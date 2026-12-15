import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Printer as PrinterIcon, Plus, Save, X } from "lucide-react";
import { api } from "./api/client";
import type { PrinterPreset } from "./SliceSettings";
import "./ProjectPrinter.css";

export function sameBed(p: PrinterPreset, bed?: number[]) {
  return !bed || p.bed_mm.every((v, i) => Math.abs(v - bed[i]) <= 1e-6);
}
export function printerTitle(p: PrinterPreset) {
  const label = p.printer_hash ? p.id.slice(4).replaceAll("_", " ") : "Generic FDM";
  return label + " · " + p.nozzle_mm + " mm";
}

type Props = {
  bed: number[];
  nozzle: number;
  disabled?: boolean;
  saved: (printer: PrinterPreset) => void;
};
function Editor({ bed, nozzle, saved, close }: Props & { close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [code, setCode] = useState("");
  const [size, setSize] = useState(bed);
  const [tip, setTip] = useState(nozzle);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const id = "bed_" + code;
  const valid =
    /^[a-z][a-z0-9_]{0,40}$/.test(code) &&
    size.length === 3 &&
    size.every((v) => Number.isFinite(v) && v >= 1 && v <= 10000);
  useEffect(() => {
    const el = ref.current!;
    el.showModal();
    return () => el.close();
  }, []);
  async function save() {
    if (!valid || saving) return;
    setSaving(true);
    setError("");
    try {
      const reply = await api<PrinterPreset>("printers", { id, bed_mm: size, nozzle_mm: tip });
      saved(reply);
      close();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save this printer.");
      setSaving(false);
    }
  }
  return (
    <dialog
      ref={ref}
      aria-label="New project printer"
      className="model-action project-printer"
      onCancel={(e) => {
        e.preventDefault();
        e.stopPropagation();
        if (!saving) close();
      }}
    >
      <div className="action-heading">
        <PrinterIcon />
        <h2>New project printer</h2>
        <button aria-label="Close printer setup" disabled={saving} onClick={close}>
          <X />
        </button>
      </div>
      <div className="action-body">
        <p>
          Set the rectangular build volume and nozzle for this printer. The origin is at the lower left. Other
          settings use the generic FDM preset.
        </p>
        <label>
          Printer name
          <input
            aria-label="Printer name"
            autoComplete="off"
            disabled={saving}
            placeholder="workshop_mini"
            maxLength={41}
            value={code}
            onChange={(e) => {
              setCode(e.target.value.toLowerCase().replaceAll(" ", "_"));
              setError("");
            }}
          />
        </label>
        <small>Start with a letter. Use lowercase letters, digits and underscores.</small>
        <div className="printer-dims">
          {["Width", "Depth", "Height"].map((k, i) => (
            <label key={k}>
              {k} (mm)
              <input
                aria-label={"Printer " + k.toLowerCase() + " in mm"}
                min={1}
                max={10000}
                step="any"
                type="number"
                disabled={saving}
                value={Number.isFinite(size[i]) ? size[i] : ""}
                onChange={(e) => {
                  const values = [...size];
                  values[i] = e.target.valueAsNumber;
                  setSize(values);
                }}
              />
            </label>
          ))}
        </div>
        <label>
          Nozzle
          <select
            aria-label="Printer nozzle"
            disabled={saving}
            value={tip}
            onChange={(e) => setTip(+e.target.value)}
          >
            <option value="0.4">0.4 mm</option>
            <option value="0.6">0.6 mm</option>
          </select>
        </label>
        {valid && (
          <div className="output-profile">
            <strong>Project profile</strong>
            <p>
              {size.join(" × ")} mm · {tip} mm nozzle
            </p>
            <code>printer:{id}</code>
            <p>
              Creates <code>cadforai_profiles/printer/{id}.json</code> in this project. A connected AI can select
              it by ID. Existing profiles and slicer preferences stay unchanged.
            </p>
          </div>
        )}
        {error && (
          <p role="alert" className="warning">
            {error}
          </p>
        )}
      </div>
      <div className="action-footer">
        <button onClick={close} disabled={saving}>
          Cancel
        </button>
        <button className="primary" onClick={() => void save()} disabled={!valid || saving}>
          <Save />
          {saving ? "Saving…" : "Save printer"}
        </button>
      </div>
    </dialog>
  );
}

export function NewPrinter(props: Props) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="new-printer" type="button" disabled={props.disabled} onClick={() => setOpen(true)}>
        <Plus />
        New printer
      </button>
      {open && createPortal(<Editor {...props} close={() => setOpen(false)} />, document.body)}
    </>
  );
}
