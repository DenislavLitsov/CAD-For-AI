// Morton-sorted triangles with a packed, complete bounding volume hierarchy.
// The renderer keeps the original buffers and face numbering. Only the lookup
// permutation and bounding boxes come back from the worker.
export type Triangles = { positions: Float32Array; indices: Uint16Array | Uint32Array };
export type TriangleTree = { order: Uint32Array; bounds: Float32Array; leaf: number };
export const LEAF_SIZE = 16;

function spread(n: number) {
  // Leave two zero bits between successive bits of a 10-bit coordinate.
  let x = Math.max(0, Math.min(1023, n)) | 0;
  x = (x | (x << 16)) & 0x030000ff;
  x = (x | (x << 8)) & 0x0300f00f;
  x = (x | (x << 4)) & 0x030c30c3;
  return (x | (x << 2)) & 0x09249249;
}

export function buildTree({ positions: p, indices: idx }: Triangles): TriangleTree {
  const size = idx.length / 3;
  const code = new Uint32Array(size);
  let order = new Uint32Array(size),
    next = new Uint32Array(size);
  const lo = [Infinity, Infinity, Infinity],
    hi = [-Infinity, -Infinity, -Infinity];
  for (let i = 0; i < p.length; i += 3) {
    for (let d = 0; d < 3; d++) {
      lo[d] = Math.min(lo[d], p[i + d]);
      hi[d] = Math.max(hi[d], p[i + d]);
    }
  }
  const scale = hi.map((x, d) => (x > lo[d] ? 1023 / (3 * (x - lo[d])) : 0));
  for (let i = 0; i < size; i++) {
    order[i] = i;
    const a = 3 * idx[3 * i],
      b = 3 * idx[3 * i + 1],
      c = 3 * idx[3 * i + 2];
    let key = 0;
    for (let d = 0; d < 3; d++) key |= spread((p[a + d] + p[b + d] + p[c + d] - 3 * lo[d]) * scale[d]) << d;
    code[i] = key;
  }

  // Three stable linear passes, independent of input triangle ordering.
  const offsets = new Uint32Array(1024);
  for (let shift = 0; shift < 30; shift += 10) {
    offsets.fill(0);
    for (let i = 0; i < size; i++) offsets[(code[i] >>> shift) & 1023]++;
    let total = 0;
    for (let i = 0; i < offsets.length; i++) {
      const n = offsets[i];
      offsets[i] = total;
      total += n;
    }
    for (let i = 0; i < size; i++) {
      const id = order[i];
      next[offsets[(code[id] >>> shift) & 1023]++] = id;
    }
    [order, next] = [next, order];
  }

  let leaf = 1;
  while (leaf * LEAF_SIZE < size) leaf *= 2;
  const bounds = new Float32Array(12 * leaf);
  for (let group = 0; group < leaf; group++) {
    const j = (leaf + group) * 6;
    bounds.fill(Infinity, j, j + 3);
    bounds.fill(-Infinity, j + 3, j + 6);
    const end = Math.min(size, (group + 1) * LEAF_SIZE);
    for (let i = group * LEAF_SIZE; i < end; i++) {
      const k = 3 * order[i];
      for (let corner = k; corner < k + 3; corner++) {
        const pos = 3 * idx[corner];
        for (let d = 0; d < 3; d++) {
          const value = p[pos + d];
          bounds[j + d] = Math.min(bounds[j + d], value);
          bounds[j + 3 + d] = Math.max(bounds[j + 3 + d], value);
        }
      }
    }
  }
  for (let i = leaf - 1; i > 0; i--) {
    const l = 12 * i,
      r = l + 6;
    for (let d = 0; d < 3; d++) {
      bounds[6 * i + d] = Math.min(bounds[l + d], bounds[r + d]);
      bounds[6 * i + 3 + d] = Math.max(bounds[l + 3 + d], bounds[r + 3 + d]);
    }
  }
  return { order, bounds, leaf };
}
