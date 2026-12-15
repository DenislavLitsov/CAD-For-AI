import * as T from "three";
import { planes, type Clip } from "./clipping.ts";
import { LineMaterial } from "three/addons/lines/LineMaterial.js";
import { LineSegments2 } from "three/addons/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/addons/lines/LineSegmentsGeometry.js";
import type { Edge, Piece, Vertex } from "./features.ts";

type Detail = { piece: Piece; row: Edge | Vertex };
type Drawing = { source: T.Object3D; shape: T.Points<T.BufferGeometry, T.PointsMaterial> | LineSegments2 };

// Highlights have their own tiny buffers. Keep the rest of the model shared
// and use pixel sizes, independent of the model's dimensions or camera zoom.
function draw({ piece, row }: Detail, selected: boolean): Drawing | undefined {
  const style = {
    color: selected ? 0x4936ed : 0x1397e2,
    depthTest: false,
    depthWrite: false,
    transparent: true,
  };
  if ("at_mm" in row) {
    const point = new T.Vector3(...row.at_mm).applyMatrix4(piece.homeInverse);
    const geometry = new T.BufferGeometry().setFromPoints([point]);
    const material = new T.PointsMaterial({ ...style, size: selected ? 10 : 8, sizeAttenuation: false });
    return { source: piece.object, shape: new T.Points(geometry, material) };
  }
  if (!piece.lines) return;
  const geometry = piece.lines.geometry;
  const position = geometry.getAttribute("position");
  const segments = new Float32Array(row.count * 6);
  const point = new T.Vector3();
  for (let i = 0; i < row.count * 2; i++) {
    const j = 2 * row.start + i;
    point.fromBufferAttribute(position, geometry.index ? geometry.index.getX(j) : j).toArray(segments, i * 3);
  }
  const lines = new LineSegmentsGeometry().setPositions(segments);
  const material = new LineMaterial({ ...style, linewidth: selected ? 3 : 2.5 });
  material.clipping = true;
  return { source: piece.lines, shape: new LineSegments2(lines, material) };
}

export class DetailHighlights {
  readonly group = new T.Group();
  private details = new Map<string, Detail>();
  private active = new Map<string, Drawing>();
  reset(pieces: Piece[] = []) {
    for (const key of this.active.keys()) this.remove(key);
    this.details.clear();
    for (const piece of pieces) {
      for (const row of piece.vertices) this.details.set(row.name, { piece, row });
      for (const row of piece.edges) this.details.set(row.name, { piece, row });
    }
  }
  private remove(key: string) {
    const { shape } = this.active.get(key)!;
    this.active.delete(key);
    this.group.remove(shape);
    shape.geometry.dispose();
    shape.material.dispose();
  }
  select(selected?: string, hovered?: string) {
    const keep = new Set<string>();
    for (const name of new Set([selected, hovered])) {
      const detail = name && this.details.get(name);
      if (!detail) continue;
      const key = (name === selected ? "selected:" : "hover:") + name;
      keep.add(key);
      if (this.active.has(key)) continue;
      const drawing = draw(detail, name === selected);
      if (!drawing) continue;
      const { shape } = drawing;
      shape.matrixAutoUpdate = false;
      shape.renderOrder = name === selected ? 7 : 6;
      this.active.set(key, drawing);
      this.group.add(shape);
    }
    for (const key of this.active.keys()) if (!keep.has(key)) this.remove(key);
  }
  update(plane?: Clip) {
    for (const { source, shape } of this.active.values()) {
      shape.visible = true;
      for (let o: T.Object3D | null = source; o; o = o.parent) if (!o.visible) shape.visible = false;
      shape.matrix.copy(source.matrixWorld);
      shape.matrixWorldNeedsUpdate = true;
      if ((shape.material.clippingPlanes?.length ?? 0) !== planes(plane).length) {
        shape.material.clippingPlanes = planes(plane);
        shape.material.needsUpdate = true;
      }
    }
  }
}
