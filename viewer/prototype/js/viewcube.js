// View cube, 96 px, 26 hot regions (6 faces, 12 edges, 8 corners), faces labelled in the toolkit's directions
// (front looks along +y, right along -x, top along -z). Built from DOM elements so labels stay crisp;
// it follows the camera rotation on every render. Click a region to fly there; drag to orbit.

import { h } from "./util.js";

export const FACES = [
  { id: "front", label: "FRONT", n: [0, -1, 0], r: [1, 0, 0], u: [0, 0, 1] },
  { id: "back", label: "BACK", n: [0, 1, 0], r: [-1, 0, 0], u: [0, 0, 1] },
  { id: "right", label: "RIGHT", n: [1, 0, 0], r: [0, 1, 0], u: [0, 0, 1] },
  { id: "left", label: "LEFT", n: [-1, 0, 0], r: [0, -1, 0], u: [0, 0, 1] },
  { id: "top", label: "TOP", n: [0, 0, 1], r: [1, 0, 0], u: [0, 1, 0] },
  { id: "bottom", label: "BOTTOM", n: [0, 0, -1], r: [1, 0, 0], u: [0, -1, 0] },
];
const S = 58; // face size, px

// Adjacent faces share the same direction on each edge and corner.
export function cubeDirection(face, column, row) {
  return face.n.map((value, i) => value + column * face.r[i] - row * face.u[i]);
}

function directionLabel(dir) {
  return [dir[2] > 0 ? "top" : dir[2] < 0 ? "bottom" : "",
    dir[1] > 0 ? "back" : dir[1] < 0 ? "front" : "",
    dir[0] > 0 ? "right" : dir[0] < 0 ? "left" : "", "view"].filter(Boolean).join(" ");
}

// Project each face directly. A shared 3D parent becomes edge-on in the four side views,
// which can leave the visible face unreachable by browser hit testing.
export function projectFace({ n, r, u }, e) {
  const dot = (v, row) => v[0] * e[row] + v[1] * e[row + 4] + v[2] * e[row + 8];
  if (dot(n, 2) < 0.0002) return null;
  return [dot(r, 0), -dot(r, 1), -dot(u, 0), dot(u, 1), dot(n, 0) * S / 2, -dot(n, 1) * S / 2];
}

export function bindCubePointer(root, rotate) {
  let drag = null;
  let dragged = false;
  root.addEventListener("pointerdown", (e) => {
    if (!e.isPrimary || e.button !== 0) return;
    drag = { id: e.pointerId, x: e.clientX, y: e.clientY };
    dragged = false;
    // Capturing on the container redirects the eventual click away from the hit cell.
    e.target.setPointerCapture(e.pointerId);
  });
  root.addEventListener("pointermove", (e) => {
    if (e.pointerId !== drag?.id) return;
    const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (!dragged && Math.hypot(dx, dy) <= 3) return;
    dragged = true;
    rotate(dx, dy);
    drag.x = e.clientX;
    drag.y = e.clientY;
  });
  const end = (e) => { if (drag?.id === e.pointerId) drag = null; };
  for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) root.addEventListener(event, end);
  // A drag can generate a click after pointerup. Keyboard activation has no click count.
  root.addEventListener("click", (e) => {
    if (dragged && e.detail) e.stopPropagation();
  }, true);
}

export class ViewCube {
  constructor(host, engine, onView) {
    this.engine = engine;
    this.onView = onView;
    const style = h("style", `
      .vc { position: relative; width: 96px; height: 96px; touch-action: none; user-select: none; }
      .vc-cube { position: absolute; left: 50%; top: 50%; }
      .vc-face { position: absolute; left: ${-S / 2}px; top: ${-S / 2}px; width: ${S}px; height: ${S}px; display: grid;
        grid-template-columns: 11px 1fr 11px; grid-template-rows: 11px 1fr 11px;
        background: color-mix(in srgb, var(--surface-2) 90%, transparent); box-shadow: inset 0 0 0 1px var(--border-strong);
        overflow: hidden; }
      [data-theme="dark"] .vc-face { background: color-mix(in srgb, var(--surface-2) 92%, transparent); }
      .vc-cell { position: relative; cursor: pointer; background: transparent; padding: 0; border: 0; min-width: 0; }
      .vc-cell:focus-visible { outline: 2px solid var(--accent); outline-offset: -2px; }
      .vc-cell.on { background: color-mix(in srgb, var(--accent) 34%, transparent); }
      .vc-cell.center { display: grid; place-content: center; font: 650 9.5px/1 var(--font-ui); letter-spacing: 0.04em; color: var(--text-2); user-select: none; }
      .vc-cell.center.on { color: var(--accent-text); background: color-mix(in srgb, var(--accent) 18%, transparent); }
      .vc-triad { position: absolute; left: -30px; bottom: -6px; width: 44px; height: 44px; pointer-events: none; overflow: visible; }
      .vc-triad text { font: 700 9px/1 var(--font-ui); fill: var(--text); dominant-baseline: central; text-anchor: middle; }
      .vc-shadow { position: absolute; left: 50%; top: 50%; width: 70px; height: 70px; margin: -35px 0 0 -35px; border-radius: 50%;
        background: radial-gradient(closest-side, color-mix(in srgb, var(--text) 10%, transparent), transparent); pointer-events: none; }
    `);
    const cube = h("div.vc-cube");
    this.el = h("div.vc", { "aria-label": "View cube", role: "group" }, style, h("div.vc-shadow"), cube);
    host.appendChild(this.el);
    this.cells = [];
    this.faces = [];
    for (const f of FACES) {
      const face = h("div.vc-face");
      for (let j = -1; j <= 1; j++) {
        for (let i = -1; i <= 1; i++) {
          const dir = cubeDirection(f, i, j);
          const key = dir.join(",");
          const center = i === 0 && j === 0;
          const cell = h(`button.vc-cell${center ? ".center" : ""}`, {
            type: "button", dataset: { key }, "aria-label": `Fit model to ${directionLabel(dir)}`,
            tabindex: center ? 0 : -1,
          }, center ? f.label : null);
          cell.addEventListener("pointerenter", () => this.hover(key));
          cell.addEventListener("pointerleave", () => this.hover(null));
          cell.addEventListener("click", (e) => {
            e.stopPropagation();
            // Named views handle the camera's up axis at the poles. Always refit, even on a repeat click.
            this.onView(center ? f.id : dir, e.detail > 0);
          });
          face.appendChild(cell);
          this.cells.push(cell);
        }
      }
      this.faces.push({ face, axes: f });
      cube.appendChild(face);
    }
    // XYZ triad (letters drawn upright in the text colour)
    const NS = "http://www.w3.org/2000/svg";
    this.triad = document.createElementNS(NS, "svg");
    this.triad.setAttribute("viewBox", "0 0 44 44");
    this.triad.setAttribute("class", "vc-triad");
    this.triad.setAttribute("aria-hidden", "true");
    this.el.appendChild(this.triad);
    bindCubePointer(this.el, (dx, dy) => {
      engine.manualOrbit?.();
      engine.ctl.rotate(-dx * 0.012, -dy * 0.012, false);
      engine.invalidate();
    });
    engine.on("render", () => this.sync());
  }

  hover(key) {
    for (const c of this.cells) c.classList.toggle("on", key !== null && c.dataset.key === key);
  }

  sync() {
    const e = this.engine.viewRotation();
    for (const { face, axes } of this.faces) {
      const m = projectFace(axes, e);
      face.style.visibility = m ? "visible" : "hidden";
      if (m) face.style.transform = `matrix(${m.join(",")})`;
    }
    const axes = [["x", e[0], e[1], e[2]], ["y", e[4], e[5], e[6]], ["z", e[8], e[9], e[10]]].sort((a, b) => a[3] - b[3]);
    const NS = "http://www.w3.org/2000/svg";
    this.triad.replaceChildren();
    for (const [name, vx, vy] of axes) {
      const L = 14, x2 = 22 + vx * L, y2 = 22 - vy * L;
      const line = document.createElementNS(NS, "line");
      line.setAttribute("x1", "22"); line.setAttribute("y1", "22"); line.setAttribute("x2", x2.toFixed(2)); line.setAttribute("y2", y2.toFixed(2));
      line.setAttribute("style", `stroke: var(--axis-${name}); stroke-width: 2; stroke-linecap: round`);
      const t = document.createElementNS(NS, "text");
      t.setAttribute("x", (22 + vx * (L + 6)).toFixed(2)); t.setAttribute("y", (22 - vy * (L + 6)).toFixed(2));
      t.textContent = name.toUpperCase();
      this.triad.append(line, t);
    }
  }
}
