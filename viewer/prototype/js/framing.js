// Center the projected silhouette at a fixed, already safe camera distance. Each
// point is relative to the box center, with positive z toward the camera.
export function projectedCenter(points, distance, desired = [0, 0]) {
  function midpoint(axis) {
    let offset = 0;
    for (let pass = 0; pass < 12; pass++) {
      let lo = Infinity, hi = -Infinity, loScale, hiScale;
      for (const p of points) {
        const scale = 1 / (1 - p[2] / distance); // Infinity gives orthographic projection.
        const value = (p[axis] - offset) * scale - desired[axis];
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
