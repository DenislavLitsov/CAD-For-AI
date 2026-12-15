import { useEffect, useRef, useState } from "react";
import { Activity, X } from "lucide-react";
import { api, type Selection, type Snapshot, type WorkspaceEvent } from "./api/client";
import { currentReads, receiptDetail, ReceiptQueue, type Receipt } from "./receipts";

type Row = { id: string; label: string; when: number; detail: string; running?: boolean; issue?: boolean };
type Update = { model: string; v: number; race: boolean };
const messages: Record<string, string> = {
  "viewer.selection": "Reading selection",
  "viewer.notes": "Reviewing notes",
  "asm.interference": "Checking part clearance",
  "asm.pose": "Moving assembly",
  "asm.sweep": "Checking motion",
  "asm.create": "Building assembly",
  "io.read": "Importing geometry",
  "io.write": "Exporting model",
  "model.diff": "Comparing versions",
  "measure.mass": "Calculating mass",
  "check.fdm": "Checking printability",
};
const text = (value: unknown) => (typeof value === "string" ? value.slice(0, 128) : "");

export function useActivity() {
  const [history, setHistory] = useState<Row[]>([]);
  const [update, setUpdate] = useState<Update>();
  const queue = useRef(new ReceiptQueue());
  const [receipts, setReceipts] = useState<Receipt[]>([]);
  const read = (snapshot: Snapshot | undefined, model: string, item?: Selection) =>
    currentReads(receipts, snapshot, model, item);
  const event = (entry: WorkspaceEvent) => {
    const confirmed = queue.current.accept(entry);
    const now = Date.now();
    const actor = text(entry.by?.client) || text(entry.by?.via) || "Local workspace";
    if (entry.ev === "reset") {
      setReceipts([]);
      setHistory((rows) =>
        rows.map((row) => (row.running ? { ...row, running: false, detail: "Connection interrupted" } : row)),
      );
      return;
    }
    if (entry.ev === "trash" && typeof entry.name === "string" && typeof entry.trashed === "boolean") {
      const label = (entry.trashed ? "Moved to trash · " : "Restored · ") + text(entry.name);
      setHistory((rows) => [{ id: label + now, label, when: now, detail: actor }, ...rows].slice(0, 40));
      if (entry.trashed) setUpdate((old) => (old?.model === entry.name ? undefined : old));
    }
    if (entry.ev === "model" && typeof entry.name === "string" && Number.isSafeInteger(entry.v)) {
      const { name, v } = entry;
      setUpdate({ model: name, v: v!, race: entry.race === true });
      setHistory((rows) =>
        [{ id: name + "@v" + v, label: "Saved " + name + " v" + v, when: now, detail: actor }, ...rows].slice(
          0,
          40,
        ),
      );
    }
    if (entry.ev !== "start" && entry.ev !== "end") return;
    const op = text(entry.op).split("@")[0];
    if (!op || !text(entry.call)) return;
    const id = text(entry.call);
    const running = entry.ev === "start";
    const issue = !running && entry.ok === false;
    const label = running
      ? Object.hasOwn(messages, op)
        ? messages[op]
        : op.replaceAll(".", " · ").replaceAll("_", " ")
      : op;
    const elapsed = typeof entry.ms === "number" ? " · " + entry.ms.toLocaleString() + " ms" : "";
    let detail =
      actor + (running ? " · Running" : issue ? " · Failed " + text(entry.error) : " · Completed") + elapsed;
    if (confirmed.length) {
      setReceipts((previous) => [...confirmed, ...previous].slice(0, 500));
      detail =
        confirmed.slice(0, 3).map(receiptDetail).join(" · ") +
        (confirmed.length > 3 ? " · More receipts on the notes" : "") +
        elapsed;
    }
    setHistory((rows) =>
      [{ id, label, when: now, detail, running, issue }, ...rows.filter((row) => row.id !== id)].slice(0, 40),
    );
  };
  useEffect(() => {
    if (!update || update.race) return;
    const timer = setTimeout(() => setUpdate(undefined), 10000);
    return () => clearTimeout(timer);
  }, [update]);
  return { event, history, read, update, dismiss: () => setUpdate(undefined) };
}

export function ActivityLog({ history, snapshot }: { history: Row[]; snapshot: Snapshot }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [explanations, setExplanations] = useState<Record<string, string>>({});
  const explain = async (op: string) => {
    try {
      const { doc } = await api<{ doc: string }>("explain?op=" + encodeURIComponent(op));
      setExplanations((old) => ({ ...old, [op]: doc }));
    } catch {
      setExplanations((old) => ({ ...old, [op]: "No local description available." }));
    }
  };
  const working = history.find((row) => row.running);
  const here = snapshot.ai.sessions.filter((s) => s.here).map((s) => s.name);
  return (
    <>
      <button
        className={"activity-button" + (working ? " working" : "")}
        onClick={() => dialog.current?.showModal()}
        aria-label="Workspace activity"
        title={working?.detail || "Workspace activity"}
      >
        <Activity />
        <span>{working?.label || here.join(", ") || "Activity"}</span>
      </button>
      <dialog className="activity-dialog connect-dialog" ref={dialog} aria-label="Workspace activity">
        <div className="panel-title">
          Workspace activity
          <button aria-label="Close activity" onClick={() => dialog.current?.close()}>
            <X />
          </button>
        </div>
        <div className="dialog-content">
          <h3>{snapshot.folder.name}</h3>
          {snapshot.folder.writable && (
            <p>
              {snapshot.folder.trusted
                ? "Trusted project tree."
                : "Viewer-following clients use safe mode by default."}
              {snapshot.folder.syncHint &&
                " This folder appears to sync across devices. Avoid simultaneous edits."}
            </p>
          )}
          {!!snapshot.folder.restricted?.length && (
            <details>
              <summary>Project settings that can run code</summary>
              <p>Review these files before trusting this folder.</p>
              <ul>
                {snapshot.folder.restricted.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </details>
          )}
          {snapshot.ai.sessions.map((session, i) => (
            <p key={i}>
              <strong>{session.name}</strong> · {session.here ? "In this project" : "Working in " + session.folder}
              {session.following ? " · Follows viewer" : " · Pinned"}
              <br />
              Scripts {session.scripts ? "enabled" : "off"} · Plugins {session.plugins ? "enabled" : "off"}
              {session.engine && " · Engine " + session.engine}
            </p>
          ))}
          {!history.length && <p>Changes made while this tab is open will appear here.</p>}
          {history.map((row) => (
            <div className={"activity-row" + (row.issue ? " warning" : "")} key={row.id + "-" + row.when}>
              {!row.running && /^[a-z0-9_]+\.[a-z0-9_]+$/.test(row.label) ? (
                <button
                  className="explain-op"
                  title="Explain this operation"
                  onClick={() => void explain(row.label)}
                >
                  {row.label}
                </button>
              ) : (
                <b>{row.label}</b>
              )}
              <time>{new Date(row.when).toLocaleTimeString()}</time>
              <small>{row.detail}</small>
              {Object.hasOwn(explanations, row.label) && <small>{explanations[row.label]}</small>}
            </div>
          ))}
        </div>
      </dialog>
    </>
  );
}
