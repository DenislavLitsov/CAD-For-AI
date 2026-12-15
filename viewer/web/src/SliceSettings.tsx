import { RotateCcw } from "lucide-react";
import { printerTitle } from "./ProjectPrinter";

type Preset = {
  layer_mm: number;
  infill_pct: number;
  pattern: string;
  walls: number;
  top_layers: number;
  bottom_layers: number;
  brim_mm: number;
  supports: boolean;
};
export type PrinterPreset = {
  id: string;
  printer_hash?: string;
  nozzle_mm: number;
  bed_mm: number[];
  first_layer_mm: number;
  layer_heights: number[];
  presets: Record<string, Preset>;
};
type Count = "walls" | "top_layers" | "bottom_layers" | "infill_pct" | "brim_mm";
export type SliceProfiles = {
  printers: PrinterPreset[];
  materials: { id: string; nozzle_degc: number; bed_degc: number }[];
  patterns: string[];
  ranges: Record<Count, [number, number]>;
};
export type SliceProfile = Preset & { printer: string; printer_hash?: string; material: string; process: string };

export function presetFor(printer: PrinterPreset, material: string, process: string): SliceProfile {
  return {
    printer: printer.id,
    ...(printer.printer_hash ? { printer_hash: printer.printer_hash } : {}),
    material,
    process,
    ...printer.presets[process],
  };
}
const title = (id: string) => id.charAt(0).toUpperCase() + id.slice(1);

export function SliceSettings({
  profiles,
  value,
  busy,
  onChange,
}: {
  profiles: SliceProfiles;
  value: SliceProfile;
  busy: boolean;
  onChange: (selection: SliceProfile) => void;
}) {
  const printer = profiles.printers.find((row) => row.id === value.printer)!;
  const material = profiles.materials.find((row) => row.id === value.material)!;
  const preset = printer.presets[value.process];
  const modified = (Object.keys(preset) as (keyof Preset)[]).some((key) => preset[key] !== value[key]);
  function count(key: Count, label: string) {
    const [min, max] = profiles.ranges[key];
    return (
      <label>
        {label}
        <select
          aria-label={label}
          disabled={busy}
          value={value[key]}
          onChange={(e) => {
            const n = Number(e.target.value);
            const next = { ...value, [key]: n };
            if (key === "infill_pct" && n === 100) next.pattern = "rectilinear";
            onChange(next);
          }}
        >
          {Array.from({ length: max - min + 1 }, (_, i) => i + min).map((n) => {
            const caption = key === "brim_mm" ? (n ? n + " mm" : "Off") : key === "infill_pct" ? n + "%" : n;
            return (
              <option key={n} value={n}>
                {caption}
              </option>
            );
          })}
        </select>
      </label>
    );
  }
  return (
    <>
      <div className="slice-options">
        <label>
          Printer
          <select
            aria-label="Printer"
            disabled={busy}
            value={value.printer}
            onChange={(e) =>
              onChange(
                presetFor(
                  profiles.printers.find((p) => p.id === e.target.value)!,
                  value.material,
                  value.process,
                ),
              )
            }
          >
            {profiles.printers.map((p) => (
              <option key={p.id} value={p.id}>
                {printerTitle(p)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Material
          <select
            aria-label="Material"
            disabled={busy}
            value={value.material}
            onChange={(e) => onChange({ ...value, material: e.target.value })}
          >
            {profiles.materials.map((m) => (
              <option key={m.id} value={m.id}>
                {m.id.toUpperCase()}
              </option>
            ))}
          </select>
        </label>
        <label>
          Process preset
          <select
            aria-label="Process preset"
            disabled={busy}
            value={value.process}
            onChange={(e) => onChange(presetFor(printer, value.material, e.target.value))}
          >
            {Object.keys(printer.presets).map((id) => (
              <option key={id} value={id}>
                {title(id)}
                {modified && value.process === id ? " · edited" : ""}
              </option>
            ))}
          </select>
        </label>
        <label>
          Layer height
          <select
            aria-label="Layer height"
            disabled={busy}
            value={value.layer_mm}
            onChange={(e) => onChange({ ...value, layer_mm: Number(e.target.value) })}
          >
            {printer.layer_heights.map((n) => (
              <option key={n} value={n}>
                {n} mm
              </option>
            ))}
          </select>
        </label>
        {count("infill_pct", "Infill")}
        <label>
          Infill pattern
          <select
            aria-label="Infill pattern"
            disabled={busy || value.infill_pct === 100}
            value={value.pattern}
            onChange={(e) => onChange({ ...value, pattern: e.target.value })}
          >
            {profiles.patterns.map((id) => (
              <option key={id} value={id}>
                {title(id)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <details className="slice-more">
        <summary>Walls, shells, supports and brim</summary>
        <div className="slice-options">
          {count("walls", "Wall count")}
          {count("brim_mm", "Outer brim")}
          {count("top_layers", "Top layers")}
          {count("bottom_layers", "Bottom layers")}
          <label className="slice-supports">
            <input
              type="checkbox"
              checked={value.supports}
              disabled={busy}
              onChange={(e) => onChange({ ...value, supports: e.target.checked })}
            />
            Generate supports
          </label>
        </div>
      </details>
      {value.infill_pct === 0 && (
        <p className="warning">
          A hollow core can trigger the low-fill check. If verification fails, the preview will be withheld.
        </p>
      )}
      {value.infill_pct === 100 && <p>Solid infill uses a rectilinear pattern.</p>}
      <div className="output-profile">
        <div className="slice-summary">
          <b>
            {printer.printer_hash ? "Project" : "Generic"} {value.material.toUpperCase()} preview
          </b>
          {modified && (
            <button
              type="button"
              disabled={busy}
              onClick={() => onChange(presetFor(printer, value.material, value.process))}
            >
              <RotateCcw />
              Reset preset
            </button>
          )}
        </div>
        <p>
          {printer.bed_mm.join(" × ")} mm build volume · {printer.nozzle_mm} mm nozzle
        </p>
        {printer.printer_hash && (
          <p>
            For MCP use <code>printer:{printer.id}</code>
          </p>
        )}
        <p>
          First layer {printer.first_layer_mm} mm · Extruder {material.nozzle_degc} °C · Bed {material.bed_degc} °C
        </p>
        <p>
          {value.walls} {value.walls === 1 ? "wall" : "walls"} · {value.top_layers} top / {value.bottom_layers}{" "}
          bottom layers
        </p>
        <p>
          Supports {value.supports ? "on" : "off"} · {value.brim_mm ? value.brim_mm + " mm outer brim" : "No brim"}
        </p>
      </div>
      {modified && <p>Changing printer or process resets edited settings.</p>}
    </>
  );
}
