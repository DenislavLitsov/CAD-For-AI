import test from "node:test";
import assert from "node:assert/strict";
import * as T from "three";
import { buildTree } from "../src/viewport/triangleTree.ts";
import { hitMesh } from "../src/viewport/picking.ts";
import { detailPick, locateFace, type Piece } from "../src/viewport/features.ts";
import { SectionCaps } from "../src/viewport/sections.ts";
import { SectionBox, kept, raySpan } from "../src/viewport/clipping.ts";
import { displayPoint, pinLayout, spreadParts } from "../src/viewport/layout.ts";
import { DetailHighlights } from "../src/viewport/highlights.ts";
import { References } from "../src/viewport/references.ts";
import { gridSpacing } from "../src/viewport/ground.ts";
import { centerSilhouette, ViewCoverage } from "../src/viewport/framing.ts";
import { PlacementBounds, transformedBounds } from "../src/viewport/bounds.ts";
import type { Face } from "../src/api/client.ts";

const V = T.Vector3;
function index(geometry: T.BufferGeometry) {
  return buildTree({
    positions: new Float32Array(geometry.getAttribute("position").array),
    indices: new Uint32Array(geometry.index!.array),
  });
}
function pieceAt(name: string, object: T.Object3D): Piece {
  return { name, object, homeInverse: new T.Matrix4(), vertices: [], edges: [], faces: [], offset: new V() };
}

test("recovery appears only when all visible placed parts leave either camera", () => {
  const coverage = new ViewCoverage();
  for (const camera of [
    new T.PerspectiveCamera(45, 1, 0.1, 100),
    new T.OrthographicCamera(-4, 4, 4, -4, 0.1, 100),
  ]) {
    camera.position.z = 10;
    camera.updateMatrixWorld();
    const geometry = new T.BoxGeometry(1, 1, 1);
    const pieces = [-20, 20].map((x) => {
      const mesh = new T.Mesh(geometry);
      const object = new T.Group();
      object.add(mesh);
      object.position.x = x;
      object.updateMatrixWorld();
      return { ...pieceAt("box", object), mesh };
    });
    assert.equal(coverage.outside(camera, []), false);
    assert.equal(coverage.outside(camera, pieces), true, "the large empty gap is not geometry");
    const first = pieces[0].object;
    first.position.x = 4.2;
    first.updateMatrixWorld();
    assert.equal(coverage.outside(camera, pieces), false, "a partially visible edge is enough");
    first.visible = false;
    assert.equal(coverage.outside(camera, pieces), true);
    pieces[1].object.visible = false;
    assert.equal(coverage.outside(camera, pieces), false, "fit cannot recover a hidden model");
    first.visible = true;
    first.position.set(0, 0, 20);
    first.updateMatrixWorld();
    assert.equal(coverage.outside(camera, pieces), true, "behind the camera");
    const dots = new T.Points(new T.BufferGeometry().setFromPoints([new V()]));
    assert.equal(coverage.outside(camera, [{ object: dots, dots }]), false);
    dots.position.y = -10;
    dots.updateMatrixWorld();
    assert.equal(coverage.outside(camera, [{ object: dots, dots }]), true);
  }
});

test("posed limits use actual vertices of a rotated shape, including under BVH acceleration", () => {
  const mesh = new T.Mesh(new T.TorusGeometry(24, 5, 45, 95));
  mesh.rotation.set(0.7, 0.5, -0.35);
  mesh.position.set(1e6, 500, -15);
  mesh.updateMatrixWorld();
  const ref = new T.Box3().setFromObject(mesh, true);
  const loose = new T.Box3().setFromObject(mesh);
  assert.ok(loose.max.z - ref.max.z > 1);
  for (const tree of [undefined, index(mesh.geometry)]) {
    const result = transformedBounds(mesh.geometry, mesh.matrixWorld, tree);
    assert.ok(ref.min.distanceTo(result.min) < 1e-8);
    assert.ok(ref.max.distanceTo(result.max) < 1e-8);
  }
});

test("posed limits include hidden parts and remain independent of displayed explosion", () => {
  const base = new T.Mesh(new T.BoxGeometry(10, 10, 2));
  const lid = new T.Mesh(new T.BoxGeometry(10, 10, 1));
  const pieces = [
    { ...pieceAt("base", base), mesh: base },
    { ...pieceAt("lid", lid), mesh: lid },
  ];
  const bounds = new PlacementBounds();
  const pose = new Map([
    ["base", new T.Matrix4()],
    ["lid", new T.Matrix4().makeTranslation(0, 0, 1.5)],
  ]);
  const lookups: T.Mesh[] = [];
  const evaluate = () =>
    bounds.evaluate(pieces, pose, (mesh) => {
      lookups.push(mesh);
      return undefined;
    });
  const closed = evaluate();
  assert.equal(closed.min.z, -1);
  assert.equal(closed.max.z, 2);
  lid.visible = false;
  pose.set("lid", new T.Matrix4().makeRotationY(Math.PI / 2).setPosition(5, 0, 6));
  const open = evaluate();
  assert.ok(Math.abs(open.max.z - 11) < 1e-8);
  assert.equal(open.min.z, -1);
  assert.ok(Math.abs(open.min.clone().lerp(open.max, 0.5).z - 5) < 1e-8);
  spreadParts(pieces, 1, bounds);
  assert.ok(evaluate().equals(open));
  assert.deepEqual(lookups, [base, lid, lid]);
});

test("accelerated local-space hits preserve input triangle IDs without sorting the display index", () => {
  const geometry = new T.TorusGeometry(12, 3, 41, 151);
  const old = geometry.index!.array.slice();
  const tree = index(geometry);
  assert.deepEqual(old, geometry.index!.array);
  assert.equal(new Set(tree.order).size, old.length / 3);
  assert.equal(tree.order.length, old.length / 3);
  const mesh = new T.Mesh(geometry, new T.MeshBasicMaterial({ side: T.DoubleSide }));
  mesh.rotation.set(0.35, -0.73, 0.12);
  mesh.position.set(1e6, -132, 20);
  mesh.updateMatrixWorld();
  const origin = mesh.position.clone().add(new V(23, 26, 34));
  const caster = new T.Raycaster();
  let hits = 0;
  for (let i = 0; i < 32; i++) {
    const angle = ((i + 0.37) * Math.PI) / 16;
    const target = new V(Math.cos(angle) * 12, Math.sin(angle) * 12, 0).applyMatrix4(mesh.matrixWorld);
    caster.set(origin, target.sub(origin).normalize());
    const ref = caster.intersectObject(mesh, false)[0];
    const hit = hitMesh(mesh, caster.ray, undefined, true, tree)!;
    assert.equal(hit.index, ref.faceIndex);
    assert.ok(hit.point.distanceTo(ref.point) < 1e-6);
    assert.ok(Math.abs(hit.distance - ref.distance) < 1e-6);
    hits++;
  }
  assert.equal(hits, 32);
  assert.equal(hitMesh(mesh, new T.Ray(origin, new V(1, 0, 0)), undefined, true, tree), undefined);
});

test("six planes bound a volume even when no original outside face remains", () => {
  const mesh = new T.Mesh(new T.BoxGeometry(20, 10, 8));
  mesh.position.set(400, 0, 4);
  mesh.updateMatrixWorld();
  const trim = new SectionBox();
  const bounds = new T.Box3(new V(390, -5, 0), new V(410, 5, 8));
  trim.update(bounds, [0.1, 0.2, 0.3, 0.9, 0.8, 0.7]);
  assert.ok(kept(trim.planes, new V(400, 2, 4)));
  assert.ok(!kept(trim.planes, new V(400, 4, 4)));
  for (const tree of [undefined, index(mesh.geometry)]) {
    for (const axis of [0, 1, 2])
      for (const sign of [-1, 1]) {
        const direction = new V().setComponent(axis, sign);
        const origin = mesh.position.clone().addScaledVector(direction, -50);
        const ray = new T.Ray(origin, direction);
        const clip = hitMesh(mesh, ray, trim.planes, true, tree)!;
        assert.equal(clip.index, -1);
        assert.ok(
          Math.abs(
            clip.point.getComponent(axis) - (sign > 0 ? trim.bounds.min : trim.bounds.max).getComponent(axis),
          ) < 1e-8,
        );
        assert.equal(clip.normal.dot(direction), -1);
        assert.equal(hitMesh(mesh, ray, trim.planes, false, tree), undefined);
      }
    const miss = new T.Ray(new V(409, 0, 30), new V(0, 0, -1));
    assert.equal(hitMesh(mesh, miss, trim.planes, true, tree), undefined);
    assert.equal(raySpan(trim.planes, miss), undefined);
  }
  trim.update(bounds, [0, 0, 0, 1, 1, 1]);
  const uncut = hitMesh(mesh, new T.Ray(new V(400, 0, 30), new V(0, 0, -1)), trim.planes, true)!;
  assert.ok(uncut.index >= 0);
  assert.equal(uncut.point.z, 8);
});

test("a cap is a clipped point. Open surfaces still return the actual far face", () => {
  const mesh = new T.Mesh(new T.BoxGeometry(20, 10, 8));
  mesh.position.set(400, 0, 4);
  mesh.updateMatrixWorld();
  const ray = new T.Ray(new V(401, 2, 20), new V(0, 0, -1));
  const section = new T.Plane(new V(0, 0, -1), 3);
  for (const tree of [undefined, index(mesh.geometry)]) {
    const uncut = hitMesh(mesh, ray, undefined, true, tree)!;
    assert.equal(uncut.point.z, 8);
    const cap = hitMesh(mesh, ray, section, true, tree)!;
    assert.equal(cap.index, -1);
    assert.equal(cap.point.z, 3);
    assert.equal(cap.normal.z, 1);
    const behind = hitMesh(mesh, ray, section, false, tree)!;
    assert.equal(behind.point.z, 0);
    assert.ok(behind.index >= 0);
    assert.equal(hitMesh(mesh, ray, new T.Plane(new V(0, 0, -1), -10), true, tree), undefined);
  }
  const caps = new SectionCaps(section);
  caps.reset([mesh], 30);
  caps.update(true);
  assert.equal(caps.group.visible, true);
  mesh.visible = false;
  caps.update(true);
  assert.equal(caps.group.visible, false);
  caps.dispose();
  assert.equal(caps.group.children.length, 0);
});

test("choosing a curved face picks a real triangle, not the empty bore, with pose and explosion removed correctly", () => {
  const mesh = new T.Mesh(new T.CylinderGeometry(5, 5, 10, 32, 1, true));
  mesh.position.set(24, 7, 0);
  mesh.updateMatrixWorld();
  const row: Face = {
    name: "lid/rim.wall",
    start: 0,
    count: mesh.geometry.index!.count / 3,
    centroid_mm: [10, 0, 0],
    type: "cyl",
    radius_mm: 5,
    prim: 0,
    area_mm2: 100 * Math.PI,
    normal: null,
  };
  const piece = {
    ...pieceAt("lid", mesh),
    mesh,
    offset: new V(8, 0, 0),
    homeInverse: new T.Matrix4().makeTranslation(-10, 0, 0),
  };
  const result = locateFace(piece, row, 0.5);
  const point = new V(...result.selection.at_mm);
  assert.ok(Math.abs(Math.hypot(point.x - 20, point.z) - 5) < 0.04);
  assert.equal(result.displayPoint.x - point.x, 4);
  assert.ok(result.bounds.containsPoint(result.displayPoint));
  assert.equal(result.selection.ref, row.name);
  assert.equal(result.selection.radius_mm, 5);
});

test("screen-space snap distinguishes occluded vertices from named edges", () => {
  const camera = new T.OrthographicCamera(-50, 50, 50, -50, 0.01, 200);
  camera.position.z = 75;
  camera.updateMatrixWorld();
  const caster = new T.Raycaster();
  const lines = new T.LineSegments(new T.BufferGeometry().setFromPoints([new V(-20, 0, 0), new V(20, 0, 0)]));
  const part: Piece = {
    ...pieceAt("", lines),
    lines,
    vertices: [{ name: "vertex", at_mm: [0, 0, 0] }],
    edges: [{ name: "rim", start: 0, count: 1, length_mm: 40 }],
  };
  const pick = (px: number, cover = Infinity) => {
    const screen = new T.Vector2(px / 50, 0.04);
    caster.setFromCamera(screen, camera);
    return detailPick("auto", [part], camera, caster, screen, 100, 100, undefined, cover, 0);
  };
  assert.equal(pick(4)?.ref, "vertex");
  assert.equal(pick(8)?.ref, "rim");
  assert.equal(pick(4, 20), undefined);
});

test("exploded poses keep the central part fixed and attach annotations to their own visible parts", () => {
  const pieces = [-10, 0, 10].map((x, i) => {
    const obj = new T.Mesh(new T.BoxGeometry(2, 2, 2));
    obj.position.set(x, 7, 0);
    return pieceAt("part" + i, obj);
  });
  const map = new Map(pieces.map((p) => [p.name, p]));
  pieces[0].object.visible = false;
  spreadParts(pieces, 0.5);
  assert.deepEqual(pieces[1].object.position.toArray(), [0, 7, 0]);
  const dx = 0.5 * Math.hypot(22, 2, 2);
  assert.ok(Math.abs(pieces[2].object.position.x - 10 - dx) < 1e-8);
  assert.equal(displayPoint(map, 0.5, [-10, 7, 0], "part0/face"), undefined);
  assert.deepEqual(displayPoint(map, 0.5, [1, 7, 0])?.toArray(), [1, 7, 0]);
  assert.equal(displayPoint(map, 0.5, [10, 7, 0], "gearbox@v4::part2/face")?.x, pieces[2].object.position.x);
  assert.equal(displayPoint(map, 0, [10, 7, 0], "part2")?.x, 10);
});

test("pin labels next to the view cube stay in the viewport without overlapping", () => {
  const layout = pinLayout(430, 550);
  const rows = Array.from({ length: 6 }, () => layout(398, 110)!);
  for (const [i, [x, y]] of rows.entries()) {
    assert.ok(x > 14 && x < 416 && y > 45 && y < 474);
    assert.ok(x < 293 || y >= 180);
    for (const [a, b] of rows.slice(0, i)) assert.ok(Math.abs(x - a) >= 30 || Math.abs(y - b) >= 30);
  }
});

test("vertex and edge highlights follow poses, clipping, hidden parts and cleanup", () => {
  const geometry = new T.BufferGeometry().setFromPoints([new V(-1, 0, 0), new V(0, 0, 0), new V(2, 0, 0)]);
  geometry.setIndex([0, 1, 1, 2]);
  const lines = new T.LineSegments(geometry);
  const part = pieceAt("lid", lines);
  part.lines = lines;
  part.edges = [{ name: "lid/rim", start: 1, count: 1, length_mm: 2 }];
  part.vertices = [{ name: "lid/tip", at_mm: [2, 0, 0] }];
  const highlights = new DetailHighlights();
  highlights.reset([part]);
  highlights.select("lid/rim", "lid/tip");
  lines.position.set(1, 2, 3);
  lines.updateMatrixWorld();
  const plane = new T.Plane(new V(0, 0, 1), 2);
  highlights.update(plane);
  const [edge, point] = highlights.group.children as [T.Mesh<T.BufferGeometry, T.Material>, T.Points];
  assert.ok(edge.matrix.equals(lines.matrixWorld));
  assert.equal(edge.geometry.getAttribute("instanceStart").getX(0), 0);
  assert.equal(edge.geometry.getAttribute("instanceEnd").getX(0), 2);
  assert.equal(edge.material.clippingPlanes?.[0], plane);
  assert.equal(point.geometry.getAttribute("position").getX(0), 2);
  lines.visible = false;
  highlights.update();
  assert.equal(edge.visible, false);
  assert.equal(point.visible, false);
  highlights.reset();
  assert.equal(highlights.group.children.length, 0);
});

test("grid adapts to the camera with readable metric intervals", () => {
  for (let n = -30; n < 30; n++) {
    const scale = 1.5 ** n,
      step = gridSpacing(scale);
    const mantissa = step / 10 ** Math.floor(Math.log10(step));
    assert.ok([1, 2, 5, 10].some((s) => Math.abs(s - mantissa) < 1e-10));
    assert.ok(step / scale >= 8 && step / scale <= 23);
  }
});

test("streamed camera framing centers every projected extreme across distant instances", () => {
  const first = new T.Mesh(new T.ConeGeometry(7, 11, 17));
  first.position.set(1e6, -486, 105);
  first.rotation.set(0.35, -0.73, 0.12);
  const second = first.clone();
  second.position.add(new V(8, 3, -5));
  const sources = [first, second];
  for (const o of sources) o.updateMatrixWorld();
  const dir = new V(2, -3, 1).normalize();
  const right = new V().crossVectors(new V(0, 0, 1), dir).normalize();
  const up = new V().crossVectors(dir, right);
  for (const distance of [25, Infinity]) {
    const center = first.position.clone();
    centerSilhouette(sources, center, right, up, dir, distance);
    for (const axis of [right, up]) {
      const xs = [];
      for (const o of sources) {
        const attr = o.geometry.getAttribute("position");
        for (let i = 0; i < attr.count; i++) {
          const point = new V().fromBufferAttribute(attr, i).applyMatrix4(o.matrixWorld).sub(center);
          xs.push(point.dot(axis) / (1 - point.dot(dir) / distance));
        }
      }
      assert.ok(Math.abs(Math.max(...xs) + Math.min(...xs)) < 1e-8);
    }
  }
});

test("reference layers keep world placement, honor clipping and release each geometry once", async () => {
  const refs = new References();
  const plane = new T.Plane(new V(0, 0, 1), 2);
  refs.clip(plane);
  const mesh = new T.Mesh(new T.BoxGeometry(1, 2, 3));
  mesh.position.set(1, 5, 10);
  let releases = 0;
  mesh.geometry.addEventListener("dispose", () => releases++);
  const data = new T.Group().add(new T.Group().add(mesh, mesh.clone()));
  await refs.load("old", [11, 2, 3], async () => data);
  assert.deepEqual(mesh.getWorldPosition(new V()).toArray(), [12, 7, 13]);
  assert.equal(mesh.material.clippingPlanes?.[0], plane);
  refs.show("old", false);
  assert.equal(refs.group.children[0].visible, false);
  refs.show("old", true);
  assert.equal(refs.group.children[0].visible, true);
  refs.clip();
  assert.deepEqual(mesh.material.clippingPlanes, []);
  refs.clear();
  assert.equal(releases, 1);
  assert.equal(refs.group.children.length, 0);
});

test("a stale reference parse releases its buffers and never replaces a newer request", async () => {
  const refs = new References();
  let supply!: (data: T.Group) => void;
  const first = refs.load("part", [1, 2, 3], () => new Promise((resolve) => (supply = resolve)));
  const mesh = new T.Mesh(new T.BoxGeometry(3, 3, 3));
  let released = 0;
  mesh.geometry.addEventListener("dispose", () => released++);
  const sphere = new T.Mesh(new T.SphereGeometry(3));
  await refs.load("part", [4, 5, 6], async () => new T.Group().add(new T.Group().add(sphere)));
  supply(new T.Group().add(new T.Group().add(mesh)));
  assert.equal(await first, false);
  assert.equal(released, 1);
  assert.equal(refs.group.children[0].children[0], sphere);
  const ctrl = new AbortController();
  const aborted = refs.load(
    "part",
    [7, 8, 9],
    async () => {
      ctrl.abort();
      return new T.Group().add(new T.Group().add(new T.Mesh(new T.PlaneGeometry())));
    },
    ctrl.signal,
  );
  assert.equal(await aborted, false);
  assert.equal(refs.group.children[0].children[0], sphere);
  refs.clear();
});
