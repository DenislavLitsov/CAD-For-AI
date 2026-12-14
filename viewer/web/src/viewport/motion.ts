import { Matrix4, Vector3 } from "three";
import type { Joint, Pose } from "../api/client.ts";

export function solvePose(home: Map<string, Matrix4>, joints: Joint[], pose: Pose) {
  const byChild = new Map(joints.map((j) => [j.child, j]));
  const byName = new Map(joints.map((j) => [j.name, j]));
  const values: Pose = Object.create(null);
  const resolving = new Set<string>();
  function value(name: string): number {
    if (Object.hasOwn(values, name)) return values[name];
    const j = byName.get(name);
    if (!j || resolving.has(name)) throw Error("Invalid joint coupling.");
    resolving.add(name);
    if (j.driver && (j.ratio === null || j.offset === null)) throw Error("Missing joint coupling values.");
    const x = j.driver ? j.ratio! * value(j.driver) + j.offset! : Object.hasOwn(pose, name) ? pose[name] : j.home;
    resolving.delete(name);
    if (!Number.isFinite(x) || (j.range && (x < j.range[0] - 1e-9 || x > j.range[1] + 1e-9)))
      throw Error("Position outside the range of " + name);
    values[name] = x;
    return x;
  }
  const placed = new Map<string, Matrix4>();
  const visiting = new Set<string>();
  function place(name: string): Matrix4 {
    if (placed.has(name)) return placed.get(name)!;
    if (visiting.has(name) || !home.has(name)) throw Error("Invalid joint hierarchy.");
    visiting.add(name);
    const j = byChild.get(name),
      m = home.get(name)!.clone();
    if (j) {
      const offset = value(j.name) - j.home;
      const axis = new Vector3(...j.axis).normalize();
      const p = new Vector3(...j.origin_mm);
      const parent = place(j.parent).clone().multiply(home.get(j.parent)!.clone().invert());
      if (j.kind === "revolute") {
        parent
          .multiply(new Matrix4().makeTranslation(p))
          .multiply(new Matrix4().makeRotationAxis(axis, (offset * Math.PI) / 180))
          .multiply(new Matrix4().makeTranslation(p.negate()));
      } else if (j.kind === "prismatic") {
        parent.multiply(new Matrix4().makeTranslation(axis.multiplyScalar(offset)));
      }
      m.premultiply(parent);
    }
    visiting.delete(name);
    placed.set(name, m);
    return m;
  }
  for (const name of home.keys()) place(name);
  return { placed, values };
}

export function triangleAt<T extends { start: number; count: number }>(ranges: T[], index: number): T | undefined {
  let lo = 0,
    hi = ranges.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1,
      range = ranges[mid];
    if (index < range.start) hi = mid;
    else if (index >= range.start + range.count) lo = mid + 1;
    else return range;
  }
}
