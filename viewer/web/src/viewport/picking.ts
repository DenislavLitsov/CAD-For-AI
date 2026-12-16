import { Box3, Ray, Triangle, Vector3 } from "three";
import { raySpan, type Clip } from "./clipping.ts";
import type { BufferGeometry, Mesh } from "three";
import { LEAF_SIZE, type TriangleTree } from "./triangleTree.ts";

export type SurfaceHit = { point: Vector3; normal: Vector3; distance: number; index: number };

export function hitMesh(
  mesh: Mesh,
  worldRay: Ray,
  clip: Clip,
  closed: boolean,
  tree?: TriangleTree,
): SurfaceHit | undefined {
  const geo = mesh.geometry;
  const inverse = mesh.matrixWorld.clone().invert();
  const ray = worldRay.clone().applyMatrix4(inverse);
  if (!geo.boundingBox) geo.computeBoundingBox();
  if (!geo.boundingBox || !ray.intersectsBox(geo.boundingBox)) return;
  const span = raySpan(clip, worldRay);
  if (!span) return;
  const startDistance =
    span.near === 0
      ? 0
      : worldRay.at(span.near, new Vector3()).applyMatrix4(inverse).distanceToSquared(ray.origin);
  const position = geo.getAttribute("position");
  const vertex = (i: number) => (geo.index ? geo.index.getX(i) : i);
  const a = new Vector3(),
    b = new Vector3(),
    c = new Vector3(),
    point = new Vector3();
  const closest = new Vector3(),
    normal = new Vector3();
  let best = Infinity,
    id = -1;
  function visit(index: number) {
    const start = index * 3;
    a.fromBufferAttribute(position, vertex(start));
    b.fromBufferAttribute(position, vertex(start + 1));
    c.fromBufferAttribute(position, vertex(start + 2));
    if (!ray.intersectTriangle(a, b, c, false, point)) return;
    const dist = point.distanceToSquared(ray.origin);
    if (dist < startDistance - 1e-10) return;
    if (dist > best || (dist === best && id < index)) return;
    best = dist;
    id = index;
    closest.copy(point);
    Triangle.getNormal(a, b, c, normal);
  }
  if (tree) {
    const stack = [1];
    const box = new Box3();
    while (stack.length) {
      const node = stack.pop()!;
      const at = node * 6;
      box.min.fromArray(tree.bounds, at);
      box.max.fromArray(tree.bounds, at + 3);
      if (box.isEmpty() || !ray.intersectsBox(box)) continue;
      if (node < tree.leaf) {
        stack.push(2 * node, 2 * node + 1);
        continue;
      }
      const start = (node - tree.leaf) * LEAF_SIZE;
      for (let j = start; j < Math.min(start + LEAF_SIZE, tree.order.length); j++) visit(tree.order[j]);
    }
  } else {
    const count = (geo.index?.count ?? position.count) / 3;
    for (let i = 0; i < count; i++) visit(i);
  }
  if (id < 0) return;
  closest.applyMatrix4(mesh.matrixWorld);
  normal.transformDirection(mesh.matrixWorld);
  // A back-facing first surviving hit means the plane sliced through this
  // solid. Its cut is a new point, never a face on the far side of the part.
  // Even a rear face beyond the far cut tells us whether the ray entered
  // inside the material. The visible cap can be wholly enclosed by a solid.
  if (
    span.entry &&
    closed &&
    normal.dot(worldRay.direction) > 0 &&
    span.near ** 2 < closest.distanceToSquared(worldRay.origin)
  ) {
    worldRay.at(span.near, closest);
    normal.copy(span.entry.normal).negate();
    id = -1;
  }
  const distance = worldRay.origin.distanceTo(closest);
  if (distance > span.far + 1e-7) return;
  return { point: closest, normal, index: id, distance };
}

// The glTF exporter shares attributes across identical parts. Build an index once per
// source and work in local coordinates so exploded and moving parts never rebuild it.
export class Picking {
  private createWorker: () => Worker;
  private trees = new Map<object, TriangleTree>();
  // Parsed revisions can share immutable GLB attributes. Dropping the last
  // geometry reference also releases the associated tree.
  private built = new WeakMap<object, { positions: object; tree: TriangleTree }>();
  private worker?: Worker;
  private pending = new Set<object>();

  constructor(createWorker: () => Worker) {
    this.createWorker = createWorker;
  }

  reset(meshes: Mesh[] = []) {
    this.worker?.terminate();
    this.worker = undefined;
    this.trees.clear();
    this.pending.clear();
    const queue: BufferGeometry[] = [];
    for (const mesh of meshes) {
      const geo = mesh.geometry;
      if (!geo.index || geo.index.count < 3 * 8192 || this.pending.has(geo.index)) continue;
      const cached = this.built.get(geo.index);
      if (cached && cached.positions === geo.attributes.position) {
        this.trees.set(geo.index, cached.tree);
        continue;
      }
      this.pending.add(geo.index);
      queue.push(geo);
    }
    if (!queue.length) return;
    const finish = () => {
      this.pending.clear();
      this.worker?.terminate();
      this.worker = undefined;
    };
    try {
      const worker = this.createWorker();
      this.worker = worker;
      worker.onerror = () => {
        if (this.worker === worker) finish();
      };
      function send(geo: BufferGeometry) {
        const positions = new Float32Array(geo.attributes.position.array);
        const source = geo.index!.array;
        // Transfer a private copy. Detaching the GLB's own view would break
        // the display, pick results and all revisions sharing that buffer.
        const indices = source instanceof Uint16Array ? source.slice() : new Uint32Array(source);
        worker.postMessage({ positions, indices }, [positions.buffer, indices.buffer]);
      }
      worker.onmessage = ({ data }: MessageEvent<TriangleTree>) => {
        if (this.worker !== worker) return;
        const geo = queue.shift()!;
        const key = geo.index!;
        this.built.set(key, { positions: geo.attributes.position, tree: data });
        this.trees.set(key, data);
        this.pending.delete(key);
        if (queue.length) send(queue[0]);
        else finish();
      };
      send(queue[0]);
    } catch {
      finish();
    }
  }
  get building() {
    return this.pending.size > 0;
  }
  tree(mesh: Mesh) {
    return mesh.geometry.index ? this.trees.get(mesh.geometry.index) : undefined;
  }
}
