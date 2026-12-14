// View cube, 96 px, 26 hot regions (6 faces, 12 edges, 8 corners), faces labelled in the toolkit's directions
// (front looks along +y, right along -x, top along -z). Built from DOM elements in CSS 3D so labels stay crisp;
// it follows the camera rotation on every render. Click a region to fly there; drag to orbit.

import { h } from "./util.js";

const FACES = [
  { id: "front", label: "FRONT", n: [0, -1, 0], r: [1, 0, 0], u: [0, 0, 1] },
  { id: "back", label: "BACK", n: [0, 1, 0], r: [-1, 0, 0], u: [0, 0, 1] },
  { id: "right", label: "RIGHT", n: [1, 0, 0], r: [0, 1, 0], u: [0, 0, 1] },
  { id: "left", label: "LEFT", n: [-1, 0, 0], r: [0, -1, 0], u: [0, 0, 1] },
  { id: "top", label: "TOP", n: [0, 0, 1], r: [1, 0, 0], u: [0, 1, 0] },
  { id: "bottom", label: "BOTTOM", n: [0, 0, -1], r: [1, 0, 0], u: [0, -1, 0] },
];
const S = 58; // face size, px

const add = (a, b, k = 1) => a.map((x, i) => x + k * b[i]);

export class ViewCube {
  constructor(host, engine, onView) {
    this.engine = engine;
    this.onView = onView;
    this.last = null;
    const style = h("style", `
      .vc { position: relative; width: 96px; height: 96px; }
      .vc-scene { position: absolute; inset: 0; transform-style: preserve-3d; }
      .vc-cube { position: absolute; left: 50%; top: 50%; width: 0; height: 0; transform-style: preserve-3d; }
      .vc-face { position: absolute; left: ${-S / 2}px; top: ${-S / 2}px; width: ${S}px; height: ${S}px; display: grid;
        grid-template-columns: 11px 1fr 11px; grid-template-rows: 11px 1fr 11px; backface-visibility: hidden;
        background: color-mix(in srgb, var(--surface-2) 90%, transparent); border: 1px solid var(--border-strong);
        border-radius: 5px; box-sizing: border-box; overflow: hidden; }
      [data-theme="dark"] .vc-face { background: color-mix(in srgb, var(--surface-2) 92%, transparent); }
      .vc-cell { position: relative; cursor: pointer; }
      .vc-cell.on { background: color-mix(in srgb, var(--accent) 34%, transparent); }
      .vc-cell.center { display: grid; place-items: center; font: 650 9.5px/1 var(--font-ui); letter-spacing: 0.04em; color: var(--text-2); user-select: none; }
      .vc-cell.center.on { color: var(--accent-text); background: color-mix(in srgb, var(--accent) 18%, transparent); }
      .vc-triad { position: absolute; left: -30px; bottom: -6px; width: 44px; height: 44px; pointer-events: none; overflow: visible; }
      .vc-triad text { font: 700 9px/1 var(--font-ui); fill: var(--text); dominant-baseline: central; text-anchor: middle; }
      .vc-shadow { position: absolute; left: 50%; top: 50%; width: 70px; height: 70px; margin: -35px 0 0 -35px; border-radius: 50%;
        background: radial-gradient(closest-side, color-mix(in srgb, var(--text) 10%, transparent), transparent); pointer-events: none; }
    `);
    this.cube = h("div.vc-cube");
    this.el = h("div.vc", { "aria-label": "View cube", role: "group" }, style, h("div.vc-shadow"), h("div.vc-scene", this.cube));
    host.appendChild(this.el);
    this.cells = [];
    for (const f of FACES) {
      const face = h("div.vc-face");
      for (let j = -1; j <= 1; j++) {
        for (let i = -1; i <= 1; i++) {
          const dir = add(add(f.n, f.r, i * 0.75), f.u, -j * 0.75);
          const key = dir.map((x) => Math.sign(Math.round(x * 100))).join(",");
          const center = i === 0 && j === 0;
          const cell = h(`div.vc-cell${center ? ".center" : ""}`, { dataset: { key } }, center ? f.label : null);
          cell.addEventListener("pointerenter", () => this.hover(key));
          cell.addEventListener("pointerleave", () => this.hover(null));
          cell.addEventListener("click", (e) => {
            if (this.dragged) return;
            e.stopPropagation();
            let d = key.split(",").map(Number);
            if (center && this.last === key) d = d.map((x) => -x); // the face already in view flips
            this.last = d.join(",");
            this.onView(d.map((x, idx) => (f.id === "top" || f.id === "bottom") && idx === 1 && center ? x - 1e-4 : x));
          });
          face.appendChild(cell);
          this.cells.push(cell);
        }
      }
      // place the face: columns [r, -u, n], translated by n * S/2
      const r = f.r, u = f.u, n = f.n, t = n.map((x) => x * S / 2);
      face.style.transform = `matrix3d(${r[0]},${r[1]},${r[2]},0, ${-u[0]},${-u[1]},${-u[2]},0, ${n[0]},${n[1]},${n[2]},0, ${t[0]},${t[1]},${t[2]},1)`;
      this.cube.appendChild(face);
    }
    // XYZ triad (letters drawn upright in the text colour)
    const NS = "http://www.w3.org/2000/svg";
    this.triad = document.createElementNS(NS, "svg");
    this.triad.setAttribute("viewBox", "0 0 44 44");
    this.triad.setAttribute("class", "vc-triad");
    this.triad.setAttribute("aria-hidden", "true");
    this.el.appendChild(this.triad);
    // drag on the cube orbits the view
    let drag = null;
    this.el.addEventListener("pointerdown", (e) => { drag = { x: e.clientX, y: e.clientY, moved: 0 }; this.dragged = false; this.el.setPointerCapture(e.pointerId); });
    this.el.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag.moved += Math.abs(dx) + Math.abs(dy);
      if (drag.moved > 3) {
        this.dragged = true;
        engine.ctl.rotate(-dx * 0.012, -dy * 0.012, false);
        engine.invalidate();
      }
      drag.x = e.clientX; drag.y = e.clientY;
    });
    this.el.addEventListener("pointerup", () => { drag = null; setTimeout(() => { this.dragged = false; }, 0); });
    engine.on("render", () => this.sync());
    engine.on("controlstart", () => { this.last = null; });
  }

  hover(key) {
    for (const c of this.cells) c.classList.toggle("on", key !== null && c.dataset.key === key);
  }

  sync() {
    const e = this.engine.viewRotation();
    // world -> CSS screen: view rotation with y flipped (CSS y points down)
    const m = [e[0], -e[1], e[2], 0, e[4], -e[5], e[6], 0, e[8], -e[9], e[10], 0, 0, 0, 0, 1];
    this.cube.style.transform = `matrix3d(${m.map((x) => x.toFixed(6)).join(",")})`;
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
