import type { Selection, Snapshot, WorkspaceEvent } from "./api/client";

type Pin = [id: string, no: number, excerpt: boolean];
type Target = { name: string; v: number; hash: string; rev: number };
export type Receipt = Target & {
  call: string;
  actor: string;
  time: number;
} & ({ kind: "selection"; shown: number; total: number } | { kind: "notes"; pins: Pin[] });

function isPin(pin: unknown): pin is Pin {
  return (
    Array.isArray(pin) &&
    pin.length === 3 &&
    typeof pin[0] === "string" &&
    /^n:[0-9a-f]{8}$/.test(pin[0]) &&
    Number.isSafeInteger(pin[1]) &&
    pin[1] > 0 &&
    typeof pin[2] === "boolean"
  );
}

function parse(event: WorkspaceEvent): Receipt | undefined {
  const row = event as WorkspaceEvent &
    Partial<Target> & {
      t?: number;
      kind?: string;
      shown?: number;
      total?: number;
      pins?: unknown[];
    };
  const { call, name, v, hash, rev, t, kind, pins, shown, total } = row;
  if (
    typeof call !== "string" ||
    !call ||
    typeof name !== "string" ||
    !/^[a-z][a-z0-9_-]{0,63}$/.test(name) ||
    !v ||
    !Number.isSafeInteger(v) ||
    v < 1 ||
    !rev ||
    !Number.isSafeInteger(rev) ||
    rev < 1 ||
    typeof hash !== "string" ||
    !/^[0-9a-f]{64}$/.test(hash) ||
    !t ||
    !Number.isFinite(t) ||
    t < 0 ||
    t > 8.64e12
  )
    return;
  const by = row.by?.client || row.by?.via;
  const actor = typeof by === "string" && by ? by.slice(0, 128) : "Local client";
  const base = { call, name, v, hash, rev, actor, time: t * 1000 };
  if (kind === "notes" && Array.isArray(pins) && pins.length && pins.length <= 32 && pins.every(isPin))
    return { ...base, kind, pins };
  if (
    kind === "selection" &&
    shown !== undefined &&
    total !== undefined &&
    Number.isSafeInteger(shown) &&
    Number.isSafeInteger(total) &&
    shown >= 0 &&
    shown <= total &&
    total <= 200
  )
    return { ...base, kind, shown, total };
}

// The signed receipt precedes execution's end event. A failed operation, a
// disconnected watcher or a generic viewer.notes completion cannot confirm a read.
export class ReceiptQueue {
  pending: Receipt[] = [];
  accept(entry: WorkspaceEvent): Receipt[] {
    if (entry.ev === "reset") this.pending = [];
    if (entry.ev === "receipt") {
      const read = parse(entry);
      if (read) this.pending = [...this.pending.slice(-999), read];
    }
    if (entry.ev !== "end" || !entry.call) return [];
    const pending = this.pending;
    this.pending = pending.filter((read) => read.call !== entry.call);
    if (entry.ok !== true || typeof entry.op !== "string") return [];
    const op = entry.op.split("@")[0];
    return pending.filter((read) => read.call === entry.call && "viewer." + read.kind === op);
  }
}

const ref = (row: Target) => row.name + "@v" + row.v;
const time = (row: Receipt) => new Date(row.time).toLocaleTimeString();

export function receiptDetail(row: Receipt) {
  if (row.kind === "selection") {
    const count = row.total ? " · " + row.shown + " of " + row.total + (row.total === 1 ? " item" : " items") : "";
    return (
      row.actor + " retrieved " + (row.total ? "selection" : "whole model selection") + " · " + ref(row) + count
    );
  }
  const pins = row.pins.map(([, no, short]) => "#" + no + (short ? " (excerpt)" : ""));
  return row.actor + " retrieved " + pins.join(", ") + " · " + ref(row);
}

export function currentReads(reads: Receipt[], snapshot: Snapshot | undefined, model: string, item?: Selection) {
  let selection: string | undefined;
  const noteLabels = new Map<string, string>();
  const result = () => ({
    selection,
    notes: noteLabels.size
      ? noteLabels.size +
        (noteLabels.size === 1 ? " note retrieved" : " notes retrieved") +
        " · See the receipts below."
      : undefined,
    noteLabels,
  });
  if (!snapshot || !reads.length) return result();
  const pick = snapshot.selection;
  const notes = new Map(snapshot.notes.notes.map((note) => [note.id, note]));
  for (const row of reads) {
    const version = snapshot.models.find((m) => m.name === row.name)?.versions.find((r) => r.v === row.v);
    if (version?.hash !== row.hash) continue;
    if (row.kind === "selection") {
      if (
        selection ||
        !pick.verified ||
        !pick.active ||
        pick.rev !== row.rev ||
        model !== ref(row) ||
        pick.hash !== row.hash ||
        pick.model !== row.name ||
        pick.v !== row.v ||
        pick.items.length !== row.total
      )
        continue;
      if (
        item
          ? !pick.items
              .slice(0, row.shown)
              .some(
                (hit) =>
                  hit.kind === item.kind &&
                  (hit.ref || "") === (item.ref || "") &&
                  JSON.stringify(hit.at_mm) === JSON.stringify(item.at_mm),
              )
          : row.total !== 0
      )
        continue;
      selection = receiptDetail(row) + " · " + time(row);
    } else if (snapshot.notes.rev === row.rev) {
      for (const [id, no, short] of row.pins) {
        const note = notes.get(id);
        if (
          !noteLabels.has(id) &&
          note?.verified &&
          note.no === no &&
          note.model === row.name &&
          note.v === row.v &&
          note.hash === row.hash
        )
          noteLabels.set(id, row.actor + " retrieved " + (short ? "an excerpt" : "this note") + " · " + time(row));
      }
    }
  }
  return result();
}
