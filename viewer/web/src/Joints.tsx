import { useState } from "react";
import { Pause, Play } from "lucide-react";
import type { Joint, Pose } from "./api/client";

type Props = {
  joints: Joint[];
  pose: Pose;
  span: number;
  play?: string;
  start: (name?: string) => void;
  move: (joint: string, value: number) => void;
};
export function range(joint: Joint, span: number): [number, number] {
  if (joint.range) return joint.range;
  const radius = joint.kind === "revolute" ? 180 : Math.max(span, 1);
  return [joint.home - radius, joint.home + radius];
}

function NumberField({ value, joint, move }: { value: number; joint: Joint; move: (n: number) => void }) {
  const [text, setText] = useState<string>();
  const precision = joint.kind === "revolute" ? 1 : 2;
  function commit(value: string) {
    const n = Number(value);
    if (value.trim() && Number.isFinite(n)) {
      move(joint.range ? Math.max(joint.range[0], Math.min(joint.range[1], n)) : n);
    }
    setText(undefined);
  }
  return (
    <label className="joint-value">
      <input
        type="number"
        aria-label={joint.name + " position"}
        step={precision === 1 ? "0.1" : "0.01"}
        min={joint.range?.[0]}
        max={joint.range?.[1]}
        value={text ?? Number(value.toFixed(precision))}
        onChange={(event) => setText(event.target.value)}
        onBlur={(event) => {
          if (text !== undefined) commit(event.target.value);
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            event.currentTarget.blur();
          }
          if (event.key === "Escape") {
            event.preventDefault();
            event.stopPropagation();
            setText(undefined);
          }
        }}
      />
      {joint.unit}
    </label>
  );
}

export function Joints({ joints, pose, span, play, start, move }: Props) {
  const byName = new Map(joints.map((j) => [j.name, j]));
  const values = new Map<string, number>();
  function position(j: Joint): number {
    if (values.has(j.name)) return values.get(j.name)!;
    const driver = j.driver && byName.get(j.driver);
    const n = driver ? position(driver) * (j.ratio ?? 1) + (j.offset ?? 0) : (pose[j.name] ?? j.home);
    values.set(j.name, n);
    return n;
  }
  return (
    <>
      {joints.map((j) => {
        const [low, high] = range(j, span),
          v = position(j);
        const label = play === j.name ? "Pause motion" : "Play " + j.name;
        const adjust = (n: number) => move(j.name, Math.min(high, Math.max(low, n)));
        if (j.kind === "fixed") return null;
        return (
          <div key={j.name} className="joint">
            <strong>{j.name.replaceAll("_", " ")}</strong>
            {j.driver ? (
              <>
                <output>
                  {Number(v.toFixed(3))} {j.unit}
                </output>
                <small>
                  Driven by {j.driver} · ratio {j.ratio}
                </small>
              </>
            ) : (
              <>
                <NumberField value={v} joint={j} move={(n) => move(j.name, n)} />
                <div className="control">
                  <button
                    type="button"
                    className="tool"
                    aria-label={label}
                    title={label}
                    onClick={() => start(play === j.name ? undefined : j.name)}
                  >
                    {play === j.name ? <Pause /> : <Play />}
                  </button>
                  <button type="button" aria-label={"Minimum " + j.name} onClick={() => adjust(low)}>
                    Min
                  </button>
                  <input
                    type="range"
                    aria-label={j.name}
                    min={low}
                    max={high}
                    step="any"
                    value={v}
                    onChange={(e) => adjust(+e.target.value)}
                    onKeyDown={(e) => {
                      if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;
                      e.preventDefault();
                      const dir = e.key === "ArrowLeft" || e.key === "ArrowDown" ? -1 : 1;
                      adjust(v + dir * (e.shiftKey ? 10 : 1));
                    }}
                  />
                  <button type="button" aria-label={"Maximum " + j.name} onClick={() => adjust(high)}>
                    Max
                  </button>
                </div>
              </>
            )}
          </div>
        );
      })}
    </>
  );
}
