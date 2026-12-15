import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ChevronLeft, ChevronRight, Copy, Layers, Save, X } from "lucide-react";
import { api, fetchLayer, type OutputReport } from "./api/client";
import type { OutputRequest } from "./ModelActions";
import "./ToolpathReview.css";

type Props = {
  request: OutputRequest;
  part: string;
  report: OutputReport;
};

type Layer = {
  number: number;
  z_mm: number;
  volume_mm3: number;
  travel_mm: number;
  retract_restore_moves: number;
  judged?: boolean;
  ratio?: number | null;
  reason?: string;
  moves: number;
};
type Fill = {
  verdict: string;
  compared: number;
  total?: number;
  excluded?: number;
  in_minimum?: number;
  reasons?: ["exception" | "excluded", string, number][];
  missing: number | null;
  min_ratio: number | null;
  warnings?: string[];
  error?: string;
};
type Slice = { output: OutputReport; fill: Fill };
type Review = Slice & {
  retractions: number;
  bounds: [number, number, number, number];
  features: string[];
  layers: Layer[];
  saved?: string;
  alternatives: Slice[];
};
const colors = {
  Walls: "#195fd8",
  Infill: "#087f79",
  Surfaces: "#6147d1",
  Bridges: "#d05e06",
  Supports: "#99711c",
  Travel: "#808ba3",
  "Retract / restore": "#cf1662",
  Other: "#293d56",
};
type Group = keyof typeof colors;
function group(feature: string, code: number): Group {
  if (code === -2) return "Retract / restore";
  if (code < 0) return "Travel";
  if (feature === "bridge" || feature === "overhang_wall") return "Bridges";
  if (feature.endsWith("_wall")) return "Walls";
  if (feature.includes("infill")) return "Infill";
  if (["top", "bottom", "ironing"].includes(feature)) return "Surfaces";
  if (feature === "support") return "Supports";
  return "Other";
}

function draw(
  canvas: HTMLCanvasElement,
  review: Review,
  moves: Float32Array,
  hidden: Set<Group>,
  zoom: number,
  progress: number,
) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const dpr = Math.min(devicePixelRatio, 2);
  const w = (canvas.width = Math.max(1, Math.round(canvas.clientWidth * dpr)));
  const h = (canvas.height = Math.max(1, Math.round(canvas.clientHeight * dpr)));
  const [x0, y0, x1, y1] = review.bounds;
  const scale = zoom * 0.88 * Math.min(w / Math.max(1, x1 - x0), h / Math.max(1, y1 - y0));
  const x = (value: number) => w / 2 + (value - (x0 + x1) / 2) * scale;
  const y = (value: number) => h / 2 - (value - (y0 + y1) / 2) * scale;
  ctx.fillStyle = "#f8fafc";
  ctx.fillRect(0, 0, w, h);
  ctx.lineWidth = dpr;
  ctx.strokeStyle = "#e1e7f0";
  ctx.beginPath();
  const spacing = scale * 10 ** Math.ceil(Math.log10((20 * dpr) / scale));
  for (let i = (w / 2) % spacing; i < w; i += spacing) {
    ctx.moveTo(i, 0);
    ctx.lineTo(i, h);
  }
  for (let i = (h / 2) % spacing; i < h; i += spacing) {
    ctx.moveTo(0, i);
    ctx.lineTo(w, i);
  }
  ctx.stroke();
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  const limit = Math.round(((moves.length / 6) * progress) / 100) * 6;
  // Draw extrusion first and keep travel and retract markers legible above it.
  for (const pass of [0, 1, 2]) {
    for (let i = 0; i < limit; i += 6) {
      const code = moves[i + 5];
      if ((code === -2 ? 2 : code < 0 ? 1 : 0) !== pass) continue;
      const kind = group(review.features[code] ?? "", code);
      if (hidden.has(kind)) continue;
      const a = x(moves[i]),
        b = y(moves[i + 1]),
        c = x(moves[i + 2]),
        d = y(moves[i + 3]);
      if (kind === "Retract / restore") {
        ctx.fillStyle = colors[kind];
        ctx.beginPath();
        ctx.arc(c, d, 3.3 * dpr, 0, Math.PI * 2);
        ctx.fill();
      } else {
        ctx.setLineDash(kind === "Travel" ? [4 * dpr, 3 * dpr] : []);
        ctx.lineWidth = kind === "Travel" ? dpr : Math.max(dpr, Math.min(moves[i + 4] * scale, scale * 3));
        ctx.strokeStyle = colors[kind];
        ctx.beginPath();
        ctx.moveTo(a, b);
        ctx.lineTo(c, d);
        ctx.stroke();
      }
    }
  }
}

const rounded = (n: number) => n.toLocaleString("en-US", { maximumFractionDigits: 3 });
const human = (e: unknown) => (e instanceof Error ? e.message : "The layer is unavailable.");
const reasonName = (reason: string) => reason.replaceAll("_", " ").replaceAll("+", " and ");

function FillBreakdown({ review, show }: { review: Review; show: (index: number) => void }) {
  const { fill, layers } = review;
  if (fill.in_minimum == null || fill.excluded == null || fill.total == null) return null;
  return (
    <div className="fill-breakdown">
      <p>
        {fill.in_minimum} of {fill.total} layers used for the minimum · {fill.excluded} excluded
      </p>
      {!!fill.reasons?.length && (
        <details>
          <summary>Exclusions and exceptions</summary>
          <p>Excluded layers skip comparison. Exceptions are compared and left out of the minimum.</p>
          {fill.reasons.map(([group, reason, count]) => {
            const first = layers.findIndex(
              (layer) => layer.reason === reason && layer.judged === (group === "exception"),
            );
            const label = reasonName(reason);
            return (
              <button
                type="button"
                key={group + reason}
                disabled={first < 0}
                aria-label={"Show first layer with " + label}
                onClick={() => show(first)}
              >
                <span>{label}</span>
                <span>
                  {count} {group === "excluded" ? "excluded" : count === 1 ? "exception" : "exceptions"}
                </span>
              </button>
            );
          })}
        </details>
      )}
    </div>
  );
}

function CompareSlices({ review }: { review: Review }) {
  const [index, setIndex] = useState(0);
  const other = review.alternatives[index];
  if (!other) return null;
  const id = (out: OutputReport) => out.config_hash?.slice(0, 12) || "ID unavailable";
  const stats = (slice: Slice) => {
    const { output, fill } = slice;
    return [
      [output.slicer, output.version].join(" "),
      id(output),
      output.layers,
      output.time_s == null ? null : rounded(output.time_s / 60),
      output.filament_g == null ? null : rounded(output.filament_g),
      fill.verdict,
      fill.compared,
      fill.in_minimum ?? null,
      fill.excluded ?? null,
      fill.missing,
      fill.min_ratio == null ? null : rounded(fill.min_ratio * 100),
      [...output.warnings, ...(fill.warnings ?? [])].join(", ") || "None",
    ];
  };
  const labels = [
    "Slicer",
    "Settings ID",
    "Layers",
    "Estimate (min)",
    "Filament (g)",
    "Fill check",
    "Layers compared",
    "Layers used for minimum",
    "Excluded layers",
    "Missing layers",
    "Minimum without exceptions (%)",
    "Warnings",
  ];
  const a = stats(review),
    b = stats(other);
  const settings = {
    printer: "Printer",
    material: "Material",
    process: "Process",
    layer_mm: "Layer (mm)",
    infill_pct: "Infill (%)",
    pattern: "Pattern",
    walls: "Walls",
    top_layers: "Top layers",
    bottom_layers: "Bottom layers",
    supports: "Supports",
    brim_mm: "Brim (mm)",
  };
  for (const [key, label] of Object.entries(settings)) {
    const x = review.output.profile?.[key],
      y = other.output.profile?.[key];
    if (x === y) continue;
    labels.push(label);
    a.push(x == null ? null : String(x));
    b.push(y == null ? null : String(y));
  }
  return (
    <details className="compare-slices">
      <summary>Compare slices</summary>
      <p>
        Same source and pose. Only settings that differ are listed. Layer counts and coverage can change with the
        profile.
      </p>
      <select aria-label="Comparison slice" value={index} onChange={(e) => setIndex(+e.target.value)}>
        {review.alternatives.map(({ output }, i) => (
          <option value={i} key={i}>
            {i + 1} · {output.slicer} · {String(output.profile?.material ?? "")} ·{" "}
            {String(output.profile?.layer_mm ?? "?")} mm · {id(output)}
          </option>
        ))}
      </select>
      <table aria-label="Slice comparison">
        <thead>
          <tr>
            <th>Metric</th>
            <th>Current</th>
            <th>Comparison</th>
          </tr>
        </thead>
        <tbody>
          {labels.map((label, i) => (
            <tr key={label}>
              <th scope="row">{label}</th>
              <td>{a[i] ?? "Unknown"}</td>
              <td>{b[i] ?? "Unknown"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </details>
  );
}

function LayerDialog({ request, report, part, close }: Props & { close: () => void }) {
  const id = report.review!;
  const ref = useRef<HTMLDialogElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [review, setReview] = useState<Review>();
  const [layer, setLayer] = useState(0);
  const [zoom, setZoom] = useState(1);
  const [progress, setProgress] = useState(100);
  const [data, setData] = useState<{ index: number; moves: Float32Array }>();
  const [hidden, setHidden] = useState(new Set<Group>(["Travel", "Retract / restore"]));
  const [failure, setFailure] = useState("");
  const [folder, setFolder] = useState("");
  const [saving, setSaving] = useState(false);
  const [copied, setCopied] = useState(false);
  const row = review?.layers[layer];
  const moves = data?.index === layer ? data.moves : undefined;
  useEffect(() => {
    const dialog = ref.current!;
    const ctrl = new AbortController();
    dialog.showModal();
    void api<Review>("slice-review/" + id, undefined, ctrl.signal)
      .then((result) => {
        if (ctrl.signal.aborted) return;
        setReview(result);
        setFolder(result.saved ?? "");
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setFailure(human(e));
      });
    return () => {
      ctrl.abort();
      dialog.close();
    };
  }, [id]);
  useEffect(() => {
    if (!row) return;
    const ctrl = new AbortController();
    setFailure("");
    setProgress(100);
    setCopied(false);
    const timer = setTimeout(() => {
      void fetchLayer(id, layer, ctrl.signal)
        .then((array) => {
          if (ctrl.signal.aborted) return;
          if (array.length !== row.moves * 6) throw Error("The layer transfer was incomplete.");
          setData({ index: layer, moves: array });
        })
        .catch((e) => {
          if (!ctrl.signal.aborted) setFailure(human(e));
        });
    }, 35);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [id, layer, row]);
  useEffect(() => {
    const surface = canvas.current;
    if (!surface || !review || !moves) return;
    const paint = () => draw(surface, review, moves, hidden, zoom, progress);
    const observer = new ResizeObserver(paint);
    observer.observe(surface);
    paint();
    return () => observer.disconnect();
  }, [review, moves, hidden, zoom, progress]);
  async function save() {
    if (saving || folder) return;
    setSaving(true);
    setFailure("");
    try {
      const response = await api<{ folder: string }>("slice-review/save", { id });
      setFolder(response.folder);
    } catch (e) {
      setFailure(human(e));
    } finally {
      setSaving(false);
    }
  }
  const name = "model" in request.source ? request.source.model + "@v" + request.source.v : request.title;
  const check = review?.fill;
  const prompt =
    "Review the saved slice of " +
    name +
    (part ? " / " + part : "") +
    " at layer index " +
    row?.number +
    " (Z " +
    row?.z_mm +
    " mm). " +
    "Check " +
    folder +
    "/report.json and the recorded hashes. Read " +
    folder +
    "/preview.gcode using gcode.read with the recorded plate_transform, inspect gcode.stats and compare against " +
    folder +
    "/source.stl (mm) using gcode.fill. Report warnings, exclusions and evidence before proposing edits. Do not send anything to a printer.";
  const low =
    review?.layers.flatMap((entry, i) => (entry.judged && entry.ratio != null && entry.ratio < 0.95 ? [i] : [])) ??
    [];
  return (
    <dialog
      ref={ref}
      className="layer-review"
      aria-label="Layer review"
      onCancel={(e) => {
        e.preventDefault();
        e.stopPropagation();
        if (!saving) close();
      }}
    >
      <div className="layer-heading">
        <Layers />
        <h2>Layer review</h2>
        <button aria-label="Close layer review" disabled={saving} onClick={close}>
          <X />
        </button>
      </div>
      <div className="layer-content">
        {failure && (
          <p role="alert" className="warning">
            {failure}
          </p>
        )}
        {!review && !failure && <p role="status">Reading the toolpath…</p>}
        {review && row && check && (
          <>
            <div className="layer-info">
              <b>
                {name}
                {part && " / " + part}
              </b>
              <span>
                {report.slicer === "prusa" ? "PrusaSlicer" : "OrcaSlicer"} {report.version} ·{" "}
                {String(report.profile?.material ?? "").toUpperCase()}
              </span>
            </div>
            <div className="layer-layout">
              <div className="layer-visual">
                <div className="layer-drawing">
                  <canvas
                    ref={canvas}
                    aria-label="Layer toolpath"
                    style={{ visibility: moves ? "visible" : "hidden" }}
                  />
                  {!moves && !failure && <span role="status">Loading layer…</span>}
                  <div>
                    <button
                      aria-label="Zoom out"
                      disabled={zoom <= 1}
                      onClick={() => setZoom(Math.max(1, zoom / 1.5))}
                    >
                      −
                    </button>
                    <button aria-label="Fit layer" onClick={() => setZoom(1)}>
                      {Math.round(zoom * 100)}%
                    </button>
                    <button
                      aria-label="Zoom in"
                      disabled={zoom >= 8}
                      onClick={() => setZoom(Math.min(8, zoom * 1.5))}
                    >
                      +
                    </button>
                  </div>
                </div>
                <div className="layer-caption">
                  <b>
                    Layer {layer + 1} of {review.layers.length}
                  </b>
                  <span>Z {rounded(row.z_mm)} mm</span>
                </div>
                <div className="layer-slider">
                  <button aria-label="Previous layer" disabled={!layer} onClick={() => setLayer(layer - 1)}>
                    <ChevronLeft />
                  </button>
                  <input
                    aria-label="Layer number"
                    type="range"
                    min={1}
                    max={review.layers.length}
                    value={layer + 1}
                    onChange={(e) => setLayer(+e.target.value - 1)}
                  />
                  <button
                    aria-label="Next layer"
                    disabled={layer + 1 === review.layers.length}
                    onClick={() => setLayer(layer + 1)}
                  >
                    <ChevronRight />
                  </button>
                </div>
                <label className="layer-slider">
                  Moves
                  <input
                    aria-label="Move progress"
                    type="range"
                    min={0}
                    max={100}
                    value={progress}
                    onChange={(e) => setProgress(+e.target.value)}
                  />
                  <output>{progress}%</output>
                </label>
                <div className="layer-legend" role="group" aria-label="Visible toolpaths">
                  {(Object.keys(colors) as Group[]).map((kind) => (
                    <button
                      key={kind}
                      aria-pressed={!hidden.has(kind)}
                      onClick={() => {
                        const next = new Set(hidden);
                        if (next.has(kind)) next.delete(kind);
                        else next.add(kind);
                        setHidden(next);
                      }}
                    >
                      <i style={{ background: colors[kind] }} />
                      {kind}
                    </button>
                  ))}
                </div>
              </div>
              <div className="layer-stats">
                <h3>Current layer</h3>
                <dl>
                  <dt>G-code layer index</dt>
                  <dd>{row.number}</dd>
                  <dt>Moves</dt>
                  <dd>{row.moves.toLocaleString()}</dd>
                  <dt>Extrusion</dt>
                  <dd>{rounded(row.volume_mm3)} mm³</dd>
                  <dt>XY travel</dt>
                  <dd>{rounded(row.travel_mm)} mm</dd>
                  <dt>Retract / restore moves</dt>
                  <dd>{row.retract_restore_moves}</dd>
                </dl>
                <p>Whole print · {review.retractions.toLocaleString()} retractions</p>
                <h3>Fill check</h3>
                <p>
                  {row.judged === undefined
                    ? "No fill result for this layer."
                    : row.judged
                      ? "Compared with the model"
                      : "Excluded from the fill check"}
                  {row.reason ? " · " + reasonName(row.reason) : ""}
                </p>
                {row.ratio != null && <p>Extruded / solid volume · {rounded(row.ratio * 100)}%</p>}
                <p className={check.verdict === "pass" ? "" : "warning"}>
                  <b>{(check.verdict || "incomplete").toUpperCase()}</b> · {check.compared} layers compared
                </p>
                <FillBreakdown
                  review={review}
                  show={(index) => {
                    setLayer(index);
                    canvas.current?.closest(".layer-visual")?.scrollIntoView({ block: "start" });
                  }}
                />
                {check.missing == null ? (
                  <p className="warning">Missing layer count unavailable</p>
                ) : (
                  check.missing > 0 && <p className="warning">{check.missing} expected layers missing</p>
                )}
                {check.min_ratio != null && <p>Minimum without exceptions · {rounded(check.min_ratio * 100)}%</p>}
                {check.error && <p className="warning">{check.error}</p>}
                {check.warnings?.map((w) => (
                  <p className="warning" key={w}>
                    {w}
                  </p>
                ))}
                {!!low.length && (
                  <label>
                    Layers below 95%
                    <select
                      aria-label="Low fill layers"
                      value={low.includes(layer) ? layer : ""}
                      onChange={(e) => setLayer(+e.target.value)}
                    >
                      <option value="" disabled>
                        Choose a layer
                      </option>
                      {low.map((i) => (
                        <option key={i} value={i}>
                          Layer {i + 1} · Z {rounded(review.layers[i].z_mm)} mm
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                <small>
                  Sparse and bridge layers can be excluded. These checks cover deposited material only. Review
                  machine settings before use.
                </small>
              </div>
            </div>
            <CompareSlices review={review} />
            {request.writable &&
              (folder ? (
                <div className="layer-handoff">
                  <p>
                    Saved in <code>{folder}</code>
                  </p>
                  <button
                    onClick={async () => {
                      try {
                        await navigator.clipboard.writeText(prompt);
                        setCopied(true);
                      } catch {
                        setFailure("Clipboard unavailable. Select the review prompt below.");
                      }
                    }}
                  >
                    <Copy />
                    {copied ? "Prompt copied" : "Copy AI review prompt"}
                  </button>
                  <details>
                    <summary>Review prompt</summary>
                    <p>{prompt}</p>
                  </details>
                </div>
              ) : (
                <div className="layer-handoff">
                  <p>
                    Save the posed STL, G-code, settings and available layer checks in a new project folder for
                    review.
                  </p>
                  <button className="primary" disabled={saving} onClick={() => void save()}>
                    <Save />
                    {saving ? "Saving…" : "Save slice to project"}
                  </button>
                </div>
              ))}
            {!request.writable && (
              <small>
                Save the model to a writable project before slicing to share the result with your agent.
              </small>
            )}
          </>
        )}
      </div>
    </dialog>
  );
}

export function ToolpathReview(props: Props) {
  const [open, setOpen] = useState(false);
  if (!props.report.review) return null;
  return (
    <>
      <button className="review-layers" onClick={() => setOpen(true)}>
        <Layers /> Inspect layers
      </button>
      {open && createPortal(<LayerDialog {...props} close={() => setOpen(false)} />, document.body)}
    </>
  );
}
