import { useEffect, useRef, useState } from "react";
import { Focus } from "lucide-react";
import { api, type Pose, type Vec, type ReportDistance, type Snapshot } from "./api/client";
import type { BookmarkView } from "./SavedViews";
import "./FocusCallout.css";

export type FocusItem = {
  id: string;
  model: string;
  v: number;
  hash: string;
  ref?: string;
  at_mm?: Vec;
  pose: Pose;
  result?: string;
  finding?: string;
  text: string;
  expires: number;
  view?: BookmarkView;
  dimension?: ReportDistance;
};

type Props = {
  item?: FocusItem | null;
  writable: boolean;
  show: (item: FocusItem) => boolean | Promise<boolean>;
  stopFollowing?: () => void;
};

export function FocusCallout({ item, writable, show, stopFollowing }: Props) {
  const [hidden, setHidden] = useState("");
  const [pending, setPending] = useState("");
  const [failure, setFailure] = useState("");
  const active = useRef(item?.id);
  active.current = item?.id;
  const id = item?.id;
  const expiry = item?.expires;
  useEffect(() => {
    setFailure("");
    if (!id || !expiry) return;
    const timer = setTimeout(() => setHidden(id), Math.max(0, Math.ceil(expiry * 1000 - Date.now())));
    return () => clearTimeout(timer);
  }, [id, expiry]);

  if (!item || hidden === item.id || item.expires * 1000 <= Date.now()) return null;
  const busy = pending === item.id;
  const target = item.model + "@v" + item.v + (item.ref ? "::" + item.ref : "");
  const act = async (callout: FocusItem, open: boolean) => {
    if (busy || active.current !== callout.id || callout.expires * 1000 <= Date.now()) return;
    setPending(callout.id);
    setFailure("");
    try {
      if (open && callout.view) {
        const fresh = await api<BookmarkView>("views?id=" + encodeURIComponent(callout.view.id));
        if (active.current !== callout.id || fresh.hash !== callout.hash) return;
      }
      if (open && callout.result) {
        const fresh = await api<Snapshot>("state");
        if (active.current !== callout.id || fresh.focus?.id !== callout.id)
          throw Error("The referenced result changed or expired. Ask the AI to check it again.");
      }
      if (open && !(await show(callout))) return;
      if (writable) await api("focus/dismiss", { id: callout.id });
      if (active.current === callout.id) setHidden(callout.id);
    } catch (e) {
      if (active.current === callout.id)
        setFailure(e instanceof Error ? e.message : "The request is unavailable.");
    } finally {
      setPending((previous) => (previous === callout.id ? "" : previous));
    }
  };
  return (
    <section className="focus-callout float" aria-label="AI callout">
      <div role="status" aria-live="polite" aria-atomic="true" tabIndex={0}>
        <strong>
          <Focus aria-hidden="true" /> AI callout
        </strong>
        <p>
          <bdi>{target}</bdi>
        </p>
        {item.view && (
          <p>
            Saved view · <bdi>{item.view.label}</bdi>
          </p>
        )}
        {item.result && (
          <p>
            <span className="focus-result">{item.result}</span>
            {item.finding && " · Finding " + item.finding}
          </p>
        )}
        {item.dimension && (
          <p>
            {item.dimension.mode === "min" ? "Minimum" : "Maximum"} distance ·{" "}
            {item.dimension.distance_mm.toLocaleString("en-US", { maximumSignificantDigits: 8 })} mm
          </p>
        )}
        {item.text && (
          <p className="focus-message" dir="auto">
            {item.text}
          </p>
        )}
        {failure && <p className="warning">{failure}</p>}
      </div>
      <div className="focus-actions">
        <button type="button" className="primary" disabled={busy} onClick={() => void act(item, true)}>
          Show
        </button>
        <button type="button" disabled={busy} onClick={() => void act(item, false)}>
          Dismiss
        </button>
        {stopFollowing && (
          <button type="button" onClick={stopFollowing}>
            Stop following
          </button>
        )}
      </div>
    </section>
  );
}
