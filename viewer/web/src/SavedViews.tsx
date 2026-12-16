import { useEffect, useRef, useState } from "react";
import { Bookmark, Check, Copy, Save, Trash2, X } from "lucide-react";
import { api, type Pose } from "./api/client";
import type { Flags, Stage } from "./viewport/scene";
import { appearances, type Appearance } from "./viewport/appearance";
import "./SavedViews.css";

export type Capture = {
  model: string;
  v: number;
  hash: string;
  camera: ReturnType<Stage["cameraState"]>;
  pose: Pose;
  hidden: string[];
  explode: number;
  flags: Flags;
  appearance?: Appearance & { ambient: boolean };
};
export type BookmarkView = Capture & { id: string; label: string; available: boolean };
type State = { views: BookmarkView[]; rev: number; ignored: number };
type Props = {
  capture: Capture;
  writable: boolean;
  show: (item: BookmarkView) => boolean;
  close: () => void;
};

const human = (e: unknown) => (e instanceof Error ? e.message : "Saved view unavailable.");
function details(row: Capture) {
  return [
    row.camera.ortho ? "Orthographic" : "Perspective",
    ...(row.appearance && row.appearance.mode !== "cad" ? [appearances[row.appearance.mode]] : []),
    ...(row.appearance?.ambient ? ["Ambient occlusion"] : []),
    ...Object.entries(row.pose).map(([k, v]) => k + " " + Number(v.toFixed(3))),
    ...(row.flags.section ? [row.flags.box ? "Section box" : "Section " + row.flags.axis.toUpperCase()] : []),
    ...(row.hidden.length ? [row.hidden.length + " hidden"] : []),
    ...(row.explode ? ["Exploded " + Math.round(row.explode * 100) + "%"] : []),
  ].join(" · ");
}

export function SavedViews({ capture, writable, show, close }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [state, setState] = useState<State>();
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [confirm, setConfirm] = useState("");
  const [copied, setCopied] = useState("");
  const [notice, setNotice] = useState("");
  useEffect(() => {
    const el = dialog.current!;
    el.showModal();
    const ctrl = new AbortController();
    void api<State>("views", undefined, ctrl.signal)
      .then((result) => {
        if (!ctrl.signal.aborted) setState(result);
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setError(human(e));
      });
    return () => {
      ctrl.abort();
      el.close();
    };
  }, []);
  async function change(action: "save" | "delete", row?: BookmarkView) {
    if (busy || !state || !writable) return;
    setBusy(true);
    setError("");
    setNotice("");
    setConfirm("");
    try {
      const next = await api<State>("views", {
        base_rev: state.rev,
        action,
        ...(row ? { id: row.id } : { ...capture, label: title.trim() }),
      });
      setState(next);
      if (!row) setTitle("");
      setNotice(row ? "Removed saved view." : "View saved for " + capture.model + "@v" + capture.v + ".");
    } catch (e) {
      setError(human(e));
      await api<State>("views")
        .then(setState)
        .catch(() => {});
    } finally {
      setBusy(false);
    }
  }
  async function restore(row: BookmarkView) {
    if (busy || !row.available) return;
    setBusy(true);
    setError("");
    try {
      const fresh = await api<BookmarkView>("views?id=" + encodeURIComponent(row.id));
      if (show(fresh)) close();
    } catch (e) {
      setError(human(e));
    } finally {
      setBusy(false);
    }
  }
  async function copy(row: BookmarkView) {
    const prompt =
      "Read viewer.views with view_id=" +
      row.id +
      " in this workspace. Check " +
      row.model +
      "@v" +
      row.v +
      " at the recorded joint pose. Verify your measurements on the original geometry. Use viewer.focus with this view_id to offer the same view to me.";
    try {
      await navigator.clipboard.writeText(prompt);
      setCopied(row.id);
    } catch {
      setError(prompt);
    }
  }
  return (
    <dialog
      className="views-dialog"
      ref={dialog}
      aria-label="Saved views"
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) close();
      }}
    >
      <div className="action-heading">
        <Bookmark />
        <h2>Saved views</h2>
        <button aria-label="Close saved views" disabled={busy} onClick={close}>
          <X />
        </button>
      </div>
      <div className="view-list">
        {writable && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (title.trim()) void change("save");
            }}
          >
            <b>
              {capture.model} · v{capture.v}
            </b>
            <p>{details(capture)}</p>
            <label htmlFor="saved-view-name">View name</label>
            <div>
              <input
                id="saved-view-name"
                autoComplete="off"
                maxLength={80}
                placeholder="e.g. Hinge at full travel"
                autoFocus
                disabled={busy}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
              <button className="primary" type="submit" disabled={!state || busy || !title.trim()}>
                <Save />
                Save view
              </button>
            </div>
            <small>
              Stores the camera, joint positions, visible parts and display settings for this revision. The
              model stays unchanged.
            </small>
          </form>
        )}
        {notice && <p role="status">{notice}</p>}
        {error && <p role="alert">{error}</p>}
        {state && state.ignored > 0 && (
          <p className="warning">{state.ignored} unverified views excluded from this project.</p>
        )}
        <h3>Project views</h3>
        {!state && !error && <p>Loading views…</p>}
        {state && !state.views.length && <p>No views saved in this project.</p>}
        {state?.views
          .slice()
          .reverse()
          .map((view) => (
            <article key={view.id}>
              <b dir="auto">{view.label}</b>
              <p>
                {view.model} · v{view.v} · {details(view)}
              </p>
              <small>{view.id}</small>
              {!view.available && <p className="warning">This revision is unavailable.</p>}
              <div>
                <button
                  className="soft"
                  disabled={busy || !view.available}
                  onClick={() => void restore(view)}
                >
                  Open view
                </button>
                <button disabled={busy || !view.available} onClick={() => void copy(view)}>
                  {copied === view.id ? <Check /> : <Copy />}
                  {copied === view.id ? "Copied" : "Copy for AI"}
                </button>
                {writable && (
                  <button
                    className="delete-view"
                    aria-label={"Delete view " + view.label}
                    disabled={busy}
                    onClick={() => setConfirm(view.id)}
                  >
                    <Trash2 />
                  </button>
                )}
              </div>
              {confirm === view.id && (
                <div className="confirm">
                  <button className="delete-view" disabled={busy} onClick={() => void change("delete", view)}>
                    Confirm removal
                  </button>
                  <button disabled={busy} onClick={() => setConfirm("")}>
                    Cancel
                  </button>
                </div>
              )}
            </article>
          ))}
      </div>
    </dialog>
  );
}
