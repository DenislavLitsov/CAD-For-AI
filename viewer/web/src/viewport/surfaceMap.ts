import * as T from "three";
import { planes, type Clip } from "./clipping.ts";
import type { Vec } from "../api/client.ts";
import { dispose } from "./references.ts";
import type { FieldPlot } from "./field.ts";

type Meta = {
  hash: string;
  method: string;
  accuracy: Record<string, number>;
  options: Record<string, number | string | boolean>;
  warnings: string[];
  verdict: string | null;
};
export type Triangle = [number, number, number, number, number, number, number, number];
export type WallMap = Meta & {
  mode: "thickness";
  data: {
    min_mm: number;
    median_mm: number;
    max_mm: number;
    thin_area_mm2: number;
    sampled: number;
    below: number;
    at_mm: Vec;
    points: [number, number, number, number][];
  };
};
export type SteepMap = Meta & {
  mode: "overhang";
  data: {
    layers: number;
    overhang_mm2: number;
    islands: number;
    bodies_off_bed: number;
    bed_z_mm: number;
    triangles: Triangle[];
  };
};
export type DraftMap = Meta & {
  mode: "draft";
  data: {
    min_draft_deg: number;
    area_below_mm2: number;
    negative_area_mm2: number;
    faces: [string, number, number, number][];
  };
};
export type Mapped = WallMap | SteepMap | DraftMap;

// Each color is a statement about the whole source face. A range crossing
// a threshold stays mixed, even if a large fraction lies on one side.
export function draftBand(low: number, high: number, limit: number) {
  if (low >= limit) return 0;
  if (high <= -limit) return 1;
  if (low > -limit && high < limit) return 2;
  return 3;
}
export const draftPalette = [0x149a89, 0x4583da, 0xe64642, 0xe09b23] as const;
export const tint = { thin: 0xe83237, close: 0xfa9b1d, thick: 0x138578, steep: 0xe64125 };
export function wallColor(mm: number, limit: number) {
  return mm < limit ? tint.thin : mm < limit * 1.25 ? tint.close : tint.thick;
}
export function layerAreas(triangles: Triangle[]) {
  const rows = new Map<number, number>();
  for (const [k, , ax, ay, bx, by, cx, cy] of triangles) {
    const area = Math.abs((bx - ax) * (cy - ay) - (cx - ax) * (by - ay)) * 0.5;
    rows.set(k, (rows.get(k) ?? 0) + area);
  }
  return [...rows].sort(([i], [j]) => i - j);
}

// Solver samples are nodes, not filled square cells. A small reusable texture
// keeps their circular footprint independent of zoom and device resolution.
function nodeSprite() {
  const size = 32;
  const bytes = new Uint8Array(size * size * 4).fill(255);
  for (let y = 0; y < size; y++)
    for (let x = 0; x < size; x++) {
      const r = Math.hypot(x + 0.5 - size / 2, y + 0.5 - size / 2);
      bytes[(y * size + x) * 4 + 3] = 255 * Math.max(0, Math.min(1, (size / 2 - r) / 3));
    }
  const texture = new T.DataTexture(bytes, size, size);
  texture.magFilter = texture.minFilter = T.LinearFilter;
  texture.needsUpdate = true;
  return texture;
}

/** Unpickable, world-space evidence. Leave the CAD material and identity buffers alone. */
export class SurfaceMap {
  readonly group = new T.Group();
  private readonly layerRanges = new Map<number, [number, number]>();
  private material?: T.PointsMaterial | T.MeshBasicMaterial;
  private geometry?: T.BufferGeometry;
  private active?: Mapped | FieldPlot;
  private clip?: Clip;
  clear() {
    this.active = undefined;
    this.material?.map?.dispose();
    this.material = undefined;
    this.geometry = undefined;
    this.layerRanges.clear();
    dispose(this.group);
    this.group.clear();
  }
  show(report: WallMap | SteepMap, through: boolean, layer: number) {
    if (report !== this.active) {
      this.clear();
      if (report.mode === "thickness") this.walls(report);
      else this.overhangs(report);
      this.active = report;
    }
    if (!this.material || !this.geometry) return;
    this.material.depthTest = !through;
    const [start, count] = layer ? (this.layerRanges.get(layer) ?? [0, 0]) : [0, Infinity];
    this.geometry.setDrawRange(start, count);
    this.section(this.clip);
  }
  section(plane?: Clip) {
    this.clip = plane;
    if (!this.material) return;
    const changed = (this.material.clippingPlanes?.length ?? 0) !== planes(plane).length;
    this.material.clippingPlanes = planes(plane);
    if (changed) this.material.needsUpdate = true;
  }
  field(plot: FieldPlot, through: boolean) {
    if (plot !== this.active) {
      this.clear();
      this.points(plot.xyz, plot.rgb, plot.shown > 4000 ? 4 : plot.shown > 1000 ? 6 : 8, true);
      this.active = plot;
    }
    if (this.material) this.material.depthTest = !through;
    this.section(this.clip);
  }
  private walls(report: WallMap) {
    const pts = report.data.points;
    const xyz = new Float32Array(pts.length * 3);
    const colors = new Float32Array(xyz.length);
    const c = new T.Color();
    const limit = Number(report.options.limit_mm);
    pts.forEach(([x, y, z, mm], i) => {
      xyz.set([x, y, z], i * 3);
      c.setHex(wallColor(mm, limit)).toArray(colors, i * 3);
    });
    this.points(xyz, colors, pts.length > 10000 ? 3.5 : 5);
  }
  private points(xyz: Float32Array, colors: Float32Array, size: number, round = false) {
    const geom = new T.BufferGeometry();
    geom.setAttribute("position", new T.BufferAttribute(xyz, 3));
    geom.setAttribute("color", new T.BufferAttribute(colors, 3));
    const mat = new T.PointsMaterial({
      map: round ? nodeSprite() : null,
      vertexColors: true,
      size,
      sizeAttenuation: false,
      transparent: true,
      opacity: 0.9,
      depthWrite: false,
      toneMapped: false,
    });
    const cloud = new T.Points(geom, mat);
    cloud.renderOrder = 5;
    this.geometry = geom;
    this.material = mat;
    this.group.add(cloud);
  }
  private overhangs(report: SteepMap) {
    const rows = report.data.triangles;
    if (!rows.length) return;
    const xyz = new Float32Array(rows.length * 9);
    // The engine emits triangles in layer order. Refined cuts retain their exact Z.
    rows.forEach(([layer, z, ax, ay, bx, by, cx, cy], i) => {
      xyz.set([ax, ay, z, bx, by, z, cx, cy, z], i * 9);
      const range = this.layerRanges.get(layer);
      if (range) range[1] += 3;
      else this.layerRanges.set(layer, [i * 3, 3]);
    });
    const geom = new T.BufferGeometry();
    geom.setAttribute("position", new T.BufferAttribute(xyz, 3));
    const mat = new T.MeshBasicMaterial({
      color: tint.steep,
      transparent: true,
      opacity: 0.86,
      depthWrite: false,
      side: T.DoubleSide,
      toneMapped: false,
      forceSinglePass: true,
    });
    const areas = new T.Mesh(geom, mat);
    areas.renderOrder = 5;
    this.geometry = geom;
    this.material = mat;
    this.group.add(areas);
  }
}
