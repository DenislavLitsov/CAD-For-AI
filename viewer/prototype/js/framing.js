// Center the projected silhouette at a fixed, already safe camera distance. Each
// point is relative to the box center, with positive z toward the camera.
export function projectedCenter(points, distance, desired = [0, 0]) {
  // The live viewer supplies packed XYZ triples to avoid allocating an array per
  // vertex on large meshes. The sample viewer still uses arrays of triples.
  const packed = ArrayBuffer.isView(points);
  const stride = packed ? 3 : 1;
  function midpoint(axis) {
    let offset = 0;
    for (let pass = 0; pass < 12; pass++) {
      let lo = Infinity, hi = -Infinity, loScale, hiScale;
      for (let i = 0; i < points.length; i += stride) {
        const depth = packed ? points[i + 2] : points[i][2];
        const coord = packed ? points[i + axis] : points[i][axis];
        const scale = 1 / (1 - depth / distance); // Infinity gives orthographic projection.
        const value = (coord - offset) * scale - desired[axis];
        if (value < lo) { lo = value; loScale = scale; }
        if (value > hi) { hi = value; hiScale = scale; }
      }
      // Balance the two extremes, then check whether different vertices became the extremes.
      if (Math.abs(lo + hi) < 1e-8) break;
      offset += (lo + hi) / (loScale + hiScale);
    }
    return offset;
  }
  return points.length ? [midpoint(0), midpoint(1)] : [0, 0];
}
