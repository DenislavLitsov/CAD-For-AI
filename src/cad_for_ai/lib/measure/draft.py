"""Draft angles against a pull direction (measure.draft).

draft = 90 deg minus the angle between the outward normal and the pull direction = asin(n . pull): +90 on faces
facing the pull, 0 on walls parallel to it, -90 on faces facing away. Faces are classified as in a CAD draft
analysis: positive (draft >= the required minimum), negative (<= -minimum) and below (|draft| < minimum, the faces
that need draft).

Normals come from exact geometry, never raw facet normals (section 2.5 rule 3): B-rep planes their plane normal,
other B-rep faces BRepLProp_SLProps normals at UV samples inside the face (area element weights); mesh label groups
that fit a plane, cylinder, cone or sphere (MeshModel.face_props) the primitive's normal at each triangle centroid,
other groups their facet normals.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.lib.measure.deviation import tri_geometry

if TYPE_CHECKING:
    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.mesh import MeshModel

__all__ = ["DraftSamples", "as_direction", "brep_normals", "bucket_edges", "draft_deg", "mesh_normals"]

_TOKENS = {
    "+x": (1.0, 0.0, 0.0),
    "-x": (-1.0, 0.0, 0.0),
    "+y": (0.0, 1.0, 0.0),
    "-y": (0.0, -1.0, 0.0),
    "+z": (0.0, 0.0, 1.0),
    "-z": (0.0, 0.0, -1.0),
}


def as_direction(value: Any) -> np.ndarray | None:
    """A unit vector from a Dir3 value (a vector or a token +x -x +y -y +z -z; op defaults arrive as tokens), or None
    when it is not a finite non-zero direction."""
    raw = _TOKENS.get(value.strip()) if isinstance(value, str) else value
    try:
        v = np.asarray(raw, dtype=np.float64).reshape(-1)
    except (TypeError, ValueError):
        return None
    if v.shape != (3,) or not np.isfinite(v).all() or float(np.linalg.norm(v)) == 0.0:
        return None
    return v / np.linalg.norm(v)


@dataclass(frozen=True)
class DraftSamples:
    """Outward unit normals with the area they stand for, their face (B-rep face id or mesh label), and whether
    every face was exact (B-rep, or a fitted primitive)."""

    normals: np.ndarray
    weight: np.ndarray
    faces: np.ndarray
    exact: bool


def draft_deg(normals: np.ndarray, pull: np.ndarray) -> np.ndarray:
    """asin(n . pull) in degrees, clipped to [-90, 90]."""
    p = np.asarray(pull, dtype=np.float64)
    p = p / np.linalg.norm(p)
    return np.degrees(np.arcsin(np.clip(np.asarray(normals, dtype=np.float64) @ p, -1.0, 1.0)))


def bucket_edges(min_draft_deg: float) -> list[float]:
    """Bucket edges -90 -45 -10 -m 0 m 10 45 90 (m = the required draft; duplicates and m outside (0, 90) dropped)."""
    m = abs(float(min_draft_deg))
    edges = {-90.0, -45.0, -10.0, 0.0, 10.0, 45.0, 90.0}
    if 0.0 < m < 90.0:
        edges |= {-m, m}
    return sorted(edges)


def _uv_normal(face: Any, props: Any, classifier: Any, u: float, v: float) -> tuple[float, ...] | None:
    from OCP.gp import gp_Pnt2d
    from OCP.TopAbs import TopAbs_IN

    try:
        if classifier(face, gp_Pnt2d(u, v), 1e-9).State() != TopAbs_IN:
            return None
        props.SetParameters(u, v)
        if not props.IsNormalDefined():
            return None
        n, su, sv = props.Normal(), props.D1U(), props.D1V()
        return (n.X(), n.Y(), n.Z(), su.Crossed(sv).Magnitude())
    except Exception:  # noqa: BLE001  OCP failures have no common base class
        return None


def brep_normals(model: BrepModel, per_face: int = 400) -> DraftSamples:
    """Exact outward normals of every face: planes one normal with the face area; other faces a UV grid of about
    per_face samples inside the face, weighted by |Su x Sv| du dv and scaled to the face area."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_REVERSED

    faces = model.faces()
    normals, weights, ids = [], [], []
    n = max(2, math.ceil(math.sqrt(per_face)))
    for fid, face in enumerate(faces):
        fp = model.face_props(fid)
        if fp.type == "plane" and fp.normal is not None:
            normals.append(fp.normal)
            weights.append(fp.area_mm2)
            ids.append(fid)
            continue
        ad = BRepAdaptor_Surface(face, True)
        u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
        du, dv = (u1 - u0) / n, (v1 - v0) / n
        flip = -1.0 if face.Orientation() == TopAbs_REVERSED else 1.0
        props = BRepLProp_SLProps(ad, 1, 1e-9)
        got_n, got_w = [], []
        for i in range(n):
            for j in range(n):
                got = _uv_normal(face, props, BRepClass_FaceClassifier, u0 + (i + 0.5) * du, v0 + (j + 0.5) * dv)
                if got is None:
                    continue
                got_n.append((got[0] * flip, got[1] * flip, got[2] * flip))
                got_w.append(abs(got[3]) * du * dv)
        if not got_n:
            continue
        w = np.asarray(got_w)
        w = w * (fp.area_mm2 / w.sum()) if w.sum() > 0 else np.full(len(w), fp.area_mm2 / len(w))
        normals.extend(got_n)
        weights.extend(w.tolist())
        ids.extend([fid] * len(got_n))
    return DraftSamples(
        np.asarray(normals, dtype=np.float64).reshape(-1, 3),
        np.asarray(weights, dtype=np.float64),
        np.asarray(ids, dtype=np.int64),
        True,
    )


def mesh_normals(model: MeshModel) -> DraftSamples:
    """Per-triangle outward normals from each label group's primitive fit (facet normals where none fits)."""
    verts, tris, labels = model.arrays()
    t = np.asarray(tris, dtype=np.int64)
    facet, areas, cents = tri_geometry(verts, t)
    out = facet.copy()
    exact = True
    for label, idx in sorted(model.label_groups().items()):
        fp = model.face_props(label)
        sign = 1.0 if fp.convex is None or fp.convex else -1.0
        if fp.type == "plane" and fp.normal is not None:
            out[idx] = np.asarray(fp.normal, dtype=np.float64)
        elif fp.type in ("cyl", "cone") and fp.axis is not None and fp.axis_point_mm is not None:
            axis = np.asarray(fp.axis, dtype=np.float64)
            rel = cents[idx] - np.asarray(fp.axis_point_mm, dtype=np.float64)
            radial = rel - np.outer(rel @ axis, axis)
            radial /= np.maximum(np.linalg.norm(radial, axis=1), 1e-300)[:, None]
            if fp.type == "cyl":
                out[idx] = sign * radial
            else:
                half = math.radians(float(fp.half_angle_deg or 0.0))
                # the radius grows along +s axis: the outward (convex) normal tilts against that direction
                grow = _growth_sign(verts[np.unique(t[idx])], fp.axis_point_mm, axis)
                out[idx] = sign * (math.cos(half) * radial - grow * math.sin(half) * axis[None, :])
        elif fp.type == "sphere" and fp.axis_point_mm is not None:
            rel = cents[idx] - np.asarray(fp.axis_point_mm, dtype=np.float64)
            out[idx] = sign * rel / np.maximum(np.linalg.norm(rel, axis=1), 1e-300)[:, None]
        else:
            exact = False
        # keep each fitted normal on the facet's side (outward)
        flip = np.einsum("ij,ij->i", out[idx], facet[idx]) < 0
        out[idx[flip]] *= -1.0
    return DraftSamples(out, areas, labels.astype(np.int64), exact)


def _growth_sign(points: np.ndarray, axis_point: Any, axis: np.ndarray) -> float:
    """+1 when the distance from the axis grows along +axis over the points, else -1."""
    rel = points - np.asarray(axis_point, dtype=np.float64)
    h = rel @ axis
    rho = np.linalg.norm(rel - np.outer(h, axis), axis=1)
    if len(h) < 2 or float(np.ptp(h)) == 0.0:
        return 1.0
    slope = float(np.polyfit(h, rho, 1)[0])
    return 1.0 if slope >= 0 else -1.0
