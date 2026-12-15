import { useEffect, useRef, useState } from "react";
import { BoxSelect, RotateCcw } from "lucide-react";
import type { Extents } from "./viewport/clipping";
import "./SectionBox.css";

export const initialBox: Extents = [0.15, 0.15, 0.15, 0.85, 0.85, 0.85];
export const fullBox: Extents = [0, 0, 0, 1, 1, 1];
const format = (v: number) => Number(v.toFixed(5)).toString();
function PlaneValue({
  title,
  value,
  min,
  max,
  apply,
}: {
  title: string;
  value: number;
  min: number;
  max: number;
  apply: (value: number) => void;
}) {
  const [edit, setEdit] = useState<string>();
  const valid =
    edit === undefined || (!!edit.trim() && Number.isFinite(+edit) && +edit >= min && +edit <= max);
  return (
    <input
      type="number"
      step="any"
      min={min}
      max={max}
      value={edit ?? format(value)}
      aria-label={title + " in mm"}
      aria-invalid={!valid}
      title={format(min) + " to " + format(max) + " mm"}
      onChange={(event) => setEdit(event.currentTarget.value)}
      onKeyDown={(event) => {
        if (event.key === "Enter" && valid) event.currentTarget.blur();
        if (event.key === "Escape") {
          event.stopPropagation();
          setEdit(undefined);
        }
      }}
      onBlur={() => {
        if (valid && edit !== undefined) apply(+edit);
        setEdit(undefined);
      }}
    />
  );
}
export function BoxLimits({
  bounds,
  value,
  update,
  request,
}: {
  bounds: number[];
  value: Extents;
  update: (limits: Extents) => void;
  request: number;
}) {
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    panel.current?.scrollIntoView({ block: "start" });
  }, [request]);
  return (
    <section className="box-limits" ref={panel} aria-label="Section box limits">
      <div>
        <BoxSelect />
        <h3>Section box</h3>
        <button onClick={() => update(fullBox)}>
          <RotateCcw />
          Full size
        </button>
      </div>
      <p>Adjust either end of each axis. Coordinates are in millimeters.</p>
      {["X", "Y", "Z"].map((axis, i) => {
        const origin = bounds[i],
          span = bounds[i + 3] - origin;
        if (span < 1e-8) return null;
        const convert = (fraction: number) => origin + span * fraction;
        return (
          <fieldset key={axis}>
            <legend>
              {axis} · {format(span * (value[i + 3] - value[i]))} mm
            </legend>
            {[0, 3].map((offset) => {
              const key = offset + i;
              const low = offset ? value[i] + 1e-5 : 0,
                high = offset ? 1 : value[i + 3] - 1e-5;
              const set = (n: number) => {
                const next: Extents = [...value];
                next[key] = Math.max(low, Math.min(n, high));
                update(next);
              };
              const label = axis + (offset ? " maximum" : " minimum");
              return (
                <div key={key}>
                  <span>{offset ? "Max" : "Min"}</span>
                  <input
                    aria-label={label + " position"}
                    type="range"
                    min="0"
                    max="1"
                    step=".001"
                    value={value[key]}
                    aria-valuetext={format(convert(value[key])) + " mm"}
                    onChange={(e) => set(+e.target.value)}
                  />
                  <PlaneValue
                    title={label}
                    value={convert(value[key])}
                    min={convert(low)}
                    max={convert(high)}
                    apply={(v) => set((v - origin) / span)}
                  />
                </div>
              );
            })}
          </fieldset>
        );
      })}
      <small>Display only. Measurements and exports still use the full source.</small>
    </section>
  );
}
