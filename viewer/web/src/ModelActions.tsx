import { useEffect, useRef, useState, type ReactNode } from "react";
import { ArrowUpFromLine, Check, Download, LayoutGrid, Printer, RotateCcw, Trash2, X } from "lucide-react";
import { api, prepareOutput, type Index, type OutputReport, type Pose, type Source } from "./api/client";
import { SliceSettings, presetFor, type SliceProfile, type SliceProfiles } from "./SliceSettings";
import { ToolpathReview } from "./ToolpathReview";
import { NewPrinter, sameBed } from "./ProjectPrinter";
import { Progress } from "./Progress";
import type { Transfer } from "./api/transfer";
import "./ModelActions.css";

type Slicer = { id: "orca" | "prusa"; name: string; available: boolean };
export type OutputRequest = {
  action: "export" | "slice";
  source: Source;
  title: string;
  expected: string;
  parts: string[];
  selected?: string;
  pose: Pose;
  previewOnly: boolean;
  writable?: boolean;
  plate?: Index["plate"];
  printer?: string;
};

export type ChangeRequest = {
  action: "trash" | "untrash" | "remove-part";
  name: string;
  v: number;
  expected: string;
  part?: string;
  joints?: string[];
};

function ActionDialog({
  title,
  icon,
  close,
  locked,
  children,
}: {
  title: string;
  icon: ReactNode;
  close: () => void;
  locked?: boolean;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref}
      className="model-action"
      aria-label={title}
      onCancel={(event) => {
        event.preventDefault();
        if (!locked) close();
      }}
    >
      <div className="action-heading">
        {icon}
        <h2>{title}</h2>
        <button aria-label="Close dialog" disabled={locked} onClick={close}>
          <X />
        </button>
      </div>
      {children}
    </dialog>
  );
}

export function RemoveButton({ label, click, disabled }: { label: string; click: () => void; disabled?: string }) {
  return (
    <button
      className="remove-item"
      aria-label={label}
      title={disabled || label}
      disabled={!!disabled}
      onClick={click}
    >
      <Trash2 />
    </button>
  );
}

export function ChangeDialog({
  request,
  close,
  changed,
}: {
  request: ChangeRequest;
  close: () => void;
  changed: (request: ChangeRequest, revision: number) => void;
}) {
  const { action, name, v, expected, part, joints } = request;
  const restoring = action === "untrash";
  const removing = action === "remove-part";
  const title = restoring ? "Restore model" : removing ? "Remove part" : "Delete model";
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const saved = await api<{ v: number }>(action, { name, v, expected, part });
      changed(request, saved.v);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not change the model.");
      setBusy(false);
    }
  }
  return (
    <ActionDialog title={title} icon={restoring ? <RotateCcw /> : <Trash2 />} close={close} locked={busy}>
      <div className="action-body">
        <strong>
          {name} · v{v}
          {part && " / " + part}
        </strong>
        {restoring ? (
          <p>Return this model and its revision history to the project.</p>
        ) : removing ? (
          <>
            <p>
              Save a new revision of <b>{name}</b> without <b>{part}</b>. You can restore v{v} at any time.
            </p>
            {!!joints?.length && (
              <p className="warning">
                This also removes the attached joints ({joints.join(", ")}) and their motion links.
              </p>
            )}
          </>
        ) : (
          <>
            <p>
              Move <b>{name}</b> and all its revisions to Trash? You can restore them from the project panel.
            </p>
            <p>Original files and copies in other assemblies stay unchanged.</p>
          </>
        )}
        {error && (
          <p className="warning" role="alert">
            {error}
          </p>
        )}
      </div>
      <div className="action-footer">
        <button disabled={busy} onClick={close} autoFocus>
          Cancel
        </button>
        <button disabled={busy} className={restoring ? "primary" : "danger"} onClick={() => void submit()}>
          {busy ? "Saving…" : action === "trash" ? "Move to Trash" : title}
        </button>
      </div>
    </ActionDialog>
  );
}

function download(blob: Blob, name: string) {
  const link = document.createElement("a");
  const url = URL.createObjectURL(blob);
  try {
    link.href = url;
    link.download = name;
    link.hidden = true;
    document.body.append(link);
    link.click();
  } finally {
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  }
}

function outputName(request: OutputRequest, part: string, suffix: string) {
  const stem =
    ("model" in request.source ? request.source.model : request.title.replace(/\.[^.]*$/, ""))
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, "_")
      .slice(0, 48) || "model";
  const revision = "model" in request.source ? "-v" + request.source.v : "";
  const piece = part
    ? "-" +
      part
        .toLowerCase()
        .replace(/[^a-z0-9_-]+/g, "_")
        .slice(0, 48)
    : "";
  return "cad-" + stem + revision + piece + (suffix === "gcode" ? "-preview" : "") + "." + suffix;
}

export function OutputDialog({
  request,
  close,
  prepareBed,
}: {
  request: OutputRequest;
  close: () => void;
  prepareBed?: (part?: string) => void;
}) {
  const slicing = request.action === "slice";
  const [part, setPart] = useState(request.selected ?? "");
  const [format, setFormat] = useState<"stl" | "3mf">("stl");
  const [choices, setChoices] = useState<Slicer[]>();
  const [slicer, setSlicer] = useState<Slicer["id"]>();
  const [profiles, setProfiles] = useState<SliceProfiles>();
  const [profile, setProfile] = useState<SliceProfile>();
  const [output, setOutput] = useState<{ blob: Blob; report: OutputReport }>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = useRef<AbortController | null>(null);
  const [transfer, setTransfer] = useState<Transfer>();
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (slicing && (busy || output || error) && body.current) {
      body.current.scrollTop = body.current.scrollHeight;
    }
  }, [slicing, busy, output, error]);
  useEffect(() => {
    const ctrl = new AbortController();
    if (slicing)
      void Promise.all([
        api<{ slicers: Slicer[] }>("slicers", undefined, ctrl.signal),
        api<SliceProfiles>("slice-profiles", undefined, ctrl.signal),
      ])
        .then(([{ slicers }, options]) => {
          if (ctrl.signal.aborted) return;
          setChoices(slicers);
          setSlicer(slicers.find((item) => item.available)?.id);
          setProfiles(options);
          const preferred =
            options.printers.find((p) => p.id === request.printer && sameBed(p, request.plate?.bed_mm)) ??
            options.printers.find((p) => sameBed(p, request.plate?.bed_mm)) ??
            options.printers[0];
          setProfile(presetFor(preferred, options.materials[0].id, "standard"));
        })
        .catch((e) => {
          if (!ctrl.signal.aborted) setError(e.message);
        });
    return () => {
      ctrl.abort();
      pending.current?.abort();
    };
  }, [slicing]);
  const name = outputName(request, part, slicing ? "gcode" : format);
  const printer = profiles?.printers.find((p) => p.id === profile?.printer);
  const mismatch = !!(slicing && !part && printer && request.plate && !sameBed(printer, request.plate.bed_mm));
  function reset() {
    setError("");
    setOutput(undefined);
  }
  async function prepare() {
    if (busy || mismatch || (slicing && (!slicer || !profile))) return;
    const ctrl = new AbortController();
    pending.current = ctrl;
    setTransfer(undefined);
    setBusy(true);
    reset();
    try {
      const source = {
        ...request.source,
        expected: request.expected,
        part: part || undefined,
        pose: request.pose,
      };
      const result = await prepareOutput(
        slicing ? { ...source, slicer: slicer!, profile } : { ...source, format },
        ctrl.signal,
        (progress) => {
          if (!ctrl.signal.aborted) setTransfer(progress);
        },
      );
      if (ctrl.signal.aborted) return;
      setOutput(result);
      if (!slicing) download(result.blob, name);
    } catch (e) {
      if (!ctrl.signal.aborted) setError(e instanceof Error ? e.message : "Could not prepare the file.");
    } finally {
      if (!ctrl.signal.aborted) setBusy(false);
    }
  }
  const report = output?.report;
  const engine = choices?.find((item) => item.id === slicer)?.name;
  const label = slicing ? "Slice model" : "Export model";
  return (
    <ActionDialog title={label} icon={slicing ? <Printer /> : <ArrowUpFromLine />} close={close}>
      <div className="action-body" ref={body}>
        <strong>
          {request.title}
          {"model" in request.source && " · v" + request.source.v}
        </strong>
        {!!request.parts.length && (
          <>
            <label>
              Geometry
              <select
                aria-label="Geometry"
                disabled={busy}
                value={part}
                onChange={(e) => {
                  setPart(e.target.value);
                  reset();
                }}
              >
                <option value="">
                  Entire {request.plate ? "plate" : "assembly"} ({request.parts.length}{" "}
                  {request.parts.length === 1 ? "part" : "parts"})
                </option>
                {request.parts.map((id) => (
                  <option key={id} value={id}>
                    {id}
                  </option>
                ))}
              </select>
            </label>
            {request.plate ? (
              <p>
                {part && slicing
                  ? "The selected part will be centred separately."
                  : "Whole plate keeps all saved positions, including hidden parts."}{" "}
                Build volume {request.plate.bed_mm.join(" × ")} mm.
              </p>
            ) : (
              <p>Uses the pose shown when you opened this dialog. The full assembly includes hidden parts.</p>
            )}
            {slicing && !part && !request.plate && (
              <p className="warning">Parts stay assembled. Choose one part to slice it separately.</p>
            )}
          </>
        )}
        {slicing && prepareBed && !output && !busy && (
          <button className="review-layers" onClick={() => prepareBed(part || undefined)}>
            <LayoutGrid />
            {request.plate ? "Edit placement" : "Arrange on print bed"}
          </button>
        )}
        {slicing && !request.writable && !busy && !output && (
          <small>Save this model to a writable project to arrange parts on a print bed.</small>
        )}
        {request.previewOnly && (
          <p>
            Section cuts, exploded spacing and reference models are display aids. They are excluded from the file.
          </p>
        )}
        {slicing ? (
          <>
            <label>
              Slicer
              <select
                aria-label="Slicer"
                disabled={busy || !slicer}
                value={slicer ?? ""}
                onChange={(e) => {
                  setSlicer(e.target.value as Slicer["id"]);
                  reset();
                }}
              >
                {!slicer && (
                  <option value="">{choices ? "No supported slicer found" : "Looking for slicers…"}</option>
                )}
                {choices?.map((row) => (
                  <option key={row.id} value={row.id} disabled={!row.available}>
                    {row.name}
                    {!row.available && " · Not detected"}
                  </option>
                ))}
              </select>
            </label>
            {choices && !slicer && (
              <p className="warning">
                Choose a trusted installation in the desktop app under Projects and Recents → Local slicers,
                then reopen the project. You can also install OrcaSlicer or PrusaSlicer in its standard location
                or export an STL to open manually.
              </p>
            )}
            {mismatch && (
              <p role="alert" className="warning">
                Choose or create a printer matching the saved plate volume, or edit the plate.
              </p>
            )}
            {request.writable && profiles && printer && profile && (
              <NewPrinter
                bed={request.plate?.bed_mm ?? printer.bed_mm}
                nozzle={printer.nozzle_mm}
                disabled={busy}
                saved={(choice) => {
                  setProfiles({ ...profiles, printers: [...profiles.printers, choice] });
                  setProfile(presetFor(choice, profile.material, profile.process));
                  reset();
                }}
              />
            )}
            {profiles && profile && (
              <SliceSettings
                profiles={profiles}
                value={profile}
                busy={busy}
                onChange={(next) => {
                  setProfile(next);
                  reset();
                }}
              />
            )}
            <p>
              Runs locally with generic process defaults. Verify your machine, material and toolpath in your slicer
              before printing. Nothing is sent to a printer.
            </p>
          </>
        ) : (
          <>
            <fieldset disabled={busy}>
              <legend>File format</legend>
              {(["stl", "3mf"] as const).map((id) => (
                <label key={id}>
                  <input
                    type="radio"
                    name="format"
                    checked={format === id}
                    onChange={() => {
                      setFormat(id);
                      reset();
                    }}
                  />
                  <span>
                    <b>{id.toUpperCase()}</b>
                    <small>{id === "stl" ? "One mesh" : "Separate objects"}</small>
                  </span>
                </label>
              ))}
            </fieldset>
            <p>
              {format === "stl"
                ? "Import the STL in millimeters. STL files have no unit field."
                : "Includes millimeter units and part placement. Printer profiles are excluded."}
            </p>
          </>
        )}
        {busy && (
          <Progress
            title={slicing ? "Slicing locally with " + engine + "…" : "Preparing " + format.toUpperCase() + "…"}
            phase={transfer ? "Receiving file" : "Cancel to stop this request"}
            transfer={transfer}
          />
        )}
        {report && (
          <div role="status" className="output-result">
            <b>
              <Check />
              {slicing ? "Slice complete" : "Download requested"}
            </b>
            <p>{name}</p>
            {slicing && (
              <p>
                {engine} {report.version}
              </p>
            )}
            <p>
              {[
                report.layers != null && report.layers + " layers",
                report.time_s != null && Math.ceil(report.time_s / 60) + " min",
                report.filament_g != null && report.filament_g.toFixed(2) + " g",
                report.tris != null && report.tris.toLocaleString() + " triangles",
              ]
                .filter(Boolean)
                .join(" · ")}
            </p>
            {slicing && report.config_hash && (
              <p>
                Settings ID <code title={report.config_hash}>{report.config_hash.slice(0, 12)}</code>
              </p>
            )}
            {report.warnings.map((w) => (
              <p className="warning" key={w}>
                {w === "W_SLICE_SETTINGS_IGNORED"
                  ? "The slicer changed or ignored settings. Review the G-code configuration before relying on this preview."
                  : w === "W_SLICER_UNTESTED"
                    ? "This slicer version is outside the tested range. Verify the toolpath in the slicer."
                    : w === "W_VIEW_PREVIEW_UNAVAILABLE"
                      ? "The layer view is unavailable. You can still save the generated G-code."
                      : w === "W_UNITS_ASSUMED"
                        ? "The source file has no units. Confirm the model dimensions in millimeters."
                        : w}
              </p>
            ))}
          </div>
        )}
        {slicing && output && report && <ToolpathReview request={request} part={part} report={report} />}
        {error && (
          <p role="alert" className="warning">
            {error}
          </p>
        )}
      </div>
      <div className="action-footer">
        <button onClick={close}>{busy ? "Cancel" : output ? "Done" : "Close"}</button>
        {output ? (
          <button className="primary" onClick={() => download(output.blob, name)}>
            <Download />
            {slicing ? "Save G-code" : "Download again"}
          </button>
        ) : (
          <button
            className="primary"
            disabled={busy || mismatch || (slicing && (!slicer || !profile))}
            onClick={() => void prepare()}
          >
            {slicing ? <Printer /> : <Download />}
            {slicing ? (engine ? "Slice with " + engine : "Slice") : "Download " + format.toUpperCase()}
          </button>
        )}
      </div>
    </ActionDialog>
  );
}
