import { useEffect, useMemo, useRef, useState } from "react";
import { ChartNoAxesCombined, Check, ChevronDown, ChevronRight, Copy, Crosshair, X } from "lucide-react";
import { api, type Source } from "./api/client";
import type { Stage } from "./viewport/scene";
import { draftBand, draftPalette, layerAreas, type Mapped, type DraftMap } from "./viewport/surfaceMap";
import "./SurfaceChecks.css";

type Props = {
  source: Source;
  hash: string;
  stage: Stage;
  plate: boolean;
  draftAllowed: boolean;
  blocked: boolean;
  section: boolean;
  requested?: { mode: Mapped["mode"] };
  closeRequest: () => void;
};
const number = (n: number) => n.toLocaleString("en-US", { maximumFractionDigits: 4 });
function agentInstruction(source: Source, plate: boolean, report: Mapped) {
  if ("file" in source) return "";
  const ref = source.model + "@v" + source.v;
  if (report.mode === "draft")
    return (
      "Run measure.draft on " +
      ref +
      " with " +
      JSON.stringify(report.options) +
      ". Report the smallest absolute draft angle, area below the requirement and face ranges. Mention uncertainty, and distinguish opposite-facing surfaces from undercuts. Do not edit the model."
    );
  const item = plate ? "the reopened plate mesh in its original build coordinates" : ref;
  const intro = plate
    ? "Export " +
      ref +
      " to a new STL with io.write in millimeters, reopen it with io.read units=mm and verify placement. "
    : "";
  const operation = report.mode === "thickness" ? "measure.thickness" : "check.fdm";
  const details =
    report.mode === "thickness"
      ? "Report the thinnest measured point, area below the limit, sample count and accuracy."
      : "Report overhang area, affected layer numbers, islands, warnings and accuracy. Verify actual printer settings before making suggestions.";
  return (
    intro +
    "Run " +
    operation +
    " on " +
    item +
    " with " +
    JSON.stringify(report.options) +
    ". " +
    details +
    " Use the returned CSV for the coordinates. Preserve the source model."
  );
}
function DraftSummary({ report, stage }: { report: DraftMap; stage: Stage }) {
  const data = report.data;
  const limit = Number(report.options.min_draft_deg);
  const labels = ["Facing pull", "Opposite pull", "Below " + number(limit) + "°", "Mixed range"];
  const mapped = data.faces.filter(([name]) => stage.draftFace(name, report.hash));
  const counts = [0, 0, 0, 0];
  for (const [, low, high] of mapped) counts[draftBand(low, high, limit)]++;
  return (
    <>
      <dl>
        <dt>Minimum |draft|</dt>
        <dd>{number(data.min_draft_deg)}°</dd>
        <dt>Below limit</dt>
        <dd>{number(data.area_below_mm2)} mm²</dd>
        <dt>Opposite pull</dt>
        <dd>{number(data.negative_area_mm2)} mm²</dd>
      </dl>
      <div className="map-scale" aria-label="Draft angle colours">
        {labels.map((label, i) => (
          <span key={label}>
            <i style={{ background: "#" + draftPalette[i].toString(16).padStart(6, "0") }} />
            {label} · {counts[i]} {counts[i] === 1 ? "face" : "faces"}
          </span>
        ))}
      </div>
      <small>
        Each colour covers one face's full range. Opposite-facing surfaces can release from the other half of
        a mold. An undercut needs a separate visibility check.
      </small>
      <small>
        Method {report.method} · ±{number(report.accuracy.abs_deg)}° · relative area uncertainty{" "}
        {number(report.accuracy.rel * 100)}%
      </small>
      {mapped.length < data.faces.length && (
        <p role="status">
          {data.faces.length - mapped.length} faces have no matching display range. Totals include them.
        </p>
      )}
      {mapped.length > 0 && (
        <details className="draft-faces">
          <summary>Inspect draft by face ({mapped.length})</summary>
          {mapped.map(([name, low, high]) => (
            <button key={name} onClick={() => stage.focusFace(stage.draftFace(name, report.hash)!)}>
              <Crosshair aria-hidden />
              <span>
                {name} · {number(low)}°{low !== high ? " to " + number(high) + "°" : ""}
              </span>
            </button>
          ))}
        </details>
      )}
    </>
  );
}

export function SurfaceChecks({
  source,
  hash,
  stage,
  plate,
  draftAllowed,
  blocked,
  section,
  requested,
  closeRequest,
}: Props) {
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState<Mapped["mode"]>("thickness");
  const [limit, setLimit] = useState(0.8);
  const [angle, setAngle] = useState(45);
  const [draft, setDraft] = useState(1);
  const [pull, setPull] = useState("+z");
  const [samples, setSamples] = useState(10000);
  const [nozzle, setNozzle] = useState(0.4);
  const [through, setThrough] = useState(false);
  const [layer, setLayer] = useState(0);
  const [report, setReport] = useState<Mapped>();
  const [pending, setPending] = useState(false);
  const [problem, setProblem] = useState("");
  const [copied, setCopied] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const ref = useRef<HTMLElement>(null);
  const ctrl = useRef<AbortController | null>(null);
  const areas = useMemo(
    () => (report?.mode === "overhang" ? layerAreas(report.data.triangles) : []),
    [report],
  );
  const valid =
    mode === "draft"
      ? draftAllowed && Number.isFinite(draft) && draft > 0 && draft <= 90
      : mode === "thickness"
        ? Number.isFinite(limit) && limit > 0 && limit <= 100000
        : Number.isFinite(angle) && angle >= 0 && angle <= 90;
  function reset() {
    ctrl.current?.abort();
    ctrl.current = null;
    setPending(false);
    setProblem("");
    setReport(undefined);
    setCopied(false);
    setLayer(0);
  }
  function choose(next: Mapped["mode"]) {
    reset();
    setMode(next);
    setThrough(next === "overhang");
  }
  useEffect(() => {
    if (!requested) return;
    choose(requested.mode);
    setOpen(true);
    closeRequest();
    requestAnimationFrame(() => ref.current?.scrollIntoView({ block: "start" }));
  }, [requested]);
  useEffect(() => {
    return () => {
      ctrl.current?.abort();
      stage.map();
    };
  }, [hash, stage]);
  useEffect(() => {
    if (!pending) return;
    const start = performance.now();
    setSeconds(0);
    const id = setInterval(() => setSeconds(Math.floor((performance.now() - start) / 1000)), 1000);
    return () => clearInterval(id);
  }, [pending]);
  useEffect(() => {
    stage.map(open && !blocked ? report : undefined, through, layer);
  }, [stage, open, blocked, through, report, layer]);
  useEffect(() => {
    if (blocked) reset();
  }, [blocked]);
  async function inspect() {
    if (pending || blocked || !valid) return;
    reset();
    const request = new AbortController();
    ctrl.current = request;
    setPending(true);
    try {
      const choices =
        mode === "draft"
          ? { pull, min_draft_deg: draft }
          : mode === "thickness"
            ? { limit_mm: limit, samples }
            : { overhang_deg: angle, nozzle_mm: nozzle };
      const result = await api<Mapped>(
        "surface-map",
        { ...source, expected: hash, mode, ...choices },
        request.signal,
      );
      if (request.signal.aborted) return;
      if (result.hash !== hash || result.mode !== mode)
        throw Error("Map belongs to another revision. Run the check again.");
      setReport(result);
    } catch (e) {
      if (!request.signal.aborted) setProblem(e instanceof Error ? e.message : "Map unavailable.");
    } finally {
      if (!request.signal.aborted) {
        setPending(false);
        ctrl.current = null;
      }
    }
  }
  const prompt = report && agentInstruction(source, plate, report);
  return (
    <section className="surface-checks" ref={ref}>
      <button
        className="map-trigger"
        aria-expanded={open}
        onClick={() => {
          if (open) reset();
          setOpen(!open);
        }}
      >
        <ChartNoAxesCombined />
        Print maps{open ? <ChevronDown /> : <ChevronRight />}
      </button>
      {open && (
        <div className="map-panel">
          <label>
            Inspection
            <select
              aria-label="Print map type"
              value={mode}
              onChange={(e) => choose(e.target.value as Mapped["mode"])}
            >
              <option value="thickness">Wall thickness</option>
              <option value="overhang">Layer overhangs</option>
              {draftAllowed && <option value="draft">Draft angles</option>}
            </select>
          </label>
          {mode === "draft" ? (
            <>
              <label>
                Pull direction
                <select
                  aria-label="Pull direction"
                  value={pull}
                  onChange={(e) => {
                    reset();
                    setPull(e.target.value);
                  }}
                >
                  {["+x", "-x", "+y", "-y", "+z", "-z"].map((axis) => (
                    <option key={axis} value={axis}>
                      {axis.toUpperCase()}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Limit (°)
                <input
                  type="number"
                  aria-label="Required draft in degrees"
                  min="0.001"
                  max="90"
                  step="any"
                  value={Number.isFinite(draft) ? draft : ""}
                  onChange={(e) => {
                    reset();
                    setDraft(e.currentTarget.valueAsNumber);
                  }}
                />
              </label>
              <small>Zero draft is parallel to the pull. The limit applies to the absolute angle.</small>
            </>
          ) : mode === "thickness" ? (
            <>
              <label>
                Limit (mm)
                <input
                  type="number"
                  aria-label="Wall limit in mm"
                  step="0.1"
                  min="0.01"
                  value={Number.isFinite(limit) ? limit : ""}
                  onChange={(e) => {
                    reset();
                    setLimit(e.currentTarget.valueAsNumber);
                  }}
                />
              </label>
              <label>
                Samples
                <select
                  aria-label="Wall samples"
                  value={samples}
                  onChange={(e) => {
                    reset();
                    setSamples(+e.target.value);
                  }}
                >
                  {[2000, 10000, 30000].map((n) => (
                    <option key={n} value={n}>
                      {number(n)}
                    </option>
                  ))}
                </select>
              </label>
            </>
          ) : (
            <>
              <label>
                Limit (°)
                <input
                  type="number"
                  aria-label="Overhang from vertical in degrees"
                  min="0"
                  max="90"
                  value={Number.isFinite(angle) ? angle : ""}
                  onChange={(e) => {
                    reset();
                    setAngle(e.currentTarget.valueAsNumber);
                  }}
                />
              </label>
              <label>
                Nozzle
                <select
                  aria-label="Overhang nozzle"
                  value={nozzle}
                  onChange={(e) => {
                    reset();
                    setNozzle(+e.target.value);
                  }}
                >
                  <option value="0.4">0.4 mm</option>
                  <option value="0.6">0.6 mm</option>
                </select>
              </label>
              <small>FDM layers · {nozzle === 0.4 ? "0.2" : "0.3"} mm · angle from vertical</small>
            </>
          )}
          {blocked ? (
            <p role="status">Show all parts and reset exploded spacing to check this plate.</p>
          ) : !valid ? (
            <p role="alert">
              Enter a valid{" "}
              {mode === "draft"
                ? "angle above 0 and up to 90°"
                : mode === "thickness"
                  ? "positive thickness"
                  : "angle from 0 to 90°"}
              .
            </p>
          ) : pending ? (
            <div className="map-progress">
              <span role="status">Checking geometry · {seconds}s</span>
              <button onClick={reset}>
                <X />
                Cancel check
              </button>
            </div>
          ) : report ? (
            <button onClick={reset} className="map-clear">
              <X />
              Clear map
            </button>
          ) : (
            <button onClick={() => void inspect()} className="primary">
              Calculate map
            </button>
          )}
          {problem && <p role="alert">{problem}</p>}
          {report && !blocked && (
            <>
              {report.mode === "draft" ? (
                <DraftSummary report={report} stage={stage} />
              ) : report.mode === "thickness" ? (
                <>
                  <div className="map-scale" aria-label="Wall thickness colours">
                    <span>
                      <i />
                      Below {number(limit)} mm
                    </span>
                    <span>
                      <i />
                      {number(limit)} to {number(1.25 * limit)} mm
                    </span>
                    <span>
                      <i />
                      At least {number(1.25 * limit)} mm
                    </span>
                  </div>
                  <dl>
                    <dt>Minimum</dt>
                    <dd>{number(report.data.min_mm)} mm</dd>
                    <dt>Median</dt>
                    <dd>{number(report.data.median_mm)} mm</dd>
                    <dt>Maximum</dt>
                    <dd>{number(report.data.max_mm)} mm</dd>
                    <dt>Below limit</dt>
                    <dd>
                      {number(report.data.below)} / {number(report.data.sampled)}
                    </dd>
                    <dt>Thin area</dt>
                    <dd>{number(report.data.thin_area_mm2)} mm²</dd>
                  </dl>
                  <small>
                    Sampled inward rays · ±{number(report.accuracy.abs_mm)} mm. Unsampled regions may be
                    thinner.
                  </small>
                  <button onClick={() => stage.flyTo(report.data.at_mm)}>
                    <Crosshair />
                    Centre thinnest sample
                  </button>
                  <code>({report.data.at_mm.map(number).join(", ")}) mm</code>
                </>
              ) : (
                <>
                  <div className="map-scale">
                    <span>
                      <i />
                      Projected overhangs
                    </span>
                  </div>
                  <dl>
                    <dt>Overhang</dt>
                    <dd>{number(report.data.overhang_mm2)} mm²</dd>
                    <dt>Affected layers</dt>
                    <dd>
                      {areas.length} / {report.data.layers}
                    </dd>
                    <dt>Islands</dt>
                    <dd>{report.data.islands}</dd>
                    <dt>Bodies off bed</dt>
                    <dd>{report.data.bodies_off_bed}</dd>
                    <dt>FDM check</dt>
                    <dd>{report.verdict?.toUpperCase() ?? "Unrated"}</dd>
                  </dl>
                  {areas.length > 0 && (
                    <label>
                      Layer
                      <select
                        aria-label="Overhang layer"
                        value={layer}
                        onChange={(e) => setLayer(+e.target.value)}
                      >
                        <option value="0">All layers</option>
                        {areas.map(([k, a]) => (
                          <option key={k} value={k}>
                            {k} · {number(a)} mm²
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  <small>
                    Layer sections · ±{number(report.accuracy.overhang_mm2)} mm². The overall FDM verdict
                    includes other checks.
                  </small>
                </>
              )}
              {report.mode !== "draft" && (
                <label className="map-check">
                  <input
                    type="checkbox"
                    checked={through}
                    onChange={(e) => setThrough(e.currentTarget.checked)}
                  />
                  Show through solid
                </label>
              )}
              {section && <small>The cut affects the display. Results still cover the whole model.</small>}
              {report.warnings.map((code) => (
                <small className="warning" key={code}>
                  {code}
                </small>
              ))}
              {prompt && (
                <button
                  onClick={async () => {
                    try {
                      await navigator.clipboard.writeText(prompt);
                      setCopied(true);
                    } catch {
                      setProblem(prompt);
                    }
                  }}
                >
                  {copied ? <Check /> : <Copy />}
                  {copied ? "Copied" : "Copy check for AI"}
                </button>
              )}
            </>
          )}
        </div>
      )}
    </section>
  );
}
