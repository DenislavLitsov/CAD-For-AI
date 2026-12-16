import { Box3, Vector3 } from "three";
import type { Vec } from "../api/client.ts";
import type { Piece } from "./features.ts";
import type { PlacementBounds } from "./bounds.ts";

export type Pin = {
  id: string;
  label: string;
  at_mm: Vec;
  ref?: string | null;
  kind: "note" | "finding" | "peak";
  title?: string;
  severity?: string;
};

// Always derive display offsets from the assembled, posed bounds. Invisible
// parts still contribute, so hiding one doesn't move all its neighbors.
export function spreadParts(pieces: Piece[], explode: number, posed?: PlacementBounds) {
  if (!explode) return;
  const assembly = new Box3(),
    box = new Box3(),
    center = new Vector3();
  for (const p of pieces) {
    const body = posed?.part(p) ?? box.setFromObject(p.object);
    body.getCenter(p.offset);
    assembly.union(body);
  }
  assembly.getCenter(center);
  const diagonal = assembly.getSize(new Vector3()).length();
  for (const p of pieces) {
    p.offset.sub(center);
    if (p.offset.length() <= diagonal * 1e-8) p.offset.setScalar(0);
    else p.offset.setLength(diagonal);
    p.object.position.addScaledVector(p.offset, explode);
  }
}

export function displayPoint(pieces: Map<string, Piece>, explode: number, point: Vec, ref?: string | null) {
  const at = new Vector3(...point);
  if (!ref) return at;
  const name = ref.split("::").at(-1)!.split("/", 1)[0];
  const piece = pieces.get(name);
  if (!piece) return at;
  if (!piece.object.visible) return;
  return at.addScaledVector(piece.offset, explode);
}

// Small, deterministic screen-space layout. Search near the projected point
// first. If all slots are occupied, retain the panel entry as the fallback.
export function pinLayout(width: number, height: number) {
  const used = new Map<number, [number, number]>();
  const size = 30;
  const cols = Math.ceil(width / size);
  function occupied(c: number, r: number, x: number, y: number) {
    for (let i = c - 1; i <= c + 1; i++)
      for (let j = r - 1; j <= r + 1; j++) {
        const xy = used.get(i + cols * j);
        if (xy && Math.abs(xy[0] - x) < size && Math.abs(xy[1] - y) < size) return true;
      }
    return false;
  }
  return (x: number, y: number) => {
    const col = Math.floor(x / size),
      row = Math.floor(y / size);
    for (let i = 1; i <= 5; i++) {
      for (let dx = i; dx >= -i; dx--) {
        for (let dy = -i; dy <= i; dy++) {
          if (Math.max(Math.abs(dx), Math.abs(dy)) !== i) continue;
          const c = col + dx,
            r = row + dy;
          const cx = x + dx * size,
            cy = y + dy * size;
          if (cx < 17 || cx > width - 17 || cy > height - 76 || cy < 53 || (cx > width - 138 && cy < 180))
            continue;
          if (occupied(c, r, cx, cy)) continue;
          used.set(c + cols * r, [cx, cy]);
          return [cx, cy];
        }
      }
    }
  };
}
