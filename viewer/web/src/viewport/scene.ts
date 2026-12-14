import * as T from "three";
import CameraControls from "camera-controls";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { ViewCube } from "../../../prototype/js/viewcube.js";
import { projectedCenter } from "../../../prototype/js/framing.js";
import { records, type Face, type Index, type Joint, type Pose, type Selection, type Vec } from "../api/client.ts";
import { solvePose, triangleAt } from "./motion.ts";

CameraControls.install({ THREE: T });
const V = T.Vector3;
const z = new V(0, 0, 1);
const directions: Record<string, Vec> = {
  front: [0, -1, 0],
  back: [0, 1, 0],
  left: [-1, 0, 0],
  right: [1, 0, 0],
  top: [0, -0.0001, 1],
  bottom: [0, -0.0001, -1],
  iso: [1, -1, 0.85],
};
const colorList = [
  0x9ebed6, 0xe3aa6b, 0x88c4b8, 0xc0adcc, 0x85b8c5, 0xc3c98a, 0xd9908b, 0xafbdca, 0x8db8e6, 0xe1b694,
];

type Piece = { name: string; object: T.Object3D; mesh?: T.Mesh; faces: Face[]; offset: T.Vector3 };
export type Flags = {
  edges: boolean;
  grid: boolean;
  xray: boolean;
  section: boolean;
  level: number;
  axis: "x" | "y" | "z";
  flip: boolean;
};
export const defaults: Flags = {
  edges: true,
  grid: true,
  xray: false,
  section: false,
  level: 0.5,
  axis: "z",
  flip: false,
};
export class Stage {
  renderer: T.WebGLRenderer;
  scene = new T.Scene();
  perspective = new T.PerspectiveCamera(30, 1, 0.01, 1e6);
  ortho = new T.OrthographicCamera(-1, 1, 1, -1, -1e6, 1e6);
  camera: T.PerspectiveCamera | T.OrthographicCamera = this.perspective;
  ctl: CameraControls;
  canvas: HTMLCanvasElement;
  wrap: HTMLElement;
  pieces: Piece[] = [];
  home = new Map<string, T.Matrix4>();
  joints: Joint[] = [];
  origin = new V();
  bounds = new T.Box3();
  flags = { ...defaults };
  grid?: T.GridHelper;
  axisPlane = new T.Plane();
  pickRay = new T.Raycaster();
  private down?: number[];
  private observer: ResizeObserver;
  private drawCube = () => {};
  private frame = 0;
  private disposed = false;
  private dirty = true;
  private last = performance.now();
  private request = 0;
  private selected?: string;
  private hovered?: string;
  private pendingHover?: PointerEvent;
  private projected = new Float64Array(0);
  private snapped?: Vec;
  private marker = new T.Group();
  private sectionLoops = new T.Group();
  private ghost = new T.Group();
  private comparison = new Map<string, number>();
  private exploded = 0;
  private focus = new T.Group();
  onPick: (hit?: Selection) => void = () => {};
  shortcuts = true;
  onHover: (name?: string) => void = () => {};
  constructor(canvas: HTMLCanvasElement, host: HTMLElement) {
    this.canvas = canvas;
    this.wrap = canvas.parentElement!;
    this.renderer = new T.WebGLRenderer({ canvas, alpha: true, antialias: true });
    this.renderer.localClippingEnabled = true;
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.scene.add(this.marker, this.focus, this.ghost, this.sectionLoops);
    const sky = new T.HemisphereLight(0xfaffff, 0xbcc4d5, 1.66);
    sky.position.copy(z);
    const sun = new T.DirectionalLight(0xffffff, 1.9);
    sun.position.set(3, -4, 7);
    const rim = new T.DirectionalLight(0xdce9ff, 1.1);
    rim.position.set(-5, 3, 2);
    this.scene.add(sky, sun, rim);
    for (const c of [this.perspective, this.ortho]) {
      c.up.copy(z);
      c.position.set(70, -85, 56);
      c.lookAt(0, 0, 0);
    }
    this.ctl = new CameraControls(this.camera, canvas);
    this.ctl.smoothTime = 0.12;
    this.ctl.draggingSmoothTime = 0.05;
    this.ctl.dollyToCursor = true;
    this.ctl.minDistance = 0.01;
    this.ctl.mouseButtons.middle = CameraControls.ACTION.TRUCK;
    this.ctl.mouseButtons.right = CameraControls.ACTION.TRUCK;
    this.ctl.addEventListener("controlstart", () => this.hover());
    this.ctl.addEventListener("control", () => this.manualOrbit());
    host.replaceChildren();
    new ViewCube(host, this, (dir: string | Vec) => {
      canvas.focus({ preventScroll: true });
      this.view(dir);
    });
    this.observer = new ResizeObserver(() => this.resize());
    this.observer.observe(this.wrap);
    this.resize();
    canvas.onpointerdown = (e) => {
      canvas.focus({ preventScroll: true });
      this.down = e.button === 0 ? [e.clientX, e.clientY] : undefined;
    };
    canvas.onpointercancel = () => {
      this.down = undefined;
    };
    canvas.onpointerleave = () => {
      this.pendingHover = undefined;
      this.hover();
    };
    canvas.onpointermove = (e) => {
      if (!e.buttons) this.pendingHover = e;
      else if (this.down && Math.hypot(e.clientX - this.down[0], e.clientY - this.down[1]) > 4)
        this.down = undefined;
    };
    canvas.onpointerup = (e) => {
      if (this.down && Math.hypot(e.clientX - this.down[0], e.clientY - this.down[1]) <= 4)
        this.onPick(this.pick(e));
      this.down = undefined;
    };
    canvas.ondblclick = () => this.view("fit");
    canvas.oncontextmenu = (e) => e.preventDefault();
    canvas.onkeydown = (e) => {
      const key: Record<string, string> = { "0": "iso", "1": "front", "3": "right", "7": "top" };
      if (this.shortcuts && !e.ctrlKey && !e.altKey && !e.metaKey && Object.hasOwn(key, e.key)) this.view(key[e.key]);
      if (e.key.startsWith("Arrow")) {
        this.manualOrbit();
        const a = ((e.shiftKey ? 90 : e.altKey ? 5 : 15) * Math.PI) / 180;
        e.preventDefault();
        void this.ctl.rotate(
          e.key === "ArrowLeft" ? a : e.key === "ArrowRight" ? -a : 0,
          e.key === "ArrowUp" ? a : e.key === "ArrowDown" ? -a : 0,
          true,
        );
      }
    };
    this.animate(this.last);
  }
  on(event: string, callback: () => void) {
    if (event === "render") this.drawCube = callback;
  }
  viewRotation() {
    this.camera.updateMatrixWorld();
    return this.camera.matrixWorldInverse.elements;
  }
  invalidate() {
    this.dirty = true;
  }
  manualOrbit() {
    this.snapped = undefined;
  }
  animate = (t: number) => {
    const moving = this.ctl.update(Math.min(0.1, (t - this.last) / 1000));
    this.last = t;
    if (this.pendingHover) {
      if (!moving) this.hover(this.pick(this.pendingHover)?.ref);
      this.pendingHover = undefined;
    }
    if (moving || this.dirty) {
      this.renderer.render(this.scene, this.camera);
      this.drawCube();
      this.dirty = false;
    }
    this.frame = requestAnimationFrame(this.animate);
  };
  resize() {
    const w = Math.max(1, this.wrap.clientWidth),
      h = Math.max(1, this.wrap.clientHeight);
    const aspect = w / h;
    this.renderer.setSize(w, h, false);
    this.perspective.aspect = aspect;
    this.ortho.left = -50 * aspect;
    this.ortho.right = 50 * aspect;
    this.ortho.top = 50;
    this.ortho.bottom = -50;
    this.perspective.updateProjectionMatrix();
    this.ortho.updateProjectionMatrix();
    if (this.snapped && this.pieces.length) this.view(this.snapped, false);
    this.invalidate();
  }
  async load(index: Index, glb: ArrayBuffer, keepView = false) {
    const sequence = ++this.request;
    const asset = await new GLTFLoader().parseAsync(glb, "");
    if (this.request !== sequence) {
      dispose(asset.scene);
      return;
    }
    const root = asset.scene.children[0];
    const parts = records<{ name: string; node: number; hue: number }>(index.parts);
    const ranges = records<Face>(index.faces);
    const all = new Map<number, Face[]>();
    for (const f of ranges) {
      if (!all.has(f.prim)) all.set(f.prim, []);
      all.get(f.prim)!.push(f);
    }
    dispose(this.focus);
    this.focus.clear();
    this.home.clear();
    this.pieces = [];
    this.joints = records<Joint>(index.joints);
    this.origin.fromArray(index.origin_mm);
    const mins = new V().fromArray(index.bbox_mm),
      maxs = new V().fromArray(index.bbox_mm, 3);
    this.bounds.set(mins, maxs);
    const center = this.bounds.getCenter(new V());
    const diag = this.bounds.getSize(new V()).length() || 1;
    this.perspective.near = Math.max(1e-5, diag / 10000);
    this.perspective.far = Math.max(1000, diag * 2000);
    this.ortho.near = -this.perspective.far;
    this.ortho.far = this.perspective.far;
    this.resize();
    for (const [i, obj] of [...root.children].entries()) {
      const part = parts[i],
        name = part?.name || "";
      obj.position.add(this.origin);
      obj.updateMatrix();
      this.home.set(name, obj.matrix.clone());
      const piece: Piece = { name, object: obj, faces: all.get(i) || [], offset: new V() };
      obj.traverse((o) => {
        if (o instanceof T.Mesh) {
          o.geometry = o.geometry.clone();
          const palette = part ? colorList[part.hue % colorList.length] : 0xb3c3cf;
          const material = (color: number) =>
            new T.MeshStandardMaterial({
              color,
              side: T.DoubleSide,
              roughness: 0.72,
              metalness: 0.1,
              polygonOffset: true,
              polygonOffsetFactor: 1,
              polygonOffsetUnits: 1,
            });
          o.material = [
            material(palette),
            material(0x9aabe8),
            material(0x6155ef),
            material(0x62c49b),
            material(0x65a4e7),
          ];
          if (o.geometry.hasAttribute("color")) {
            o.material[0].color.set(0xffffff);
            o.material[0].vertexColors = true;
          }
          piece.mesh = o;
        } else if (o instanceof T.LineSegments) {
          o.material = new T.LineBasicMaterial({ color: 0x384556, transparent: true, opacity: 0.85 });
        } else if (o instanceof T.Points) {
          o.material = new T.PointsMaterial({ color: 0x505cca, size: 3, sizeAttenuation: false });
        }
      });
      this.focus.add(obj);
      const mid = new T.Box3().setFromObject(obj).getCenter(new V());
      piece.offset.copy(mid).sub(center);
      if (piece.offset.lengthSq() < 1e-10) piece.offset.set(Math.cos(i * 2.4), Math.sin(i * 2.4), 0);
      piece.offset.normalize().multiplyScalar(diag * 0.48);
      this.pieces.push(piece);
    }
    if (this.grid) {
      this.scene.remove(this.grid);
      dispose(this.grid);
    }
    const gridUnit = 10 ** Math.floor(Math.log10(diag / 10));
    this.grid = new T.GridHelper(gridUnit * 200, 200, 0x9ba7b6, 0xb2bfcd);
    this.grid.rotation.x = Math.PI / 2;
    this.grid.position.set(center.x, center.y, mins.z - diag * 0.001);
    this.grid.material.transparent = true;
    this.grid.material.opacity = 0.42;
    this.grid.material.depthWrite = false;
    this.scene.add(this.grid);
    this.hovered = undefined;
    this.selected = undefined;
    this.recolor();
    this.style(this.flags);
    if (!keepView) this.view("iso", false);
    else if (this.snapped) this.view(this.snapped, false);
    else {
      // Keep a deliberate zoom unless the replacement geometry is completely off screen.
      this.camera.updateMatrixWorld();
      const projection = new T.Matrix4().multiplyMatrices(
        this.camera.projectionMatrix,
        this.camera.matrixWorldInverse,
      );
      if (!new T.Frustum().setFromProjectionMatrix(projection).intersectsBox(this.bounds)) this.view("fit", false);
    }
  }
  place(pose: Pose, explode: number, hidden: Set<string>) {
    const { placed } = solvePose(this.home, this.joints, pose);
    this.exploded = explode;
    for (const p of this.pieces) {
      placed.get(p.name)!.decompose(p.object.position, p.object.quaternion, p.object.scale);
      p.object.position.addScaledVector(p.offset, explode);
      p.object.visible = !hidden.has(p.name);
    }
    this.focus.updateMatrixWorld(true);
    this.invalidate();
  }
  style(flags: Flags) {
    this.flags = flags;
    if (this.grid) this.grid.visible = flags.grid;
    if (!this.bounds.isEmpty()) {
      const point = this.bounds.min.clone().lerp(this.bounds.max, flags.level),
        axis = new V();
      axis[flags.axis] = flags.flip ? 1 : -1;
      this.axisPlane.setFromNormalAndCoplanarPoint(axis, point);
    }
    for (const piece of this.pieces)
      piece.object.traverse((o) => {
        if (o instanceof T.Mesh || o instanceof T.LineSegments || o instanceof T.Points) {
          for (const m of Array.isArray(o.material) ? o.material : [o.material]) {
            m.clippingPlanes = flags.section ? [this.axisPlane] : [];
            if (o instanceof T.Mesh) {
              m.transparent = flags.xray;
              m.opacity = flags.xray ? 0.32 : 1;
              m.depthWrite = !flags.xray;
            }
            m.needsUpdate = true;
          }
          if (o instanceof T.LineSegments) o.visible = !piece.mesh || flags.edges;
        }
      });
    this.ghost.traverse((o) => {
      if (o instanceof T.Mesh || o instanceof T.LineSegments) {
        o.material.clippingPlanes = flags.section ? [this.axisPlane] : [];
        o.material.needsUpdate = true;
      }
    });
    this.invalidate();
  }
  clearComparison() {
    this.comparison.clear();
    dispose(this.ghost);
    this.ghost.clear();
    this.focus.visible = true;
    this.marker.visible = true;
    this.sectionLoops.visible = true;
    this.ghost.visible = true;
    this.recolor();
  }
  async compare(index: Index, glb: ArrayBuffer, added: string[], modified: string[], signal: AbortSignal) {
    const asset = await new GLTFLoader().parseAsync(glb, "");
    if (signal.aborted) {
      dispose(asset.scene);
      return;
    }
    this.clearComparison();
    const root = asset.scene.children[0];
    for (const obj of [...root.children]) {
      obj.position.add(new V(...index.origin_mm));
      obj.traverse((o) => {
        if (o instanceof T.Mesh) {
          o.material = new T.MeshBasicMaterial({
            color: 0xe3783e,
            transparent: true,
            opacity: 0.23,
            depthWrite: false,
            side: T.DoubleSide,
          });
        } else if (o instanceof T.LineSegments) {
          o.material = new T.LineBasicMaterial({
            color: 0xce6825,
            transparent: true,
            opacity: 0.86,
            depthWrite: false,
          });
        }
      });
      this.ghost.add(obj);
    }
    for (const name of added) this.comparison.set(name, 3);
    for (const name of modified) this.comparison.set(name, 4);
    this.recolor();
    this.style(this.flags);
    this.view("fit");
  }
  compareMode(mode: "both" | "before" | "after") {
    this.focus.visible = mode !== "before";
    this.sectionLoops.visible = this.focus.visible;
    this.marker.visible = this.focus.visible;
    this.ghost.visible = mode !== "after";
    this.ghost.traverse((o) => {
      if (o instanceof T.Mesh) o.material.opacity = mode === "before" ? 0.85 : 0.23;
    });
    this.invalidate();
  }
  private recolor() {
    for (const p of this.pieces) {
      if (!p.mesh) continue;
      const g = p.mesh.geometry;
      g.clearGroups();
      let offset = 0;
      const total = g.index?.count ?? g.attributes.position.count;
      for (const row of p.faces) {
        const color =
          row.name === this.selected ? 2 : row.name === this.hovered ? 1 : (this.comparison.get(row.name) ?? 0);
        if (!color) continue;
        if (row.start * 3 > offset) g.addGroup(offset, row.start * 3 - offset, 0);
        g.addGroup(row.start * 3, row.count * 3, color);
        offset = (row.start + row.count) * 3;
      }
      if (offset < total) g.addGroup(offset, total - offset, 0);
    }
    this.invalidate();
  }
  select(name?: string) {
    this.selected = name;
    this.recolor();
  }
  hover(name?: string) {
    if (this.hovered !== name) {
      this.hovered = name;
      this.onHover(name);
      this.recolor();
    }
  }
  pick(e: PointerEvent): Selection | undefined {
    if (!this.focus.visible) return;
    const r = this.canvas.getBoundingClientRect();
    this.pickRay.setFromCamera(
      new T.Vector2((2 * (e.clientX - r.left)) / r.width - 1, 1 - (2 * (e.clientY - r.top)) / r.height),
      this.camera,
    );
    const picks = this.pieces.filter((p) => p.object.visible && p.mesh);
    for (const hit of this.pickRay.intersectObjects(
      picks.map((p) => p.mesh!),
      false,
    )) {
      if (this.flags.section && this.axisPlane.distanceToPoint(hit.point) < 0) continue;
      const p = picks.find((piece) => piece.mesh === hit.object)!;
      const face = triangleAt(p.faces, hit.faceIndex ?? -1);
      const normal = hit.face?.normal.clone().transformDirection(hit.object.matrixWorld).toArray();
      hit.point.addScaledVector(p.offset, -this.exploded);
      if (face)
        return {
          kind: "face",
          ref: face.name,
          type: face.type ?? undefined,
          area_mm2: face.area_mm2,
          radius_mm: face.radius_mm ?? undefined,
          at_mm: hit.point.toArray(),
          normal,
        };
      return { kind: "point", ref: "", at_mm: hit.point.toArray(), normal };
    }
  }
  contours(loops: Vec[][]) {
    dispose(this.sectionLoops);
    this.sectionLoops.clear();
    for (const points of loops) {
      if (points.length < 2) continue;
      const shape = new T.BufferGeometry().setFromPoints(points.map((p) => new V(...p)));
      const outline = new T.LineLoop(shape, new T.LineBasicMaterial({ color: 0xe75a1e, depthTest: false }));
      outline.renderOrder = 8;
      this.sectionLoops.add(outline);
    }
    this.invalidate();
  }
  mark(points: Vec[]) {
    dispose(this.marker);
    this.marker.clear();
    const r = this.bounds.getSize(new V()).length() * 0.009;
    for (const p of points) {
      const dot = new T.Mesh(
        new T.SphereGeometry(r || 0.1, 16, 12),
        new T.MeshBasicMaterial({ color: 0xf26924, depthTest: false }),
      );
      dot.position.fromArray(p);
      dot.renderOrder = 10;
      this.marker.add(dot);
    }
    if (points.length === 2) {
      const line = new T.Line(
        new T.BufferGeometry().setFromPoints(points.map((p) => new V(...p))),
        new T.LineBasicMaterial({ color: 0xd85418, depthTest: false }),
      );
      line.renderOrder = 9;
      this.marker.add(line);
    }
    this.invalidate();
  }
  cameraState() {
    return {
      eye_mm: this.camera.position.toArray(),
      target_mm: this.ctl.getTarget(new V()).toArray(),
      up: [0, 0, 1],
      ortho: this.camera === this.ortho,
      fov_deg: 30,
    };
  }
  // The WebGL buffer is cleared after presentation. Render and copy it in the same task.
  // Never capture the surrounding page, resize the live stage or move the camera.
  private snapshot(width = this.canvas.width, height = this.canvas.height): HTMLCanvasElement | undefined {
    const source = this.canvas;
    if (this.disposed || !source.width || !source.height || !this.pieces.length) return;
    let visible = false;
    const check = (node: T.Object3D) => {
      if (node instanceof T.Mesh || node instanceof T.Line || node instanceof T.Points) {
        const geometry = node.geometry;
        if (geometry.drawRange.count && (geometry.index?.count ?? geometry.attributes.position?.count))
          visible = true;
      }
    };
    this.focus.traverseVisible(check);
    if (!visible) this.ghost.traverseVisible(check);
    if (!visible) return;
    const gl = this.renderer.getContext();
    if (!gl || gl.isContextLost() || !gl.drawingBufferWidth || !gl.drawingBufferHeight) return;
    const output = document.createElement("canvas");
    output.width = width;
    output.height = height;
    const ctx = output.getContext("2d", { alpha: false });
    if (!ctx) return;

    // Match .stage's 170-degree gradient underneath the transparent drawing buffer.
    const theme = getComputedStyle(this.wrap);
    const angle = (170 * Math.PI) / 180;
    const x = Math.sin(angle),
      y = -Math.cos(angle);
    const span = Math.abs(x * width) + Math.abs(y * height);
    const background = ctx.createLinearGradient(
      (width - span * x) / 2,
      (height - span * y) / 2,
      (width + span * x) / 2,
      (height + span * y) / 2,
    );
    background.addColorStop(0, theme.getPropertyValue("--canvas-top").trim() || "#f3f5f8");
    background.addColorStop(1, theme.getPropertyValue("--canvas-bottom").trim() || "#e3e7ea");
    ctx.fillStyle = background;
    ctx.fillRect(0, 0, width, height);
    const scale = Math.min(width / source.width, height / source.height);
    const w = source.width * scale,
      h = source.height * scale;
    ctx.imageSmoothingQuality = "high";
    this.renderer.render(this.scene, this.camera);
    if (gl.isContextLost()) return;
    ctx.drawImage(source, (width - w) / 2, (height - h) / 2, w, h);
    return output;
  }
  async png(): Promise<Blob | undefined> {
    try {
      const image = this.snapshot();
      if (!image) return;
      return await new Promise<Blob | undefined>((resolve) =>
        image.toBlob((blob) => resolve(blob?.type === "image/png" && blob.size ? blob : undefined), "image/png"),
      );
    } catch {
      // A context loss or browser canvas limit must not break interaction.
      return;
    }
  }
  thumbnail(): string | undefined {
    try {
      const url = this.snapshot(320, 200)?.toDataURL("image/png");
      return url?.startsWith("data:image/png;base64,") ? url : undefined;
    } catch {
      return;
    }
  }
  projection() {
    const at = this.ctl.getTarget(new V()),
      eye = this.camera.position.clone(),
      toOrtho = this.camera === this.perspective;
    const tv = Math.tan(Math.PI / 12);
    if (toOrtho) this.ortho.zoom = 50 / (eye.distanceTo(at) * tv);
    else
      eye
        .sub(at)
        .normalize()
        .multiplyScalar(50 / (this.ortho.zoom * tv))
        .add(at);
    this.camera = toOrtho ? this.ortho : this.perspective;
    this.camera.updateProjectionMatrix();
    this.ctl.camera = this.camera;
    this.ctl.mouseButtons.wheel = toOrtho ? CameraControls.ACTION.ZOOM : CameraControls.ACTION.DOLLY;
    this.ctl.touches.two = toOrtho
      ? CameraControls.ACTION.TOUCH_ZOOM_TRUCK
      : CameraControls.ACTION.TOUCH_DOLLY_TRUCK;
    void this.ctl.setLookAt(...eye.toArray(), ...at.toArray(), false);
    // Both cameras share a controls instance. Perspective fits assume unit lens zoom.
    void this.ctl.zoomTo(toOrtho ? this.ortho.zoom : 1, false);
    if (this.snapped) this.view(this.snapped, false);
    this.invalidate();
    return toOrtho;
  }
  view(name: string | Vec, animate = true) {
    if (!this.pieces.length) return;
    const dir =
      name === "fit"
        ? this.camera.position.clone().sub(this.ctl.getTarget(new V()))
        : new V(...(typeof name === "string" ? directions[name] : name));
    dir.normalize();
    this.snapped = dir.toArray();
    const right = new V().crossVectors(z, dir).normalize(),
      up = new V().crossVectors(dir, right);
    const box = new T.Box3();
    this.focus.updateMatrixWorld(true);
    for (const p of this.pieces) if (p.object.visible) box.expandByObject(p.object);
    if (this.ghost.children.length) box.expandByObject(this.ghost);
    if (box.isEmpty()) return;
    const center = box.getCenter(new V()),
      v = new V();
    const w = this.wrap.clientWidth,
      h = this.wrap.clientHeight;
    const marginX = Math.max(0.35, Math.min(0.8, 1 - 236 / w)),
      marginY = Math.max(0.35, Math.min(0.8, 1 - 148 / h));
    const tv = Math.tan(Math.PI / 12),
      aspect = w / h;
    let half = 0,
      near = 0;
    for (let i = 0; i < 8; i++) {
      v.set(i & 1 ? box.max.x : box.min.x, i & 2 ? box.max.y : box.min.y, i & 4 ? box.max.z : box.min.z).sub(
        center,
      );
      half = Math.max(half, Math.abs(right.dot(v)) / (aspect * marginX), Math.abs(up.dot(v)) / marginY);
      near = Math.max(near, dir.dot(v));
    }
    const distance = Math.max(0.01, half / tv + near);
    const sources: (T.Mesh | T.Points | T.LineSegments)[] = [];
    if (this.ghost.children.length) {
      this.ghost.traverse((o) => {
        if (!(o instanceof T.Mesh)) return;
        sources.push(o);
      });
    }
    for (const piece of this.pieces) {
      if (!piece.object.visible) continue;
      piece.object.traverseVisible((o) => {
        if (
          !(o instanceof T.Mesh || o instanceof T.Points || o instanceof T.LineSegments) ||
          (piece.mesh && o !== piece.mesh)
        )
          return;
        sources.push(o);
      });
    }
    const length = sources.reduce((sum, o) => sum + 3 * o.geometry.attributes.position.count, 0);
    if (this.projected.length < length || this.projected.length > Math.max(4 * length, 300000))
      this.projected = new Float64Array(length);
    const points = this.projected.subarray(0, length);
    let cursor = 0;
    for (const o of sources) {
      const pos = o.geometry.attributes.position;
      for (let i = 0; i < pos.count; i++) {
        v.fromBufferAttribute(pos, i).applyMatrix4(o.matrixWorld).sub(center);
        points[cursor++] = right.dot(v);
        points[cursor++] = up.dot(v);
        points[cursor++] = dir.dot(v);
      }
    }
    const [x, y] = projectedCenter(points, this.camera === this.ortho ? Infinity : distance);
    center.addScaledVector(right, x).addScaledVector(up, y);
    const eye = center.clone().addScaledVector(dir, distance);
    const smooth = animate && !matchMedia("(prefers-reduced-motion: reduce)").matches;
    void this.ctl.setLookAt(...eye.toArray(), ...center.toArray(), smooth);
    if (this.camera === this.ortho) void this.ctl.zoomTo(50 / Math.max(0.0001, half), smooth);
    this.invalidate();
  }
  dispose() {
    this.disposed = true;
    this.request++;
    cancelAnimationFrame(this.frame);
    this.observer.disconnect();
    this.ctl.dispose();
    dispose(this.scene);
    this.renderer.dispose();
  }
}

function dispose(root: T.Object3D) {
  root.traverse((o) => {
    if (o instanceof T.Mesh || o instanceof T.Line || o instanceof T.Points) {
      o.geometry.dispose();
      for (const material of Array.isArray(o.material) ? o.material : [o.material]) material.dispose();
    }
  });
}
