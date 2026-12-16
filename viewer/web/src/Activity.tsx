import { useEffect, useRef, useState } from "react";
import { Activity, X } from "lucide-react";
import { api, type BackgroundJob, type Selection, type Snapshot, type WorkspaceEvent } from "./api/client";
import { currentReads, receiptDetail, ReceiptQueue, type Receipt } from "./receipts";
import { trackRevision } from "./projectModels";

type Row = {
  id: string;
  label: string;
  when: number;
  detail: string;
  running?: boolean;
  issue?: boolean;
  agent?: string;
};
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
  "part.fillet": "Rounding edges",
  "part.primitive": "Building a solid",
  "mesh.primitive": "Building a mesh",
  "part.hole": "Cutting a hole",
  "part.chamfer": "Beveling edges",
  "part.extrude": "Extruding a profile",
  "measure.distance": "Measuring distance",
  "measure.thickness": "Checking wall thickness",
  "measure.mass": "Calculating mass",
  "check.fdm": "Checking printability",
  "slice.run": "Slicing",
  "gcode.fill": "Checking layer fill",
  "fe.voxel_static": "Solving static loads",
};
const text = (value: unknown) => (typeof value === "string" ? value.slice(0, 128) : "");

export function useActivity() {
  const [history, setHistory] = useState<Row[]>([]);
  const [update, setUpdate] = useState<Update>();
  const notice = useRef<HTMLDivElement>(null);
  const [unseen, setUnseen] = useState(new Map<string, number>());
  const reviewed = (model: string, v: number) => {
    setUnseen((old) => trackRevision(old, model, v, true));
    setUpdate((old) => (old && !old.race && old.model === model && old.v === v ? undefined : old));
  };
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
      setUnseen(new Map());
      setUpdate(undefined);
      setHistory((rows) =>
        rows.map((row) => (row.running ? { ...row, running: false, detail: "Connection interrupted" } : row)),
      );
      return;
    }
    if (entry.ev === "trash" && typeof entry.name === "string" && typeof entry.trashed === "boolean") {
      const label = (entry.trashed ? "Moved to trash · " : "Restored · ") + text(entry.name);
      setHistory((rows) => [{ id: label + now, label, when: now, detail: actor }, ...rows].slice(0, 40));
      if (entry.trashed) {
        const model = entry.name;
        setUpdate((old) => (old?.model === model ? undefined : old));
        setUnseen((old) => trackRevision(old, model));
      }
    }
    if (entry.ev === "model" && typeof entry.name === "string" && Number.isSafeInteger(entry.v)) {
      const { name, v } = entry;
      if (entry.by?.via !== "viewer" || entry.race) {
        setUpdate({ model: name, v: v!, race: entry.race === true });
        setUnseen((old) => trackRevision(old, name, v!));
      }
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
    const agent = entry.by?.via === "mcp" || entry.by?.via === "jsonl" ? actor : undefined;
    const issue = !running && entry.ok === false;
    const label = running
      ? Object.hasOwn(messages, op)
        ? messages[op]
        : op.replaceAll(".", " · ").replaceAll("_", " ")
      : op;
    const elapsed = typeof entry.ms === "number" ? " · " + entry.ms.toLocaleString() + " ms" : "";
    let detail =
      actor + (running ? " · Running" : issue ? " · Failed " + text(entry.error) : " · Completed") + elapsed;
    if (issue && entry.error === "Client disconnected")
      detail = actor + " stopped before the operation finished";
    if (!running && !issue && /^j:[a-f0-9]{8,64}$/.test(text(entry.job)))
      detail = actor + " · Submitted " + entry.job + elapsed;
    if (confirmed.length) {
      setReceipts((previous) => [...confirmed, ...previous].slice(0, 500));
      detail =
        confirmed.slice(0, 3).map(receiptDetail).join(" · ") +
        (confirmed.length > 3 ? " · More receipts on the notes" : "") +
        elapsed;
    }
    setHistory((rows) =>
      [{ id, label, when: now, detail, running, issue, agent }, ...rows.filter((row) => row.id !== id)].slice(
        0,
        40,
      ),
    );
  };
  useEffect(() => {
    if (!update || update.race) return;
    // Keep an action reachable while someone is reading it or tabbing between
    // buttons. Do not have a previous timer dismiss an arriving replacement.
    const expire = () => {
      if (notice.current?.matches(":hover,:focus-within")) {
        timer = setTimeout(expire, 1000);
      } else setUpdate((old) => (old === update ? undefined : old));
    };
    let timer = setTimeout(expire, 10000);
    return () => clearTimeout(timer);
  }, [update]);
  return { event, history, read, update, unseen, reviewed, notice, dismiss: () => setUpdate(undefined) };
}

function active(job: BackgroundJob) {
  return !job.stale && (job.state === "running" || job.state === "queued");
}

function jobState(job: BackgroundJob) {
  if (job.stale) return "No recent update";
  const label = {
    queued: "Queued",
    running: "Running",
    done: "Finished",
    cancelled: "Cancelled",
    failed: "Failed",
  };
  const percent =
    job.state === "running" && job.progress != null && job.progress > 0
      ? " · " + Math.floor(job.progress * 100) + "%"
      : "";
  return label[job.state] + percent;
}

function BackgroundJobs({ jobs, copy }: { jobs: BackgroundJob[]; copy: (text: string) => void }) {
  if (!jobs.length) return null;
  return (
    <section className="background-jobs" aria-label="Recent background jobs">
      <h3>Recent background jobs</h3>
      <p>Last reports in this folder. A finished operation can still have a failing check.</p>
      {[...jobs]
        .sort((a, b) => Number(active(b)) - Number(active(a)))
        .map((job) => (
          <div key={job.id} className="activity-row">
            <strong>{job.op}</strong>
            <b className={job.state === "failed" || job.stale ? "warning" : ""}>{jobState(job)}</b>
            <small>
              Last update · {new Date(job.updated * 1000).toLocaleString()}
              {job.error && " · " + job.error}
            </small>
            {active(job) && (
              <progress
                aria-label={"Progress of " + job.id}
                max={1}
                value={job.state === "running" && job.progress ? job.progress : undefined}
              />
            )}
            {job.stale && <small>Check this ID with your AI before starting another job.</small>}
            <div className="job-ids">
              <button
                type="button"
                onClick={() => copy(job.id)}
                title="Copy job ID"
                aria-label={"Copy job ID " + job.id}
              >
                {job.id}
              </button>
              {job.result && (
                <button
                  type="button"
                  title="Copy result ID"
                  aria-label={"Copy result ID " + job.result}
                  onClick={() => copy(job.result!)}
                >
                  {job.result}
                </button>
              )}
            </div>
          </div>
        ))}
    </section>
  );
}

export function ActivityLog({
  history,
  snapshot,
  copy,
}: {
  history: Row[];
  snapshot: Snapshot;
  copy: (text: string) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [explanations, setExplanations] = useState<Record<string, string>>({});
  const last = useRef<{ inst: string; states: Map<string, string> } | undefined>(undefined);
  const [notice, setNotice] = useState<BackgroundJob>();
  useEffect(() => {
    const jobs = snapshot.background ?? [];
    const previous = last.current;
    last.current = { inst: snapshot.inst, states: new Map(jobs.map((job) => [job.id, job.state])) };
    if (previous?.inst !== snapshot.inst) {
      setNotice(undefined);
      return;
    }
    const finished = jobs.find(
      (job) =>
        ["done", "cancelled", "failed"].includes(job.state) &&
        previous.states.get(job.id) !== job.state &&
        (previous.states.has(job.id) || Math.abs(Date.now() - job.updated * 1000) < 15000),
    );
    if (finished) setNotice(finished);
  }, [snapshot.background, snapshot.inst]);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(undefined), 15000);
    return () => clearTimeout(timer);
  }, [notice]);
  const explain = async (op: string) => {
    try {
      const { doc } = await api<{ doc: string }>("explain?op=" + encodeURIComponent(op));
      setExplanations((old) => ({ ...old, [op]: doc }));
    } catch {
      setExplanations((old) => ({ ...old, [op]: "No local description available." }));
    }
  };
  const working = history.find((row) => row.running && row.agent) ?? history.find((row) => row.running);
  const here = snapshot.ai.sessions.filter((s) => s.here).map((s) => s.name);
  const running = snapshot.background?.find(active);
  const recent = notice || running;
  const summary = recent && recent.op + " · " + jobState(recent);
  const live = working?.agent && working.agent + " · " + working.label;
  const label = live || summary || working?.label || here.join(", ");
  return (
    <>
      <button
        className={
          "activity-button" +
          (working || running || notice ? " working" : "") +
          (notice ? " notified" : "") +
          (live ? " agent-working" : "")
        }
        onClick={() => {
          setNotice(undefined);
          dialog.current?.showModal();
        }}
        aria-label={label ? "Workspace activity · " + label : "Workspace activity"}
        title={live || summary || working?.detail || "Workspace activity"}
      >
        <Activity />
        <span>{label || "Activity"}</span>
      </button>
      <span className="job-announcement" role="status">
        {notice && notice.op + " · " + jobState(notice)}
      </span>
      <dialog className="activity-dialog connect-dialog" ref={dialog} aria-label="Workspace activity">
        <div className="panel-title">
          Workspace activity
          <button aria-label="Close activity" onClick={() => dialog.current?.close()}>
            <X />
          </button>
        </div>
        <div className="dialog-content">
          <h3>{snapshot.folder.name}</h3>
          <BackgroundJobs jobs={snapshot.background ?? []} copy={copy} />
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
              <strong>{session.name}</strong> ·{" "}
              {session.here ? "In this project" : "Working in " + session.folder}
              {session.following ? " · Follows viewer" : " · Pinned"}
              <br />
              Scripts {session.scripts ? "enabled" : "off"} · Plugins {session.plugins ? "enabled" : "off"}
              {session.engine && " · Engine " + session.engine}
            </p>
          ))}
          {!!snapshot.background?.length && <h3>Session activity</h3>}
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
