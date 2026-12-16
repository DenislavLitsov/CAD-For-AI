import type { Index, Saved, Vec } from "../api/client.ts";

export type Pin = { model: string; v: number; expected: string };
export type PlateItem = {
  id: string;
  source: Pin;
  part?: string;
  at_mm?: [number, number];
  rotate_deg?: Vec;
  face?: string;
};
export type Draft = { items: PlateItem[]; bed_mm: Vec; edge_mm: number; gap_mm: number; rotate: boolean };
export type Position = {
  at_mm: [number, number];
  rotate_deg: Vec;
  size_mm: Vec;
  min_mm: Vec;
  max_mm: Vec;
  edge_mm: number;
  area_mm2: number;
  matrix: number[][];
};
export type Checked = {
  hash: string;
  ready: boolean;
  min_gap_mm: number | null;
  min_edge_mm: number;
  bed_mm: Vec;
  edge_mm: number;
  gap_mm: number;
  items: Record<string, Position>;
  issues: { kind: string; message: string; parts: string[]; shortfall_mm: number; overlap_mm2?: number }[];
};
export type SavedPlate = { model: string; v: number; hash: string };
export type StartPlate = { source: Pin; index: Index; selected?: string };
export type Destination = "show" | "slice" | "export";
export const maxItems = 128;

// Keep the opening layout distinct from the oldest remaining undo entry.
// After 51 edits, undoing the last 50 still leaves an unsaved change.
const historyLimit = 50;
export type PlateHistory = { past: Draft[]; future: Draft[]; truncated: boolean };
export function newPlateHistory(): PlateHistory {
  return { past: [], future: [], truncated: false };
}
export function recordEdit(history: PlateHistory, draft: Draft): PlateHistory {
  return {
    past: [...history.past.slice(1 - historyLimit), draft],
    future: [],
    truncated: history.truncated || history.past.length >= historyLimit,
  };
}
export function stepHistory(history: PlateHistory, draft: Draft, forward = false) {
  const { past, future } = history;
  const next = (forward ? future : past).at(-1);
  if (!next) return;
  return {
    draft: next,
    history: {
      past: forward ? [...past, draft] : past.slice(0, -1),
      future: forward ? future.slice(0, -1) : [...future, draft],
      truncated: history.truncated,
    },
  };
}
export function unsavedPlate(history: PlateHistory, initialName: string, name: string) {
  return history.truncated || history.past.length > 0 || name !== initialName;
}

export function nextName(label: string, used: Set<string>) {
  let root = label
    .toLowerCase()
    .replace(/[^a-z0-9_]+/g, "_")
    .replace(/^_+|_+$/g, "");
  if (!/^[a-z]/.test(root)) root = "part" + (root ? "_" + root : "");
  root = root.slice(0, 55);
  let id = root;
  for (let i = 2; used.has(id); i++) id = root + "_" + i;
  return id;
}
export function instances(source: Pin, parts: string[], prior: PlateItem[] = []) {
  const used = new Set(prior.map((row) => row.id));
  return (parts.length ? parts : [""]).map((part) => {
    const id = nextName(part || source.model, used);
    used.add(id);
    return { id, source, ...(part ? { part } : {}) };
  });
}

export function asManual(draft: Draft, check?: Checked): Draft {
  return {
    ...draft,
    items: draft.items.map((item) => {
      const position = check?.items[item.id];
      if (!position) return item;
      // Turn a face selection or automatic quarter-turn into an editable, explicit rotation.
      const { face: _, ...rest } = item;
      return { ...rest, at_mm: position.at_mm, rotate_deg: position.rotate_deg };
    }),
  };
}

export function opened(source: Pin, layout: Checked): Draft {
  const { bed_mm, edge_mm, gap_mm } = layout;
  const items = Object.entries(layout.items).map(([id, { at_mm, rotate_deg }]) => ({
    id,
    source,
    part: id,
    at_mm,
    rotate_deg,
  }));
  return { items, bed_mm, edge_mm, gap_mm, rotate: true };
}
export function arrange(draft: Draft): Draft {
  return { ...draft, items: draft.items.map(({ at_mm: _, ...row }) => row) };
}
export function manualFallback(draft: Draft): Draft {
  const [w, d] = draft.bed_mm;
  return { ...draft, items: draft.items.map((item) => ({ ...item, at_mm: item.at_mm ?? [w / 2, d / 2] })) };
}
export function stale(draft: Draft, models: Saved[]) {
  return draft.items.find(
    ({ source }) =>
      !models.some(
        (m) => m.name === source.model && m.versions.some((v) => v.v === source.v && v.hash === source.expected),
      ),
  );
}
export function validDraft(draft: Draft) {
  return (
    draft.bed_mm.every((v) => Number.isFinite(v) && v > 0) &&
    Number.isFinite(draft.edge_mm) &&
    draft.edge_mm >= 0 &&
    Number.isFinite(draft.gap_mm) &&
    draft.gap_mm >= 0 &&
    draft.items.length > 0 &&
    draft.items.every(
      (item) => (item.at_mm ?? []).every(Number.isFinite) && (item.rotate_deg ?? []).every(Number.isFinite),
    )
  );
}
export function rounded(n: number) {
  return Number(n.toFixed(5));
}
export function fmt(n: number) {
  return n.toLocaleString("en-US", { maximumFractionDigits: 3 });
}
