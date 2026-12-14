// The 3D view: three.js r187 WebGLRenderer, render on demand,
// camera-controls for orbit / pan / zoom and animated views, one mesh per named face, per-face tint uniforms,
// named edges as fat lines, an adaptive grid, a baked contact shadow, a clipping section with stencil caps,
// x-ray, compare ghosts and the AI change glow. Units are mm, Z up; the GLB root node (metres, Y up) is ignored.

import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { LineSegments2 } from "three/addons/lines/LineSegments2.js";
import { LineSegmentsGeometry } from "three/addons/lines/LineSegmentsGeometry.js";
import { LineMaterial } from "three/addons/lines/LineMaterial.js";
import CameraControls from "camera-controls";
import { splitTop } from "./labels.js";
import { projectedCenter } from "./framing.js";

CameraControls.install({ THREE });

const V3 = THREE.Vector3;
const Z_UP = new V3(0, 0, 1);

// --- loading -------------------------------------------------------------------------------------------------------
const loader = new GLTFLoader();
const cache = new Map();

export function loadModel(name, v) {
  const key = `${name}@v${v}`;
  if (!cache.has(key)) cache.set(key, fetchModel(name, v, key));
  return cache.get(key);
}

async function fetchModel(name, v, key) {
  const [buf, side] = await Promise.all([
    fetch(`assets/${name}_v${v}.glb`).then((r) => { if (!r.ok) throw new Error(`${r.status} ${r.url}`); return r.arrayBuffer(); }),
    fetch(`assets/${name}_v${v}.json`).then((r) => { if (!r.ok) throw new Error(`${r.status} ${r.url}`); return r.json(); }),
  ]);
  const gltf = await loader.parseAsync(buf, "");
  const json = gltf.parser.json;
  const cols = side.faces.cols;
  const props = new Map(side.faces.rows.map((row) => {
    const o = {};
    cols.forEach((c, i) => { o[c] = row[i]; });
    return [o.name, o];
  }));
  const faces = new Map();
  gltf.scene.traverse((o) => {
    if (!o.isMesh) return;
    // GLTFLoader sanitises node names ("hole.wall[0]" -> "holewall0"); the exact stable name is the glTF mesh name.
    const assoc = gltf.parser.associations.get(o);
    const exact = assoc && assoc.meshes !== undefined ? json.meshes[assoc.meshes].name : o.name;
    const p = props.get(exact) || { name: exact, type: "other", area_mm2: 0, centroid_mm: [0, 0, 0] };
    const g = o.geometry;
    g.computeBoundingBox();
    faces.set(exact, { ...p, name: exact, geometry: g });
  });
  const edges = side.edges.rows.map(([ename, length, pts]) => ({ name: ename, length_mm: length, points: pts, faces: splitTop(ename) }));
  const b = side.bbox_mm;
  return {
    key, name, v, kind: side.kind, sidecar: side, faces, edges,
    bbox: new THREE.Box3(new V3(b[0], b[1], b[2]), new V3(b[3], b[4], b[5])),
    overlay: side.overlay || null, measures: side.measures || [], history: side.history || {},
    volume_mm3: side.volume_mm3, area_mm2: side.area_mm2,
  };
}

// --- helpers ---------------------------------------------------------------------------------------------------------
// Minimum distance between two triangle meshes: vertices of each against triangles of the other (sampled to keep
// a click under about 50 ms).
export function minFaceDistance(ga, gb) {
  const tri = new THREE.Triangle(), p = new V3(), q = new V3();
  const one = (gv, gt) => {
    const pv = gv.attributes.position.array;
    const pt = gt.attributes.position.array, it = gt.index ? gt.index.array : null;
    const nt = it ? it.length / 3 : pt.length / 9;
    const nv = pv.length / 3;
    const vstep = Math.max(1, Math.floor((nv * nt) / 400000));
    let best = Infinity;
    for (let v = 0; v < nv; v += vstep) {
      p.set(pv[3 * v], pv[3 * v + 1], pv[3 * v + 2]);
      for (let t = 0; t < nt; t++) {
        const i0 = it ? it[3 * t] : 3 * t, i1 = it ? it[3 * t + 1] : 3 * t + 1, i2 = it ? it[3 * t + 2] : 3 * t + 2;
        tri.a.set(pt[3 * i0], pt[3 * i0 + 1], pt[3 * i0 + 2]);
        tri.b.set(pt[3 * i1], pt[3 * i1 + 1], pt[3 * i1 + 2]);
        tri.c.set(pt[3 * i2], pt[3 * i2 + 1], pt[3 * i2 + 2]);
        tri.closestPointToPoint(p, q);
        const d = p.distanceTo(q);
        if (d < best) best = d;
      }
    }
    return best;
  };
  return Math.min(one(ga, gb), one(gb, ga));
}

function cssColor(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888888";
}
function srgbVec(hex) {
  const c = new THREE.Color(hex);
  return new V3(c.r, c.g, c.b); // linear components, as the lit shader works in linear space
}
function rawRGB(hex) {
  const v = parseInt(hex.replace("#", ""), 16);
  return new V3(((v >> 16) & 255) / 255, ((v >> 8) & 255) / 255, (v & 255) / 255);
}

function segmentsFromPolylines(polys) {
  const arr = [];
  for (const pts of polys) {
    for (let i = 0; i + 1 < pts.length; i++) arr.push(...pts[i], ...pts[i + 1]);
  }
  return arr;
}

function lineObject(positions, { color, width = 1.5, opacity = 1, dashed = false, depthTest = true, dash = 1.2, gap = 0.8, order = 3 }) {
  const g = new LineSegmentsGeometry();
  g.setPositions(positions);
  const m = new LineMaterial({
    color, linewidth: width, transparent: opacity < 1, opacity, dashed, dashSize: dash, gapSize: gap,
    depthTest, depthWrite: false, worldUnits: false,
  });
  const l = new LineSegments2(g, m);
  if (dashed) l.computeLineDistances();
  l.renderOrder = order;
  return l;
}

// Face material: standard PBR plus per-face uniforms for state tints (hover, selection, AI glow, compare), a
// fade towards the background, and up to 4 finding regions painted per fragment inside their extent boxes.
function faceMaterial(color) {
  const m = new THREE.MeshStandardMaterial({
    color, roughness: 0.6, metalness: 0.1, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1,
  });
  const u = {
    uTint: { value: new THREE.Vector4(0, 0, 0, 0) },
    uFade: { value: new THREE.Vector4(0, 0, 0, 0) },
    uBoxN: { value: 0 },
    uBoxMin: { value: [new V3(), new V3(), new V3(), new V3()] },
    uBoxMax: { value: [new V3(), new V3(), new V3(), new V3()] },
    uBoxCol: { value: [new THREE.Vector4(), new THREE.Vector4(), new THREE.Vector4(), new THREE.Vector4()] },
  };
  m.userData.u = u;
  m.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, u);
    shader.vertexShader = shader.vertexShader
      .replace("#include <common>", "#include <common>\nvarying vec3 vPosMM;")
      .replace("#include <begin_vertex>", "#include <begin_vertex>\nvPosMM = position;");
    shader.fragmentShader = shader.fragmentShader
      .replace("#include <common>", `#include <common>
varying vec3 vPosMM;
uniform vec4 uTint; uniform vec4 uFade; uniform int uBoxN;
uniform vec3 uBoxMin[4]; uniform vec3 uBoxMax[4]; uniform vec4 uBoxCol[4];`)
      .replace("#include <color_fragment>", `#include <color_fragment>
for (int i = 0; i < 4; i++) {
  if (i >= uBoxN) break;
  vec3 d = max(uBoxMin[i] - vPosMM, vPosMM - uBoxMax[i]);
  float o = max(max(d.x, d.y), d.z);
  float w = 1.0 - smoothstep(0.0, 0.45, o);
  diffuseColor.rgb = mix(diffuseColor.rgb, uBoxCol[i].rgb, uBoxCol[i].a * w);
}
diffuseColor.rgb = mix(diffuseColor.rgb, uTint.rgb, uTint.a);
diffuseColor.rgb = mix(diffuseColor.rgb, uFade.rgb, uFade.a);`);
  };
  m.customProgramCacheKey = () => "cfa-face-1";
  return m;
}

const GRID_VS = `varying vec3 vW;
void main() { vec4 w = modelMatrix * vec4(position, 1.0); vW = w.xyz; gl_Position = projectionMatrix * viewMatrix * w; }`;
const GRID_FS = `uniform vec3 uMinor; uniform vec3 uMajor; uniform float uStep; uniform float uFade; uniform vec2 uCenter; uniform float uOpacity;
varying vec3 vW;
float grid(vec2 p, float s, float w) {
  vec2 q = p / s; vec2 fw = fwidth(q);
  vec2 g = abs(fract(q - 0.5) - 0.5) / max(fw, vec2(1e-5));
  float l = min(g.x, g.y);
  float dens = 1.0 - smoothstep(0.18, 0.45, max(fw.x, fw.y));
  return (1.0 - min(l / w, 1.0)) * dens;
}
void main() {
  float minor = grid(vW.xy, uStep, 1.0);
  float major = grid(vW.xy, uStep * 10.0, 1.25);
  float d = length(vW.xy - uCenter);
  float fade = 1.0 - smoothstep(uFade * 0.25, uFade, d);
  float a = max(minor * 0.6, major) * fade * uOpacity;
  if (a < 0.004) discard;
  gl_FragColor = vec4(mix(uMinor, uMajor, step(minor * 0.6, major)), a);
}`;

// --- the engine ------------------------------------------------------------------------------------------------------
export class Viewport {
  constructor(canvas, wrap) {
    this.canvas = canvas;
    this.wrap = wrap;
    this.listeners = {};
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, stencil: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.NeutralToneMapping;
    this.renderer.toneMappingExposure = 1.0;
    this.renderer.localClippingEnabled = true;
    this.renderer.setClearColor(0x000000, 0);

    this.scene = new THREE.Scene();
    const pmrem = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    this.scene.environmentIntensity = 0.8;
    pmrem.dispose();

    this.persp = new THREE.PerspectiveCamera(30, 1, 0.5, 20000);
    this.ortho = new THREE.OrthographicCamera(-50, 50, 50, -50, -20000, 20000);
    for (const c of [this.persp, this.ortho]) {
      c.up.set(0, 0, 1);
      c.position.set(80, -110, 80);
      // key light fixed to the camera's upper left
      const key = new THREE.DirectionalLight(0xffffff, 1.35);
      key.position.set(-1, 1.1, 0.6);
      const tgt = new THREE.Object3D();
      tgt.position.set(0, 0, -1);
      c.add(key, tgt);
      key.target = tgt;
      this.scene.add(c);
    }
    this.camera = this.persp;
    this.controls = {
      persp: this.makeControls(this.persp),
      ortho: this.makeControls(this.ortho),
    };
    this.controls.ortho.enabled = false;
    this.ctl = this.controls.persp;

    this.root = new THREE.Group();
    this.scene.add(this.root);
    this.decor = new THREE.Group();
    this.scene.add(this.decor);
    this.overlays = new THREE.Group();
    this.scene.add(this.overlays);

    this.views = new WeakMap(); // ModelView -> render objects
    this.current = null; // render objects of the shown model
    this.base = null; // compare base render objects
    this.flags = { edges: true, grid: true, xray: false, boxes: true };
    this.state = { hover: null, selection: [], findings: null, compare: null, ghostExcept: null, glow: new Map(), measures: null, blink: false };
    this.section = null;
    this.raycaster = new THREE.Raycaster();
    this.needs = true;
    this.anims = new Set();
    this.lastFrame = performance.now();
    this.size = { w: 1, h: 1 };
    this.theme = {};
    this.readTheme();
    this.makeGrid();
    this.bindPointer();
    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(wrap);
    this.resize();
    const loop = () => {
      requestAnimationFrame(loop);
      const now = performance.now();
      const dt = Math.min(0.1, (now - this.lastFrame) / 1000);
      this.lastFrame = now;
      const moved = this.ctl.update(dt);
      for (const a of this.anims) if (a(now) === false) this.anims.delete(a);
      if (moved || this.needs || this.anims.size) this.render();
    };
    loop();
  }

  makeControls(cam) {
    const c = new CameraControls(cam, this.canvas);
    const A = CameraControls.ACTION;
    c.dollyToCursor = true;
    c.smoothTime = 0.12;
    c.draggingSmoothTime = 0.05;
    c.minDistance = 2;
    c.maxDistance = 6000;
    c.minZoom = 0.05;
    c.maxZoom = 400;
    c.mouseButtons.left = A.ROTATE;
    c.mouseButtons.middle = A.TRUCK;
    c.mouseButtons.right = A.TRUCK;
    c.mouseButtons.wheel = cam.isOrthographicCamera ? A.ZOOM : A.DOLLY;
    c.touches.one = A.TOUCH_ROTATE;
    c.touches.two = cam.isOrthographicCamera ? A.TOUCH_ZOOM_TRUCK : A.TOUCH_DOLLY_TRUCK;
    c.addEventListener("update", () => { this.emit("camera"); });
    c.addEventListener("controlstart", () => { this.userMoving = true; this.emit("controlstart"); });
    c.addEventListener("controlend", () => { this.userMoving = false; this.emit("controlend"); });
    return c;
  }

  on(ev, fn) { (this.listeners[ev] ||= new Set()).add(fn); return () => this.listeners[ev].delete(fn); }
  emit(ev, data) { for (const fn of this.listeners[ev] || []) fn(data); }
  invalidate() { this.needs = true; }

  readTheme() {
    const t = this.theme;
    for (const k of ["part", "edge", "cap", "m-select", "m-ai", "m-fail", "m-warn", "m-info", "m-added", "accent", "ai", "grid-major", "grid-minor", "canvas-bottom", "text-3"]) {
      t[k] = cssColor(`--${k}`);
    }
    t.shadow = parseFloat(cssColor("--shadow-opacity")) || 0.35;
    t.dark = document.documentElement.getAttribute("data-theme") === "dark";
  }

  setTheme() {
    this.readTheme();
    const t = this.theme;
    if (this.gridMat) {
      this.gridMat.uniforms.uMinor.value.copy(rawRGB(t["grid-minor"]));
      this.gridMat.uniforms.uMajor.value.copy(rawRGB(t["grid-major"]));
    }
    for (const ro of [this.current, this.base]) if (ro) this.restyle(ro);
    if (this.current) this.bakeShadow(this.current);
    if (this.capMat) this.capMat.color.set(t.cap);
    this.applyStates();
  }

  restyle(ro) {
    for (const f of ro.faces.values()) f.mat.color.set(this.theme.part);
    ro.edgeLines.material.color.set(this.theme.edge);
    if (ro.hiddenEdges) ro.hiddenEdges.material.color.set(this.theme.edge);
  }

  // --- size and render -------------------------------------------------------------------------------------------
  resize() {
    const r = this.wrap.getBoundingClientRect();
    const w = Math.max(1, Math.round(r.width)), h = Math.max(1, Math.round(r.height));
    this.size = { w, h };
    this.renderer.setSize(w, h, false);
    this.persp.aspect = w / h;
    this.persp.updateProjectionMatrix();
    const fh = 100;
    this.ortho.left = (-fh * w / h) / 2;
    this.ortho.right = (fh * w / h) / 2;
    this.ortho.top = fh / 2;
    this.ortho.bottom = -fh / 2;
    this.ortho.updateProjectionMatrix();
    this.scene.traverse((o) => { if (o.material && o.material.isLineMaterial) o.material.resolution.set(w, h); });
    this.invalidate();
  }

  render() {
    this.needs = false;
    this.renderer.render(this.scene, this.camera);
    this.emit("render");
  }

  // --- grid and shadow --------------------------------------------------------------------------------------------
  makeGrid() {
    this.gridMat = new THREE.ShaderMaterial({
      vertexShader: GRID_VS, fragmentShader: GRID_FS, transparent: true, depthWrite: false,
      uniforms: {
        uMinor: { value: rawRGB(this.theme["grid-minor"]) }, uMajor: { value: rawRGB(this.theme["grid-major"]) },
        uStep: { value: 1 }, uFade: { value: 300 }, uCenter: { value: new THREE.Vector2() }, uOpacity: { value: 1 },
      },
    });
    this.grid = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), this.gridMat);
    this.grid.renderOrder = -2;
    this.decor.add(this.grid);
    this.shadowMat = new THREE.MeshBasicMaterial({ transparent: true, depthWrite: false, color: 0x000000 });
    this.shadow = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), this.shadowMat);
    this.shadow.renderOrder = -1;
    this.shadow.visible = false;
    this.decor.add(this.shadow);
  }

  fitDecor(view) {
    const b = view.bbox;
    const size = new V3();
    b.getSize(size);
    const diag = size.length();
    const span = Math.max(size.x, size.y, 1);
    const major = 10 ** Math.floor(Math.log10(span / 5));
    this.gridStep = major;
    const fade = 3 * diag;
    const c = new V3();
    b.getCenter(c);
    this.grid.scale.set(fade * 2.2, fade * 2.2, 1);
    this.grid.position.set(c.x, c.y, b.min.z - 0.02);
    this.gridMat.uniforms.uStep.value = major / 10;
    this.gridMat.uniforms.uFade.value = fade;
    this.gridMat.uniforms.uCenter.value.set(c.x, c.y);
    this.emit("grid", major);
  }

  bakeShadow(ro) {
    const view = ro.view;
    const b = view.bbox;
    const size = new V3();
    b.getSize(size);
    const R = Math.max(size.x, size.y) * 0.5 + size.length() * 0.18;
    const c = new V3();
    b.getCenter(c);
    const N = 256;
    const cv = document.createElement("canvas");
    cv.width = cv.height = N;
    const g = cv.getContext("2d");
    const k = N / (2 * R);
    const toPx = (x, y) => [(x - (c.x - R)) * k, (c.y + R - y) * k];
    const height = Math.max(size.z, 1e-3);
    const pass = (blurPx, gain, maxLift) => {
      g.filter = `blur(${blurPx}px)`;
      for (const f of ro.faces.values()) {
        const pos = f.geo.attributes.position.array;
        const idx = f.geo.index ? f.geo.index.array : null;
        const nt = idx ? idx.length / 3 : pos.length / 9;
        for (let t = 0; t < nt; t++) {
          const ia = idx ? idx[3 * t] : 3 * t, ib = idx ? idx[3 * t + 1] : 3 * t + 1, ic = idx ? idx[3 * t + 2] : 3 * t + 2;
          const zmin = Math.min(pos[3 * ia + 2], pos[3 * ib + 2], pos[3 * ic + 2]) - b.min.z;
          if (zmin > maxLift * height) continue;
          const alpha = (1 - zmin / height) * gain;
          g.fillStyle = `rgba(0,0,0,${alpha.toFixed(3)})`;
          g.beginPath();
          g.moveTo(...toPx(pos[3 * ia], pos[3 * ia + 1]));
          g.lineTo(...toPx(pos[3 * ib], pos[3 * ib + 1]));
          g.lineTo(...toPx(pos[3 * ic], pos[3 * ic + 1]));
          g.closePath();
          g.fill();
        }
      }
    };
    pass(N * 0.06, 0.55, 1.0);
    pass(N * 0.015, 0.9, 0.35);
    if (this.shadowMat.alphaMap) this.shadowMat.alphaMap.dispose();
    // canvas alpha -> alphaMap via a luminance copy
    const out = document.createElement("canvas");
    out.width = out.height = N;
    const o = out.getContext("2d");
    const src = g.getImageData(0, 0, N, N);
    const dst = o.createImageData(N, N);
    for (let i = 0; i < src.data.length; i += 4) {
      const a = src.data[i + 3];
      dst.data[i] = dst.data[i + 1] = dst.data[i + 2] = a;
      dst.data[i + 3] = 255;
    }
    o.putImageData(dst, 0, 0);
    const am = new THREE.CanvasTexture(out);
    this.shadowMat.alphaMap = am;
    this.shadowMat.opacity = this.theme.shadow;
    this.shadowMat.needsUpdate = true;
    this.shadow.scale.set(2 * R, 2 * R, 1);
    this.shadow.position.set(c.x, c.y, b.min.z - 0.01);
    this.shadow.visible = this.flags.grid;
  }

  // --- model render objects ---------------------------------------------------------------------------------------
  build(view) {
    if (this.views.has(view)) return this.views.get(view);
    const group = new THREE.Group();
    group.name = view.key;
    const faces = new Map();
    for (const [name, f] of view.faces) {
      const mat = faceMaterial(this.theme.part);
      const mesh = new THREE.Mesh(f.geometry, mat);
      mesh.name = name;
      mesh.userData.face = name;
      mesh.renderOrder = 2;
      group.add(mesh);
      faces.set(name, { name, mesh, mat, geo: f.geometry, props: f });
    }
    const edgeLines = lineObject(segmentsFromPolylines(view.edges.map((e) => e.points)), {
      color: this.theme.edge, width: 1.5, opacity: 0.85,
    });
    edgeLines.material.resolution.set(this.size.w, this.size.h);
    group.add(edgeLines);
    const ro = { view, group, faces, edgeLines, hiddenEdges: null, depthPre: null, stencil: null, boundary: new Map() };
    this.views.set(view, ro);
    return ro;
  }

  boundaryOf(ro, names) {
    const set = new Set(names);
    const polys = ro.view.edges.filter((e) => e.faces.some((f) => set.has(f))).map((e) => e.points);
    return segmentsFromPolylines(polys);
  }

  // base edges that are gone or moved in the target (same name and length = unchanged)
  ghostEdges(base, target) {
    const t = new Map(target.view.edges.map((e) => [e.name, e]));
    return base.view.edges.filter((e) => {
      const o = t.get(e.name);
      if (!o) return true;
      if (Math.abs(o.length_mm - e.length_mm) > 0.01) return true;
      const a = o.points[0], b = e.points[0];
      return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]) > 0.01;
    }).map((e) => e.points);
  }

  // Show a model view. mode: "first" (fade in and fit), "swap" (200 ms crossfade, camera kept), "instant".
  show(view, { mode = "swap", glow = [] } = {}) {
    const ro = this.build(view);
    const old = this.current;
    if (old === ro) return;
    if (ro === this.base) { this.base = null; this.state.compare = null; }
    this.resetRo(ro);
    this.current = ro;
    this.root.add(ro.group);
    this.fitDecor(view);
    this.bakeShadow(ro);
    this.applyFlags();
    if (this.section) this.applySection();
    if (mode === "first") {
      if (old) this.root.remove(old.group);
      this.fade(ro, 0, 1, this.instant ? 0 : 260);
      this.view("iso", { animate: false, distanceScale: 1.25 });
      this.view("iso", { animate: true });
    } else if (mode === "swap" && old) {
      this.fade(old, 1, 0, this.instant ? 0 : 200, () => { if (this.current !== old && this.base !== old) this.root.remove(old.group); this.setOpacity(old, 1); });
      this.fade(ro, 0, 1, this.instant ? 0 : 200);
    } else {
      if (old && this.base !== old) this.root.remove(old.group);
      this.setOpacity(ro, 1);
    }
    if (glow && (glow.length || Object.keys(glow).length)) this.glow(glow);
    this.applyStates();
    this.invalidate();
  }

  // Opacity of a shown model = crossfade alpha x x-ray (35 %) x ghosting (22 %, "ghost the rest").
  applyOpacity(ro) {
    const x = this.flags.xray;
    const a = ro.alpha === undefined ? 1 : ro.alpha;
    for (const f of ro.faces.values()) {
      const op = a * (x ? 0.35 : 1) * (f.ghosted ? 0.3 : 1);
      f.mat.opacity = op;
      f.mat.transparent = op < 0.999;
      f.mat.depthWrite = op >= 0.999;
    }
    ro.edgeLines.material.opacity = 0.85 * a;
    ro.edgeLines.material.transparent = true;
  }

  setOpacity(ro, a) { ro.alpha = a; this.applyOpacity(ro); }

  fade(ro, from, to, ms, done) {
    const t0 = performance.now();
    this.setOpacity(ro, from);
    const step = (now) => {
      const k = ms <= 0 ? 1 : Math.min(1, (now - t0) / ms);
      const e = 1 - (1 - k) * (1 - k);
      this.setOpacity(ro, from + (to - from) * e);
      if (k >= 1) { this.setOpacity(ro, to); if (done) done(); return false; }
      return true;
    };
    this.anims.add(step);
  }

  // --- face states ---------------------------------------------------------------------------------------------------
  setHover(h) { this.state.hover = h; this.applyStates(); }
  setSelection(sel) { this.state.selection = sel; this.applyStates(); }
  setFindings(list) { this.state.findings = list; this.applyStates(); }
  setGhostExcept(names) { this.state.ghostExcept = names ? new Set(names) : null; this.applyStates(); }
  setCompare(base, diff) {
    const next = base ? this.build(base) : null;
    if (this.base && this.base !== next) {
      this.resetRo(this.base);
      if (this.base !== this.current) this.root.remove(this.base.group);
      this.base = null;
    }
    this.state.compare = base ? diff : null;
    this.state.blink = false;
    if (next) {
      this.base = next;
      this.root.add(next.group);
      next.group.visible = true;
    }
    this.applyStates();
  }

  // undo the ghost styling of a former compare base
  resetRo(ro) {
    for (const f of ro.faces.values()) {
      f.mesh.visible = true;
      f.mat.polygonOffsetFactor = 1;
      f.mat.polygonOffsetUnits = 1;
      f.mat.userData.u.uTint.value.set(0, 0, 0, 0);
    }
    ro.edgeLines.visible = this.flags.edges;
    ro.group.visible = true;
    this.setOpacity(ro, 1);
  }
  setBlink(on) { this.state.blink = on; this.applyStates(); }

  // names: array, or {name: weight} (trimmed faces glow at a lower weight)
  glow(names, hold = 1500) {
    const t0 = performance.now();
    const w = Array.isArray(names) ? Object.fromEntries(names.map((n) => [n, 1])) : names;
    names = Object.keys(w);
    for (const n of names) this.state.glow.set(n, w[n]);
    const step = (now) => {
      const t = now - t0;
      let a = 1;
      if (t > hold) a = Math.max(0, 1 - Math.ceil((t - hold) / 100) / 6); // fade 600 ms in 6 steps
      for (const n of names) this.state.glow.set(n, a * w[n]);
      this.applyStates();
      if (a <= 0) { for (const n of names) this.state.glow.delete(n); this.applyStates(); return false; }
      return true;
    };
    this.anims.add(step);
  }

  applyStates() {
    const ro = this.current;
    if (!ro) return;
    const T = this.theme;
    const sel = new Set(this.state.selection.filter((s) => s.kind === "face").map((s) => s.ref));
    const hov = this.state.hover && this.state.hover.kind === "face" ? this.state.hover.ref : null;
    const cmp = this.state.compare;
    const fade = rawRGB(T["canvas-bottom"]);
    const tint = (f, hex, a) => {
      const c = srgbVec(hex);
      f.mat.userData.u.uTint.value.set(c.x, c.y, c.z, a);
    };
    const finds = !cmp && this.state.findings ? this.state.findings : [];
    for (const f of ro.faces.values()) {
      const u = f.mat.userData.u;
      u.uTint.value.set(0, 0, 0, 0);
      u.uFade.value.set(0, 0, 0, 0);
      u.uBoxN.value = 0;
      f.ghosted = false;
      if (cmp && !this.state.blink) {
        const mod = cmp.modified.find((m) => m.name === f.name);
        if (cmp.added.includes(f.name)) tint(f, T["m-added"], 0.55);
        else if (mod) tint(f, T["m-warn"], mod.kind === "trimmed" ? 0.12 : 0.55);
        else {
          const lin = new THREE.Color().setRGB(fade.x, fade.y, fade.z, THREE.SRGBColorSpace);
          u.uFade.value.set(lin.r, lin.g, lin.b, 0.4);
        }
      }
      let k = 0;
      for (const fd of finds) {
        if (k >= 4 || !fd.faces.includes(f.name)) continue;
        const e = fd.extent_mm;
        const pad = 0.05;
        u.uBoxMin.value[k].set(e[0] - pad, e[1] - pad, e[2] - pad);
        u.uBoxMax.value[k].set(e[3] + pad, e[4] + pad, e[5] + pad);
        const c = srgbVec(T[fd.sev === "fail" ? "m-fail" : fd.sev === "warn" ? "m-warn" : "m-info"]);
        u.uBoxCol.value[k].set(c.x, c.y, c.z, 0.55);
        k++;
      }
      u.uBoxN.value = k;
      const g = this.state.glow.get(f.name);
      if (g) tint(f, T["m-ai"], 0.6 * g);
      if (hov === f.name && !sel.has(f.name)) tint(f, T["m-select"], 0.2);
      if (sel.has(f.name)) tint(f, T["m-select"], 0.45);
      if (this.state.ghostExcept && !this.state.ghostExcept.has(f.name)) f.ghosted = true;
    }
    this.applyOpacity(ro);
    // compare base: a ghost of the old surfaces. Every base face is drawn translucent and pushed behind the target
    // (polygon offset), so surfaces that did not move hide under the new ones and only moved or removed ones show.
    if (this.base && cmp) {
      for (const f of this.base.faces.values()) {
        const u = f.mat.userData.u;
        u.uBoxN.value = 0;
        u.uFade.value.set(0, 0, 0, 0);
        f.mesh.visible = true;
        if (this.state.blink) {
          u.uTint.value.set(0, 0, 0, 0);
          f.mat.opacity = 1; f.mat.transparent = false; f.mat.depthWrite = true;
          f.mat.polygonOffsetFactor = 1; f.mat.polygonOffsetUnits = 1;
        } else {
          tint(f, T["m-fail"], 0.8);
          f.mat.opacity = 0.22; f.mat.transparent = true; f.mat.depthWrite = false;
          f.mat.polygonOffsetFactor = 4; f.mat.polygonOffsetUnits = 12;
        }
      }
      this.base.edgeLines.visible = this.state.blink;
      ro.group.visible = !this.state.blink;
      this.setLines("ghost", this.state.blink ? null : segmentsFromPolylines(this.ghostEdges(this.base, ro)), {
        color: T["m-fail"], width: 1.75, dashed: true, opacity: 0.95, dash: 1.0, gap: 0.7,
      });
    } else {
      ro.group.visible = true;
      this.setLines("ghost", null);
    }
    // outlines: selection 2.5 px, hover 2 px, AI glow 2 px
    const selEdges = this.state.selection.filter((s) => s.kind === "edge").map((s) => s.ref);
    const selSeg = this.boundaryOf(ro, [...sel]);
    for (const e of ro.view.edges) if (selEdges.includes(e.name)) selSeg.push(...segmentsFromPolylines([e.points]));
    this.setLines("sel", selSeg.length ? selSeg : null, { color: T["m-select"], width: 2.5 });
    let hovSeg = null;
    if (this.state.hover) {
      if (this.state.hover.kind === "face" && !sel.has(this.state.hover.ref)) hovSeg = this.boundaryOf(ro, [this.state.hover.ref]);
      if (this.state.hover.kind === "edge") {
        const e = ro.view.edges.find((x) => x.name === this.state.hover.ref);
        if (e) hovSeg = segmentsFromPolylines([e.points]);
      }
    }
    this.setLines("hover", hovSeg && hovSeg.length ? hovSeg : null, { color: T["m-select"], width: this.state.hover && this.state.hover.kind === "edge" ? 3 : 2 });
    const glowNames = [...this.state.glow.entries()].filter(([, a]) => a > 0.5).map(([n]) => n);
    const ga = glowNames.length ? Math.max(...glowNames.map((n) => this.state.glow.get(n))) : 0;
    this.setLines("glow", glowNames.length ? this.boundaryOf(ro, glowNames) : null, { color: T["m-ai"], width: 2, opacity: Math.max(0.05, ga) });
    // finding extent boxes: dashed, in the severity colour
    for (let i = 0; i < 4; i++) {
      const fd = finds[i];
      if (!fd || !this.flags.boxes) { this.setLines(`box${i}`, null); continue; }
      const e = fd.extent_mm;
      const a = [e[0], e[1], e[2]], b = [e[3], e[4], e[5]];
      const P = (x, y, z) => [x ? b[0] : a[0], y ? b[1] : a[1], z ? b[2] : a[2]];
      const pairs = [[0, 0, 0, 1, 0, 0], [0, 1, 0, 1, 1, 0], [0, 0, 1, 1, 0, 1], [0, 1, 1, 1, 1, 1], [0, 0, 0, 0, 1, 0], [1, 0, 0, 1, 1, 0], [0, 0, 1, 0, 1, 1], [1, 0, 1, 1, 1, 1], [0, 0, 0, 0, 0, 1], [1, 0, 0, 1, 0, 1], [0, 1, 0, 0, 1, 1], [1, 1, 0, 1, 1, 1]];
      const seg = [];
      for (const p of pairs) seg.push(...P(p[0], p[1], p[2]), ...P(p[3], p[4], p[5]));
      const col = T[fd.sev === "fail" ? "m-fail" : fd.sev === "warn" ? "m-warn" : "m-info"];
      this.setLines(`box${i}`, seg, { color: col, width: 1.25, dashed: true, opacity: 0.95, dash: 0.7, gap: 0.5 });
    }
    this.invalidate();
  }

  setLines(key, positions, opts = {}) {
    this.lineObjs ||= {};
    const old = this.lineObjs[key];
    const sig = positions && positions.length
      ? `${positions.length}|${positions[0]}|${positions[1]}|${positions[positions.length - 1]}|${opts.width}|${opts.dashed}|${opts.depthTest}`
      : null;
    if (old && sig && old.userData.sig === sig) {
      old.material.color.set(opts.color);
      old.material.opacity = opts.opacity === undefined ? 1 : opts.opacity;
      old.material.transparent = old.material.opacity < 1;
      old.material.clippingPlanes = this.section && opts.depthTest !== false ? [this.section.plane] : null;
      return;
    }
    if (old) { this.overlays.remove(old); old.geometry.dispose(); old.material.dispose(); delete this.lineObjs[key]; }
    if (!sig) return;
    const l = lineObject(positions, { order: 5, ...opts });
    l.userData.sig = sig;
    l.material.resolution.set(this.size.w, this.size.h);
    if (this.section && opts.depthTest !== false) l.material.clippingPlanes = [this.section.plane];
    this.lineObjs[key] = l;
    this.overlays.add(l);
  }

  // --- flags: edges, grid, x-ray -------------------------------------------------------------------------------------
  setFlag(name, on) { this.flags[name] = on; this.applyFlags(); this.applyStates(); }
  applyFlags() {
    const ro = this.current;
    this.grid.visible = this.flags.grid;
    this.shadow.visible = this.flags.grid && !!ro;
    if (!ro) return;
    ro.edgeLines.visible = this.flags.edges;
    const x = this.flags.xray;
    if (x && !ro.depthPre) {
      ro.depthPre = new THREE.Group();
      const dm = new THREE.MeshBasicMaterial({ colorWrite: false, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
      for (const f of ro.faces.values()) {
        const m = new THREE.Mesh(f.geo, dm);
        m.renderOrder = 0;
        m.raycast = () => {};
        ro.depthPre.add(m);
      }
      ro.hiddenEdges = lineObject(segmentsFromPolylines(ro.view.edges.map((e) => e.points)), {
        color: this.theme.edge, width: 1.25, opacity: 0.3, dashed: true, dash: 1.0, gap: 0.8,
      });
      ro.hiddenEdges.material.depthFunc = THREE.GreaterDepth;
      ro.hiddenEdges.material.resolution.set(this.size.w, this.size.h);
      ro.hiddenEdges.raycast = () => {};
    }
    if (ro.depthPre) {
      if (x) { ro.group.add(ro.depthPre, ro.hiddenEdges); } else { ro.group.remove(ro.depthPre, ro.hiddenEdges); }
    }
    this.applyOpacity(ro);
    this.invalidate();
  }

  // --- section with stencil caps ---------------------------------------------------------------------------------
  // s = {axis: "x"|"y"|"z"|"face", offset_mm, flip, normal?}
  setSection(s) {
    this.section = s ? { ...s } : null;
    this.applySection();
  }

  applySection() {
    const ro = this.current;
    if (this.capGroup) { this.scene.remove(this.capGroup); this.capGroup = null; }
    const clear = (r) => { if (!r) return; for (const f of r.faces.values()) { f.mat.clippingPlanes = null; f.mat.needsUpdate = true; } r.edgeLines.material.clippingPlanes = null; };
    clear(this.current);
    clear(this.base);
    for (const l of Object.values(this.lineObjs || {})) l.material.clippingPlanes = null;
    this.shadow.visible = this.flags.grid && !!ro && !this.section;
    if (!this.section || !ro) { this.setLines("cut", null); this.invalidate(); return; }
    const s = this.section;
    // keep the half away from the usual camera (front looks along +y, right along -x, top along -z)
    let nrm = s.normal ? new V3(...s.normal) : new V3(s.axis === "x" ? -1 : 0, s.axis === "y" ? 1 : 0, s.axis === "z" ? -1 : 0);
    if (s.flip) nrm.negate();
    // keep the side where n . p + c >= 0; the cut sits at offset along the axis (or the face plane)
    const point = s.point ? new V3(...s.point) : new V3(s.axis === "x" ? s.offset_mm : 0, s.axis === "y" ? s.offset_mm : 0, s.axis === "z" ? s.offset_mm : 0);
    if (s.axis === "face" && s.offset_mm) point.addScaledVector(nrm, s.flip ? -s.offset_mm : s.offset_mm); // depth into the part
    const plane = new THREE.Plane().setFromNormalAndCoplanarPoint(nrm, point);
    this.section.plane = plane;
    for (const r of [this.current, this.base]) {
      if (!r) continue;
      for (const f of r.faces.values()) { f.mat.clippingPlanes = [plane]; f.mat.needsUpdate = true; }
      r.edgeLines.material.clippingPlanes = [plane];
    }
    // stencil: back faces +1, front faces -1; the cap draws where the count is not 0 (inside the solid)
    const g = new THREE.Group();
    const base = { depthWrite: false, depthTest: false, colorWrite: false, stencilWrite: true, stencilFunc: THREE.AlwaysStencilFunc, clippingPlanes: [plane] };
    const back = new THREE.MeshBasicMaterial({ ...base, side: THREE.BackSide, stencilFail: THREE.IncrementWrapStencilOp, stencilZFail: THREE.IncrementWrapStencilOp, stencilZPass: THREE.IncrementWrapStencilOp });
    const front = new THREE.MeshBasicMaterial({ ...base, side: THREE.FrontSide, stencilFail: THREE.DecrementWrapStencilOp, stencilZFail: THREE.DecrementWrapStencilOp, stencilZPass: THREE.DecrementWrapStencilOp });
    for (const f of ro.faces.values()) {
      const a = new THREE.Mesh(f.geo, back); a.renderOrder = 1; a.raycast = () => {};
      const b = new THREE.Mesh(f.geo, front); b.renderOrder = 1; b.raycast = () => {};
      g.add(a, b);
    }
    if (!this.hatch) {
      const cv = document.createElement("canvas");
      cv.width = cv.height = 32;
      const g2 = cv.getContext("2d");
      g2.fillStyle = "#ffffff";
      g2.fillRect(0, 0, 32, 32);
      g2.strokeStyle = "rgba(0,0,0,0.28)";
      g2.lineWidth = 2;
      for (const o of [-32, 0, 32]) { g2.beginPath(); g2.moveTo(o, 32); g2.lineTo(o + 32, 0); g2.stroke(); }
      this.hatch = new THREE.CanvasTexture(cv);
      this.hatch.wrapS = this.hatch.wrapT = THREE.RepeatWrapping;
      this.hatch.colorSpace = THREE.SRGBColorSpace;
      this.hatch.anisotropy = 4;
    }
    this.capMat ||= new THREE.MeshStandardMaterial({
      color: this.theme.cap, roughness: 0.75, metalness: 0.05, side: THREE.DoubleSide, map: this.hatch,
      stencilWrite: true, stencilRef: 0, stencilFunc: THREE.NotEqualStencilFunc,
      stencilFail: THREE.ReplaceStencilOp, stencilZFail: THREE.ReplaceStencilOp, stencilZPass: THREE.ReplaceStencilOp,
    });
    this.capMat.color.set(this.theme.cap);
    const size = ro.view.bbox.getSize(new V3()).length() * 3;
    this.hatch.repeat.set(size / 2.5, size / 2.5); // one hatch line every 2.5 mm
    const cap = new THREE.Mesh(new THREE.PlaneGeometry(size, size), this.capMat);
    const cp = plane.coplanarPoint(new V3());
    const bc = ro.view.bbox.getCenter(new V3());
    cp.add(bc.clone().sub(cp).projectOnPlane(nrm));
    cap.position.copy(cp);
    cap.lookAt(cp.clone().sub(nrm));
    cap.renderOrder = 1.5;
    cap.onAfterRender = (r) => r.clearStencil();
    cap.raycast = () => {};
    g.add(cap);
    this.capGroup = g;
    this.scene.add(g);
    // the cut outline: where the plane crosses each face, drawn like an edge
    const seg = [];
    const pa = new V3(), pb = new V3(), pc = new V3();
    for (const f of ro.faces.values()) {
      const pos = f.geo.attributes.position.array, idx = f.geo.index ? f.geo.index.array : null;
      const nt = idx ? idx.length / 3 : pos.length / 9;
      for (let t = 0; t < nt; t++) {
        const ids = idx ? [idx[3 * t], idx[3 * t + 1], idx[3 * t + 2]] : [3 * t, 3 * t + 1, 3 * t + 2];
        const P = [pa, pb, pc].map((v, i) => v.set(pos[3 * ids[i]], pos[3 * ids[i] + 1], pos[3 * ids[i] + 2]));
        const d = P.map((v) => plane.distanceToPoint(v));
        const hits = [];
        for (let i = 0; i < 3; i++) {
          const j = (i + 1) % 3;
          if ((d[i] > 0) !== (d[j] > 0)) {
            const k = d[i] / (d[i] - d[j]);
            hits.push([P[i].x + k * (P[j].x - P[i].x), P[i].y + k * (P[j].y - P[i].y), P[i].z + k * (P[j].z - P[i].z)]);
          }
        }
        if (hits.length === 2) seg.push(...hits[0], ...hits[1]);
      }
    }
    this.setLines("cut", seg.length ? seg : null, { color: this.theme.edge, width: 1.75, opacity: 0.95, depthTest: false });
    for (const [k, l] of Object.entries(this.lineObjs || {})) if (k !== "boxes" && k !== "ghost" && l.material.depthTest) l.material.clippingPlanes = [plane];
    this.invalidate();
  }

  // --- measures as dimension lines -------------------------
  setMeasures(list) {
    this.state.measures = list;
    const seg = [];
    for (const m of list || []) {
      if (!m.from_mm) continue;
      const a = new V3(...m.from_mm), b = new V3(...m.to_mm);
      const off = m.offset_mm ? new V3(...m.offset_mm) : null;
      const a2 = off ? a.clone().add(off) : a, b2 = off ? b.clone().add(off) : b;
      if (off) {
        const ext = off.clone().setLength(off.length() + 1.5);
        seg.push(...a.toArray(), ...a.clone().add(ext).toArray(), ...b.toArray(), ...b.clone().add(ext).toArray());
      }
      seg.push(...a2.toArray(), ...b2.toArray());
      const dir = b2.clone().sub(a2).normalize();
      let tick = new V3().crossVectors(dir, Z_UP);
      if (tick.lengthSq() < 1e-6) tick = new V3(1, 0, 0);
      tick = Math.abs(dir.z) < 0.5 ? new V3(0, 0, 1) : tick.normalize();
      const t = 1.4;
      for (const p of [a2, b2]) {
        const q = p.clone().addScaledVector(tick, t), r = p.clone().addScaledVector(tick, -t);
        seg.push(...q.toArray(), ...r.toArray());
        const d1 = p.clone().addScaledVector(dir, p === a2 ? 1.6 : -1.6);
        seg.push(...p.toArray(), ...d1.clone().addScaledVector(tick, 0.7).toArray(), ...p.toArray(), ...d1.clone().addScaledVector(tick, -0.7).toArray());
      }
    }
    this.setLines("measures", seg.length ? seg : null, { color: this.theme["m-ai"], width: 1.5, depthTest: false, opacity: 0.95 });
    this.invalidate();
  }

  setPointMeasure(points) {
    const seg = points.length === 2 ? [...points[0], ...points[1]] : null;
    this.setLines("pmeasure", seg, { color: this.theme["m-select"], width: 2, depthTest: false });
  }

  // --- camera ---------------------------------------------------------------------------------------------------------
  basisFor(dir) {
    const f = dir.clone().negate().normalize();
    let r = new V3().crossVectors(f, Z_UP);
    if (r.lengthSq() < 1e-8) r = new V3(1, 0, 0);
    r.normalize();
    const u = new V3().crossVectors(r, f).normalize();
    return { f, r, u };
  }

  fitParams(box, dir, margin = 0.8, frame) {
    const { f, r, u } = this.basisFor(dir);
    const c = box.getCenter(new V3());
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity, near = -Infinity;
    for (let i = 0; i < 8; i++) {
      const p = new V3(i & 1 ? box.max.x : box.min.x, i & 2 ? box.max.y : box.min.y, i & 4 ? box.max.z : box.min.z).sub(c);
      const x = p.dot(r), y = p.dot(u), z = -p.dot(f);
      minX = Math.min(minX, x); maxX = Math.max(maxX, x); minY = Math.min(minY, y); maxY = Math.max(maxY, y); near = Math.max(near, z);
    }
    const target = c.clone().addScaledVector(r, (minX + maxX) / 2).addScaledVector(u, (minY + maxY) / 2);
    const halfW = (maxX - minX) / 2 / (frame?.width ?? margin);
    const halfH = (maxY - minY) / 2 / (frame?.height ?? margin);
    const aspect = this.size.w / this.size.h;
    const tv = Math.tan(THREE.MathUtils.degToRad(this.persp.fov / 2));
    // At an off-center target, the nearest corners also spread away from the screen center.
    const spread = frame ? Math.max(frame.x / frame.width, frame.y / frame.height) : 0;
    const dist = Math.max(halfH / tv, halfW / (tv * aspect)) + near * (1 + spread);
    const zoom = 100 / Math.max(2 * halfH, (2 * halfW) / aspect);
    return { target, dist, zoom, tv };
  }

  // Standard views in the toolkit's directions (2.5 rule 7): front looks along +y, right along -x, top along -z.
  static DIRS = {
    front: [0, -1, 0], back: [0, 1, 0], right: [1, 0, 0], left: [-1, 0, 0], top: [0, -1e-4, 1], bottom: [0, -1e-4, -1],
    iso: [1, -1, 0.85],
  };

  view(name, { animate = true, distanceScale = 1, box, frame } = {}) {
    if (!this.current) return;
    if (this.instant) animate = false;
    let dir;
    if (Array.isArray(name)) dir = new V3(...name);
    else if (name === "fit" || name === "fit-all") dir = this.camera.position.clone().sub(this.ctl.getTarget(new V3()));
    else dir = new V3(...Viewport.DIRS[name]);
    dir.normalize();
    const bx = box || this.current.view.bbox;
    const { target, dist, zoom, tv } = this.fitParams(bx, dir, 0.8, frame);
    if (frame) {
      // The box guarantees clearance. Center the actual outline of asymmetric parts inside it.
      const { r, u } = this.basisFor(dir);
      const points = [], p = new V3();
      for (const { geo } of this.current.faces.values()) {
        const pos = geo.attributes.position;
        for (let i = 0; i < pos.count; i++) {
          p.fromBufferAttribute(pos, i).sub(target);
          points.push([p.dot(r), p.dot(u), p.dot(dir)]);
        }
      }
      const ortho = this.camera.isOrthographicCamera;
      const halfHeight = (ortho ? 50 / zoom : dist * tv) * distanceScale;
      const desired = [frame.x * halfHeight * this.persp.aspect, frame.y * halfHeight];
      const [x, y] = projectedCenter(points, ortho ? Infinity : dist * distanceScale, desired);
      target.addScaledVector(r, x).addScaledVector(u, y);
    }
    const eye = target.clone().addScaledVector(dir, dist * distanceScale);
    for (const c of [this.controls.persp, this.controls.ortho]) {
      c.setLookAt(eye.x, eye.y, eye.z, target.x, target.y, target.z, animate && c === this.ctl);
    }
    this.controls.ortho.zoomTo(zoom / distanceScale, animate && this.ctl === this.controls.ortho);
    this.invalidate();
  }

  fitFaces(names, animate = true) {
    const ro = this.current;
    if (!ro) return;
    const box = new THREE.Box3();
    for (const n of names) { const f = ro.faces.get(n); if (f) box.union(f.geo.boundingBox); }
    if (box.isEmpty()) return this.view("fit", { animate });
    const size = box.getSize(new V3());
    const pad = Math.max(size.length() * 0.35, 4);
    box.expandByScalar(pad);
    this.view("fit", { animate, box });
  }

  flyTo(point_mm, extent, dirOverride) {
    const box = extent ? new THREE.Box3(new V3(extent[0], extent[1], extent[2]), new V3(extent[3], extent[4], extent[5])) : new THREE.Box3().setFromCenterAndSize(new V3(...point_mm), new V3(12, 12, 12));
    box.expandByScalar(Math.max(box.getSize(new V3()).length() * 0.3, 4));
    this.view(dirOverride || "fit", { animate: true, box });
  }

  cameraState() {
    const p = this.camera.position, t = this.ctl.getTarget(new V3());
    return { eye_mm: [p.x, p.y, p.z].map((x) => +x.toFixed(2)), target_mm: [t.x, t.y, t.z].map((x) => +x.toFixed(2)), up: [0, 0, 1], ortho: !!this.camera.isOrthographicCamera, fov_deg: 30 };
  }

  setCamera(c) {
    for (const k of [this.controls.persp, this.controls.ortho]) k.setLookAt(...c.eye_mm, ...c.target_mm, k === this.ctl && !this.instant);
  }

  toggleProjection() {
    const from = this.ctl, toOrtho = this.camera === this.persp;
    const t = from.getTarget(new V3()), p = this.camera.position.clone();
    const to = toOrtho ? this.controls.ortho : this.controls.persp;
    from.enabled = false;
    to.enabled = true;
    to.setLookAt(p.x, p.y, p.z, t.x, t.y, t.z, false);
    if (toOrtho) {
      const d = p.distanceTo(t);
      const H = 2 * d * Math.tan(THREE.MathUtils.degToRad(this.persp.fov / 2));
      to.zoomTo(100 / H, false);
    } else {
      const H = 100 / this.ortho.zoom;
      const d = H / (2 * Math.tan(THREE.MathUtils.degToRad(this.persp.fov / 2)));
      const dir = p.clone().sub(t).normalize();
      const e = t.clone().addScaledVector(dir, d);
      to.setLookAt(e.x, e.y, e.z, t.x, t.y, t.z, false);
    }
    this.camera = toOrtho ? this.ortho : this.persp;
    this.ctl = to;
    this.invalidate();
    return toOrtho;
  }

  setShiftPan(on) {
    for (const c of [this.controls.persp, this.controls.ortho]) c.mouseButtons.left = on ? CameraControls.ACTION.TRUCK : CameraControls.ACTION.ROTATE;
  }

  moveTarget(p) { this.ctl.moveTo(p.x, p.y, p.z, true); }

  orbitBy(azDeg, polDeg) { this.ctl.rotate(THREE.MathUtils.degToRad(azDeg), THREE.MathUtils.degToRad(polDeg), true); }

  // camera rotation for the view cube: a 3x3 world-to-view rotation as a 16-element column-major array
  viewRotation() {
    this.camera.updateMatrixWorld();
    return this.camera.matrixWorldInverse.elements.slice();
  }

  // --- picking and projection ---------------------------------------------------------------------------------------
  ndc(x, y) { return new THREE.Vector2((x / this.size.w) * 2 - 1, -(y / this.size.h) * 2 + 1); }

  hitFace(x, y) {
    const ro = this.current;
    if (!ro || !ro.group.visible) return null;
    this.raycaster.setFromCamera(this.ndc(x, y), this.camera);
    const meshes = [...ro.faces.values()].map((f) => f.mesh);
    const hits = this.raycaster.intersectObjects(meshes, false);
    for (const h of hits) {
      if (this.section && this.section.plane.distanceToPoint(h.point) < 0) continue;
      const n = h.face ? h.face.normal.clone() : new V3(0, 0, 1);
      return { kind: "face", ref: h.object.userData.face, point: h.point.clone(), normal: n, distance: h.distance };
    }
    return null;
  }

  hitEdge(x, y, faceHit) {
    const ro = this.current;
    if (!ro || !this.flags.edges) return null;
    let best = null;
    const camPos = this.camera.position;
    const v = new V3();
    for (const e of ro.view.edges) {
      const pts = e.points;
      for (let i = 0; i + 1 < pts.length; i++) {
        const a = this.project(pts[i]), b = this.project(pts[i + 1]);
        if (!a || !b) continue;
        const dx = b.x - a.x, dy = b.y - a.y;
        const L2 = dx * dx + dy * dy || 1e-9;
        let t = ((x - a.x) * dx + (y - a.y) * dy) / L2;
        t = Math.max(0, Math.min(1, t));
        const px = a.x + t * dx, py = a.y + t * dy;
        const d = Math.hypot(x - px, y - py);
        if (d > 4 || (best && d >= best.d)) continue;
        v.set(pts[i][0] + t * (pts[i + 1][0] - pts[i][0]), pts[i][1] + t * (pts[i + 1][1] - pts[i][1]), pts[i][2] + t * (pts[i + 1][2] - pts[i][2]));
        if (this.section && this.section.plane.distanceToPoint(v) < 0) continue;
        const dist = this.camera.isOrthographicCamera ? null : v.distanceTo(camPos);
        if (faceHit && dist !== null && dist > faceHit.distance + 0.6) continue; // hidden behind a face
        best = { kind: "edge", ref: e.name, point: v.clone(), d, edge: e };
      }
    }
    return best;
  }

  pick(x, y, filter = "all") {
    const f = this.hitFace(x, y);
    if (filter !== "faces") {
      const e = this.hitEdge(x, y, f);
      if (e) return e;
    }
    if (filter === "edges") return null;
    return f;
  }

  project(p) {
    const v = Array.isArray(p) ? new V3(p[0], p[1], p[2]) : p.clone();
    v.project(this.camera);
    if (v.z > 1 || v.z < -1) return null;
    return { x: (v.x + 1) / 2 * this.size.w, y: (1 - v.y) / 2 * this.size.h, z: v.z };
  }

  // is the point cut away by the section plane?
  clipped(p) {
    return !!(this.section && this.section.plane && this.section.plane.distanceToPoint(new V3(...p)) < -0.01);
  }

  // is the point hidden behind the model or facing away? (pins and badges dim to 35 %)
  occluded(p, normal) {
    const pt = new V3(...p);
    const cam = this.camera.position;
    if (normal) {
      const toCam = this.camera.isOrthographicCamera ? this.camera.getWorldDirection(new V3()).negate() : cam.clone().sub(pt).normalize();
      if (new V3(...normal).dot(toCam) < -0.05) return true;
    }
    const s = this.project(pt);
    if (!s) return true;
    const h = this.hitFace(s.x, s.y);
    if (!h) return false;
    const d = this.camera.isOrthographicCamera ? null : cam.distanceTo(pt);
    if (d === null) return h.point.distanceTo(pt) > 0.8 && h.point.clone().sub(pt).dot(this.camera.getWorldDirection(new V3())) < 0;
    return h.distance < d - 0.8;
  }

  bindPointer() {
    const el = this.canvas;
    let down = null;
    let raf = 0;
    let last = null;
    el.addEventListener("pointerdown", (e) => {
      down = { x: e.offsetX, y: e.offsetY, t: performance.now(), b: e.button };
      this.pointerDown = true;
      this.emit("pointerdown", e);
    });
    window.addEventListener("pointerup", (e) => {
      this.pointerDown = false;
      if (!down) return;
      const r = el.getBoundingClientRect();
      const x = e.clientX - r.left, y = e.clientY - r.top;
      const moved = Math.hypot(x - down.x, y - down.y);
      const dt = performance.now() - down.t;
      if (moved < 4 && dt < 500 && down.b === 0 && e.target === el) {
        this.emit("click", { x, y, shift: e.shiftKey, ctrl: e.ctrlKey || e.metaKey, alt: e.altKey });
      }
      down = null;
      this.emit("pointerup", e);
    });
    el.addEventListener("dblclick", (e) => this.emit("dblclick", { x: e.offsetX, y: e.offsetY }));
    el.addEventListener("pointermove", (e) => {
      last = { x: e.offsetX, y: e.offsetY, buttons: e.buttons };
      if (raf) return;
      raf = requestAnimationFrame(() => { raf = 0; if (last && !last.buttons) this.emit("move", last); });
    });
    el.addEventListener("pointerleave", () => { last = null; this.emit("leave"); });
    el.addEventListener("contextmenu", (e) => e.preventDefault());
  }

  // --- thumbnails ---------------------------------------------------------------------------------------------------
  snapshotCanvas() { return this.canvas; }
}

// A tiny offscreen renderer for thumbnails (Home cards, Models list, timeline hover).
export class Thumbs {
  constructor() {
    this.canvas = document.createElement("canvas");
    this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, antialias: true, alpha: true, preserveDrawingBuffer: true });
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.NeutralToneMapping;
    this.renderer.setPixelRatio(1);
    this.scene = new THREE.Scene();
    const pmrem = new THREE.PMREMGenerator(this.renderer);
    this.scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    pmrem.dispose();
    this.cam = new THREE.PerspectiveCamera(30, 1.6, 0.5, 20000);
    this.cam.up.set(0, 0, 1);
    const key = new THREE.DirectionalLight(0xffffff, 1.5);
    key.position.set(-1, 1.1, 0.6);
    const tgt = new THREE.Object3D();
    tgt.position.set(0, 0, -1);
    this.cam.add(key, tgt);
    key.target = tgt;
    this.scene.add(this.cam);
    this.cache = new Map();
  }

  async render(view, { w = 320, h = 200, dir = [1, -1, 0.85], highlight = null } = {}) {
    const theme = document.documentElement.getAttribute("data-theme");
    const ck = `${view.key}|${w}x${h}|${theme}|${dir}|${highlight || ""}`;
    if (this.cache.has(ck)) return this.cache.get(ck);
    const part = cssColor("--part"), edge = cssColor("--edge"), hi = cssColor("--m-ai");
    const g = new THREE.Group();
    const mats = [];
    for (const [name, f] of view.faces) {
      const m = new THREE.MeshStandardMaterial({ color: highlight && highlight.includes(name) ? new THREE.Color(part).lerp(new THREE.Color(hi), 0.6) : part, roughness: 0.6, metalness: 0.1, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
      mats.push(m);
      g.add(new THREE.Mesh(f.geometry, m));
    }
    const lines = lineObject(segmentsFromPolylines(view.edges.map((e) => e.points)), { color: edge, width: 1.25, opacity: 0.8 });
    lines.material.resolution.set(w, h);
    g.add(lines);
    this.scene.add(g);
    this.renderer.setSize(w, h, false);
    this.cam.aspect = w / h;
    this.cam.updateProjectionMatrix();
    const d = new V3(...dir).normalize();
    const b = view.bbox;
    const vp = { size: { w, h }, persp: this.cam };
    const { target, dist } = Viewport.prototype.fitParams.call({ ...vp, basisFor: Viewport.prototype.basisFor }, b, d, 0.78);
    this.cam.position.copy(target).addScaledVector(d, dist);
    this.cam.lookAt(target);
    this.renderer.setClearColor(0x000000, 0);
    this.renderer.render(this.scene, this.cam);
    const url = this.canvas.toDataURL("image/png");
    this.scene.remove(g);
    for (const m of mats) m.dispose();
    lines.geometry.dispose();
    lines.material.dispose();
    this.cache.set(ck, url);
    return url;
  }
}
