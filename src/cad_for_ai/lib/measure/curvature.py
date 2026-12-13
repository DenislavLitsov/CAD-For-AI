"""Principal curvatures of faces (measure.curvature).

Convention: curvature is positive where the surface is convex (bends away from the outward normal, a boss or a
ball) and negative where it is concave (a hole, an inner fillet); k1 >= k2; mean = (k1 + k2) / 2 (manifold returns
the sum, section 2.5 rule 6); gauss = k1 k2.

- B-rep: BRepLProp_SLProps at UV samples inside each face (BRepClass_FaceClassifier), weighted by the area element
  |Su x Sv| du dv; OCCT's signs are taken relative to the face's outward normal (IsCurvatureDefined() must be called
  first: the getters return stale values otherwise).
- Mesh: each label group fitted as a plane, cylinder, cone or sphere (MeshModel.face_props) has the curvature of its
  primitive; other groups take Manifold.calculate_curvature vertex values (mean = sum / 2) at the vertices inside
  the group (vertices on a group boundary sit on edges, where discrete curvature measures the crease), interpolated
  at area-weighted samples.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.lib.measure.deviation import surface_samples

if TYPE_CHECKING:
    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.mesh import MeshModel

__all__ = [
    "CurvatureSamples",
    "brep_curvature",
    "brep_curvature_at",
    "mesh_curvature",
    "model_faces",
    "nearest_samples",
    "principal_from_mean_gauss",
]


@dataclass(frozen=True)
class CurvatureSamples:
    """Per-sample principal curvatures (k1 >= k2, 1/mm), positions, area weights and face labels."""

    points: np.ndarray
    k1: np.ndarray
    k2: np.ndarray
    weight: np.ndarray
    labels: np.ndarray  # B-rep face id, or mesh label
    exact: bool

    def __len__(self) -> int:
        return len(self.points)


def principal_from_mean_gauss(mean: np.ndarray, gauss: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(k1, k2) from the mean H = (k1 + k2) / 2 and Gaussian K = k1 k2: H +- sqrt(max(H^2 - K, 0))."""
    h = np.asarray(mean, dtype=np.float64)
    k = np.asarray(gauss, dtype=np.float64)
    root = np.sqrt(np.maximum(h * h - k, 0.0))
    return h + root, h - root


# --- B-rep -----------------------------------------------------------------------------------------------------------


def _uv_curvature(face: Any, props: Any, classifier: Any, u: float, v: float) -> tuple[float, ...] | None:
    """(x, y, z, max, min, area element) at (u, v) inside the face, OCCT signs; None outside or undefined."""
    from OCP.gp import gp_Pnt2d
    from OCP.TopAbs import TopAbs_IN

    try:
        if classifier(face, gp_Pnt2d(u, v), 1e-9).State() != TopAbs_IN:
            return None
        props.SetParameters(u, v)
        if not props.IsCurvatureDefined():
            return None
        p, su, sv = props.Value(), props.D1U(), props.D1V()
        return (p.X(), p.Y(), p.Z(), props.MaxCurvature(), props.MinCurvature(), su.Crossed(sv).Magnitude())
    except Exception:  # noqa: BLE001  OCP failures have no common base class
        return None


def brep_curvature(model: BrepModel, face_ids: list[int], per_face: int = 400) -> CurvatureSamples:
    """Curvature samples on the exact faces: a UV grid of about per_face points per face (inside points only),
    weighted by the area element |Su x Sv| du dv."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_REVERSED

    faces = model.faces()
    pts, k1s, k2s, ws, labs = [], [], [], [], []
    n = max(2, math.ceil(math.sqrt(per_face)))
    for fid in face_ids:
        face = faces[fid]
        ad = BRepAdaptor_Surface(face, True)
        u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
        du, dv = (u1 - u0) / n, (v1 - v0) / n
        sign = 1.0 if face.Orientation() == TopAbs_REVERSED else -1.0
        props = BRepLProp_SLProps(ad, 2, 1e-9)
        for i in range(n):
            for j in range(n):
                got = _uv_curvature(face, props, BRepClass_FaceClassifier, u0 + (i + 0.5) * du, v0 + (j + 0.5) * dv)
                if got is None:
                    continue
                x, y, z, a, b, element = got
                pts.append((x, y, z))
                k1s.append(max(a * sign, b * sign))
                k2s.append(min(a * sign, b * sign))
                ws.append(abs(element) * du * dv)
                labs.append(fid)
    if not pts:
        z3 = np.zeros((0, 3))
        return CurvatureSamples(z3, np.zeros(0), np.zeros(0), np.zeros(0), np.zeros(0, dtype=np.int64), True)
    return CurvatureSamples(
        np.asarray(pts, dtype=np.float64),
        np.asarray(k1s),
        np.asarray(k2s),
        np.asarray(ws),
        np.asarray(labs, dtype=np.int64),
        True,
    )


def brep_curvature_at(model: BrepModel, face_ids: list[int], points: np.ndarray) -> tuple[np.ndarray, ...]:
    """(k1, k2, face id, foot point) at the point of the selected faces nearest to each point, exact: the nearest
    face by BRepExtrema_DistShapeShape, its parameters by projecting onto its surface, the curvatures there by
    BRepLProp_SLProps."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_REVERSED

    faces = model.faces()
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    k1 = np.full(len(pts), np.nan)
    k2 = np.full(len(pts), np.nan)
    fid_out = np.full(len(pts), -1, dtype=np.int64)
    foot = np.full((len(pts), 3), np.nan)
    for i, q in enumerate(pts):
        gq = gp_Pnt(float(q[0]), float(q[1]), float(q[2]))
        vertex = BRepBuilderAPI_MakeVertex(gq).Vertex()
        best, best_d = -1, math.inf
        for fid in face_ids:
            dist = BRepExtrema_DistShapeShape(vertex, faces[fid])
            if dist.IsDone() and dist.NbSolution() > 0 and dist.Value() < best_d - 1e-12:
                best, best_d = fid, float(dist.Value())
        if best < 0:
            continue
        face = faces[best]
        proj = GeomAPI_ProjectPointOnSurf(gq, BRep_Tool.Surface_s(face))
        if proj.NbPoints() == 0:
            continue
        u, v = proj.LowerDistanceParameters()
        props = BRepLProp_SLProps(BRepAdaptor_Surface(face, True), u, v, 2, 1e-9)
        if not props.IsCurvatureDefined():
            continue
        sign = 1.0 if face.Orientation() == TopAbs_REVERSED else -1.0
        a, b = props.MaxCurvature() * sign + 0.0, props.MinCurvature() * sign + 0.0
        p = props.Value()
        k1[i], k2[i], fid_out[i] = max(a, b), min(a, b), best
        foot[i] = (p.X(), p.Y(), p.Z())
    return k1, k2, fid_out, foot


# --- mesh ------------------------------------------------------------------------------------------------------------


def _vertex_curvature(model: MeshModel) -> tuple[np.ndarray, np.ndarray]:
    """(k1, k2) per vertex of model.arrays() from Manifold.calculate_curvature (gaussian, mean = sum / 2)."""
    cur = model.manifold.calculate_curvature(0, 1)
    mm = cur.to_mesh64()
    props = np.asarray(mm.vert_properties, dtype=np.float64)
    pos = props[:, :3]
    gauss = props[:, 3 + 0] if props.shape[1] > 3 else np.zeros(len(pos))
    total = props[:, 3 + 1] if props.shape[1] > 4 else np.zeros(len(pos))
    k1, k2 = principal_from_mean_gauss(total / 2.0, gauss)
    verts, _, _ = model.arrays()
    from scipy.spatial import cKDTree

    _, idx = cKDTree(pos).query(verts, k=1)
    return k1[idx], k2[idx]


def mesh_curvature(model: MeshModel, labels: list[int], samples: int = 4000) -> CurvatureSamples:
    """Curvature samples of the label groups `labels` (see the module notes); exact is True when every group is a
    fitted primitive."""
    verts, tris, lab = model.arrays()
    t = np.asarray(tris, dtype=np.int64)
    mask = np.isin(lab.astype(np.int64), np.asarray(labels, dtype=np.int64))
    smp = surface_samples(verts, tris, lab, samples, mask=mask)
    k1 = np.full(len(smp), np.nan)
    k2 = np.full(len(smp), np.nan)
    exact = True
    vertex_k: tuple[np.ndarray, np.ndarray] | None = None
    for label in sorted({int(x) for x in np.unique(smp.labels)}):
        sel = np.flatnonzero(smp.labels == label)
        fp = model.face_props(label)
        if fp.type == "plane":
            k1[sel], k2[sel] = 0.0, 0.0
        elif fp.type == "cyl" and fp.radius_mm:
            c = 1.0 / fp.radius_mm
            k1[sel], k2[sel] = (c, 0.0) if fp.convex else (0.0, -c)
        elif fp.type == "sphere" and fp.radius_mm:
            c = 1.0 / fp.radius_mm if fp.convex else -1.0 / fp.radius_mm
            k1[sel], k2[sel] = c, c
        elif fp.type == "cone" and fp.axis is not None and fp.axis_point_mm is not None and fp.half_angle_deg:
            axis = np.asarray(fp.axis, dtype=np.float64)
            rel = smp.points[sel] - np.asarray(fp.axis_point_mm, dtype=np.float64)
            rho = np.linalg.norm(rel - np.outer(rel @ axis, axis), axis=1)
            c = math.cos(math.radians(fp.half_angle_deg)) / np.maximum(rho, 1e-12)
            k1[sel], k2[sel] = (c, 0.0) if fp.convex else (0.0, -c)
        else:
            exact = False
            if vertex_k is None:
                vertex_k = _vertex_curvature(model)
            vk1, vk2 = vertex_k
            group_tris = t[lab == label]
            inner = _inner_vertices(t, lab, label)
            # interpolate the inner vertices' values at the samples (boundary corners take the group's median)
            med1 = float(np.median(vk1[inner])) if inner.any() else float(np.median(vk1[np.unique(group_tris)]))
            med2 = float(np.median(vk2[inner])) if inner.any() else float(np.median(vk2[np.unique(group_tris)]))
            corners = t[smp.tri[sel]]
            w = _barycentric(verts, corners, smp.points[sel])
            v1 = np.where(inner[corners], vk1[corners], med1)
            v2 = np.where(inner[corners], vk2[corners], med2)
            a = (w * v1).sum(axis=1)
            b = (w * v2).sum(axis=1)
            k1[sel], k2[sel] = np.maximum(a, b), np.minimum(a, b)
    return CurvatureSamples(smp.points, k1, k2, smp.weight, smp.labels.astype(np.int64), exact)


def _inner_vertices(tris: np.ndarray, labels: np.ndarray, label: int) -> np.ndarray:
    """Bool per vertex: used by group `label` and by no other group."""
    n = int(tris.max()) + 1 if len(tris) else 0
    inside = np.zeros(n, dtype=bool)
    outside = np.zeros(n, dtype=bool)
    inside[np.unique(tris[labels == label])] = True
    outside[np.unique(tris[labels != label])] = True
    return inside & ~outside


def _barycentric(verts: np.ndarray, corners: np.ndarray, p: np.ndarray) -> np.ndarray:
    a, b, c = verts[corners[:, 0]], verts[corners[:, 1]], verts[corners[:, 2]]
    v0, v1, v2 = b - a, c - a, p - a
    d00 = np.einsum("ij,ij->i", v0, v0)
    d01 = np.einsum("ij,ij->i", v0, v1)
    d11 = np.einsum("ij,ij->i", v1, v1)
    d20 = np.einsum("ij,ij->i", v2, v0)
    d21 = np.einsum("ij,ij->i", v2, v1)
    den = d00 * d11 - d01 * d01
    with np.errstate(divide="ignore", invalid="ignore"):
        v = np.where(den != 0, (d11 * d20 - d01 * d21) / den, 1.0 / 3.0)
        w = np.where(den != 0, (d00 * d21 - d01 * d20) / den, 1.0 / 3.0)
    return np.column_stack([1.0 - v - w, v, w])


def nearest_samples(samples: CurvatureSamples, points: np.ndarray) -> np.ndarray:
    """Index of the curvature sample nearest to each point."""
    from scipy.spatial import cKDTree

    _, idx = cKDTree(samples.points).query(np.asarray(points, dtype=np.float64).reshape(-1, 3), k=1)
    return np.asarray(idx, dtype=np.int64)


def model_faces(model: Any) -> list[int]:
    """Every face id (B-rep) or label (mesh) of a model."""
    if model.kind == "brep":
        return list(range(len(model.faces())))
    return sorted(int(x) for x in model.label_groups())
