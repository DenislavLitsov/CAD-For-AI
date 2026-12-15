import { useState, useEffect } from "react";
import { api, type Pose, type Source, type Vec } from "./api/client";
import type { Stage, Flags } from "./viewport/scene";

type FaceProperties = {
  ref: string;
  type: string;
  area_mm2: number;
  diameter_mm: number | null;
  direction: Vec | null;
  center_mm: Vec | null;
  fit_rms_mm: number | null;
  radius_method: string | null;
};
type Measurement = {
  method: string;
  accuracy: { abs_mm?: number };
  items: FaceProperties[];
  distance_mm: number | null;
  point_a_mm: Vec | null;
  point_b_mm: Vec | null;
  angle_deg: number | null;
  supplement_deg: number | null;
};
type Section = {
  aggregation: string;
  level_mm: number;
  axis: string;
  method: string;
  area_mm2: number;
  perimeter_mm: number;
  centroid_mm: Vec | null;
  regions: number;
  holes: number;
  loops_mm: Vec[][];
};

const fmt = (n: number) => n.toLocaleString("en-US", { maximumFractionDigits: 6 });
const vec = (v: Vec) => v.map(fmt).join(", ");
const title = (type: string) =>
  type === "torus" ? "Tube diameter" : type === "cone" ? "Diameter at centroid height" : "Diameter";

function useAnalysis<T>(route: string, params: object | null) {
  const payload = params && JSON.stringify(params);
  const [result, setResult] = useState<T>();
  const [error, setError] = useState("");
  useEffect(() => {
    setResult(undefined);
    setError("");
    if (!payload) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      api<T>(route, JSON.parse(payload), controller.signal)
        .then((value) => {
          if (!controller.signal.aborted) setResult(value);
        })
        .catch((e) => {
          if (!controller.signal.aborted) setError(e.message);
        });
    }, 180);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [route, payload]);
  return { result, error };
}

type Base = { stage: Stage; source: Source; pose: Pose; playing: boolean };
type Witness = "picked" | "nearest" | "centers";
export function FaceAnalysis({
  stage,
  source,
  pose,
  playing,
  refs,
  points,
}: { refs: string[]; points: Vec[] } & Base) {
  const [witness, setWitness] = useState<Witness>("picked");
  const { result, error } = useAnalysis<Measurement>("measure", playing ? null : { ...source, pose, refs });
  const a = result?.items[0]?.center_mm;
  const b = result?.items[1]?.center_mm;
  const delta = a && b ? b.map((coordinate, i) => coordinate - a[i]) : null;
  useEffect(() => {
    if (!points.length) return;
    if (witness === "centers" && a && b) stage.mark([a, b], refs);
    else if (witness === "nearest" && result?.point_a_mm && result?.point_b_mm)
      stage.mark([result.point_a_mm, result.point_b_mm], refs);
    else stage.mark(points, refs);
  }, [witness, result, stage, points, refs, a, b]);
  if (playing) return <p>Pause motion to inspect faces.</p>;
  if (error) return <p className="warning">{error}</p>;
  if (!result) return <p role="status">Measuring source geometry…</p>;
  return (
    <section className="analysis">
      <h3>Source geometry</h3>
      {result.distance_mm != null && (
        <>
          <dl>
            <dt>Face distance</dt>
            <dd>{fmt(result.distance_mm)} mm</dd>
            {delta && (
              <>
                <dt>Center distance</dt>
                <dd>{fmt(Math.hypot(...delta))} mm</dd>
                {delta.map((d, i) => (
                  <div className="pair" key={i}>
                    <dt>Δ{"XYZ"[i]}</dt>
                    <dd>{fmt(d)} mm</dd>
                  </div>
                ))}
              </>
            )}
            {result.angle_deg != null && (
              <>
                <dt>Angle</dt>
                <dd>{fmt(result.angle_deg)}°</dd>
              </>
            )}
            {result.supplement_deg != null && (
              <>
                <dt>Supplement</dt>
                <dd>{fmt(result.supplement_deg)}°</dd>
              </>
            )}
          </dl>
          <button
            className="subtle"
            aria-pressed={witness === "nearest"}
            onClick={() => setWitness(witness === "nearest" ? "picked" : "nearest")}
          >
            {witness === "nearest" ? "Show picked points" : "Show nearest points"}
          </button>
          {delta && (
            <button
              className="subtle"
              aria-pressed={witness === "centers"}
              onClick={() => setWitness(witness === "centers" ? "picked" : "centers")}
            >
              {witness === "centers" ? "Show picked points" : "Show centers"}
            </button>
          )}
          {delta && <p>Δ runs from the first center to the second. Flat faces use area centroids.</p>}
        </>
      )}
      {result.items.map((f, i) => (
        <div key={i}>
          <code>{f.ref}</code>
          <dl>
            {f.diameter_mm != null && (
              <>
                <dt>{f.radius_method === "fit" ? "Fitted " + title(f.type).toLowerCase() : title(f.type)}</dt>
                <dd>{fmt(f.diameter_mm)} mm</dd>
              </>
            )}
            {f.fit_rms_mm != null && (
              <>
                <dt>Fit RMS</dt>
                <dd>{fmt(f.fit_rms_mm)} mm</dd>
              </>
            )}
            {points.length > 0 && (
              <>
                <dt>Face area</dt>
                <dd>{fmt(f.area_mm2)} mm²</dd>
              </>
            )}
          </dl>
          {f.center_mm && (
            <p>
              {f.type === "plane" ? "Centroid" : "Reference point"} · {vec(f.center_mm)} mm
            </p>
          )}
          {f.direction && <p>Direction · {vec(f.direction)}</p>}
          <button className="subtle" onClick={() => stage.focusFace(f.ref)} aria-label={"Focus " + f.ref}>
            Focus face
          </button>
        </div>
      ))}
      <small>
        {result.method}
        {result.accuracy?.abs_mm != null ? " · tolerance " + result.accuracy.abs_mm + " mm" : ""}
      </small>
    </section>
  );
}

export function SectionAnalysis({
  stage,
  source,
  pose,
  flags,
  bounds,
  playing,
  exploded,
}: { flags: Flags; bounds: number[]; exploded: boolean } & Base) {
  const i = "xyz".indexOf(flags.axis);
  const level = bounds[i] + flags.level * (bounds[i + 3] - bounds[i]);
  const { result, error } = useAnalysis<Section>(
    "section",
    playing || exploded ? null : { ...source, pose, axis: flags.axis, level_mm: level },
  );
  useEffect(() => {
    stage.contours(result?.loops_mm || []);
    return () => stage.contours([]);
  }, [stage, result]);
  return (
    <section className="analysis">
      <h3>
        Section · {flags.axis.toUpperCase()} = {fmt(level)} mm
      </h3>
      {playing || exploded ? (
        <p>Pause motion and show the assembled parts to analyze the section.</p>
      ) : error ? (
        <p className="warning">{error}</p>
      ) : !result ? (
        <p role="status">Computing section…</p>
      ) : (
        <>
          <dl>
            <dt>Section area</dt>
            <dd>{fmt(result.area_mm2)} mm²</dd>
            <dt>Perimeter</dt>
            <dd>{fmt(result.perimeter_mm)} mm</dd>
            <dt>Regions / holes</dt>
            <dd>
              {result.regions} / {result.holes}
            </dd>
          </dl>
          {result.centroid_mm && <p>Centroid · {vec(result.centroid_mm)} mm</p>}
          {result.aggregation === "part_sum" && (
            <p>Sum over all parts, including hidden ones. Overlaps count once per part.</p>
          )}
          <small>{result.method}</small>
        </>
      )}
    </section>
  );
}
