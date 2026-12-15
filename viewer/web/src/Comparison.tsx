import { useState, useEffect } from "react";
import { api, loadView, type Version, type Vec } from "./api/client";
import { Columns2 } from "lucide-react";
import type { Pair } from "./SideBySide";
import type { Stage } from "./viewport/scene";

type ChangeTable = { rows: [string, number][] };
export type Diff = {
  current: string;
  earlier: string;
  method: string;
  accuracy: { abs_mm: number };
  data: {
    d_volume_mm3: number;
    d_area_mm2: number;
    d_bbox_mm: Vec;
    faces_added: string[];
    faces_removed: string[];
    faces_changed: ChangeTable;
    faces_moved: ChangeTable;
    unchanged: number;
  };
};
const signed = (value: number) =>
  value.toLocaleString("en-US", { signDisplay: "exceptZero", maximumFractionDigits: 6 });
type Mode = "both" | "before" | "after";
type FaceChange = "Added" | "Removed" | "Moved" | "Resized";

function FaceChanges({
  change,
  faces,
  focus,
  highlighted,
}: {
  change: FaceChange;
  faces: string[] | ChangeTable["rows"];
  focus: (ref: string, removed: boolean) => void;
  highlighted?: string;
}) {
  const [limit, setLimit] = useState(40);
  if (!faces.length) return null;
  return (
    <details>
      <summary>{change} faces</summary>
      {faces.slice(0, limit).map((item) => {
        const [ref, delta] = typeof item === "string" ? [item, undefined] : item;
        const distance =
          delta === undefined
            ? ""
            : change === "Moved"
              ? " · " + delta.toFixed(4) + " mm"
              : " · " + signed(delta) + " mm²";
        return (
          <button
            className={"row" + (ref === highlighted ? " chosen" : "")}
            key={ref}
            onClick={() => focus(ref, change === "Removed")}
          >
            {ref}
            {distance}
          </button>
        );
      })}
      {faces.length > limit && (
        <button className="subtle" onClick={() => setLimit(limit + 40)}>
          Show more {change.toLowerCase()} faces
        </button>
      )}
    </details>
  );
}

export function Comparison({
  stage,
  model,
  current,
  versions,
  split,
  onBegin,
}: {
  stage: Stage;
  model: string;
  current: Version;
  versions: Version[];
  split: (pair: Pair) => void;
  onBegin: () => void;
}) {
  const [against, setAgainst] = useState(0);
  const [report, setReport] = useState<Diff>();
  const [problem, setProblem] = useState("");
  const [mode, setMode] = useState<Mode>("both");
  const [blinking, setBlinking] = useState(false);
  const [removedFocus, setRemovedFocus] = useState<string>();
  const choices = versions.filter((v) => v.v !== current.v && ["mesh", "brep"].includes(v.kind));
  const previous = versions.find((row) => row.v === against);
  useEffect(() => {
    setReport(undefined);
    setProblem("");
    setMode("both");
    setBlinking(false);
    setRemovedFocus(undefined);
    if (!previous) return;
    const ctrl = new AbortController();
    const signal = ctrl.signal;
    Promise.all([
      loadView({ model, v: against }, signal),
      api<Diff>("compare", { model, v: current.v, against }, signal),
    ])
      .then(async ([asset, diff]) => {
        if (signal.aborted) return;
        if (diff.earlier !== asset.index.hash || diff.earlier !== previous.hash || diff.current !== current.hash)
          throw Error("The requested revisions changed. Select them again.");
        const data = diff.data;
        const modified = [...data.faces_moved.rows, ...data.faces_changed.rows].map(([ref]) => ref);
        await stage.compare(asset.index, asset.glb, data.faces_added, modified, signal);
        if (!signal.aborted) setReport(diff);
      })
      .catch((e) => {
        if (!signal.aborted) setProblem(e.message);
      });
    return () => {
      ctrl.abort();
      stage.clearComparison();
    };
  }, [stage, model, current.hash, against, previous?.hash]);
  useEffect(() => {
    if (!report || !blinking) return;
    let before = true;
    stage.compareMode("before");
    setMode("before");
    const timer = setInterval(() => {
      if (document.hidden) return;
      before = !before;
      const next = before ? "before" : "after";
      stage.compareMode(next);
      setMode(next);
    }, 900);
    return () => clearInterval(timer);
  }, [stage, blinking, report]);
  if (!choices.length) return null;
  const data = report?.data;
  function focus(ref: string, removed: boolean) {
    setProblem("");
    setBlinking(false);
    if (removed) {
      if (!stage.focusRemovedFace(ref)) {
        setProblem("This face could not be focused. Check the displayed revision and any unsaved note.");
        return;
      }
      setMode("before");
      setRemovedFocus(ref);
      return;
    }
    setRemovedFocus(undefined);
    setMode("both");
    stage.compareMode("both");
    if (!stage.selectFace(ref) || !stage.focusFace(ref))
      setProblem("This face has no selectable geometry in the current display.");
  }
  const modes: { label: string; mode: Mode }[] = [
    { label: "v" + against, mode: "before" },
    { label: "Overlay", mode: "both" },
    { label: "v" + current.v, mode: "after" },
  ];
  return (
    <section className="comparison">
      <label>
        Compare with
        <select
          aria-label="Compare with"
          value={against}
          onChange={(e) => {
            onBegin();
            setAgainst(+e.target.value);
          }}
        >
          <option value="0">Off</option>
          {choices.map((r) => (
            <option key={r.v} value={r.v}>
              v{r.v} {r.op?.split("@")[0]}
            </option>
          ))}
        </select>
      </label>
      {problem ? (
        <p role="alert" className="warning">
          {problem}
        </p>
      ) : (
        previous && !report && <p role="status">Comparing revisions…</p>
      )}
      {report && data && (
        <>
          <div className="modes" role="group" aria-label="Revision display">
            {modes.map((m) => (
              <button
                key={m.mode}
                aria-pressed={mode === m.mode}
                className={mode === m.mode ? "active" : ""}
                onClick={() => {
                  setBlinking(false);
                  setRemovedFocus(undefined);
                  setProblem("");
                  stage.compareMode(m.mode);
                  setMode(m.mode);
                }}
              >
                {m.label}
              </button>
            ))}
          </div>
          {previous && (
            <button
              className="subtle"
              onClick={() => {
                setBlinking(false);
                split({ model, before: previous, after: current, report });
              }}
            >
              <Columns2 />
              Side by side
            </button>
          )}
          <button
            className="subtle"
            aria-pressed={blinking}
            onClick={() => {
              setRemovedFocus(undefined);
              setProblem("");
              setBlinking(!blinking);
            }}
          >
            {blinking ? "Stop blinking" : "Blink revisions"}
          </button>
          <p>
            Orange shows v{against}. Blue faces changed and green faces were added in v{current.v}. Pick faces on v
            {current.v}.
          </p>
          <strong>
            v{current.v} minus v{against}
          </strong>
          <dl>
            <dt>Volume change</dt>
            <dd>{signed(data.d_volume_mm3)} mm³</dd>
            <dt>Area change</dt>
            <dd>{signed(data.d_area_mm2)} mm²</dd>
            <dt>X, Y, Z</dt>
            <dd>{data.d_bbox_mm.map(signed).join(", ")} mm</dd>
            <dt>Added / removed</dt>
            <dd>
              {data.faces_added.length} / {data.faces_removed.length}
            </dd>
            <dt>Moved / resized</dt>
            <dd>
              {data.faces_moved.rows.length} / {data.faces_changed.rows.length}
            </dd>
            <dt>Unchanged</dt>
            <dd>{data.unchanged}</dd>
          </dl>
          <small>
            {report.method} · tolerance {report.accuracy.abs_mm} mm
          </small>
          <FaceChanges change="Moved" faces={data.faces_moved.rows} focus={focus} />
          <FaceChanges change="Resized" faces={data.faces_changed.rows} focus={focus} />
          <FaceChanges change="Added" faces={data.faces_added} focus={focus} />
          <FaceChanges change="Removed" faces={data.faces_removed} focus={focus} highlighted={removedFocus} />
          {removedFocus && (
            <p role="status">
              Red shows {removedFocus} on v{against} only. Open v{against} to select that face.
            </p>
          )}
          <button className="subtle" onClick={() => setAgainst(0)}>
            Close comparison
          </button>
        </>
      )}
    </section>
  );
}
