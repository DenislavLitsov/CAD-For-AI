import { useEffect, useMemo, useRef, useState } from "react";
import { Copy, Crosshair, X } from "lucide-react";
import { api } from "./api/client";
import {
  checkSolidField,
  palette,
  pointPlot,
  type SolidField,
} from "./viewport/field";
import type { Stage } from "./viewport/scene";

type Props = {
  model: string;
  v: number;
  hash: string;
  operation: string;
  result: string;
  stage: Stage;
  blocked: boolean;
  section: boolean;
  copy: (text: string) => void;
};

const labels = {
  von_mises_mpa: ["Von Mises stress", "MPa", "integration"],
  displacement_mm: ["Displacement", "mm", "displacement"],
  temperature_degc: ["Temperature", "°C", "temperature"],
  mode: ["Relative motion", "", "mode"],
} as const;
const fmt = (n: number) =>
  n.toLocaleString("en-US", { maximumSignificantDigits: 5 });

export function ContinuumField({
  model,
  v,
  hash,
  operation,
  result,
  stage,
  blocked,
  section,
  copy,
}: Props) {
  const [data, setData] = useState<SolidField>();
  const [selected, setSelected] = useState(0);
  const [percent, setPercent] = useState(0);
  const [through, setThrough] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const controller = useRef<AbortController | null>(null);
  const ref = model + "@v" + v;
  const field = data?.fields[selected];
  const plot = useMemo(
    () => field && pointPlot(field.rows, labels[field.metric][2], percent),
    [field, percent],
  );
  const unit = field ? labels[field.metric][1] : "";
  const point =
    field?.metric === "von_mises_mpa" ? "integration point" : "node";
  const name = (group: SolidField["fields"][number], index: number) =>
    group.metric === "mode"
      ? "Mode " +
        (index + 1) +
        " · " +
        fmt(group.mode_value!) +
        (operation === "fe.modal" ? " Hz" : " × load")
      : labels[group.metric][0];

  useEffect(() => () => controller.current?.abort(), []);
  useEffect(() => {
    if (blocked || !plot) return;
    stage.solverField(plot, through);
    return () => stage.solverField();
  }, [stage, plot, through, blocked]);
  function clear() {
    controller.current?.abort();
    controller.current = null;
    setBusy(false);
    setData(undefined);
    setSelected(0);
    setPercent(0);
    setThrough(true);
  }
  async function load() {
    if (controller.current || blocked) return;
    const ctrl = new AbortController();
    controller.current = ctrl;
    setBusy(true);
    setError("");
    try {
      const answer = await api<SolidField>(
        "field",
        { model, v, expected: hash, result },
        ctrl.signal,
      );
      if (!ctrl.signal.aborted)
        setData(checkSolidField(answer, ref, hash, result, operation));
    } catch (e) {
      if (!ctrl.signal.aborted)
        setError(
          e instanceof Error ? e.message : "Cannot read the solver field.",
        );
    } finally {
      if (controller.current === ctrl) {
        controller.current = null;
        setBusy(false);
      }
    }
  }

  return (
    <section className="solver-field map-panel" aria-label="Solver field">
      <strong>Solver field</strong>
      <code>{result}</code>
      {blocked && (
        <small role="status">
          Return to the saved pose and show every part to display this field.
        </small>
      )}
      {error && (
        <small className="field-warning" role="alert">
          {error}
        </small>
      )}
      {!data && !busy && (
        <button
          className="primary"
          onClick={() => void load()}
          disabled={blocked}
        >
          Show solver field
        </button>
      )}
      {busy && <button onClick={clear}>Cancel field loading</button>}
      {data && field && plot && !blocked && (
        <>
          <small>
            {ref} · {data.elements.toLocaleString("en-US")} quadratic tetrahedra
            · {fmt(data.size_mm)} mm target
          </small>
          {data.fields.length > 1 ? (
            <label>
              {field.metric === "mode" ? "Mode" : "Quantity"}
              <select
                aria-label="Field quantity"
                value={selected}
                onChange={(e) => setSelected(Number(e.currentTarget.value))}
              >
                {data.fields.map((group, i) => (
                  <option key={i} value={i}>
                    {name(group, i)}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <strong>{name(field, selected)}</strong>
          )}
          <div>
            <div
              className="field-spectrum"
              aria-hidden="true"
              style={{
                background:
                  plot.max > plot.min
                    ? "linear-gradient(90deg, " + palette.join(", ") + ")"
                    : palette[0],
              }}
            />
            <div className="field-ticks">
              <span>
                {fmt(plot.min)} {unit}
              </span>
              <b>
                Peak {fmt(plot.max)} {unit}
              </b>
            </div>
          </div>
          <dl>
            <dt>Peak {point}</dt>
            <dd>{plot.peak}</dd>
            <dt>XYZ (mm)</dt>
            <dd>{plot.at.map(fmt).join(", ")}</dd>
          </dl>
          {field.metric === "mode" && (
            <small>
              Motion magnitudes are normalized to 1. Positions show the
              undeformed part.
            </small>
          )}
          {field.metric === "von_mises_mpa" && (
            <small>
              Stress is sampled inside each element. Check peaks near supports
              on a finer mesh.
            </small>
          )}
          <label>
            Show from
            <select
              aria-label="Minimum percentage of range"
              value={percent}
              onChange={(e) => setPercent(Number(e.currentTarget.value))}
            >
              {[0, 25, 50, 75, 90, 100].map((level) => (
                <option key={level} value={level}>
                  {level === 0 ? "All values" : level + "% of range"}
                </option>
              ))}
            </select>
          </label>
          <small role="status">
            {plot.shown.toLocaleString("en-US")} of{" "}
            {field.rows.length.toLocaleString("en-US")} samples at or above{" "}
            {fmt(plot.cutoff)} {unit}. {field.count.toLocaleString("en-US")}{" "}
            total {point}s.
          </small>
          <label className="map-check">
            <input
              type="checkbox"
              checked={through}
              onChange={(e) => setThrough(e.currentTarget.checked)}
            />
            Show through solid
          </label>
          {plot.max > plot.min && (
            <button className="subtle" onClick={() => stage.flyTo(plot.at)}>
              <Crosshair />
              Centre peak
            </button>
          )}
          {section && (
            <small>
              Section clipping applies to the samples. The range covers the
              entire result.
            </small>
          )}
          <button
            className="subtle"
            onClick={() =>
              copy(
                "Review " +
                  operation +
                  " result " +
                  result +
                  " on " +
                  ref +
                  ". Verify the revision before reviewing " +
                  name(field, selected) +
                  " at " +
                  point +
                  " " +
                  plot.peak +
                  " near [" +
                  plot.at.join(", ") +
                  "] mm. Check boundary conditions, mesh resolution and residuals. Explain the limits of this analysis. Leave the geometry unchanged.",
              )
            }
          >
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
