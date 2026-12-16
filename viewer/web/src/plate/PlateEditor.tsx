import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  ArrowUpFromLine,
  Box,
  CheckCircle2,
  CircleAlert,
  Copy,
  Crosshair,
  Grid2X2,
  LayoutGrid,
  Maximize,
  Minus,
  MousePointer2,
  Plus,
  Printer,
  Redo2,
  RotateCcw,
  Save,
  ScanLine,
  Trash2,
  Undo2,
  X,
} from "lucide-react";
import { api, loadView, records, type Saved, type Vec } from "../api/client";
import { PlateScene } from "./PlateScene";
import { NewPrinter, printerTitle, sameBed } from "../ProjectPrinter";
import type { PrinterPreset, SliceProfiles } from "../SliceSettings";
import {
  arrange,
  asManual,
  fmt,
  instances,
  manualFallback,
  maxItems,
  newPlateHistory,
  nextName,
  opened,
  recordEdit,
  rounded,
  stale,
  stepHistory,
  unsavedPlate,
  validDraft,
  type Checked,
  type Destination,
  type Draft,
  type Pin,
  type PlateItem,
  type SavedPlate,
  type StartPlate,
} from "./layout";
import "./PlateEditor.css";

type Props = {
  start: StartPlate;
  models: Saved[];
  readOnly: boolean;
  dark: boolean;
  close: () => void;
  saved: (result: SavedPlate, destination: Destination, layout: Checked, printer?: string) => void;
};
type Current = { draft: Draft; layout: Checked; manual: Draft };
const message = (error: unknown) => (error instanceof Error ? error.message : "Cannot check this layout.");
const currentPin = (model: Saved, version?: number): Pin => {
  const row = model.versions.find((v) => v.v === version) ?? model.versions.at(-1)!;
  return { model: model.name, v: row.v, expected: row.hash };
};

function Value({
  label,
  name,
  n,
  change,
  min,
  step = 1,
}: {
  label: string;
  name: string;
  n: number;
  change: (n: number) => void;
  min?: number;
  step?: number;
}) {
  return (
    <label>
      <span>{label}</span>
      <input
        aria-label={name}
        type="number"
        step={step}
        min={min}
        value={Number.isFinite(n) ? rounded(n) : ""}
        onChange={(e) => change(e.currentTarget.valueAsNumber)}
      />
    </label>
  );
}
function Icon({
  text,
  children,
  click,
  disabled = false,
}: {
  text: string;
  children: ReactNode;
  click: () => void;
  disabled?: boolean;
}) {
  return (
    <button type="button" onClick={click} title={text} aria-label={text} disabled={disabled}>
      {children}
    </button>
  );
}
function AddParts({
  models,
  existing,
  add,
}: {
  models: Saved[];
  existing: PlateItem[];
  add: (items: PlateItem[]) => void;
}) {
  const choices = models.filter((m) => ["asm", "mesh", "brep", "surface"].includes(m.kind));
  const [source, setSource] = useState<Pin | undefined>(() =>
    choices.length ? currentPin(choices[0]) : undefined,
  );
  const model = choices.find((m) => m.name === source?.model);
  const [part, setPart] = useState("");
  const [parts, setParts] = useState<string[]>();
  const [error, setError] = useState("");
  useEffect(() => {
    setPart("");
    setError("");
    setParts(undefined);
    if (!source || !model) return;
    if (model.versions.find((row) => row.v === source.v)?.kind !== "asm") {
      setParts([]);
      return;
    }
    const ctrl = new AbortController();
    void loadView({ model: source.model, v: source.v }, ctrl.signal)
      .then(({ index }) => {
        if (ctrl.signal.aborted) return;
        if (index.hash !== source.expected) throw Error("The assembly has changed. Choose the revision again.");
        setParts(records<{ name: string }>(index.parts).map((p) => p.name));
      })
      .catch((err) => {
        if (!ctrl.signal.aborted) setError(message(err));
      });
    return () => ctrl.abort();
  }, [source, model?.name]);
  const count = part ? 1 : Math.max(1, parts?.length ?? 0);
  const large = count + existing.length > maxItems;
  return (
    <div className="bed-add">
      <div className="bed-model">
        <label>
          Model
          <select
            aria-label="Model to add"
            value={source?.model ?? ""}
            onChange={(e) => {
              const selected = choices.find((m) => m.name === e.target.value);
              if (selected) setSource(currentPin(selected));
            }}
          >
            {choices.map((m) => (
              <option key={m.name} value={m.name}>
                {m.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Revision
          <select
            aria-label="Revision to add"
            value={source?.v ?? ""}
            onChange={(e) => model && setSource(currentPin(model, +e.target.value))}
          >
            {model?.versions.map((v) => (
              <option key={v.v} value={v.v}>
                v{v.v}
              </option>
            ))}
          </select>
        </label>
      </div>
      {!!parts?.length && (
        <label>
          Component
          <select aria-label="Part to add" value={part} onChange={(e) => setPart(e.target.value)}>
            <option value="">All {parts.length} parts</option>
            {parts.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </label>
      )}
      {large && <p role="alert">A single plate can hold up to {maxItems} parts.</p>}
      {error && <p role="alert">{error}</p>}
      <button
        className="soft"
        disabled={!source || !model || !parts || large}
        onClick={() => {
          if (source && parts) add(instances(source, part ? [part] : parts, existing));
        }}
      >
        <Plus />
        Add to bed
      </button>
    </div>
  );
}

export function PlateEditor({ start, models, dark, readOnly, close, saved }: Props) {
  const { source, index } = start;
  const editing = Boolean(index.plate);
  const activeModel = models.find((m) => m.name === source.model);
  const latest = activeModel?.versions.at(-1)?.v === source.v;
  const suggested = nextName(source.model + "_plate", new Set(models.map((m) => m.name)));
  const [initialName, setInitialName] = useState(editing && latest ? source.model : suggested);
  const [name, setName] = useState(initialName);
  const [payload, setPayload] = useState<Draft>();
  const [current, setCurrent] = useState<Current>();
  const [shown, setShown] = useState<Checked>();
  const [selected, setSelected] = useState("");
  const [camera, setCamera] = useState<"top" | "3D">("top");
  const [laying, setLaying] = useState(false);
  const [adding, setAdding] = useState(false);
  const [saving, setSaving] = useState(false);
  const [printers, setPrinters] = useState<PrinterPreset[]>([]);
  const [preferred, setPreferred] = useState("");
  const [history, setHistory] = useState(newPlateHistory);
  const dirty = unsavedPlate(history, initialName, name);
  const [error, setError] = useState("");
  const [checkingError, setCheckingError] = useState("");
  const [drag, setDrag] = useState("");
  const [retry, setRetry] = useState(0);
  const scene = useRef<PlateScene | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const sidebar = useRef<HTMLDivElement>(null);
  const check = current?.draft === payload ? current?.layout : undefined;
  const draft = check ? current!.manual : payload;
  const printer = draft
    ? (printers.find((p) => p.id === preferred && sameBed(p, draft.bed_mm)) ??
      printers.find((p) => sameBed(p, draft.bed_mm)))
    : undefined;
  function choosePrinter(choice: PrinterPreset) {
    if (!draft) return;
    setPreferred(choice.id);
    if (!sameBed(choice, draft.bed_mm))
      update({ ...draft, bed_mm: [choice.bed_mm[0], choice.bed_mm[1], choice.bed_mm[2]] });
  }
  const items = draft?.items ?? [];
  const selectedItem = items.find((r) => r.id === selected) ?? items[0];
  const id = selectedItem?.id ?? "";
  const position = check?.items[id];
  const loaded = !!check && shown === check;
  const hasBadValue = !!payload && !validDraft(payload);
  const missing = payload && stale(payload, models);
  const base = editing && name === source.model ? source : undefined;
  const nameIssue = !/^[a-z][a-z0-9_-]{0,63}$/.test(name)
    ? "Use a lowercase name, beginning with a letter."
    : base && !latest
      ? "A newer plate exists. Save under another name."
      : !base && models.some((m) => m.name === name)
        ? "This model name is already in use."
        : "";
  const ready = !!(loaded && check.ready && !missing && !saving && !readOnly && !nameIssue && !checkingError);
  function update(next: Draft, focus?: string) {
    if (saving || !draft) return;
    setHistory((previous) => recordEdit(previous, draft));
    setError("");
    setCheckingError("");
    setLaying(false);
    if (focus) setSelected(focus);
    setPayload(next);
  }
  function undo(forward = false) {
    if (!draft || saving) return;
    const next = stepHistory(history, draft, forward);
    if (!next) return;
    setHistory(next.history);
    setPayload(next.draft);
    setError("");
    setCheckingError("");
    setLaying(false);
  }
  function itemChange(key: string, patch: Partial<PlateItem>) {
    if (!draft) return;
    update({ ...draft, items: draft.items.map((item) => (item.id === key ? { ...item, ...patch } : item)) }, key);
  }
  function lay(key: string, face: string) {
    if (!draft) return;
    itemChange(key, { face, rotate_deg: [0, 0, 0] });
    setLaying(false);
  }
  function add(entries: PlateItem[]) {
    if (!draft || !entries.length) return;
    const expanded = manualFallback({ ...draft, items: [...draft.items, ...entries] });
    // Keep previous work in place until the user explicitly chooses Arrange.
    update(expanded, entries[0].id);
    setAdding(false);
  }
  function copyPart() {
    if (!draft || !selectedItem || !position) return;
    const next = nextName(selectedItem.id, new Set(items.map((i) => i.id)));
    const [x, y] = position.at_mm;
    const dx = position.size_mm[0] + draft.gap_mm;
    const dy = position.size_mm[1] + draft.gap_mm;
    const options: [[number, number], [number, number], [number, number], [number, number]] = [
      [x + dx, y],
      [x - dx, y],
      [x, y + dy],
      [x, y - dy],
    ];
    const xy =
      options.find(
        ([x, y]) =>
          x - position.size_mm[0] / 2 >= draft.edge_mm &&
          x + position.size_mm[0] / 2 <= draft.bed_mm[0] - draft.edge_mm &&
          y - position.size_mm[1] / 2 >= draft.edge_mm &&
          y + position.size_mm[1] / 2 <= draft.bed_mm[1] - draft.edge_mm,
      ) ?? options[0];
    add([{ ...selectedItem, id: next, at_mm: xy }]);
  }
  function cancel() {
    if (saving) return;
    if (laying) {
      setLaying(false);
      return;
    }
    if (!dirty || window.confirm("Discard your unsaved print layout?")) close();
  }
  async function publish(to: Destination) {
    if (!ready || !payload || !check) return;
    setSaving(true);
    setError("");
    try {
      const reply = await api<SavedPlate>("plate/save", { ...payload, name, base, reviewed: check.hash });
      setInitialName(name);
      setHistory(newPlateHistory());
      saved(reply, to, check, printer?.id);
    } catch (e) {
      setError(message(e));
      setSaving(false);
    }
  }
  const actions = useRef({ move: (key: string, xy: [number, number]) => itemChange(key, { at_mm: xy }), lay });
  actions.current = { move: (key, xy) => itemChange(key, { at_mm: xy }), lay };
  useEffect(() => {
    const el = dialog.current!;
    el.showModal();
    const controller = new AbortController();
    void api<SliceProfiles>("slice-profiles", undefined, controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setPrinters(result.printers);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(message(e));
      });
    try {
      scene.current = new PlateScene(canvas.current!, {
        select: setSelected,
        move: (key, xy) => actions.current.move(key, xy),
        lay: (key, face) => actions.current.lay(key, face),
        hover: setDrag,
        error: (msg) => {
          setLaying(false);
          setError(msg);
        },
      });
    } catch {
      setError("WebGL could not start. Close another 3D view and try again.");
    }
    if (editing) {
      void api<Checked>("plate/open", source, controller.signal)
        .then((report) => {
          if (controller.signal.aborted) return;
          const draft = opened(source, report);
          setPayload(draft);
          setSelected(draft.items[0].id);
        })
        .catch((e) => {
          if (!controller.signal.aborted) setError(message(e));
        });
    } else {
      const list = records<{ name: string }>(index.parts).map((p) => p.name);
      const chosen = start.selected && list.includes(start.selected) ? [start.selected] : list;
      const items = instances(source, chosen);
      setSelected(items[0].id);
      setPayload({ items, bed_mm: [220, 220, 250], gap_mm: 5, edge_mm: 2.5, rotate: true });
    }
    return () => {
      controller.abort();
      scene.current?.close();
      scene.current = null;
      el.close();
    };
  }, [start]);
  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = true;
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  useEffect(() => {
    if (!payload || hasBadValue || missing) return;
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      void api<Checked>("plate/check", payload, ctrl.signal)
        .then((layout) => {
          if (ctrl.signal.aborted) return;
          setCheckingError("");
          setCurrent({ draft: payload, layout, manual: asManual(payload, layout) });
        })
        .catch((e) => {
          if (ctrl.signal.aborted) return;
          if (payload.items.every((item) => !item.at_mm)) {
            setError(message(e) + " Centred for manual adjustment.");
            setPayload(manualFallback(payload));
          } else setCheckingError(message(e));
        });
    }, 100);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [payload, hasBadValue, missing, retry]);
  useEffect(() => {
    if (!current || !scene.current) return;
    let active = true;
    void scene.current
      .show(current.manual.items, current.layout, dark)
      .then(() => {
        if (active) setShown(current.layout);
      })
      .catch((e) => {
        if (active) setCheckingError(message(e));
      });
    return () => {
      active = false;
    };
  }, [current, dark]);
  useEffect(() => {
    const stage = scene.current;
    if (!stage) return;
    stage.locked = !loaded || saving;
    stage.laying = laying;
    stage.select(id);
  }, [id, shown, laying, saving, loaded]);

  const issues = check?.issues ?? [];
  const feedback = missing
    ? "Source unavailable: " + missing.source.model + "@v" + missing.source.v + ". Restore it or remove that part."
    : hasBadValue
      ? "Enter valid dimensions, positions and angles."
      : checkingError || error || nameIssue;
  const status = feedback || (saving ? "Saving revision…" : !loaded ? "Checking geometry…" : issues[0]?.message);
  const angles = selectedItem?.rotate_deg ?? [0, 0, 0];
  const at = selectedItem?.at_mm ?? [0, 0];
  const dimensions = position?.size_mm;
  const headerLabel = editing ? "Edit print plate" : "Prepare print bed";
  const setTurn = (axis: number, value: number) => {
    const next: Vec = [...angles];
    next[axis] = value;
    itemChange(id, { face: undefined, rotate_deg: next });
  };
  const faces = loaded ? (scene.current?.faces(id) ?? []) : [];
  return (
    <dialog
      ref={dialog}
      className="plate-editor"
      aria-label="Print bed"
      onCancel={(e) => {
        e.preventDefault();
        cancel();
      }}
      onKeyDown={(e) => {
        if (
          (e.ctrlKey || e.metaKey) &&
          e.key.toLowerCase() === "z" &&
          !(e.target as Element).closest("input, select")
        ) {
          e.preventDefault();
          undo(e.shiftKey);
        }
      }}
    >
      <div className="bed-heading">
        <LayoutGrid />
        <h2>{headerLabel}</h2>
        <span className="bed-origin" title={source.model + "@v" + source.v}>
          {source.model} · v{source.v}
        </span>
        <div className="grow" />
        <Icon text="Undo plate edit" disabled={!history.past.length || saving} click={() => undo()}>
          <Undo2 />
        </Icon>
        <Icon text="Redo plate edit" disabled={!history.future.length || saving} click={() => undo(true)}>
          <Redo2 />
        </Icon>
        <Icon text="Close print bed" disabled={saving} click={cancel}>
          <X />
        </Icon>
      </div>
      <div className="bed-work">
        <div className="bed-stage">
          <canvas
            ref={canvas}
            aria-label="Interactive print bed"
            role="img"
            className={laying ? "picking-face" : ""}
          />
          <div className="bed-stage-toolbar">
            <div>
              <button
                aria-pressed={camera === "top"}
                onClick={() => {
                  scene.current?.view("top");
                  setCamera("top");
                }}
              >
                Top
              </button>
              <button
                aria-pressed={camera === "3D"}
                onClick={() => {
                  scene.current?.view("3D");
                  setCamera("3D");
                }}
              >
                <Box />
                3D
              </button>
            </div>
            <div>
              <Icon text="Zoom out on bed" click={() => scene.current?.zoom(1 / 1.5)}>
                <Minus />
              </Icon>
              <Icon text="Fit bed" click={() => scene.current?.fit()}>
                <Maximize />
              </Icon>
              <Icon text="Zoom in on bed" click={() => scene.current?.zoom(1.5)}>
                <Plus />
              </Icon>
            </div>
          </div>
          <div className={"bed-instruction" + (laying ? " active" : "")}>
            {drag ||
              (laying
                ? "Pick a flat outside face"
                : camera === "top"
                  ? "Drag parts to move · Scroll to zoom"
                  : "Drag background to orbit · Drag a part to move")}
          </div>
        </div>
        <div className="bed-fields" ref={sidebar}>
          {draft && (
            <fieldset disabled={saving}>
              <section>
                <div className="bed-line">
                  <h3>
                    Parts on bed <small>{items.length}</small>
                  </h3>
                  <button className="soft" aria-expanded={adding} onClick={() => setAdding(!adding)}>
                    {adding ? <Minus /> : <Plus />}
                    {adding ? "Hide" : "Add part"}
                  </button>
                </div>
                {adding && <AddParts models={models} existing={items} add={add} />}
                <div className="bed-line bed-select">
                  <select
                    aria-label="Part on bed"
                    value={id}
                    onChange={(e) => {
                      setSelected(e.target.value);
                      setLaying(false);
                    }}
                  >
                    {items.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.id}
                      </option>
                    ))}
                  </select>
                  <Icon text="Fit selected part" disabled={!loaded} click={() => scene.current?.fit(true)}>
                    <ScanLine />
                  </Icon>
                  <Icon text="Duplicate part" disabled={!loaded || items.length >= maxItems} click={copyPart}>
                    <Copy />
                  </Icon>
                  <Icon
                    text="Remove from bed"
                    disabled={items.length === 1}
                    click={() => {
                      const keep = items.filter((row) => row.id !== id);
                      update({ ...draft, items: keep }, keep[0].id);
                    }}
                  >
                    <Trash2 />
                  </Icon>
                </div>
                {selectedItem && (
                  <p className="bed-secondary">
                    {selectedItem.source.model}@v{selectedItem.source.v}
                    {selectedItem.part && " / " + selectedItem.part}
                  </p>
                )}
                <p className="bed-dimensions">
                  {dimensions ? dimensions.map(fmt).join(" × ") + " mm" : "Checking dimensions…"}
                </p>
              </section>
              <section>
                <div className="bed-line">
                  <h3>
                    Position <small>mm</small>
                  </h3>
                  <button
                    className="bed-link"
                    onClick={() => itemChange(id, { at_mm: [draft.bed_mm[0] / 2, draft.bed_mm[1] / 2] })}
                  >
                    <Crosshair />
                    Centre
                  </button>
                </div>
                <div className="bed-columns">
                  {["X", "Y"].map((axis, i) => (
                    <Value
                      key={axis}
                      label={axis}
                      name={axis + " centre in mm"}
                      n={at[i]}
                      change={(n) => itemChange(id, { at_mm: i === 0 ? [n, at[1]] : [at[0], n] })}
                    />
                  ))}
                </div>
                <div className="bed-line">
                  <h3>
                    Rotation <small>degrees</small>
                  </h3>
                  <button
                    className="bed-link"
                    onClick={() => itemChange(id, { face: undefined, rotate_deg: [0, 0, 0] })}
                  >
                    <RotateCcw />
                    Reset
                  </button>
                </div>
                <div className="bed-columns">
                  {["X", "Y", "Z"].map((axis, i) => (
                    <div key={axis}>
                      <Value
                        label={axis}
                        name={"Rotate " + axis + " in degrees"}
                        n={angles[i]}
                        change={(n) => setTurn(i, n)}
                      />
                      <button
                        className="quarter"
                        aria-label={"Turn " + axis + " by 90 degrees"}
                        onClick={() => setTurn(i, (angles[i] + 90) % 360)}
                      >
                        +90°
                      </button>
                    </div>
                  ))}
                </div>
                <div className="bed-line bed-face">
                  <button
                    className="soft"
                    aria-pressed={laying}
                    disabled={!loaded}
                    onClick={() => {
                      setLaying(!laying);
                      setError("");
                    }}
                  >
                    <MousePointer2 />
                    {laying ? "Cancel pick" : "Lay on face"}
                  </button>
                  <select
                    aria-label="Flat face down"
                    disabled={!faces.length}
                    value=""
                    onChange={(e) => {
                      if (e.target.value) lay(id, e.target.value);
                    }}
                  >
                    <option value="" disabled>
                      Flat faces
                    </option>
                    {faces.map((face, i) => (
                      <option key={i} value={face.name}>
                        {face.name} · {fmt(face.area_mm2)} mm²
                      </option>
                    ))}
                  </select>
                </div>
              </section>
              <section>
                <div className="bed-line">
                  <h3>
                    Build volume <small>mm</small>
                  </h3>
                  {!readOnly && (
                    <NewPrinter
                      disabled={saving}
                      bed={draft.bed_mm}
                      nozzle={printer?.nozzle_mm ?? 0.4}
                      saved={(choice) => {
                        setPrinters([...printers, choice]);
                        choosePrinter(choice);
                      }}
                    />
                  )}
                </div>
                <select
                  aria-label="Bed printer"
                  value={printer?.id ?? ""}
                  onChange={(e) => {
                    const chosen = printers.find((p) => p.id === e.target.value);
                    if (chosen) choosePrinter(chosen);
                  }}
                >
                  {!printer && (
                    <option value="" disabled>
                      Custom volume
                    </option>
                  )}
                  {printers.map((p) => (
                    <option key={p.id} value={p.id}>
                      {printerTitle(p)}
                    </option>
                  ))}
                </select>
                {printers.length > 0 && !printer && (
                  <p className="bed-secondary">Save a matching printer before slicing this volume.</p>
                )}
                <div className="bed-columns">
                  {["Width", "Depth", "Height"].map((axis, i) => (
                    <Value
                      key={axis}
                      label={axis}
                      min={1}
                      name={"Bed " + axis.toLowerCase() + " in mm"}
                      n={draft.bed_mm[i]}
                      change={(n) => {
                        const bed: Vec = [...draft.bed_mm];
                        bed[i] = n;
                        update({ ...draft, bed_mm: bed });
                      }}
                    />
                  ))}
                </div>
                <div className="bed-columns">
                  <Value
                    name="Part gap in mm"
                    label="Part gap"
                    min={0}
                    step={0.5}
                    n={draft.gap_mm}
                    change={(n) => update({ ...draft, gap_mm: n })}
                  />
                  <Value
                    name="Edge margin in mm"
                    label="Edge margin"
                    min={0}
                    step={0.5}
                    n={draft.edge_mm}
                    change={(n) => update({ ...draft, edge_mm: n })}
                  />
                </div>
                <label className="bed-check">
                  <input
                    type="checkbox"
                    checked={draft.rotate}
                    onChange={(e) => update({ ...draft, rotate: e.target.checked })}
                  />
                  Allow 90° turns when arranging
                </label>
                <p className="bed-secondary">
                  Each part rests on Z zero. Gaps use projected outlines. Review supports and brims separately.
                </p>
              </section>
              {issues.length > 0 && (
                <section className="bed-conflicts">
                  <h3>Placement issues</h3>
                  {issues.slice(0, 32).map((issue, i) => (
                    <button
                      key={i}
                      onClick={() => {
                        setSelected(issue.parts[0]);
                        sidebar.current?.scrollTo(0, 0);
                      }}
                    >
                      {issue.message}
                    </button>
                  ))}
                  {issues.length > 32 && <p>{issues.length - 32} more. Try Auto-arrange.</p>}
                </section>
              )}
            </fieldset>
          )}
        </div>
      </div>
      <div
        className={"bed-status" + (feedback || issues.length ? " problem" : "")}
        role={feedback || issues.length ? "alert" : "status"}
      >
        {status ? (
          <>
            {(feedback || issues.length > 0) && <CircleAlert />}
            <span>{status}</span>
            {checkingError && (
              <button
                onClick={() => {
                  setCheckingError("");
                  setRetry((n) => n + 1);
                }}
              >
                Retry
              </button>
            )}
          </>
        ) : (
          <>
            <CheckCircle2 />
            <b>Layout fits</b>
            {check?.min_gap_mm != null && <span>Min gap {fmt(check.min_gap_mm)} mm</span>}
            {check && <span>Edge {fmt(check.min_edge_mm)} mm</span>}
          </>
        )}
        {draft && (
          <button
            className="arrange"
            aria-label="Auto-arrange"
            title="Auto-arrange"
            disabled={hasBadValue || saving || !!missing}
            onClick={() => update(arrange(draft))}
          >
            <Grid2X2 />
            <span>Auto-arrange</span>
          </button>
        )}
      </div>
      <div className="bed-footer">
        <label>
          Plate name
          <input
            aria-label="Plate name"
            maxLength={64}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setError("");
            }}
            disabled={saving}
          />
        </label>
        <div className="bed-actions">
          <button disabled={!ready} onClick={() => void publish("show")}>
            <Save />
            {base ? "Save revision" : "Save plate"}
          </button>
          <button
            disabled={!ready}
            aria-label="Save and export"
            title="Save and export"
            onClick={() => void publish("export")}
          >
            <ArrowUpFromLine />
            <span>Save and export</span>
          </button>
          <button disabled={!ready} className="primary" onClick={() => void publish("slice")}>
            <Printer />
            Save &amp; slice
          </button>
        </div>
      </div>
    </dialog>
  );
}
