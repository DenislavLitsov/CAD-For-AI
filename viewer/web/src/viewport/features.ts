import * as T from "three";
import { kept, type Clip } from "./clipping.ts";
import type { Face, Selection, Vec } from "../api/client.ts";
import { triangleAt } from "./motion.ts";

export type PickFilter = "auto" | "face" | "edge" | "vertex" | "part";
export type Edge = { name: string; start: number; count: number; length_mm: number };
export type Vertex = { name: string; at_mm: Vec };
export type Piece = {
  name: string;
  object: T.Object3D;
  mesh?: T.Mesh;
  lines?: T.LineSegments;
  dots?: T.Points;
  faces: Face[];
  edges: Edge[];
  vertices: Vertex[];
  homeInverse: T.Matrix4;
  offset: T.Vector3;
};

export function faceDetails(face: Face, point: T.Vector3, normal: T.Vector3): Selection {
  return {
    kind: "face",
    ref: face.name,
    type: face.type ?? undefined,
    area_mm2: face.area_mm2,
    radius_mm: face.radius_mm ?? undefined,
    at_mm: point.toArray(),
    normal: normal.toArray(),
  };
}

// A curved wall's centroid can lie in empty space. Use the nearest triangle
// center to select a real surface location even for rings and concave faces.
export function locateFace(piece: Piece, face: Face, explode: number) {
  const mesh = piece.mesh!;
  const geometry = mesh.geometry;
  const target = new T.Vector3(...face.centroid_mm).applyMatrix4(piece.homeInverse);
  const position = geometry.getAttribute("position");
  const vertex = (i: number) => (geometry.index ? geometry.index.getX(i) : i);
  const bounds = new T.Box3(),
    triangle = new T.Triangle();
  const candidate = new T.Vector3(),
    point = new T.Vector3(),
    normal = new T.Vector3();
  let best = Infinity;
  for (let i = 3 * face.start; i < 3 * (face.start + face.count); i += 3) {
    triangle.a.fromBufferAttribute(position, vertex(i));
    triangle.b.fromBufferAttribute(position, vertex(i + 1));
    triangle.c.fromBufferAttribute(position, vertex(i + 2));
    bounds.expandByPoint(triangle.a).expandByPoint(triangle.b).expandByPoint(triangle.c);
    triangle.getMidpoint(candidate);
    const dist = candidate.distanceToSquared(target);
    if (dist >= best) continue;
    best = dist;
    triangle.getNormal(normal);
    point.copy(candidate);
  }
  bounds.applyMatrix4(mesh.matrixWorld);
  const displayPoint = point.applyMatrix4(mesh.matrixWorld).clone();
  point.addScaledVector(piece.offset, -explode);
  normal.transformDirection(mesh.matrixWorld);
  return { selection: faceDetails(face, point, normal), bounds, displayPoint, normal };
}

export function detailPick(
  filter: PickFilter,
  pieces: Piece[],
  camera: T.Camera,
  caster: T.Raycaster,
  screen: T.Vector2,
  width: number,
  height: number,
  clip: Clip,
  occluder: number,
  explode: number,
): Selection | undefined {
  const scale = 2 / (height * camera.projectionMatrix.elements[5]);
  const ortho = camera instanceof T.OrthographicCamera;
  const projected = new T.Vector3();
  let best = Infinity,
    winner: Selection | undefined;
  const consider = (p: Piece, kind: string, ref: string, point: T.Vector3, radius: number) => {
    if (!kept(clip, point)) return;
    const distance = caster.ray.origin.distanceTo(point);
    if (distance > occluder + scale * radius * (ortho ? 1 : distance)) return;
    projected.copy(point).project(camera);
    if (Math.abs(projected.z) > 1) return;
    const pixels = Math.hypot((projected.x - screen.x) * width, (projected.y - screen.y) * height) * 0.5;
    if (pixels > radius || distance >= best) return;
    best = distance;
    winner = { kind, ref, at_mm: point.clone().addScaledVector(p.offset, -explode).toArray() };
  };

  if (filter === "auto" || filter === "vertex") {
    const current = new T.Matrix4(),
      point = new T.Vector3();
    for (const piece of pieces) {
      current.multiplyMatrices(piece.object.matrixWorld, piece.homeInverse);
      for (const row of piece.vertices) {
        point.fromArray(row.at_mm).applyMatrix4(current);
        consider(piece, "vertex", row.name, point, 6);
      }
    }
    if (winner || filter === "vertex") return winner;
  }

  for (const p of pieces) {
    // Use a conservative world threshold and enforce exact screen pixels on each hit.
    if (!p.lines?.visible && !p.dots) continue;
    const object = p.lines?.visible ? p.lines : p.dots!;
    if (!object.geometry.boundingSphere) object.geometry.computeBoundingSphere();
    const sphere = object.geometry.boundingSphere!.clone().applyMatrix4(object.matrixWorld);
    const threshold = scale * (ortho ? 1 : sphere.center.distanceTo(camera.position) + sphere.radius);
    if (p.lines?.visible && p.edges.length) {
      caster.params.Line.threshold = threshold * 4;
      for (const hit of caster.intersectObject(p.lines, false)) {
        const row = triangleAt(p.edges, Math.floor((hit.index ?? 0) / 2));
        if (row) consider(p, "edge", row.name, hit.point, 4);
      }
    }
    if (p.dots && !p.vertices.length && filter === "auto") {
      caster.params.Points.threshold = threshold * 6;
      for (const hit of caster.intersectObject(p.dots, false)) {
        const point = new T.Vector3()
          .fromBufferAttribute(p.dots.geometry.getAttribute("position"), hit.index!)
          .applyMatrix4(p.dots.matrixWorld);
        consider(p, "point", "", point, 6);
      }
    }
  }
  return winner;
}
