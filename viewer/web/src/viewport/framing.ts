import * as T from "three";

type Shape = T.Mesh | T.LineSegments | T.Points;

// Iterate both projected axes together, in object-local coordinates. Identical
// instances need only another 4x4 transform, never a projected copy of all
// their vertices. At six million vertices this avoids a 144 MB scratch array.
export function centerSilhouette(
  sources: Shape[],
  center: T.Vector3,
  right: T.Vector3,
  up: T.Vector3,
  dir: T.Vector3,
  distance: number,
) {
  const basis = new T.Matrix4().makeBasis(right, up, dir).setPosition(center).invert();
  const batches = sources.map((o) => ({
    m: basis.clone().multiply(o.matrixWorld).elements,
    pos: o.geometry.getAttribute("position") as T.BufferAttribute | T.InterleavedBufferAttribute,
  }));
  let x = 0,
    y = 0;
  for (let pass = 0; pass < 12; pass++) {
    let left = Infinity,
      rightmost = -Infinity,
      down = Infinity,
      top = -Infinity;
    let a = 1,
      b = 1,
      c = 1,
      d = 1;
    for (const { m, pos } of batches) {
      for (let i = 0; i < pos.count; i++) {
        const u = pos.getX(i),
          v = pos.getY(i),
          w = pos.getZ(i);
        const scale =
          distance === Infinity ? 1 : 1 / (1 - (m[2] * u + m[6] * v + m[10] * w + m[14]) / distance);
        const px = (m[0] * u + m[4] * v + m[8] * w + m[12] - x) * scale;
        const py = (m[1] * u + m[5] * v + m[9] * w + m[13] - y) * scale;
        if (px < left) {
          left = px;
          a = scale;
        }
        if (px > rightmost) {
          rightmost = px;
          b = scale;
        }
        if (py < down) {
          down = py;
          c = scale;
        }
        if (py > top) {
          top = py;
          d = scale;
        }
      }
    }
    if (!Number.isFinite(left)) break;
    x += (left + rightmost) / (a + b);
    y += (down + top) / (c + d);
    if (distance === Infinity || Math.max(Math.abs(left + rightmost), Math.abs(down + top)) < 1e-8) break;
  }
  center.addScaledVector(right, x).addScaledVector(up, y);
}
