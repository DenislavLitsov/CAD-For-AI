import * as T from "three";
import { LEAF_SIZE, type TriangleTree } from "./triangleTree.ts";
import type { Piece } from "./features.ts";

// A rotated local bounding box can substantially overstate a part's actual
// dimensions. Query the same original display vertices used for picking.
// The local hierarchy lets us skip a subtree only after real vertices have
// established wider extrema on all three world axes.
export function transformedBounds(geometry: T.BufferGeometry, matrix: T.Matrix4, tree?: TriangleTree) {
  const pos = geometry.getAttribute("position");
  const bounds = new T.Box3(),
    point = new T.Vector3();
  if (!tree || !geometry.index) {
    for (let i = 0; i < pos.count; i++)
      bounds.expandByPoint(point.fromBufferAttribute(pos, i).applyMatrix4(matrix));
    return bounds;
  }
  const stack = [1],
    box = new T.Box3();
  while (stack.length) {
    const node = stack.pop()!;
    box.min.fromArray(tree.bounds, 6 * node);
    box.max.fromArray(tree.bounds, 6 * node + 3);
    if (box.isEmpty() || bounds.containsBox(box.applyMatrix4(matrix))) continue;
    if (node < tree.leaf) {
      stack.push(2 * node, 2 * node + 1);
      continue;
    }
    const start = (node - tree.leaf) * LEAF_SIZE;
    for (let i = start; i < Math.min(start + LEAF_SIZE, tree.order.length); i++) {
      const index = tree.order[i] * 3;
      for (let j = index; j < index + 3; j++) {
        point.fromBufferAttribute(pos, geometry.index.getX(j));
        bounds.expandByPoint(point.applyMatrix4(matrix));
      }
    }
  }
  return bounds;
}

// Cache unchanged parts while a joint moves and reuse their centers for
// explosion. Inputs are absolute placements before any display offsets.
export class PlacementBounds {
  private cache = new WeakMap<Piece, { matrix: T.Matrix4; bounds: T.Box3 }>();
  evaluate(
    pieces: Piece[],
    placed: Map<string, T.Matrix4>,
    tree: (mesh: T.Mesh) => TriangleTree | undefined,
  ) {
    const assembly = new T.Box3();
    for (const piece of pieces) {
      const shape = piece.mesh ?? piece.lines ?? piece.dots;
      if (!shape) continue;
      const matrix = placed.get(piece.name)!;
      let part = this.cache.get(piece);
      if (!part?.matrix.equals(matrix)) {
        const bounds = transformedBounds(shape.geometry, matrix, piece.mesh ? tree(piece.mesh) : undefined);
        part = { matrix: matrix.clone(), bounds };
        this.cache.set(piece, part);
      }
      assembly.union(part.bounds);
    }
    return assembly;
  }
  part(piece: Piece) {
    return this.cache.get(piece)?.bounds;
  }
}
