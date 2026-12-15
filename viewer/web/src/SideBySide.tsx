import { useEffect, useRef, useState } from "react";
import { ArrowRight, Columns2, Maximize, X } from "lucide-react";
import { api, type MousePreset, type Version } from "./api/client";
import type { Diff } from "./Comparison";
import type { Stage } from "./viewport/scene";
import { SplitScene, type SplitAxis } from "./viewport/split";
import "./SideBySide.css";

export type Revisions = { before: Version; after: Version; model: string };
export type Pair = Revisions & { report: Diff };
function modified(data: Diff["data"]) {
  return Array.from(new Set([...data.faces_changed.rows, ...data.faces_moved.rows].map(([name]) => name)));
}
const signed = (n: number) =>
  n.toLocaleString("en-US", { signDisplay: "exceptZero", maximumFractionDigits: 4 });

export function LiveChanges({
  revisions,
  stage,
  split,
  dismiss,
}: {
  revisions: Revisions;
  stage: Stage;
  split: (pair: Pair) => void;
  dismiss: () => void;
}) {
  const { model, before, after } = revisions;
  const [report, setReport] = useState<Diff>();
  const [failed, setFailed] = useState(false);
  const expired = useRef(dismiss);
  expired.current = dismiss;
  useEffect(() => {
    setReport(undefined);
    setFailed(false);
    const ctrl = new AbortController();
    let hide: ReturnType<typeof setTimeout>;
    const timeout = setTimeout(() => {
      void api<Diff>("compare", { model, v: after.v, against: before.v }, ctrl.signal)
        .then((result) => {
          if (ctrl.signal.aborted) return;
          if (result.current !== after.hash || result.earlier !== before.hash)
            throw Error("Stale comparison");
          stage.highlightChanges(result.data.faces_added, modified(result.data));
          setReport(result);
        })
        .catch(() => {
          if (!ctrl.signal.aborted) setFailed(true);
        })
        .finally(() => {
          if (!ctrl.signal.aborted) hide = setTimeout(() => expired.current(), 15000);
        });
    }, 250);
    return () => {
      clearTimeout(timeout);
      clearTimeout(hide);
      ctrl.abort();
      stage.highlightChanges();
    };
  }, [revisions, stage]);
  return (
    <section className="live-diff float" aria-label="Recent changes">
      <div role="status">
        <strong>
          v{before.v} <ArrowRight /> v{after.v}
        </strong>
        {report ? (
          <p>
            <span className="diff-changed">{modified(report.data).length} changed</span> ·{" "}
            <span className="diff-added">{report.data.faces_added.length} added</span> ·{" "}
            {report.data.faces_removed.length} removed
          </p>
        ) : (
          <p>{failed ? "Change summary unavailable" : "Checking changes…"}</p>
        )}
      </div>
      {report && (
        <button
          aria-label="Review side by side"
          title="Review side by side"
          onClick={() => split({ ...revisions, report })}
        >
          <Columns2 />
        </button>
      )}
      <button aria-label="Hide recent changes" onClick={dismiss}>
        <X />
      </button>
    </section>
  );
}

export function SideBySide({ pair, mouse, close }: { pair: Pair; mouse: MousePreset; close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null),
    canvas = useRef<HTMLCanvasElement>(null);
  const stage = useRef<SplitScene | null>(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  const [highlight, setHighlight] = useState(true);
  const [swipe, setSwipe] = useState(false);
  const [divider, setDivider] = useState(50);
  function slide(event: React.PointerEvent<HTMLDivElement>) {
    const rect = event.currentTarget.parentElement!.getBoundingClientRect();
    setDivider(Math.min(100, Math.max(0, Math.round((100 * (event.clientX - rect.left)) / rect.width))));
  }
  useEffect(() => {
    if (ready) stage.current?.swipe(swipe ? divider : null);
  }, [ready, swipe, divider]);
  const {
    model,
    before,
    after,
    report: { data },
  } = pair;
  useEffect(() => {
    const el = dialog.current!;
    el.showModal();
    let active = true;
    try {
      const viewer = new SplitScene(canvas.current!, mouse);
      stage.current = viewer;
      void viewer
        .load(model, [before, after], {
          added: data.faces_added,
          removed: data.faces_removed,
          modified: modified(data),
        })
        .then(() => {
          if (active) {
            setReady(true);
            canvas.current?.focus({ preventScroll: true });
          }
        })
        .catch((e) => {
          if (active) setError(e.message);
        });
    } catch {
      setError("WebGL could not start a comparison window. Try the overlay instead.");
    }
    return () => {
      active = false;
      stage.current?.close();
      stage.current = null;
      el.close();
    };
  }, [pair, mouse]);
  return (
    <dialog
      aria-label="Side by side"
      className="split-dialog"
      ref={dialog}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
    >
      <div className="action-heading">
        <Columns2 />
        <h2>Side by side</h2>
        <span>{model}</span>
        <button aria-label="Close side by side" onClick={close}>
          <X />
        </button>
      </div>
      <div className="split-tools">
        <button disabled={!ready} onClick={() => stage.current?.fit("Fit")}>
          <Maximize />
          Fit both
        </button>
        <select
          aria-label="View both revisions"
          disabled={!ready}
          value=""
          onChange={(e) => stage.current?.fit(e.target.value as SplitAxis)}
        >
          <option value="" disabled>
            View
          </option>
          {["3D", "Top", "Front", "Right"].map((axis) => (
            <option key={axis}>{axis}</option>
          ))}
        </select>
        <label>
          <input
            type="checkbox"
            checked={highlight}
            disabled={!ready}
            onChange={(e) => {
              setHighlight(e.target.checked);
              stage.current?.highlight(e.target.checked);
            }}
          />
          Highlight differences
        </label>
        <button aria-pressed={swipe} disabled={!ready} onClick={() => setSwipe(!swipe)}>
          Swipe
        </button>
        <small>
          {swipe
            ? "Move the divider to reveal either revision"
            : "Shared scale · Drag to orbit · Scroll to zoom"}
        </small>
      </div>
      <div className={"split-content" + (swipe ? " split-swipe" : "")}>
        <canvas ref={canvas} tabIndex={0} aria-label="Linked revision views" role="img" />
        <span className="split-before">v{before.v}</span>
        <span className="split-after">v{after.v}</span>
        {swipe && ready && (
          <div
            className="split-divider"
            style={{ left: divider + "%" }}
            role="slider"
            tabIndex={0}
            aria-label="Revision divider"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={divider}
            aria-valuetext={divider + "% v" + before.v + " · " + (100 - divider) + "% v" + after.v}
            onPointerDown={(e) => {
              if (!e.isPrimary || e.button !== 0) return;
              e.currentTarget.focus({ preventScroll: true });
              e.currentTarget.setPointerCapture(e.pointerId);
            }}
            onPointerMove={(e) => {
              if (e.currentTarget.hasPointerCapture(e.pointerId)) slide(e);
            }}
            onDoubleClick={() => setDivider(50)}
            onKeyDown={(e) => {
              const step = e.shiftKey ? 10 : 1;
              const values: Record<string, number> = {
                ArrowLeft: divider - step,
                ArrowDown: divider - step,
                ArrowRight: divider + step,
                ArrowUp: divider + step,
                PageUp: divider + 10,
                PageDown: divider - 10,
                Home: 0,
                End: 100,
              };
              if (!Object.hasOwn(values, e.key)) return;
              e.preventDefault();
              setDivider(Math.max(0, Math.min(100, values[e.key])));
            }}
          >
            <span
              aria-hidden
              style={{
                transform: divider < 8 ? "translateX(50%)" : divider > 92 ? "translateX(-50%)" : undefined,
              }}
            >
              ↔
            </span>
          </div>
        )}
        {!ready && (
          <div className="split-loading" role={error ? "alert" : "status"}>
            {error || "Loading both revisions…"}
          </div>
        )}
      </div>
      <div className="split-info">
        <div>
          <b>
            v{after.v} minus v{before.v}
          </b>
          <span>{signed(data.d_volume_mm3)} mm³</span>
          <span>{signed(data.d_area_mm2)} mm²</span>
        </div>
        <div>
          <span className="diff-changed">{modified(data).length} changed</span>
          <span className="diff-added">{data.faces_added.length} added</span>
          <span className="diff-removed">{data.faces_removed.length} removed</span>
        </div>
      </div>
    </dialog>
  );
}
