import * as T from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { loadView, records, type Face } from "../api/client";
import { triangleAt } from "../viewport/motion";
import { dispose } from "../viewport/references";
import { rounded, type Checked, type Pin, type PlateItem } from "./layout";

type Asset = { root: T.Object3D; pieces: Map<string, Piece> };
type Piece = { geometry: T.BufferGeometry; lines?: T.BufferGeometry; offset: T.Matrix4; faces: Face[] };
type Item = { group: T.Group; piece: Piece; solid: T.Mesh<T.BufferGeometry, T.MeshStandardMaterial> };
type Drag = { id: string; pointer: number; start: T.Vector3; before: T.Matrix4; origin: [number, number] };
type Listeners = {
  select: (id: string) => void;
  move: (id: string, xy: [number, number]) => void;
  hover: (message: string) => void;
  lay: (id: string, face: string) => void;
  error: (message: string) => void;
};
const palette = [0x3e9a98, 0xe29b50, 0x6799cf, 0xae83d2, 0x91ae54, 0xc77988];

function frame(x0: number, y0: number, x1: number, y1: number, z: number) {
  return [
    new T.Vector3(x0, y0, z),
    new T.Vector3(x1, y0, z),
    new T.Vector3(x1, y1, z),
    new T.Vector3(x0, y1, z),
    new T.Vector3(x0, y0, z),
  ];
}

async function parse(source: Pin, signal: AbortSignal): Promise<Asset> {
  const { index, glb } = await loadView({ model: source.model, v: source.v }, signal);
  if (index.hash !== source.expected) throw Error("Source revision changed. Reopen this plate.");
  const asset = await new GLTFLoader().parseAsync(glb, "");
  if (signal.aborted) {
    dispose(asset.scene);
    throw new DOMException("Closed", "AbortError");
  }
  const parts = records<{ name: string }>(index.parts);
  const faces = records<Face>(index.faces);
  const pieces = new Map<string, Piece>();
  for (const [i, obj] of asset.scene.children[0].children.entries()) {
    const name = parts[i]?.name ?? "";
    let geometry: T.BufferGeometry | undefined, lines: T.BufferGeometry | undefined;
    obj.traverse((child) => {
      if (child instanceof T.Mesh) geometry = child.geometry;
      if (child instanceof T.LineSegments) lines = child.geometry;
    });
    if (!geometry) continue;
    const localFaces = faces
      .filter((f) => f.prim === i)
      .map((f) => ({ ...f, name: name ? f.name.slice(name.length + 1) : f.name }));
    // Assembly buffers are part-local. Standalone buffers were shifted by the display origin.
    const offset = new T.Matrix4();
    if (!name) offset.makeTranslation(...index.origin_mm);
    pieces.set(name, { geometry, lines, faces: localFaces, offset });
  }
  return { root: asset.scene, pieces };
}

export class PlateScene {
  private readonly renderer: T.WebGLRenderer;
  private readonly scene = new T.Scene();
  private readonly camera = new T.OrthographicCamera(-1, 1, 1, -1, 0.01, 10000);
  private readonly controls: OrbitControls;
  private readonly observer: ResizeObserver;
  private readonly bed = new T.Group();
  private readonly pieces = new Map<string, Item>();
  private readonly assets = new Map<string, Promise<Asset>>();
  private readonly abort = new AbortController();
  private readonly ray = new T.Raycaster();
  private readonly plane = new T.Plane(new T.Vector3(0, 0, 1), 0);
  private geometry?: Checked;
  private active = "";
  private step = 0;
  private drag?: Drag;
  private previewFrame = 0;
  private mode: "top" | "3D" = "top";
  private dark = false;
  private sizeKey = "";
  laying = false;
  locked = false;
  constructor(
    private canvas: HTMLCanvasElement,
    private events: Listeners,
  ) {
    this.renderer = new T.WebGLRenderer({ canvas, alpha: true, antialias: true });
    this.renderer.setPixelRatio(Math.min(2, window.devicePixelRatio));
    this.camera.up.set(0, 0, 1);
    this.camera.position.set(0, -0.0001, 500);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.enableDamping = false;
    this.controls.screenSpacePanning = true;
    this.controls.zoomToCursor = true;
    this.controls.addEventListener("change", this.paint);
    this.scene.add(this.bed);
    const main = new T.DirectionalLight(0xfffcf8, 2.1);
    main.position.set(-80, -100, 180);
    const rim = new T.DirectionalLight(0xd0e1ff, 1.3);
    rim.position.set(120, 50, 45);
    this.scene.add(main, rim, new T.HemisphereLight(0xf8fdff, 0xa6b6cc, 1.65));
    this.observer = new ResizeObserver(this.resize);
    this.observer.observe(canvas);
    this.resize();
    const opts = { capture: true, signal: this.abort.signal };
    canvas.addEventListener("pointerdown", this.down, opts);
    canvas.addEventListener("pointermove", this.move, opts);
    canvas.addEventListener("pointerup", this.up, opts);
    canvas.addEventListener("pointercancel", this.cancelDrag, opts);
    canvas.addEventListener("lostpointercapture", this.cancelDrag, opts);
    canvas.addEventListener("webglcontextrestored", this.paint, opts);
    canvas.addEventListener(
      "webglcontextlost",
      (event) => {
        event.preventDefault();
        this.cancelDrag();
      },
      opts,
    );
  }
  private paint = () => {
    if (this.abort.signal.aborted || this.previewFrame) return;
    this.previewFrame = requestAnimationFrame(() => {
      this.previewFrame = 0;
      this.renderer.render(this.scene, this.camera);
    });
  };
  private resize = () => {
    const w = Math.max(this.canvas.clientWidth, 1),
      h = Math.max(this.canvas.clientHeight, 1);
    this.renderer.setSize(w, h, false);
    this.camera.left = -w / 2;
    this.camera.right = w / 2;
    this.camera.top = h / 2;
    this.camera.bottom = -h / 2;
    if (this.geometry) this.fit();
    else this.camera.updateProjectionMatrix();
    this.paint();
  };
  private grid(layout: Checked, dark: boolean) {
    dispose(this.bed);
    this.bed.clear();
    const [w, d] = layout.bed_mm;
    const plate = new T.Mesh(
      new T.BoxGeometry(w, d, Math.min(w, d) * 0.012),
      new T.MeshStandardMaterial({
        color: dark ? 0x283241 : 0xe5eaf2,
        roughness: 0.83,
        metalness: 0.1,
      }),
    );
    plate.position.set(w / 2, d / 2, -Math.min(w, d) * 0.006 - 0.04);
    this.bed.add(plate);
    const base = Math.max(w, d);
    const unit = base <= 500 ? 10 : 10 ** Math.ceil(Math.log10(base / 50));
    for (const major of [false, true]) {
      const points: T.Vector3[] = [];
      for (let i = 1; i * unit < w; i++)
        if ((i % 5 === 0) === major)
          points.push(new T.Vector3(i * unit, 0, -0.02), new T.Vector3(i * unit, d, -0.02));
      for (let i = 1; i * unit < d; i++)
        if ((i % 5 === 0) === major)
          points.push(new T.Vector3(0, i * unit, -0.02), new T.Vector3(w, i * unit, -0.02));
      const grid = new T.LineSegments(
        new T.BufferGeometry().setFromPoints(points),
        new T.LineBasicMaterial({
          color: dark ? 0xc1d4ef : 0x5b789d,
          transparent: true,
          opacity: major ? 0.38 : 0.16,
        }),
      );
      this.bed.add(grid);
    }
    const edge = layout.edge_mm;
    const margin = new T.Line(
      new T.BufferGeometry().setFromPoints(frame(edge, edge, w - edge, d - edge, -0.01)),
      new T.LineDashedMaterial({
        color: dark ? 0xabc6eb : 0x5c7093,
        dashSize: base * 0.012,
        gapSize: base * 0.009,
        transparent: true,
        opacity: 0.85,
      }),
    );
    margin.computeLineDistances();
    const outline = new T.Line(
      new T.BufferGeometry().setFromPoints(frame(0, 0, w, d, 0)),
      new T.LineBasicMaterial({ color: dark ? 0x9caec2 : 0x7087aa }),
    );
    this.bed.add(outline, margin);
    for (const [x, y, color] of [
      [1, 0, 0xd54751],
      [0, 1, 0x0e986c],
    ]) {
      const len = Math.min(w, d) * 0.11;
      this.bed.add(
        new T.ArrowHelper(new T.Vector3(x, y, 0), new T.Vector3(0, 0, 0.03), len, color, len * 0.2, len * 0.12),
      );
    }
  }
  view(mode: "top" | "3D") {
    this.mode = mode;
    this.fit();
  }
  fit(selectedOnly = false) {
    const layout = this.geometry;
    if (!layout) return;
    const [x, y] = layout.bed_mm;
    const box = new T.Box3(new T.Vector3(0, 0, 0), new T.Vector3(x, y, 0));
    if (selectedOnly && layout.items[this.active]) box.makeEmpty();
    for (const [id, p] of Object.entries(layout.items)) {
      if (selectedOnly && id !== this.active) continue;
      box.expandByPoint(new T.Vector3(...p.min_mm));
      box.expandByPoint(new T.Vector3(...p.max_mm));
    }
    const span = box.getSize(new T.Vector3());
    const target = box.getCenter(new T.Vector3());
    const extent = Math.max(1, span.length(), x, y);
    const top = this.mode === "top";
    this.camera.near = 0.01;
    this.camera.far = extent * 20;
    this.controls.target.copy(target);
    const direction = top ? new T.Vector3(0, -1e-7, 1) : new T.Vector3(0.82, -1.02, 1.08);
    this.camera.position.copy(target).addScaledVector(direction.normalize(), extent * 3);
    this.camera.lookAt(target);
    const width = top ? span.x : 0.79 * (span.x + span.y);
    const height = top ? span.y : 0.53 * (span.x + span.y) + 0.8 * span.z;
    const zoom =
      Math.min(
        this.canvas.clientWidth / Math.max(0.1, width),
        Math.max(1, this.canvas.clientHeight - 60) / Math.max(0.1, height),
      ) * 0.86;
    this.controls.maxZoom = Math.max(zoom * 50, 200);
    this.controls.minZoom = zoom / 20;
    this.controls.enableRotate = !top;
    this.controls.mouseButtons.LEFT = top ? T.MOUSE.PAN : T.MOUSE.ROTATE;
    this.camera.zoom = zoom;
    this.camera.updateProjectionMatrix();
    this.controls.update();
    this.paint();
  }
  zoom(factor: number) {
    this.camera.zoom = T.MathUtils.clamp(this.camera.zoom * factor, this.controls.minZoom, this.controls.maxZoom);
    this.camera.updateProjectionMatrix();
    this.paint();
  }
  private remove(id: string) {
    const old = this.pieces.get(id);
    if (!old) return;
    old.group.removeFromParent();
    old.group.traverse((obj) => {
      if (obj instanceof T.Mesh || obj instanceof T.LineSegments) obj.material.dispose();
    });
    this.pieces.delete(id);
  }
  private tint() {
    let i = 0;
    const issues = new Set(this.geometry?.issues.flatMap((issue) => issue.parts));
    for (const [id, { solid }] of this.pieces) {
      const selected = id === this.active;
      solid.material.color.setHex(issues.has(id) ? 0xd45549 : selected ? 0x6563e8 : palette[i % palette.length]);
      solid.material.emissive.setHex(selected ? 0x191635 : 0x000000);
      i++;
    }
    this.paint();
  }
  select(id: string) {
    this.active = id;
    this.tint();
  }
  faces(id: string) {
    return (
      this.pieces
        .get(id)
        ?.piece.faces.filter((f) => f.type === "plane")
        .sort((a, b) => b.area_mm2 - a.area_mm2) ?? []
    );
  }
  async show(items: PlateItem[], layout: Checked, dark: boolean) {
    const ticket = ++this.step;
    const current = () => !this.abort.signal.aborted && this.step === ticket;
    const needed = new Set(items.map((item) => item.source.expected));
    const loaded = new Map<string, Asset>();
    for (const { source } of items) {
      if (loaded.has(source.expected)) continue;
      let entry = this.assets.get(source.expected);
      if (!entry) {
        entry = parse(source, this.abort.signal);
        this.assets.set(source.expected, entry);
        entry.catch(() => this.assets.delete(source.expected));
      }
      const asset = await entry;
      if (!current()) return;
      loaded.set(source.expected, asset);
    }
    const prepared = items.map((row) => {
      const piece = loaded.get(row.source.expected)?.pieces.get(row.part ?? "");
      if (!piece) throw Error("No 3D geometry for " + row.id + ".");
      return { id: row.id, piece };
    });
    const fit = !this.geometry || layout.bed_mm.join() !== this.geometry.bed_mm.join();
    this.cancelDrag();
    this.geometry = layout;
    this.dark = dark;
    const key = layout.bed_mm.join() + "/" + layout.edge_mm + "/" + this.dark;
    if (key !== this.sizeKey) {
      this.grid(layout, this.dark);
      this.sizeKey = key;
    }
    for (const [id, old] of this.pieces)
      if (!prepared.some((item) => item.id === id && item.piece === old.piece)) this.remove(id);
    for (const { id, piece } of prepared) {
      if (!this.pieces.has(id)) {
        const material = new T.MeshStandardMaterial({
          roughness: 0.7,
          metalness: 0.06,
          side: T.DoubleSide,
          polygonOffset: true,
          polygonOffsetFactor: 1,
          polygonOffsetUnits: 1,
        });
        const solid = new T.Mesh(piece.geometry, material);
        const group = new T.Group();
        group.matrixAutoUpdate = false;
        solid.name = id;
        group.add(solid);
        if (piece.lines)
          group.add(
            new T.LineSegments(
              piece.lines,
              new T.LineBasicMaterial({ color: 0x243450, transparent: true, opacity: 0.7 }),
            ),
          );
        this.pieces.set(id, { group, piece, solid });
        this.scene.add(group);
      }
      const { group } = this.pieces.get(id)!;
      group.matrix.set(...(layout.items[id].matrix.flat() as Parameters<T.Matrix4["set"]>)).multiply(piece.offset);
      group.matrixWorldNeedsUpdate = true;
    }
    for (const [digest, asset] of this.assets)
      if (!needed.has(digest)) {
        this.assets.delete(digest);
        void asset.then(
          (a) => dispose(a.root),
          () => {},
        );
      }
    if (fit) this.fit();
    this.tint();
  }
  private point(e: PointerEvent) {
    const rect = this.canvas.getBoundingClientRect();
    this.camera.updateMatrixWorld();
    this.ray.setFromCamera(
      new T.Vector2(
        (2 * (e.clientX - rect.left)) / rect.width - 1,
        1 - (2 * (e.clientY - rect.top)) / rect.height,
      ),
      this.camera,
    );
    return this.ray.ray.intersectPlane(this.plane, new T.Vector3());
  }
  private down = (e: PointerEvent) => {
    if (e.button !== 0 || this.drag || this.locked || !this.geometry) return;
    const at = this.point(e);
    this.scene.updateMatrixWorld(true);
    const hit = this.ray.intersectObjects(
      Array.from(this.pieces.values(), (p) => p.solid),
      false,
    )[0];
    if (!hit) return;
    e.stopImmediatePropagation();
    const id = hit.object.name;
    this.events.select(id);
    const { group, piece } = this.pieces.get(id)!;
    if (this.laying) {
      const face = triangleAt(piece.faces, hit.faceIndex ?? -1);
      if (face && face.type !== "cyl" && face.type !== "sphere" && face.type !== "cone")
        this.events.lay(id, face.name);
      else this.events.error("Choose a flat outside face.");
      return;
    }
    if (!at || Math.abs(this.ray.ray.direction.z) < 0.05) {
      this.events.hover("Use Top to drag parts in the bed plane.");
      return;
    }
    this.canvas.setPointerCapture(e.pointerId);
    this.controls.enabled = false;
    this.drag = {
      id,
      pointer: e.pointerId,
      start: at,
      before: group.matrix.clone(),
      origin: this.geometry.items[id].at_mm,
    };
    this.canvas.style.cursor = "grabbing";
  };
  private move = (e: PointerEvent) => {
    const d = this.drag;
    if (!d || d.pointer !== e.pointerId) return;
    e.stopImmediatePropagation();
    const point = this.point(e);
    if (!point) return;
    const group = this.pieces.get(d.id)!.group;
    const delta = point.sub(d.start);
    group.matrix.copy(d.before);
    group.matrix.elements[12] += delta.x;
    group.matrix.elements[13] += delta.y;
    group.matrixWorldNeedsUpdate = true;
    this.events.hover(
      "X " + (d.origin[0] + delta.x).toFixed(2) + "   Y " + (d.origin[1] + delta.y).toFixed(2) + " mm",
    );
    this.paint();
  };
  private up = (e: PointerEvent) => {
    const d = this.drag;
    if (!d || d.pointer !== e.pointerId) return;
    e.stopImmediatePropagation();
    const delta = this.point(e)?.sub(d.start);
    if (delta && delta.lengthSq() > 1e-8) {
      // Leave the part at the drop point while the engine checks the new position.
      this.move(e);
      this.endDrag(false);
      this.events.move(d.id, [rounded(d.origin[0] + delta.x), rounded(d.origin[1] + delta.y)]);
    } else this.cancelDrag();
  };
  private cancelDrag = () => this.endDrag(true);
  private endDrag(restore: boolean) {
    const d = this.drag;
    if (!d) return;
    this.drag = undefined;
    const group = this.pieces.get(d.id)?.group;
    if (restore && group) {
      group.matrix.copy(d.before);
      group.matrixWorldNeedsUpdate = true;
    }
    if (this.canvas.hasPointerCapture(d.pointer)) this.canvas.releasePointerCapture(d.pointer);
    this.canvas.style.cursor = "";
    this.controls.enabled = true;
    this.events.hover("");
    this.paint();
  }
  close() {
    this.abort.abort();
    this.observer.disconnect();
    this.controls.dispose();
    if (this.previewFrame) cancelAnimationFrame(this.previewFrame);
    for (const id of this.pieces.keys()) this.remove(id);
    for (const asset of this.assets.values())
      void asset.then(
        (a) => dispose(a.root),
        () => {},
      );
    this.assets.clear();
    dispose(this.bed);
    this.renderer.dispose();
  }
}
