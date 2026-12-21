import { useEffect, useMemo, useRef, useState } from "react";
import { Crosshair, Copy, X } from "lucide-react";
import { api } from "./api/client";
import { checkField, gridMetrics, palette, prepareField, type FieldData, type Quantity } from "./viewport/field";
import type { Stage } from "./viewport/scene";
import { ContinuumField } from "./ContinuumField";
import "./SolverField.css";

type Props = {
  model: string;
  v: number;
  hash: string;
  result: string;
  stage: Stage;
  parts: string[];
  blocked: boolean;
  section: boolean;
  copy: (text: string) => void;
};
const fmt = (n: number) => n.toLocaleString("en-US", { maximumSignificantDigits: 5 });

export function SolverField(props: Props & {operation: string}) {
  if(props.operation !== "fe.voxel_static") return <ContinuumField {...props} />;
  return <VoxelField {...props} />;
}

function VoxelField({ model, v, hash, result, stage, parts, blocked, section, copy }: Props) {
  const [data, setData] = useState<FieldData>();
  const [quantity, setQuantity] = useState<Quantity>("stress");
  const [percent, setPercent] = useState(0);
  const [through, setThrough] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const request = useRef<AbortController | null>(null);
  const ref = model + "@v" + v;
  const stress = quantity === "stress";
  const unit = stress ? "MPa" : "mm";
  const plot = useMemo(() => data && prepareField(data, quantity, percent), [data, quantity, percent]);

  useEffect(() => () => request.current?.abort(), []);
  useEffect(() => {
    if (blocked || !plot) return;
    stage.solverField(plot, through);
    return () => stage.solverField();
  }, [stage, plot, through, blocked]);

  async function load() {
    if (request.current || blocked) return;
    const ctrl = new AbortController();
    request.current = ctrl;
    setBusy(true);
    setError("");
    try {
      const answer = await api<FieldData>("field", { model, v, expected: hash, result }, ctrl.signal);
      if (!ctrl.signal.aborted) setData(checkField(answer, ref, hash, result, parts));
    } catch (e) {
      if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : "Cannot read the solver field.");
    } finally {
      if (request.current === ctrl) {
        request.current = null;
        if (!ctrl.signal.aborted) setBusy(false);
      }
    }
  }

  function clear() {
    request.current?.abort();
    request.current = null;
    setBusy(false);
    setData(undefined);
    setError("");
    setPercent(0);
    setThrough(true);
  }
  function prompt() {
    if (!data || !plot) return;
    const metric = stress ? "max_von_mises_mpa" : "max_disp_mm";
    copy(
      "Review fe.voxel_static result " +
        result +
        " on " +
        ref +
        (data.part ? " at the home pose of " + data.part : "") +
        ". Verify the workspace and revision first. Read data." +
        metric +
        " and accuracy with cad_show. " +
        "The " +
        data.mode +
        " field shows node " +
        plot.peak +
        " at [" +
        plot.at.join(", ") +
        "] mm. " +
        "Check the loads, constraints, voxel spacing and uncertainty before interpreting this peak. " +
        (data.grid ? "Read data.grid_comparison with cad_show and explain the largest change between grids. " : "") +
        "Explain limitations. Leave the geometry unchanged.",
    );
  }

  return (
    <section className="solver-field map-panel" aria-label="Solver field">
      <strong>Solver field</strong>
      <code>{result}</code>
      {blocked && (
        <small role="status">
          Return to the home pose, stop playback and show every part to display this field.
        </small>
      )}
      {error && <span role="alert">{error}</span>}
      {!data && !busy && (
        <button className="primary" onClick={() => void load()} disabled={blocked}>
          Show solver field
        </button>
      )}
      {busy && <button onClick={clear}>Cancel field loading</button>}
      {data && plot && !blocked && (
        <>
          <small>
            {ref}
            {data.part ? " · " + data.part + " at home" : ""} ·{" "}
            {data.mode === "printed" ? "Printed beads" : "Model"} · {fmt(data.voxel_mm)} mm voxels
          </small>
          <label>
            Quantity
            <select
              aria-label="Field quantity"
              value={quantity}
              onChange={(e) => setQuantity(e.currentTarget.value as Quantity)}
            >
              <option value="stress">Von Mises stress</option>
              <option value="displacement">Displacement</option>
            </select>
          </label>
          <div>
            <div
              className="field-spectrum"
              aria-hidden="true"
              style={{
                background: plot.max ? "linear-gradient(90deg, " + palette.join(", ") + ")" : palette[0],
              }}
            />
            <div className="field-ticks">
              <span>0 {unit}</span>
              <b>
                Peak {fmt(plot.max)} {unit}
              </b>
            </div>
          </div>
          <dl>
            <dt>Peak node</dt>
            <dd>{plot.peak}</dd>
            <dt>XYZ (mm)</dt>
            <dd>{plot.at.map(fmt).join(", ")}</dd>
            <dt>Relative band</dt>
            <dd>{fmt(100 * (stress ? data.accuracy.stress_rel : data.accuracy.rel))}%</dd>
          </dl>
          {data.grid && (
            <div className="grid-review">
              <strong>Grid comparison</strong>
              <small>
                {fmt(data.grid.coarse_mm)} mm → {fmt(data.voxel_mm)} mm voxels
              </small>
              <span>
                {gridMetrics[data.grid.metric]} changed most ({fmt(100 * data.grid.max_change_ratio)}%).
              </span>
              {data.grid.limit_ratio === null ? (
                <small>No grid limit set.</small>
              ) : (
                <strong className={data.grid.max_change_ratio > data.grid.limit_ratio ? "field-warning" : ""}>
                  {data.grid.max_change_ratio > data.grid.limit_ratio ? "Exceeds" : "Within"} the{" "}
                  {fmt(100 * data.grid.limit_ratio)}% limit
                </strong>
              )}
            </div>
          )}
          <label>
            Show from
            <select
              aria-label="Minimum percentage of peak"
              value={percent}
              onChange={(e) => setPercent(Number(e.currentTarget.value))}
            >
              {[0, 25, 50, 75, 90, 100].map((level) => (
                <option key={level} value={level}>
                  {level === 0 ? "All values" : level + "% of peak"}
                </option>
              ))}
            </select>
          </label>
          <small role="status">
            {plot.shown.toLocaleString("en-US")} of {data.rows.length.toLocaleString("en-US")} samples at or
            above {fmt(plot.cutoff)} {unit}. {data.nodes.toLocaleString("en-US")} total nodes.
          </small>
          <label className="map-check">
            <input type="checkbox" checked={through} onChange={(e) => setThrough(e.currentTarget.checked)} />
            Show through solid
          </label>
          {plot.max > 0 ? (
            <button className="subtle" onClick={() => stage.flyTo(plot.at)}>
              <Crosshair />
              Centre peak
            </button>
          ) : (
            <small>All reported values are zero.</small>
          )}
          {plot.max > 0 && (
            <small>P marks the peak of this quantity. Clear the field to see report findings.</small>
          )}
          {section && <small>Section cuts can hide samples, including the peak.</small>}
          <small>
            Points stay at undeformed positions. Colours show relative values. They do not indicate whether a
            part is safe.
          </small>
          {data.nodes > data.rows.length && (
            <small>Sampled display. Both extrema are retained, but local detail can be missing.</small>
          )}
          {stress && (
            <small>Peaks at supports, sharp corners or point loads can increase as voxels get smaller.</small>
          )}
          <strong className={data.verdict === "pass" ? "" : "field-warning"}>
            Solver verdict · {data.verdict}
          </strong>
          {data.warnings.length > 0 && <code>{data.warnings.join(" · ")}</code>}
          <button className="subtle" onClick={prompt}>
            <Copy />
            Copy field request
          </button>
        </>
      )}
      {data && (
        <button className="map-clear" onClick={clear}>
          <X />
          Clear solver field
        </button>
      )}
    </section>
  );
}
