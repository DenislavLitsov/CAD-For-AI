/// <reference types="vite/client" />
import * as T from "three";
import CameraControls from "camera-controls";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { ViewCube } from "../../../prototype/js/viewcube.js";
import { centerSilhouette, ViewCoverage } from "./framing.ts";
import { PlacementBounds } from "./bounds.ts";
import {
  records,
  type Face,
  type Index,
  type Joint,
  type MousePreset,
  type Pose,
  type Selection,
  type Vec,
} from "../api/client.ts";
import { solvePose, triangleAt } from "./motion.ts";
import { Picking, hitMesh, type SurfaceHit } from "./picking.ts";
import { RevisionCache } from "./revisions.ts";
import PickingWorker from "./picking.worker.ts?worker";
import { displayPoint, spreadParts, type Pin } from "./layout.ts";
export type { Pin } from "./layout.ts";
import {
  detailPick,
  faceDetails,
  locateFace,
  type Edge,
  type Vertex,
  type Piece,
  type PickFilter,
} from "./features.ts";
import { SectionSet } from "./sections.ts";
import { planes, type Extents, type Clip } from "./clipping.ts";
import { DetailHighlights } from "./highlights.ts";
import { Ground } from "./ground.ts";
import { Ambient } from "./ambient.ts";
import { SurfaceLighting, type Appearance } from "./appearance.ts";
import { References, dispose } from "./references.ts";
import { Labels } from "./overlays.ts";
import { SurfaceMap, draftBand, draftPalette, type Mapped, type DraftMap } from "./surfaceMap";
import type { FieldPlot } from "./field.ts";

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

export type Flags = {
  box?: Extents;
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
  private homeBounds = new T.Box3();
  private placements = new PlacementBounds();
  private coverage = new ViewCoverage();
  private outside = false;
  onOutside: (outside: boolean) => void = () => {};
  private moved = false;
  onBounds: (bounds: number[], approximate: boolean) => void = () => {};
  flags = { ...defaults };
  private ground = new Ground();
  private ambient = new Ambient(() => this.invalidate());
  private lighting = new SurfaceLighting();
  private shading = false;
  private theme: MutationObserver;
  axisPlane = new T.Plane();
  pickRay = new T.Raycaster();
  pickFilter: PickFilter = "face";
  private picking = new Picking(() => new PickingWorker());
  readonly revisions = new RevisionCache<T.Group>();
  private caps = new SectionSet(this.axisPlane);
  private get clip(): Clip {
    return this.flags.section ? (this.flags.box ? this.caps.box.planes : this.axisPlane) : undefined;
  }
  private highlights = new DetailHighlights();
  private labels: Labels;
  private parts = new Map<string, Piece>();
  private marked: { points: Vec[]; refs: string[] } = { points: [], refs: [] };
  private indexKind = "";
  private faces = new Map<string, { piece: Piece; face: Face }>();
  private nativeRatio = Math.min(window.devicePixelRatio, 2);
  private restoreAt = 0;
  private pressedAt = 0;
  private down?: number[];
  private observer: ResizeObserver;
  private drawCube = () => {};
  private frame = 0;
  private lost = false;
  private disposed = false;
  private dirty = true;
  private last = 0;
  private request = 0;
  private selected?: string;
  private hovered?: string;
  private pendingHover?: PointerEvent;
  private snapped?: Vec;
  private marker = new T.Group();
  private readonly analysis = new SurfaceMap();
  private ordinaryPins: Pin[] = [];
  private peak?: Pin;
  private fieldShown = false;
  private sectionLoops = new T.Group();
  private ghost = new T.Group();
  private comparisonFaces = new Map<string, { piece: Piece; face: Face }>();
  private comparisonHighlight?: T.Mesh;
  private references = new References();
  private comparison = new Map<string, number>();
  private recentChanges = new Map<string, number>();
  private draftColors = new Map<string, number>();
  private exploded = 0;
  private focus = new T.Group();
  onPick: (hit?: Selection) => void = () => {};
  onPin: (pin: Pin) => void = () => {};
  shortcuts = true;
  mouse: MousePreset = "orbit";
  onHover: (name?: string) => void = () => {};
  constructor(canvas: HTMLCanvasElement, host: HTMLElement) {
    this.canvas = canvas;
    this.wrap = canvas.parentElement!;
    // Let Three initialize the GPU first. A failed constructor must not leave
    // overlays, mutation observers or event handlers on the fallback page.
    this.renderer = new T.WebGLRenderer({ canvas, alpha: true, antialias: true, stencil: true });
    this.renderer.localClippingEnabled = true;
    this.renderer.setPixelRatio(this.nativeRatio);
    this.labels = new Labels(this.wrap);
    this.labels.onPin = (pin) => (pin.kind === "peak" ? this.flyTo(pin.at_mm) : this.onPin(pin));
    this.ground.theme(getComputedStyle(this.wrap));
    this.theme = new MutationObserver(() => {
      this.ground.theme(getComputedStyle(this.wrap));
      this.invalidate();
    });
    this.theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    this.scene.add(
      this.marker,
      this.analysis.group,
      this.focus,
      this.ghost,
      this.sectionLoops,
      this.caps.group,
      this.highlights.group,
      this.ground.mesh,
      this.references.group,
    );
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
    canvas.addEventListener("pointerdown", this.panMode, true);
    this.ctl = new CameraControls(this.camera, canvas);
    // Three's restore handler runs first and recreates its WebGL caches.
    canvas.addEventListener("webglcontextlost", this.contextLost);
    canvas.addEventListener("webglcontextrestored", this.contextRestored);
    this.ctl.smoothTime = 0.12;
    this.ctl.draggingSmoothTime = 0.05;
    this.ctl.dollyToCursor = true;
    this.ctl.minDistance = 0.01;
    this.ctl.mouseButtons.middle = CameraControls.ACTION.TRUCK;
    this.ctl.mouseButtons.right = CameraControls.ACTION.TRUCK;
    this.ctl.addEventListener("controlstart", () => {
      this.hover();
      this.queueFrame();
    });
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
      if (this.lost) return;
      canvas.focus({ preventScroll: true });
      this.pressedAt = e.timeStamp;
      this.down = e.isPrimary && e.button === 0 && !e.shiftKey ? [e.clientX, e.clientY] : undefined;
    };
    canvas.onpointercancel = () => {
      this.down = undefined;
    };
    canvas.onpointerleave = () => {
      this.pendingHover = undefined;
      this.hover();
    };
    canvas.onpointermove = (e) => {
      if (this.lost) return;
      if (!e.buttons && e.pointerType !== "touch") {
        this.pendingHover = e;
        this.queueFrame();
      } else if (this.down && Math.hypot(e.clientX - this.down[0], e.clientY - this.down[1]) > 4)
        this.down = undefined;
    };
    canvas.onpointerup = (e) => {
      if (
        this.down &&
        e.isPrimary &&
        e.timeStamp - this.pressedAt < 500 &&
        Math.hypot(e.clientX - this.down[0], e.clientY - this.down[1]) < 4
      )
        this.onPick(this.pick(e));
      this.down = undefined;
    };
    canvas.ondblclick = (event) => {
      if (this.lost) return;
      const hit = this.hit(event);
      if (hit) this.flyTo(hit.surface.point.toArray());
      else this.view("fit");
    };
    canvas.oncontextmenu = (e) => e.preventDefault();
    canvas.onkeydown = (e) => {
      if (this.lost) return;
      const key: Record<string, string> = { "0": "iso", "1": "front", "3": "right", "7": "top" };
      if (this.shortcuts && !e.ctrlKey && !e.altKey && !e.metaKey && Object.hasOwn(key, e.key))
        this.view(key[e.key]);
      if (e.key.startsWith("Arrow")) {
        this.manualOrbit();
        const a = ((e.shiftKey ? 90 : e.altKey ? 5 : 15) * Math.PI) / 180;
        e.preventDefault();
        void this.ctl.rotate(
          e.key === "ArrowLeft" ? a : e.key === "ArrowRight" ? -a : 0,
          e.key === "ArrowUp" ? a : e.key === "ArrowDown" ? -a : 0,
          !matchMedia("(prefers-reduced-motion: reduce)").matches,
        );
      }
    };
    this.queueFrame();
  }
  private contextLost = (event: Event) => {
    event.preventDefault();
    if (this.lost || this.disposed) return;
    this.lost = true;
    this.ambient.reset();
    cancelAnimationFrame(this.frame);
    this.frame = 0;
    this.ctl.enabled = false;
    this.down = undefined;
    this.pendingHover = undefined;
    this.hover();
    this.canvas.setAttribute("aria-disabled", "true");
    this.labels.context(true);
  };
  private contextRestored = () => {
    if (!this.lost || this.disposed) return;
    this.lost = false;
    this.ctl.enabled = true;
    this.canvas.removeAttribute("aria-disabled");
    this.restoreAt = 0;
    this.renderer.setPixelRatio(this.nativeRatio);
    this.renderer.setSize(Math.max(1, this.wrap.clientWidth), Math.max(1, this.wrap.clientHeight), false);
    // Positions, materials, BVHs, poses and clipping planes are all still on
    // the CPU. Only the baked contact texture must be generated again.
    this.ground.changed();
    this.last = 0;
    this.invalidate();
    this.labels.context(false);
  };
  private panMode = (event: PointerEvent) => {
    const { TRUCK, ROTATE, NONE } = CameraControls.ACTION;
    const mouse = this.ctl.mouseButtons;
    if (this.mouse === "middle") {
      mouse.left = event.shiftKey ? TRUCK : NONE;
      mouse.middle = event.shiftKey ? TRUCK : ROTATE;
      mouse.right = TRUCK;
    } else {
      mouse.left = (this.mouse === "pan") !== event.shiftKey ? TRUCK : ROTATE;
      mouse.right = this.mouse === "pan" ? ROTATE : TRUCK;
      mouse.middle = TRUCK;
    }
  };
  on(event: string, callback: () => void) {
    if (event === "render") this.drawCube = callback;
  }
  viewRotation() {
    this.camera.updateMatrixWorld();
    return this.camera.matrixWorldInverse.elements;
  }
  invalidate() {
    this.dirty = true;
    this.queueFrame();
  }
  shade(enabled: boolean) {
    this.shading = enabled;
    this.invalidate();
  }
  appearance(options: Appearance) {
    if (this.lighting.configure(options)) {
      for (const piece of this.pieces) {
        const base = piece.mesh?.material;
        if (Array.isArray(base) && base.length >= 3 && base[0] instanceof T.MeshStandardMaterial)
          this.lighting.install(base as T.MeshStandardMaterial[]);
      }
    }
    this.invalidate();
  }
  private drawModel() {
    const zebra = this.lighting.prepare(
      this.flags.xray ||
        !!this.ghost.children.length ||
        !!this.analysis.group.children.length ||
        !!this.draftColors.size,
    );
    this.renderer.render(this.scene, this.camera);
    this.ambient.draw(
      this.renderer,
      this.camera,
      this.ground,
      this.bounds,
      this.shading &&
        !zebra &&
        !this.flags.section &&
        !this.flags.xray &&
        !this.exploded &&
        this.focus.visible &&
        !this.ghost.children.length &&
        !this.references.group.children.length &&
        !this.analysis.group.children.length &&
        !this.draftColors.size &&
        this.pieces.some((piece) => !!piece.mesh),
    );
  }
  private queueFrame() {
    if (!this.frame && !this.lost && !this.disposed) this.frame = requestAnimationFrame(this.animate);
  }
  manualOrbit() {
    this.snapped = undefined;
    this.queueFrame();
  }
  animate = (t: number) => {
    this.frame = 0;
    if (this.lost || this.disposed) return;
    // The first movement after a pause has no preceding render interval.
    const elapsed = this.last ? Math.max(0, t - this.last) : 1000 / 60;
    const moving = this.ctl.update(Math.min(0.1, elapsed / 1000));
    this.last = t;
    if (this.nativeRatio > 1) {
      if (moving && elapsed > 16.7 && !this.restoreAt) this.renderer.setPixelRatio(1);
      if (moving && this.renderer.getPixelRatio() === 1) this.restoreAt = t + 300;
      if (this.restoreAt && t >= this.restoreAt) {
        this.restoreAt = 0;
        this.renderer.setPixelRatio(this.nativeRatio);
        this.invalidate();
      }
    }
    if (this.pendingHover && !this.picking.building) {
      if (!moving) {
        this.labels.pointer(this.pendingHover);
        this.hover(this.pick(this.pendingHover)?.ref);
      }
      this.pendingHover = undefined;
    }
    if (moving || this.dirty || this.ground.due(t)) {
      this.camera.updateMatrixWorld();
      this.ground.update(
        this.renderer,
        this.camera,
        this.canvas.clientHeight,
        !this.flags.section &&
          !this.flags.xray &&
          !this.exploded &&
          this.focus.visible &&
          !this.ghost.children.length,
      );
      this.drawModel();
      this.labels.update(
        this.camera,
        this.focus.visible,
        (pin) => displayPoint(this.parts, this.exploded, pin.at_mm, pin.ref),
        this.clip,
      );
      this.drawCube();
      this.dirty = false;
    }
    if (moving || this.pendingHover || this.restoreAt || this.ground.pending) this.queueFrame();
    if (!this.frame) {
      this.last = 0;
      const outside = this.focus.visible && this.coverage.outside(this.camera, this.pieces);
      if (outside !== this.outside) {
        this.outside = outside;
        this.onOutside(outside);
      }
    }
  };
  resize() {
    const w = Math.max(1, this.wrap.clientWidth),
      h = Math.max(1, this.wrap.clientHeight);
    const aspect = w / h;
    if (!this.lost) this.renderer.setSize(w, h, false);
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
  async load(
    index: Index,
    glb: ArrayBuffer | T.Group,
    keepView = false,
    beforeInstall?: () => Promise<boolean>,
  ) {
    const sequence = ++this.request;
    const template = glb instanceof ArrayBuffer ? (await new GLTFLoader().parseAsync(glb, "")).scene : glb;
    if ((beforeInstall && !(await beforeInstall())) || this.request !== sequence) {
      if (glb instanceof ArrayBuffer) dispose(template);
      return;
    }
    // Keep an untouched source hierarchy. Each installation owns its transforms,
    // material groups, highlights and clipping state, sharing only static geometry.
    const retained =
      !(glb instanceof ArrayBuffer) ||
      (!index.tess.preview && this.revisions.remember(index.hash, index.q, glb.byteLength, template));
    const root = retained ? template.children[0].clone(true) : template.children[0];
    this.indexKind = index.kind;
    const parts = records<{ name: string; node: number; hue: number }>(index.parts);
    function byPart<R extends { name: string }>(rows: R[]) {
      const byName = new Map<string, R[]>();
      for (const row of rows) {
        const key = parts.length ? row.name.split("/", 1)[0] : "";
        const entries = byName.get(key);
        if (entries) entries.push(row);
        else byName.set(key, [row]);
      }
      return byName;
    }
    const edges = byPart(records<Edge>(index.edges));
    const vertices = byPart(index.vertices ? records<Vertex>(index.vertices) : []);
    const ranges = records<Face>(index.faces);
    const all = new Map<number, Face[]>();
    for (const f of ranges) {
      if (!all.has(f.prim)) all.set(f.prim, []);
      all.get(f.prim)!.push(f);
    }
    this.faces.clear();
    this.draftColors.clear();
    this.parts.clear();
    this.pins([]);
    this.mark([]);
    this.exploded = 0;
    this.picking.reset();
    dispose(this.focus);
    this.focus.clear();
    this.home.clear();
    this.pieces = [];
    this.joints = records<Joint>(index.joints);
    this.origin.fromArray(index.origin_mm);
    const mins = new V().fromArray(index.bbox_mm),
      maxs = new V().fromArray(index.bbox_mm, 3);
    this.bounds.set(mins, maxs);
    this.homeBounds.copy(this.bounds);
    this.moved = false;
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
      const piece: Piece = {
        name,
        object: obj,
        faces: all.get(i) || [],
        offset: new V(),
        homeInverse: obj.matrix.clone().invert(),
        edges: edges.get(name) ?? [],
        vertices: vertices.get(name) ?? [],
      };
      for (const face of piece.faces) this.faces.set(face.name, { piece, face });
      obj.traverse((o) => {
        if (o instanceof T.Mesh) {
          // Groups are per instance. Keep the underlying immutable meshes shared.
          const shared = o.geometry;
          o.geometry = new T.BufferGeometry().setIndex(shared.index);
          for (const [key, value] of Object.entries(shared.attributes))
            o.geometry.setAttribute(key, value as T.BufferAttribute);
          o.geometry.boundingBox = shared.boundingBox;
          o.geometry.boundingSphere = shared.boundingSphere;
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
            ...draftPalette.map(material),
          ];
          if (o.geometry.hasAttribute("color")) {
            o.material[0].color.set(0xffffff);
            o.material[0].vertexColors = true;
          }
          this.lighting.install(o.material);
          piece.mesh = o;
        } else if (o instanceof T.LineSegments) {
          piece.lines = o;
          o.material = new T.LineBasicMaterial({ color: 0x384556, transparent: true, opacity: 0.85 });
        } else if (o instanceof T.Points) {
          piece.dots = o;
          const colored = o.geometry.hasAttribute("color");
          o.material = new T.PointsMaterial({
            color: colored ? 0xffffff : 0x505cca,
            vertexColors: colored,
            size: 3,
            sizeAttenuation: false,
          });
        }
      });
      this.focus.add(obj);
      if (name) this.parts.set(name, piece);
      this.pieces.push(piece);
    }
    this.focus.updateMatrixWorld(true);
    this.hovered = undefined;
    this.labels.hover();
    this.selected = undefined;
    const meshes = this.pieces.flatMap((piece) => (piece.mesh ? [piece.mesh] : []));
    this.picking.reset(meshes);
    this.highlights.reset(this.pieces);
    this.caps.reset(["mesh", "brep", "asm"].includes(index.kind) ? meshes : [], diag);
    this.ground.reset(this.bounds, meshes);
    this.onBounds(this.posedBounds(), false);
    this.recolor();
    this.style(this.flags);
    // Keep a deliberate pan or zoom on revision changes. When the geometry
    // moves entirely outside that view, offer a fit without moving the camera.
    if (!keepView) this.view("iso", false);
    else if (this.snapped) this.view(this.snapped, false);
  }
  posedBounds() {
    return [...this.bounds.min.toArray(), ...this.bounds.max.toArray()];
  }
  place(pose: Pose, explode: number, hidden: Set<string>) {
    const { placed, values } = solvePose(this.home, this.joints, pose);
    const moved = this.joints.some(
      (j) => !j.driver && j.kind !== "fixed" && Math.abs(values[j.name] - j.home) > 1e-9,
    );
    const posed =
      moved || explode
        ? this.placements.evaluate(this.pieces, placed, (m) => this.picking.tree(m))
        : undefined;
    const bounds = moved && posed && !posed.isEmpty() ? posed : this.homeBounds;
    if (!this.bounds.equals(bounds) || this.moved !== moved) {
      this.moved = moved;
      this.bounds.copy(bounds);
      this.ground.fit(bounds);
      this.sectionPlane();
      this.onBounds(this.posedBounds(), moved);
    }
    this.exploded = explode;
    for (const p of this.pieces) {
      placed.get(p.name)!.decompose(p.object.position, p.object.quaternion, p.object.scale);
      p.object.visible = !hidden.has(p.name);
    }
    spreadParts(this.pieces, explode, posed ? this.placements : undefined);
    this.focus.updateMatrixWorld(true);
    this.ground.changed();
    this.caps.update(this.flags.section && !this.flags.xray, !!this.flags.box);
    this.highlights.update(this.clip);
    if (this.marked.points.length) this.mark(this.marked.points, this.marked.refs);
    this.invalidate();
    return this.posedBounds();
  }
  private sectionPlane() {
    const flags = this.flags;
    if (!this.bounds.isEmpty()) {
      const point = this.bounds.min.clone().lerp(this.bounds.max, flags.level),
        axis = new V();
      axis[flags.axis] = flags.flip ? 1 : -1;
      this.axisPlane.setFromNormalAndCoplanarPoint(axis, point);
      if (flags.box) this.caps.box.update(this.bounds, flags.box);
    }
  }
  style(flags: Flags) {
    this.flags = flags;
    this.analysis.section(this.clip);
    this.ground.mesh.visible = flags.grid && !!this.pieces.length;
    this.sectionPlane();
    const active = planes(this.clip);
    for (const piece of this.pieces)
      piece.object.traverse((o) => {
        if (o instanceof T.Mesh || o instanceof T.LineSegments || o instanceof T.Points) {
          for (const m of Array.isArray(o.material) ? o.material : [o.material]) {
            const changed =
              (m.clippingPlanes?.length ?? 0) !== active.length ||
              (o instanceof T.Mesh && m.transparent !== flags.xray);
            m.clippingPlanes = active;
            if (o instanceof T.Mesh) {
              m.transparent = flags.xray;
              m.opacity = flags.xray ? 0.32 : 1;
              m.depthWrite = !flags.xray;
            }
            if (changed) m.needsUpdate = true;
          }
          if (o instanceof T.LineSegments) o.visible = !piece.mesh || flags.edges;
        }
      });
    this.ghost.traverse((o) => {
      if (o instanceof T.Mesh || o instanceof T.LineSegments) {
        for (const material of Array.isArray(o.material) ? o.material : [o.material]) {
          material.clippingPlanes = active;
          material.needsUpdate = true;
        }
      }
    });
    this.caps.update(flags.section && !flags.xray, !!flags.box);
    this.references.clip(this.clip);
    this.highlights.update(this.clip);
    this.clipMarkers();
    this.invalidate();
  }
  clearComparison() {
    this.comparison.clear();
    this.comparisonFaces.clear();
    this.comparisonHighlight = undefined;
    dispose(this.ghost);
    this.ghost.clear();
    this.focus.visible = true;
    this.marker.visible = true;
    this.analysis.group.visible = true;
    this.sectionLoops.visible = true;
    this.ghost.visible = true;
    this.caps.update(this.flags.section && !this.flags.xray, !!this.flags.box);
    this.recolor();
  }
  highlightChanges(added: string[] = [], changed: string[] = []) {
    this.recentChanges.clear();
    for (const name of added) this.recentChanges.set(name, 3);
    for (const name of changed) this.recentChanges.set(name, 4);
    this.recolor();
  }
  async reference(id: string, index: Index, glb: ArrayBuffer, signal?: AbortSignal): Promise<void> {
    if (this.disposed) return;
    const installed = await this.references.load(
      id,
      index.origin_mm,
      async () => (await new GLTFLoader().parseAsync(glb, "")).scene,
      signal,
    );
    if (installed) this.view("fit");
  }
  showReference(id: string, visible: boolean) {
    this.references.show(id, visible);
    this.invalidate();
  }
  removeReference(id: string) {
    this.references.remove(id);
    this.invalidate();
  }
  clearReferences() {
    this.references.clear();
    this.invalidate();
  }
  async compare(index: Index, glb: ArrayBuffer, added: string[], modified: string[], signal: AbortSignal) {
    const asset = await new GLTFLoader().parseAsync(glb, "");
    if (signal.aborted || this.disposed) {
      dispose(asset.scene);
      return;
    }
    this.clearComparison();
    const root = asset.scene.children[0];
    const pieces: Piece[] = [];
    for (const obj of [...root.children]) {
      obj.position.add(new V(...index.origin_mm));
      obj.updateMatrix();
      const piece: Piece = {
        name: "",
        object: obj,
        offset: new V(),
        homeInverse: obj.matrix.clone().invert(),
        faces: [],
        edges: [],
        vertices: [],
      };
      pieces.push(piece);
      obj.traverse((o) => {
        if (o instanceof T.Mesh) {
          piece.mesh = o;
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
    // The comparison mesh is never a source of picks for the active revision.
    for (const face of records<Face>(index.faces)) {
      const piece = pieces[face.prim];
      if (piece?.mesh && face.count > 0) this.comparisonFaces.set(face.name, { piece, face });
    }
    for (const name of added) this.comparison.set(name, 3);
    for (const name of modified) this.comparison.set(name, 4);
    this.recolor();
    this.style(this.flags);
    this.view("fit");
  }
  compareMode(mode: "both" | "before" | "after") {
    const highlight = this.comparisonHighlight;
    if (highlight && Array.isArray(highlight.material)) {
      highlight.material[1].dispose();
      highlight.material = highlight.material[0];
      highlight.geometry.clearGroups();
      this.comparisonHighlight = undefined;
    }
    this.focus.visible = mode !== "before";
    this.sectionLoops.visible = this.focus.visible;
    this.marker.visible = this.focus.visible;
    this.analysis.group.visible = this.focus.visible;
    this.ghost.visible = mode !== "after";
    this.caps.update(this.flags.section && !this.flags.xray, !!this.flags.box);
    this.highlights.update(this.clip);
    this.ghost.traverse((o) => {
      if (o instanceof T.Mesh) o.material.opacity = mode === "before" ? 0.85 : 0.23;
    });
    this.invalidate();
  }
  focusRemovedFace(ref: string): boolean {
    const row = this.comparisonFaces.get(ref);
    if (!row?.piece.mesh) return false;
    const { piece, face } = row;
    const mesh = row.piece.mesh;
    mesh.updateWorldMatrix(true, false);
    const location = locateFace(piece, face, 0);
    if (location.bounds.isEmpty()) return false;
    // Clear the active revision's pick via the ordinary draft guard. An old
    // surface may have the same triangle number as an unrelated current face.
    this.onPick();
    if (this.selected || this.marked.points.length) return false;
    this.hover();
    this.compareMode("before");
    const geometry = mesh.geometry;
    const total = geometry.index?.count ?? geometry.getAttribute("position").count;
    const first = face.start * 3,
      end = first + face.count * 3;
    geometry.clearGroups();
    if (first) geometry.addGroup(0, first, 0);
    if (end < total) geometry.addGroup(end, total - end, 0);
    // Both layers are transparent. Draw the reviewed surface last so even
    // the opposite wall of a thin part cannot paint over the highlight.
    geometry.addGroup(first, end - first, 1);
    const highlight = new T.MeshBasicMaterial({
      color: 0xd12649,
      side: T.DoubleSide,
      transparent: true,
      depthWrite: false,
      clippingPlanes: planes(this.clip),
    });
    mesh.material = [Array.isArray(mesh.material) ? mesh.material[0] : mesh.material, highlight];
    this.comparisonHighlight = mesh;
    this.frameFace(location);
    return true;
  }
  private recolor() {
    this.highlights.select(this.selected, this.hovered);
    this.highlights.update(this.clip);
    for (const p of this.pieces) {
      if (!p.mesh) continue;
      const g = p.mesh.geometry;
      g.clearGroups();
      let offset = 0;
      const total = g.index?.count ?? g.attributes.position.count;
      if (p.name && (p.name === this.selected || p.name === this.hovered)) {
        g.addGroup(0, total, p.name === this.selected ? 2 : 1);
        continue;
      }
      // Hover and select only affect the corresponding indexed ranges. A
      // comparison can span many faces and needs their original draw order.
      const colors = this.draftColors.size
        ? this.draftColors
        : this.ghost.children.length
          ? this.comparison
          : this.recentChanges;
      const ranges = colors.size
        ? p.faces
        : [...new Set([this.hovered, this.selected])]
            .map((name) => (name ? this.faces.get(name) : undefined))
            .flatMap((row) => (row?.piece === p ? [row.face] : []))
            .sort((a, b) => a.start - b.start);
      for (const row of ranges) {
        const color =
          row.name === this.selected ? 2 : row.name === this.hovered ? 1 : (colors.get(row.name) ?? 0);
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
    this.labels.hover(name);
    if (this.hovered !== name) {
      this.hovered = name;
      this.onHover(name);
      this.recolor();
    }
  }
  private hit(e: MouseEvent) {
    if (!this.focus.visible) return;
    const rect = this.canvas.getBoundingClientRect();
    const screen = new T.Vector2(
      (2 * (e.clientX - rect.left)) / rect.width - 1,
      1 - (2 * (e.clientY - rect.top)) / rect.height,
    );
    this.camera.updateMatrixWorld();
    this.pickRay.setFromCamera(screen, this.camera);
    const clip = this.clip;
    let best: { piece: Piece; surface: SurfaceHit } | undefined;
    for (const piece of this.pieces) {
      if (!piece.object.visible || !piece.mesh) continue;
      const surface = hitMesh(
        piece.mesh,
        this.pickRay.ray,
        clip,
        this.caps.group.visible,
        this.picking.tree(piece.mesh),
      );
      if (surface && (!best || surface.distance < best.surface.distance)) best = { piece, surface };
    }
    return best;
  }
  pick(e: PointerEvent): Selection | undefined {
    if (!this.focus.visible) return;
    const best = this.hit(e);
    const filter =
      e.altKey && this.indexKind === "asm"
        ? "part"
        : this.pickFilter === "face" && ["sketch", "flat", "pointcloud"].includes(this.indexKind)
          ? "auto"
          : this.pickFilter;
    if (filter === "auto" || filter === "edge" || filter === "vertex") {
      const rect = this.canvas.getBoundingClientRect();
      const screen = new T.Vector2(
        (2 * (e.clientX - rect.left)) / rect.width - 1,
        1 - (2 * (e.clientY - rect.top)) / rect.height,
      );
      const detail = detailPick(
        filter,
        this.pieces.filter((p) => p.object.visible),
        this.camera,
        this.pickRay,
        screen,
        rect.width,
        rect.height,
        this.clip,
        this.flags.xray ? Infinity : (best?.surface.distance ?? Infinity),
        this.exploded,
      );
      if (detail || filter !== "auto") return detail;
    }
    if (!best) return;
    const {
      piece,
      surface: { index, point, normal },
    } = best;
    point.addScaledVector(piece.offset, -this.exploded);
    if (filter === "part" && piece.name)
      return { kind: "part", ref: piece.name, at_mm: point.toArray(), normal: normal.toArray() };
    const face = triangleAt(piece.faces, index);
    if (face) return faceDetails(face, point, normal);
    return { kind: "point", ref: "", at_mm: point.toArray(), normal: normal.toArray() };
  }

  private faceLocation(ref: string) {
    const row = this.faces.get(ref);
    if (!row?.piece.mesh || !row.piece.object.visible || !this.focus.visible) return;
    row.piece.mesh.updateWorldMatrix(true, false);
    return locateFace(row.piece, row.face, this.exploded);
  }

  selectFace(ref: string): Selection | undefined {
    const location = this.faceLocation(ref);
    if (!location) return;
    this.select(ref);
    this.onPick(location.selection);
    return location.selection;
  }

  // Center the point as a new orbit pivot. Keep the current scale and orientation.
  flyTo(point: Vec, ref?: string | null) {
    if (!point.every(Number.isFinite)) return;
    const target = displayPoint(this.parts, this.exploded, point, ref);
    if (!target) return;
    this.manualOrbit();
    void this.ctl.moveTo(...target.toArray(), !matchMedia("(prefers-reduced-motion: reduce)").matches);
    this.invalidate();
  }

  focusFace(ref: string): boolean {
    const face = this.faceLocation(ref);
    if (!face) return false;
    this.frameFace(face);
    return true;
  }

  fitSelection(selected: Selection): boolean {
    const ref = selected.ref ?? "";
    if (selected.kind === "face") return this.focusFace(ref);
    if (selected.kind === "part") {
      const piece = this.parts.get(ref);
      if (!piece?.object.visible || !this.focus.visible) return false;
      this.view("fit", true, piece);
      return true;
    }
    if (!selected.at_mm?.every(Number.isFinite)) return false;
    this.flyTo(selected.at_mm, ref);
    return true;
  }

  clearDistance() {
    if (this.marked.points.length === 2 || (this.marked.points.length && !this.marked.refs.length))
      this.mark([]);
  }
  showDistance(a: Vec, b: Vec) {
    // Keep both reported endpoints in frame, even when looking directly along
    // the dimension. The world coordinates do not depend on display tessellation.
    const first = new V(...a),
      second = new V(...b);
    const segment = second.clone().sub(first);
    const dir = this.camera.getWorldDirection(new V()).negate();
    if (segment.lengthSq() > 1e-18) {
      segment.normalize();
      if (Math.abs(dir.dot(segment)) > 0.94) {
        dir.set(1, -1, 0.85);
        dir.addScaledVector(segment, -segment.dot(dir));
        if (dir.lengthSq() < 1e-6) dir.crossVectors(z, segment);
        dir.normalize();
      }
    }
    if (Math.abs(dir.dot(z)) > 0.99999) dir.set(0, -0.0001, Math.sign(dir.z)).normalize();
    const box = this.bounds.clone().expandByPoint(first).expandByPoint(second);
    const radius = Math.max(0.001, box.getSize(new V()).length() * 0.5);
    const half = (radius * 1.14) / Math.min(1, this.perspective.aspect);
    const center = box.getCenter(new V());
    const eye = center.clone().addScaledVector(dir, half / Math.tan(Math.PI / 12) + radius);
    const smooth = !matchMedia("(prefers-reduced-motion: reduce)").matches;
    this.manualOrbit();
    this.mark([a, b]);
    void this.ctl.setLookAt(...eye.toArray(), ...center.toArray(), smooth);
    if (this.camera === this.ortho) void this.ctl.zoomTo(50 / half, smooth);
    this.invalidate();
  }
  private frameFace(face: ReturnType<typeof locateFace>) {
    const center = face.bounds.getCenter(new V());
    const dir =
      face.selection.type === "plane" ? face.normal : this.camera.getWorldDirection(new V()).negate();
    if (Math.abs(dir.dot(z)) > 0.999999) dir.set(0, -0.0001, Math.sign(dir.z)).normalize();
    const radius = Math.max(
      face.bounds.getSize(new V()).length() / 2,
      this.bounds.getSize(new V()).length() * 0.012,
    );
    const half = (radius * 1.35) / Math.min(1, this.perspective.aspect);
    const eye = center.clone().addScaledVector(dir, half / Math.tan(Math.PI / 12) + radius);
    this.manualOrbit();
    const smooth = !matchMedia("(prefers-reduced-motion: reduce)").matches;
    void this.ctl.setLookAt(...eye.toArray(), ...center.toArray(), smooth);
    if (this.camera === this.ortho) void this.ctl.zoomTo(50 / Math.max(0.0001, half), smooth);
    this.invalidate();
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
  draftFace(name: string, hash: string) {
    if (this.faces.has(name)) return name;
    const ref = name + "@" + hash.slice(0, 8);
    return this.faces.has(ref) ? ref : undefined;
  }
  private colorDraft(report: DraftMap) {
    for (const [name, low, high] of report.data.faces) {
      const ref = this.draftFace(name, report.hash);
      if (ref) this.draftColors.set(ref, 5 + draftBand(low, high, Number(report.options.min_draft_deg)));
    }
  }
  map(report?: Mapped, through = true, layer = 0) {
    const previous = this.draftColors.size;
    this.draftColors.clear();
    if (report && report.mode !== "draft") this.analysis.show(report, through, layer);
    else {
      this.analysis.clear();
      if (report) this.colorDraft(report);
    }
    if (previous || this.draftColors.size) this.recolor();
    else this.invalidate();
  }
  solverField(plot?: FieldPlot, through = true) {
    this.fieldShown = !!plot;
    if (plot) this.analysis.field(plot, through);
    else this.analysis.clear();
    this.peak =
      plot && plot.max > plot.min
        ? {
            kind: "peak",
            id: "field-peak",
            label: "P",
            at_mm: plot.at,
            title:
              ({
                stress: "Von Mises stress · node ",
                displacement: "Displacement · node ",
                temperature: "Temperature · node ",
                mode: "Relative motion · node ",
                integration: "Von Mises stress · integration point ",
              })[plot.quantity] + plot.peak,
          }
        : undefined;
    this.pins(this.ordinaryPins);
  }
  pins(rows: Pin[]) {
    this.ordinaryPins = rows;
    // A governing stress finding need not coincide with a displacement peak.
    // Never let its pin stand in for the quantity the person is reading.
    const allowed = this.fieldShown ? rows.filter((pin) => pin.kind === "note") : rows;
    this.labels.setPins(this.peak ? [this.peak, ...allowed] : allowed);
    this.invalidate();
  }
  private clipMarkers() {
    const active = planes(this.clip);
    this.marker.traverse((node) => {
      if (node instanceof T.Mesh || node instanceof T.Line) {
        const material = node.material;
        if ((material.clippingPlanes?.length ?? 0) !== active.length) material.needsUpdate = true;
        material.clippingPlanes = active;
      }
    });
  }
  mark(points: Vec[], refs: string[] = []) {
    this.marked = { points, refs };
    const displayed = points.flatMap((point, i) => {
      const position = displayPoint(this.parts, this.exploded, point, refs[i]);
      return position ? [position.toArray()] : [];
    });
    this.labels.mark(points, displayed);
    dispose(this.marker);
    this.marker.clear();
    const r = this.bounds.getSize(new V()).length() * 0.009;
    for (const p of displayed) {
      const dot = new T.Mesh(
        new T.SphereGeometry(r || 0.1, 16, 12),
        new T.MeshBasicMaterial({ color: 0xf26924, depthTest: false, depthWrite: false, transparent: true }),
      );
      dot.position.fromArray(p);
      dot.renderOrder = 10;
      this.marker.add(dot);
    }
    if (displayed.length === 2) {
      const line = new T.Line(
        new T.BufferGeometry().setFromPoints(displayed.map((p) => new V(...p))),
        new T.LineBasicMaterial({ color: 0xd85418, depthTest: false, depthWrite: false, transparent: true }),
      );
      line.renderOrder = 9;
      this.marker.add(line);
    }
    this.clipMarkers();
    this.invalidate();
  }
  cameraState() {
    return {
      eye_mm: this.camera.position.toArray() as Vec,
      target_mm: this.ctl.getTarget(new V(), false).toArray() as Vec,
      up: [0, 0, 1] as Vec,
      ortho: this.camera === this.ortho,
      fov_deg: 30,
      zoom: this.camera.zoom,
    };
  }
  restoreCamera(state: ReturnType<Stage["cameraState"]>) {
    if (!this.pieces.length || this.lost || this.disposed) return;
    this.manualOrbit();
    if ((this.camera === this.ortho) !== state.ortho) this.projection();
    void this.ctl.setLookAt(...state.eye_mm, ...state.target_mm, false);
    void this.ctl.zoomTo(state.ortho ? state.zoom : 1, false);
    this.ctl.update(0);
    this.invalidate();
  }
  // The WebGL buffer is cleared after presentation. Render and copy it in the same task.
  // Never capture the surrounding page, resize the live stage or move the camera.
  private snapshot(width = this.canvas.width, height = this.canvas.height): HTMLCanvasElement | undefined {
    const source = this.canvas;
    if (this.disposed || this.lost || !source.width || !source.height || !this.pieces.length) return;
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
    if (!visible) this.references.group.traverseVisible(check);
    if (!visible) return;
    const gl = this.renderer.getContext();
    if (!gl || gl.isContextLost() || !gl.drawingBufferWidth || !gl.drawingBufferHeight) return;
    const output = document.createElement("canvas");
    output.width = width;
    output.height = height;
    // Both PNG paths read the composed image back immediately. Prefer the
    // same readback surface for every capture so the gradient does not switch
    // dithering paths when the browser is busy. The live WebGL canvas is unchanged.
    const ctx = output.getContext("2d", { alpha: false, willReadFrequently: true });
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
    this.drawModel();
    if (gl.isContextLost()) return;
    ctx.drawImage(source, (width - w) / 2, (height - h) / 2, w, h);
    return output;
  }
  async png(): Promise<Blob | undefined> {
    try {
      // Orbit can temporarily lower the drawing buffer resolution. Restore it
      // before sizing the PNG so an immediate export still has full detail.
      if (!this.lost && !this.disposed && this.renderer.getPixelRatio() !== this.nativeRatio) {
        this.restoreAt = 0;
        this.renderer.setPixelRatio(this.nativeRatio);
        this.invalidate();
      }
      const image = this.snapshot();
      if (!image) return;
      return await new Promise<Blob | undefined>((resolve) =>
        image.toBlob(
          (blob) => resolve(blob?.type === "image/png" && blob.size ? blob : undefined),
          "image/png",
        ),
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
  view(name: string | Vec, animate = true, only?: Piece) {
    if (!this.pieces.length) return;
    const dir =
      name === "fit"
        ? this.camera.position.clone().sub(this.ctl.getTarget(new V()))
        : new V(...(typeof name === "string" ? directions[name] : name));
    if (Math.hypot(dir.x, dir.y) < 1e-9) dir.set(0, -0.0001, Math.sign(dir.z) || 1);
    dir.normalize();
    this.snapped = only ? undefined : dir.toArray();
    const right = new V().crossVectors(z, dir).normalize(),
      up = new V().crossVectors(dir, right);
    const box = new T.Box3();
    this.focus.updateMatrixWorld(true);
    if (this.focus.visible)
      for (const p of this.pieces)
        if (p.object.visible && (!only || p === only)) box.expandByObject(p.object);
    if (!only && this.ghost.visible && this.ghost.children.length) box.expandByObject(this.ghost);
    if (!only)
      for (const group of this.references.group.children) if (group.visible) box.expandByObject(group);
    if (box.isEmpty()) return;
    // A reference can be much larger or far from the active model.
    const far = Math.max(
      1000,
      this.bounds.getSize(new V()).length() * 2000,
      box.getSize(new V()).length() * 200,
    );
    if (far !== this.perspective.far) {
      this.ortho.far = this.perspective.far = far;
      this.ortho.near = -far;
      this.perspective.updateProjectionMatrix();
      this.ortho.updateProjectionMatrix();
    }
    const center = box.getCenter(new V()),
      v = new V();
    const w = Math.max(1, this.wrap.clientWidth),
      h = Math.max(1, this.wrap.clientHeight);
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
    if (!only)
      this.references.group.traverseVisible((o) => {
        if (o instanceof T.Mesh || o instanceof T.Points || o instanceof T.LineSegments) sources.push(o);
      });
    if (!only && this.ghost.visible && this.ghost.children.length) {
      this.ghost.traverse((o) => {
        if (!(o instanceof T.Mesh)) return;
        sources.push(o);
      });
    }
    for (const piece of this.pieces) {
      if (!this.focus.visible || !piece.object.visible || (only && piece !== only)) continue;
      piece.object.traverseVisible((o) => {
        if (
          !(o instanceof T.Mesh || o instanceof T.Points || o instanceof T.LineSegments) ||
          (piece.mesh && o !== piece.mesh)
        )
          return;
        sources.push(o);
      });
    }
    centerSilhouette(sources, center, right, up, dir, this.camera === this.ortho ? Infinity : distance);
    const eye = center.clone().addScaledVector(dir, distance);
    const smooth = animate && !matchMedia("(prefers-reduced-motion: reduce)").matches;
    void this.ctl.setLookAt(...eye.toArray(), ...center.toArray(), smooth);
    if (this.camera === this.ortho) void this.ctl.zoomTo(50 / Math.max(0.0001, half), smooth);
    this.invalidate();
  }
  dispose() {
    this.disposed = true;
    this.revisions.select("");
    this.request++;
    cancelAnimationFrame(this.frame);
    this.observer.disconnect();
    this.theme.disconnect();
    this.ambient.dispose();
    this.ground.dispose();
    this.canvas.removeEventListener("webglcontextlost", this.contextLost);
    this.canvas.removeEventListener("webglcontextrestored", this.contextRestored);
    this.canvas.removeAttribute("aria-disabled");
    this.canvas.removeEventListener("pointerdown", this.panMode, true);
    this.picking.reset();
    this.caps.dispose();
    this.analysis.clear();
    this.highlights.reset();
    this.references.clear();
    this.labels.dispose();
    this.ctl.dispose();
    dispose(this.scene);
    this.renderer.dispose();
  }
}
