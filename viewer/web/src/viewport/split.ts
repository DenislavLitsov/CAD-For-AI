import * as T from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { loadView, records, type Face, type Index, type MousePreset, type Version } from "../api/client";
import { dispose } from "./references";

export type SplitAxis = "Fit" | "Front" | "Right" | "Top" | "3D";
type Marks = { added: string[]; removed: string[]; modified: string[] };
type Side = { scene: T.Scene; materials: T.MeshStandardMaterial[]; bounds: T.Box3 };
const V = T.Vector3;
const axes = {
  Front: new V(0, -1, 0),
  Right: new V(1, 0, 0),
  Top: new V(0, -1e-6, 1),
  "3D": new V(1, -1, 0.85),
};
const colors = [0xb4c3d6, 0xe06a57, 0x65b78e, 0x6588e5];

function styleSide(root: T.Object3D, index: Index, marks: Map<string, number>): Side {
  const scene = new T.Scene();
  const materials = colors.map(
    (color) =>
      new T.MeshStandardMaterial({
        color,
        roughness: 0.72,
        metalness: 0.08,
        side: T.DoubleSide,
        polygonOffset: true,
        polygonOffsetFactor: 1,
        polygonOffsetUnits: 1,
      }),
  );
  const faces = records<Face>(index.faces);
  const light = new T.DirectionalLight(0xfffcfa, 1.9);
  light.position.set(1, -3, 6);
  const rim = new T.DirectionalLight(0xd0e1ff, 0.9);
  rim.position.set(-2, 3, 1);
  scene.add(light, rim, new T.HemisphereLight(0xfafcff, 0xaec1dc, 1.55));
  for (const [i, obj] of [...root.children].entries()) {
    obj.position.add(new V().fromArray(index.origin_mm));
    obj.updateMatrix();
    obj.traverse((child) => {
      if (child instanceof T.Mesh) {
        const shape = child.geometry;
        const total = shape.index?.count ?? shape.getAttribute("position").count;
        shape.clearGroups();
        let offset = 0;
        for (const row of faces) {
          if (row.prim !== i) continue;
          const color = marks.get(row.name);
          if (!color) continue;
          const start = row.start * 3;
          if (start > offset) shape.addGroup(offset, start - offset, 0);
          shape.addGroup(start, row.count * 3, color);
          offset = start + row.count * 3;
        }
        if (offset < total) shape.addGroup(offset, total - offset, 0);
        child.material.dispose();
        child.material = materials;
      } else if (child instanceof T.LineSegments) {
        child.material.dispose();
        child.material = new T.LineBasicMaterial({ color: 0x31405d, transparent: true, opacity: 0.76 });
      } else if (child instanceof T.Points) child.visible = false;
    });
    scene.add(obj);
  }
  return {
    scene,
    materials,
    bounds: new T.Box3(new V().fromArray(index.bbox_mm), new V().fromArray(index.bbox_mm, 3)),
  };
}

/** Two pinned geometries rendered with one camera, same viewport size and identical world origin. */
export class SplitScene {
  private readonly renderer: T.WebGLRenderer;
  private readonly camera = new T.OrthographicCamera(-1, 1, 1, -1, 0.01, 10000);
  private readonly controls: OrbitControls;
  private readonly sides: Side[] = [];
  private readonly bounds = new T.Box3();
  private readonly observer: ResizeObserver;
  private readonly abort = new AbortController();
  private dirty = 0;
  private width = 0;
  private height = 0;
  private stacked = false;
  private divider: number | null = null;
  private direction: SplitAxis = "3D";
  constructor(
    private canvas: HTMLCanvasElement,
    mouse: MousePreset,
  ) {
    this.renderer = new T.WebGLRenderer({ canvas, alpha: true, antialias: true });
    this.renderer.setPixelRatio(Math.min(2, devicePixelRatio));
    this.renderer.setScissorTest(true);
    this.camera.up.set(0, 0, 1);
    this.camera.position.set(1, -1, 1);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.mouseButtons.LEFT =
      mouse === "middle" ? null : mouse === "pan" ? T.MOUSE.PAN : T.MOUSE.ROTATE;
    this.controls.mouseButtons.MIDDLE = mouse === "middle" ? T.MOUSE.ROTATE : T.MOUSE.PAN;
    this.controls.mouseButtons.RIGHT = mouse === "pan" ? T.MOUSE.ROTATE : T.MOUSE.PAN;
    this.controls.addEventListener("change", this.invalidate);
    this.observer = new ResizeObserver(this.resize);
    this.observer.observe(canvas);
    this.resize();
    canvas.addEventListener("keydown", this.key, { signal: this.abort.signal });
    canvas.addEventListener("webglcontextrestored", this.invalidate, { signal: this.abort.signal });
  }
  async load(model: string, versions: Version[], marks: Marks) {
    const signal = this.abort.signal;
    // Load sequentially to bound the number of unparsed buffers for large files.
    for (const [i, v] of versions.entries()) {
      const { index, glb } = await loadView({ model, v: v.v }, signal);
      if (signal.aborted) return;
      if (index.hash !== v.hash || !["mesh", "brep"].includes(index.kind))
        throw Error("Revision identity changed. Reopen comparison.");
      const asset = await new GLTFLoader().parseAsync(glb, "");
      if (signal.aborted) {
        dispose(asset.scene);
        return;
      }
      const mapping = new Map<string, number>();
      for (const name of i ? marks.added : marks.removed) mapping.set(name, i ? 2 : 1);
      for (const name of marks.modified) mapping.set(name, 3);
      const side = styleSide(asset.scene.children[0], index, mapping);
      this.bounds.union(side.bounds);
      this.sides.push(side);
    }
    this.fit("3D");
  }
  highlight(active: boolean) {
    for (const side of this.sides) side.materials.forEach((m, i) => m.color.setHex(colors[active ? i : 0]));
    this.invalidate();
  }
  swipe(percent: number | null) {
    const changeLayout = (percent === null) !== (this.divider === null);
    this.divider = percent;
    if (changeLayout) this.resize();
    else this.invalidate();
  }
  private resize = () => {
    const w = Math.max(this.canvas.clientWidth, 1),
      h = Math.max(this.canvas.clientHeight, 1);
    this.stacked = this.divider === null && w < 650 && h > w * 0.72;
    this.canvas.parentElement?.toggleAttribute("data-stacked", this.stacked);
    this.width = Math.max(1, this.stacked || this.divider !== null ? w : Math.floor(w / 2));
    this.height = Math.max(1, this.stacked ? Math.floor(h / 2) : h);
    this.renderer.setSize(w, h, false);
    this.camera.left = -this.width / 2;
    this.camera.right = this.width / 2;
    this.camera.top = this.height / 2;
    this.camera.bottom = -this.height / 2;
    this.fit("Fit");
  };
  fit(dir: SplitAxis) {
    if (this.bounds.isEmpty()) return;
    const look = dir === "Fit" ? this.camera.position.clone().sub(this.controls.target) : axes[dir].clone();
    if (dir !== "Fit") this.direction = dir;
    look.normalize();
    const center = this.bounds.getCenter(new V());
    const diag = Math.max(0.1, this.bounds.getSize(new V()).length());
    const right = new V().crossVectors(this.camera.up, look).normalize();
    const up = new V().crossVectors(look, right);
    let w = 0,
      h = 0;
    for (let i = 0; i < 8; i++) {
      const a = this.bounds.min,
        b = this.bounds.max;
      const delta = new V(i & 1 ? a.x : b.x, i & 2 ? a.y : b.y, i & 4 ? a.z : b.z).sub(center);
      w = Math.max(w, Math.abs(delta.dot(right)));
      h = Math.max(h, Math.abs(delta.dot(up)));
    }
    const zoom =
      0.8 *
      Math.min(this.width / Math.max(0.001, 2 * w), Math.max(1, this.height - 64) / Math.max(0.001, 2 * h));
    this.camera.near = 0.001;
    this.camera.far = diag * 10;
    this.controls.minZoom = zoom / 20;
    this.controls.maxZoom = zoom * 120;
    this.controls.target.copy(center);
    this.camera.position.copy(center).addScaledVector(look, diag * 3);
    this.camera.zoom = zoom;
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.invalidate();
  }
  private key = (event: KeyboardEvent) => {
    if (!["ArrowUp", "ArrowRight", "ArrowDown", "ArrowLeft", "+", "=", "-", "Home"].includes(event.key))
      return;
    event.preventDefault();
    if (event.key === "Home") {
      this.fit(this.direction);
      return;
    }
    if (event.key.startsWith("Arrow")) {
      const dir = this.camera.position.clone().sub(this.controls.target);
      const about = ["ArrowLeft", "ArrowRight"].includes(event.key)
        ? this.camera.up
        : new V().crossVectors(this.camera.up, dir).normalize();
      const angle = ((event.key === "ArrowLeft" || event.key === "ArrowUp" ? 1 : -1) * Math.PI) / 12;
      this.camera.position.copy(dir.applyAxisAngle(about, angle)).add(this.controls.target);
    } else {
      this.camera.zoom = T.MathUtils.clamp(
        this.camera.zoom * (event.key === "-" ? 0.8 : 1.25),
        this.controls.minZoom,
        this.controls.maxZoom,
      );
      this.camera.updateProjectionMatrix();
    }
    this.controls.update();
    this.invalidate();
  };
  private invalidate = () => {
    if (this.dirty || this.abort.signal.aborted) return;
    this.dirty = requestAnimationFrame(() => {
      this.dirty = 0;
      if (this.sides.length !== 2) return;
      for (const [i, side] of this.sides.entries()) {
        if (this.divider !== null) {
          // Both versions use the full camera. The scissor changes only which
          // pixels each version can write, never its position or magnification.
          const cut = Math.round((this.width * this.divider) / 100);
          const width = i === 0 ? cut : this.width - cut;
          if (!width) continue;
          this.renderer.setViewport(0, 0, this.width, this.height);
          this.renderer.setScissor(i === 0 ? 0 : cut, 0, width, this.height);
          this.renderer.render(side.scene, this.camera);
          continue;
        }
        const x = this.stacked ? 0 : i * this.width,
          y = this.stacked ? (1 - i) * this.height : 0;
        this.renderer.setViewport(x, y, this.width, this.height);
        this.renderer.setScissor(x, y, this.width, this.height);
        this.renderer.render(side.scene, this.camera);
      }
    });
  };
  close() {
    this.abort.abort();
    this.controls.dispose();
    this.observer.disconnect();
    if (this.dirty) cancelAnimationFrame(this.dirty);
    for (const side of this.sides) dispose(side.scene);
    this.renderer.dispose();
  }
}
