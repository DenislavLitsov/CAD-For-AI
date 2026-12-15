import { Box3, Plane, Ray, Vector3 } from "three";

export type Extents = [number, number, number, number, number, number];
export type Clip = Plane | Plane[] | undefined;
export function planes(clip: Clip): Plane[] {
  return !clip ? [] : Array.isArray(clip) ? clip : [clip];
}
export function kept(clip: Clip, point: Vector3, tolerance = 1e-6) {
  return !clip || planes(clip).every((p) => p.distanceToPoint(point) >= -tolerance);
}

/** The six planes keep their positive half spaces. Offsets track the posed model bounds. */
export class SectionBox {
  readonly planes = Array.from({ length: 6 }, () => new Plane());
  readonly bounds = new Box3();
  update(model: Box3, fractions: Extents) {
    const a = model.min,
      b = model.max;
    for (let i = 0; i < 6; i++) {
      const axis = i % 3,
        sign = i < 3 ? 1 : -1;
      const origin = a.getComponent(axis),
        end = b.getComponent(axis);
      const value = origin + (end - origin) * fractions[i];
      const atBoundary = fractions[i] === (i < 3 ? 0 : 1);
      // Keep the outside faces at a full extent, including large float32 coordinates.
      const margin = Math.max(1e-6, 2e-7 * Math.max(Math.abs(origin), Math.abs(end)));
      const coordinate = value - (atBoundary ? sign * margin : 0);
      (i < 3 ? this.bounds.min : this.bounds.max).setComponent(axis, coordinate);
      const plane = this.planes[i];
      plane.normal.set(0, 0, 0).setComponent(axis, sign);
      plane.constant = -sign * coordinate;
    }
  }
}

/** Intersect a world-space ray with any convex collection of clipping planes. */
export function raySpan(clip: Clip, ray: Ray) {
  let near = 0,
    far = Infinity;
  let entry: Plane | undefined;
  for (const plane of planes(clip)) {
    const d = plane.distanceToPoint(ray.origin);
    const dot = plane.normal.dot(ray.direction);
    if (Math.abs(dot) < 1e-12) {
      if (d < 0) return;
      continue;
    }
    const t = -d / dot;
    if (dot > 0) {
      if (t > near) {
        near = t;
        entry = plane;
      }
    } else far = Math.min(far, t);
    if (far < near) return;
  }
  return { near, far, entry };
}
