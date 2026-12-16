import { useId } from "react";
import { appearances, original, type Appearance } from "./viewport/appearance";
import "./SurfaceAppearance.css";

type Props = { value: Appearance; change: (value: Appearance) => void; xray: boolean };
export function SurfaceAppearance({ value, change, xray }: Props) {
  const prefix = useId();
  return (
    <div className="surface-appearance" role="group" aria-label="Surface display">
      <label htmlFor={prefix}>
        Surface
        <select
          id={prefix}
          aria-label="Surface appearance"
          value={value.mode}
          onChange={(event) => change({ ...value, mode: event.currentTarget.value as Appearance["mode"] })}
        >
          {Object.entries(appearances).map(([id, name]) => (
            <option key={id} value={id}>
              {name}
            </option>
          ))}
        </select>
      </label>
      {value.mode !== "cad" && (
        <div className="light-controls">
          <label htmlFor={prefix + "angle"}>
            Light angle <span>{value.angle}°</span>
          </label>
          <input
            type="range"
            min={-180}
            max={180}
            step={1}
            value={value.angle}
            id={prefix + "angle"}
            aria-label="Light angle"
            aria-valuetext={value.angle + " degrees"}
            onChange={(event) => change({ ...value, angle: event.currentTarget.valueAsNumber })}
          />
          {value.mode === "zebra" && (
            <>
              <label htmlFor={prefix + "stripes"}>
                Stripe density <span>{value.stripes}</span>
              </label>
              <input
                type="range"
                min={3}
                max={24}
                step={1}
                value={value.stripes}
                id={prefix + "stripes"}
                aria-label="Stripe density"
                onChange={(event) => change({ ...value, stripes: event.currentTarget.valueAsNumber })}
              />
            </>
          )}
          {xray ? (
            <p role="status">Turn off X-ray to see the surface lighting.</p>
          ) : value.mode === "zebra" ? (
            <p>
              Orbit to inspect reflected stripes. Facets and display normals can interrupt a band. Use
              measurements to verify the surface. Ambient occlusion pauses while stripes are visible.
            </p>
          ) : (
            <p>Rotate the lights to inspect curves and edges. The original part colours remain underneath.</p>
          )}
          <p>CAD shading returns during comparisons and analysis maps.</p>
          <button className="subtle" onClick={() => change(original)}>
            Reset appearance
          </button>
        </div>
      )}
    </div>
  );
}
