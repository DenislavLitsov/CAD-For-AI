import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { AppWindow, FileBox, Folder, PanelsTopLeft, RefreshCw, X } from "lucide-react";
import { api } from "./api/client";
import "./ViewerSessions.css";

type Viewer = {
  id: string;
  name: string;
  kind: "home" | "file" | "project";
  app: "browser" | "desktop";
  engine: string;
  clients: number;
  busy: boolean;
  ai_folder: boolean;
  idle_s: number;
  idle_limit_s: number | null;
};
type Inventory = { current: string; viewers: Viewer[]; idle_s: number };
type Review = { viewers: Viewer[]; idleOnly: boolean };
type Props = {
  stopped: () => void;
  protectDraft: boolean;
  iconOnly?: boolean;
  disabled?: boolean;
};

function duration(seconds: number) {
  if (seconds < 60) return "<1 min";
  if (seconds < 3600) return Math.floor(seconds / 60) + " min";
  return Math.floor(seconds / 3600) + " h";
}

function protectedBy(viewer: Viewer, current: boolean, draft: boolean) {
  if (viewer.app === "desktop") return "Close from its desktop window";
  if (current && draft) return "Save or discard the draft first";
  if (viewer.busy) return "Operation in progress";
  if (viewer.clients > (current ? 1 : 0)) return "In use by another tab";
  return "";
}

export function ViewerSessions({ iconOnly, disabled, ...props }: Props) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        disabled={disabled}
        className={iconOnly ? "viewers-launch" : "subtle"}
        title="Running viewers"
        aria-label="Running viewers"
        aria-haspopup="dialog"
      >
        <PanelsTopLeft aria-hidden />
        {!iconOnly && "Running viewers"}
      </button>
      {open && createPortal(<SessionsDialog {...props} close={() => setOpen(false)} />, document.body)}
    </>
  );
}

function SessionsDialog({ stopped, protectDraft, close }: Props & { close: () => void }) {
  const node = useRef<HTMLDialogElement>(null);
  const reviewButton = useRef<HTMLButtonElement>(null);
  const refresh = useRef<HTMLButtonElement>(null);
  const [list, setList] = useState<Inventory>();
  const [review, setReview] = useState<Review>();
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  const [error, setError] = useState("");
  const [receipt, setReceipt] = useState("");

  useEffect(() => {
    const current = node.current!;
    current.showModal();
    return () => current.close();
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    setError("");
    setList(undefined);
    api<Inventory>("instances", undefined, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setList(result);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(e.message);
      });
    return () => controller.abort();
  }, [reload]);
  useEffect(() => {
    if (review) reviewButton.current?.focus();
    else refresh.current?.focus();
  }, [review]);

  function prepare(viewers: Viewer[], idleOnly: boolean) {
    setError("");
    setReceipt("");
    setReview({ viewers, idleOnly });
  }
  function dismiss() {
    if (busy) return;
    if (review) setReview(undefined);
    else close();
  }
  async function apply() {
    if (!review || !list || busy) return;
    const ids = review.viewers.map((v) => v.id);
    if (ids.includes(list.current) && protectDraft) {
      setError("Save your draft before stopping this viewer.");
      return;
    }
    setBusy(true);
    try {
      const { results } = await api<{
        results: { id: string; status: string }[];
      }>("instances", { ids, idleOnly: review.idleOnly });
      const stopping = results.filter((r) => r.status === "stopping");
      if (stopping.some((r) => r.id === list.current)) {
        sessionStorage.removeItem("viewer-session");
        stopped();
        return;
      }
      const skipped = results.length - stopping.length;
      setReceipt(
        "Stop requested for " +
          stopping.length +
          (skipped ? ". Kept " + skipped + " because the viewer changed or is in use." : "."),
      );
      setReview(undefined);
      setReload((n) => n + 1);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Refresh the list and check the viewer.");
    } finally {
      setBusy(false);
    }
  }

  const idle =
    list?.viewers
      .filter((v) => v.id !== list.current && !protectedBy(v, false, false) && v.idle_s >= list.idle_s)
      .slice(0, 64) ?? [];
  const selected = review?.viewers;
  return (
    <dialog
      className="connect-dialog viewer-sessions"
      ref={node}
      aria-label="Running viewers"
      onCancel={(e) => {
        e.preventDefault();
        // React portals still bubble native dialog cancellation to Projects.
        e.stopPropagation();
        dismiss();
      }}
      onDragOver={e=>{ e.stopPropagation(); e.preventDefault(); }}
      onDrop={e=>{ e.stopPropagation(); e.preventDefault(); }}
    >
      <div className="panel-title">
        <h2>{review ? "Stop selected viewers?" : "Running viewers"}</h2>
        <button aria-label="Close running viewers" title="Close" disabled={busy} onClick={dismiss}>
          <X aria-hidden />
        </button>
      </div>
      <div className="session-body">
        {error && <p role="alert">{error}</p>}
        {receipt && <p role="status">{receipt}</p>}
        {review ? (
          <p>
            These local servers will stop. Temporary previews and unsaved viewer state will be lost. Saved
            projects and AI connections stay in place.
          </p>
        ) : (
          <p>Closing a browser tab can leave its viewer running. Stop unused viewers here to free memory.</p>
        )}
        {!list && !error && <p role="status">Checking local viewers…</p>}
        {list && (
          <ul>
            {(selected ?? list.viewers).map((v) => {
              const current = v.id === list.current;
              const reason = protectedBy(v, current, protectDraft);
              const Icon = v.kind === "project" ? Folder : v.kind === "file" ? FileBox : AppWindow;
              return (
                <li key={v.id}>
                  <div>
                    <h3>
                      <Icon aria-hidden />
                      <bdi>{v.name}</bdi>
                    </h3>
                    <div className="session-info">
                      {current && <strong>This viewer</strong>}
                      {v.ai_folder && <strong>AI folder</strong>}
                      <span>{v.app === "desktop" ? "Desktop" : "Browser"}</span>
                      <span>
                        {v.clients
                          ? v.clients + (v.clients === 1 ? " connection" : " connections")
                          : "Idle " + duration(v.idle_s)}
                      </span>
                    </div>
                    <small>
                      Engine {v.engine} · ID {v.id}
                    </small>
                    {reason && !review && <p>{reason}</p>}
                  </div>
                  {!review && !reason && (
                    <button
                      className="subtle"
                      aria-label={"Stop " + (current ? "this viewer" : v.name)}
                      onClick={() => prepare([v], false)}
                    >
                      Stop
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
      <div className="session-controls">
        {review ? (
          <>
            <button ref={reviewButton} onClick={dismiss} disabled={busy}>
              Cancel
            </button>
            <button className="primary" onClick={apply} disabled={busy}>
              {busy ? "Stopping…" : "Confirm stop"}
            </button>
          </>
        ) : (
          <>
            <button
              ref={refresh}
              onClick={() => {
                setReceipt("");
                setReload((n) => n + 1);
              }}
            >
              <RefreshCw aria-hidden /> Refresh
            </button>
            <button
              className="subtle"
              title="Disconnected for at least 30 minutes"
              disabled={!idle.length}
              onClick={() => prepare(idle, true)}
            >
              Stop idle ({idle.length})
            </button>
          </>
        )}
      </div>
    </dialog>
  );
}
