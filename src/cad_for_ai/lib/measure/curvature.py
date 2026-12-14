"""Principal curvatures of faces (measure.curvature).

Convention: curvature is positive where the surface is convex (bends away from the outward normal, a boss or a
ball) and negative where it is concave (a hole, an inner fillet); k1 >= k2; mean = (k1 + k2) / 2 (manifold's
calculate_curvature returns the sum k1 + k2 as its "mean", so it is halved); gauss = k1 k2.

- B-rep planes, cylinders, cones, spheres and tori: closed-form principal curvatures at the nodes of the faces'
  tessellation (cut finer where the curvature varies), oriented outward by the facets; the extremes add the
  closed-form critical places on the face (a torus's outer and inner equator, a cone's apex); medians come from the
  area distribution of the curvatures interpolated linearly on the triangles (exact corner values, triangle areas
  scaled to the exact face area).
- Other B-rep faces: BRepLProp_SLProps at UV samples inside the face (BRepClass_FaceClassifier), weighted by the
  area element |Su x Sv| du dv; OCCT's signs are taken relative to the face's outward normal (IsCurvatureDefined()
  must be called first: the getters return stale values otherwise); declared as sampled.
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
    "linear_quantile",
    "mesh_curvature",
    "model_faces",
    "nearest_samples",
    "principal_from_mean_gauss",
    "surface_curvature",
]


@dataclass(frozen=True)
class CurvatureSamples:
    """Per-sample principal curvatures (k1 >= k2, 1/mm), positions, area weights and face labels; for B-reps also
    triangles (corner values of k1 and k2, areas) whose linear interpolation gives the medians, and how far a
    sampled (non-analytic) face's values may be off (abs_per_mm)."""

    points: np.ndarray
    k1: np.ndarray
    k2: np.ndarray
    weight: np.ndarray
    labels: np.ndarray  # B-rep face id, or mesh label
    exact: bool
    tri_k1: np.ndarray | None = None
    tri_k2: np.ndarray | None = None
    tri_area: np.ndarray | None = None
    abs_per_mm: float = 0.0
    tri_c1: np.ndarray | None = None  # exact values at the (sub)triangle centroids
    tri_c2: np.ndarray | None = None
    tri_miss: np.ndarray | None = None  # largest |exact - interpolated| of k1, k2 at the centroid and edge midpoints

    def __len__(self) -> int:
        return len(self.points)


def linear_quantile(q: float, tri_vals: np.ndarray, tri_area: np.ndarray, iters: int = 60) -> float:
    """The area-weighted q-quantile of a function interpolated linearly on triangles from its corner values (m, 3):
    the smallest t whose area fraction at or below t (closed form per triangle) reaches q, by bisection. (Unlike
    point masses at centroids, which on a surface of revolution give whole rings one value, it has no atoms.)"""
    from cad_for_ai.lib.measure.draft import fraction_below

    vals = np.asarray(tri_vals, dtype=np.float64)
    area = np.asarray(tri_area, dtype=np.float64)
    total = float(area.sum())
    if not len(vals) or total <= 0:
        return math.nan

    def below(t: float) -> float:
        return float(area @ fraction_below(vals, t, strict=False))

    lo, hi = float(vals.min()), float(vals.max())
    if below(lo) >= q * total:
        return lo
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        if below(mid) >= q * total:
            hi = mid
        else:
            lo = mid
    return hi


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


def brep_curvature(model: BrepModel, face_ids: list[int], mesh: Any) -> CurvatureSamples:
    """Curvature of B-rep faces (see the module notes): analytic faces on their triangles of `mesh` (the B-rep's
    tessellation, labels = face id + 1), exact; other faces on a UV grid (sampled, abs_per_mm). Every sample also
    enters the median triangles (UV samples as constant triangles of their weight)."""
    from cad_for_ai.lib.measure.draft import brep_surface

    verts, tris, labels = mesh.arrays()
    corners_all = np.asarray(verts, dtype=np.float64)[np.asarray(tris, dtype=np.int64)]
    lab = np.asarray(labels, dtype=np.int64)
    order = np.argsort(lab, kind="stable")
    cuts = np.searchsorted(lab[order], np.arange(len(model.faces()) + 2))
    faces = model.faces() if model.sheet is None else []
    parts: list[CurvatureSamples] = []
    others: list[int] = []
    for fid in face_ids:
        surf = brep_surface(faces[fid]) if faces else None
        corners = corners_all[order[cuts[fid + 1] : cuts[fid + 2]]]
        if surf is None or not len(corners):
            others.append(fid)
            continue
        parts.append(_analytic_curvature(fid, corners, surf, float(model.face_props(fid).area_mm2)))
    if others:
        grid = _uv_curvature_samples(model, others)
        k1c = np.repeat(grid.k1[:, None], 3, axis=1)
        k2c = np.repeat(grid.k2[:, None], 3, axis=1)
        parts.append(
            CurvatureSamples(
                grid.points,
                grid.k1,
                grid.k2,
                grid.weight,
                grid.labels,
                False,
                k1c,
                k2c,
                grid.weight,
                grid.abs_per_mm,
                grid.k1,
                grid.k2,
                np.zeros(len(grid.k1)),
            )
        )
    return _join(parts)


def _join(parts: list[CurvatureSamples]) -> CurvatureSamples:
    if not parts:
        z3, z = np.zeros((0, 3)), np.zeros(0)
        return CurvatureSamples(z3, z, z, z, np.zeros(0, dtype=np.int64), True, z3, z3, z, 0.0, z, z, z)

    def cat(name: str) -> np.ndarray:
        return np.concatenate([getattr(p, name) for p in parts])

    return CurvatureSamples(
        cat("points"),
        cat("k1"),
        cat("k2"),
        cat("weight"),
        cat("labels").astype(np.int64),
        all(p.exact for p in parts),
        cat("tri_k1"),
        cat("tri_k2"),
        cat("tri_area"),
        max(p.abs_per_mm for p in parts),
        cat("tri_c1"),
        cat("tri_c2"),
        cat("tri_miss"),
    )


def surface_curvature(surf: Any, pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(k1, k2) of an analytic surface (draft.Surface, oriented) at the surface points nearest to `pts` (closed
    form): plane 0, 0; cylinder
    1/r, 0; sphere 1/r, 1/r; cone cos(a) / rho, 0 (rho the distance from the axis); torus 1/r around the tube and
    cos(v) / rho along the ring (rho = R + r cos v); signs flipped where the outward normal points into the bend."""
    from cad_for_ai.lib.measure.deviation import _project_analytic

    prm, kind = surf.prm, surf.kind
    p = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
    zero = np.zeros(len(p))
    if kind == "plane":
        return zero, zero.copy()
    got = _project_analytic(kind, prm, p)  # read at the surface point (facet nodes lie inside the bend)
    if got is not None:
        p = np.where(np.isfinite(got[0]), got[0], p)
    if kind == "sphere":
        a = np.full(len(p), 1.0 / float(prm["r"]))
        b = a.copy()
    elif kind in ("cyl", "cone", "torus"):
        d = prm["d"] / np.linalg.norm(prm["d"])
        rel = p - prm["o"]
        rad = rel - np.outer(rel @ d, d)
        rho = np.linalg.norm(rad, axis=1)
        if kind == "cyl":
            a, b = np.full(len(p), 1.0 / float(prm["r"])), zero
        elif kind == "cone":
            apex = rho <= 1e-9 * max(abs(float(prm["r0"])), 1.0)
            a = np.where(apex, np.inf, math.cos(float(prm["a"])) / np.maximum(rho, 1e-300))
            b = zero
        else:
            unit = rad / np.maximum(rho, 1e-300)[:, None]
            centre = prm["o"] + float(prm["R"]) * unit
            w = p - centre
            w /= np.maximum(np.linalg.norm(w, axis=1), 1e-300)[:, None]
            cos_v = np.einsum("ij,ij->i", w, unit)
            a = np.full(len(p), 1.0 / float(prm["r"]))
            b = cos_v / np.maximum(rho, 1e-300)
    else:
        raise ValueError(f"no closed-form curvature for {kind}")
    a, b = surf.sign * a, surf.sign * b
    return np.maximum(a, b), np.minimum(a, b)


# A cone's facets fan out from its apex: k = cos(a) / rho is convex in rho, and linear interpolation over a cut of
# length rho_max / L misses its area distribution by about 0.5 / L^2 relative (5e-5 here).
APEX_LEVEL = 96


def _patch_ratio(surf: Any, pts: np.ndarray, facet: np.ndarray) -> np.ndarray:
    """Surface area over facet area near facet points `pts` (each with its facet's unit normal): the Jacobian of the
    closest-point projection onto the surface, (n . facet) / ((1 - k1 d)(1 - k2 d)), d the distance from the point
    to its foot along the outward normal n, k1 and k2 the curvatures there (+ convex)."""
    from cad_for_ai.lib.measure.deviation import _project_analytic

    got = _project_analytic(surf.kind, surf.prm, pts)
    if got is None:
        return np.ones(len(pts))
    foot, raw = got
    n = surf.sign * raw
    k1, k2 = surface_curvature(surf, foot)
    d = np.einsum("ij,ij->i", foot - pts, n)
    cos = np.clip(np.einsum("ij,ij->i", n, facet), 0.1, 1.0)
    den = (1.0 - k1 * d) * (1.0 - k2 * d)
    return np.where(np.isfinite(den) & (den > 0.1), cos / np.where(den > 0.1, den, 1.0), 1.0)


def _analytic_curvature(fid: int, corners: np.ndarray, surf: Any, area: float) -> CurvatureSamples:
    """One analytic face on its triangles: exact k1, k2 at the (projected) corners; a triangle is cut into L^2
    sub-triangles where its centroid value misses the corners' mean by more than 1e-4 x the face's largest |k| (the
    linear interpolation then misses by about 1 / L^2 of that); each (sub)triangle's area is its facet area times the
    projection's area ratio (_patch_ratio), then all are scaled to the exact face area. A cone's apex (infinite
    curvature) is read 1e-6 of the way in from it. The closed-form extremes join the samples as zero-weight points."""
    from cad_for_ai.lib.measure.deviation import tri_geometry
    from cad_for_ai.lib.measure.draft import _subdivision

    facet, facet_area, _ = tri_geometry(corners.reshape(-1, 3), np.arange(len(corners) * 3).reshape(-1, 3))
    surf.orient(corners, facet)
    cen = corners.mean(axis=1)
    k1c, k2c = (x.reshape(-1, 3) for x in surface_curvature(surf, corners.reshape(-1, 3)))
    bad = ~(np.isfinite(k1c) & np.isfinite(k2c))
    if bad.any():  # an apex corner: read just inside the triangle
        nudged = corners + 1e-6 * (cen[:, None, :] - corners)
        n1, n2 = (x.reshape(-1, 3) for x in surface_curvature(surf, nudged.reshape(-1, 3)))
        k1c, k2c = np.where(bad, n1, k1c), np.where(bad, n2, k2c)
    k1m, k2m = surface_curvature(surf, cen)
    scale = max(float(np.abs(np.concatenate([k1m, k2m])).max()), 1e-12)
    miss = np.maximum(np.abs(k1m - k1c.mean(axis=1)), np.abs(k2m - k2c.mean(axis=1)))
    level = np.clip(np.ceil(np.sqrt(miss / (1e-4 * scale))), 1, 16).astype(np.int64)
    level[bad.any(axis=1)] = APEX_LEVEL
    one = level == 1
    tk1, tk2 = [k1c[one]], [k2c[one]]
    tc1, tc2 = [k1m[one]], [k2m[one]]
    tm = [_interpolation_miss(surf, corners[one], k1c[one], k2c[one], k1m[one], k2m[one])]
    ta = [facet_area[one] * _patch_ratio(surf, cen[one], facet[one])]
    pts, p1, p2 = [cen], [k1m], [k2m]
    for lv in np.unique(level[level > 1]):
        sel = np.flatnonzero(level == lv)
        st, sub = _subdivision(int(lv))
        a, b, c = corners[sel, 0], corners[sel, 1], corners[sel, 2]
        nodes = a[:, None, :] + st[None, :, 0, None] * (b - a)[:, None, :] + st[None, :, 1, None] * (c - a)[:, None, :]
        apex = bad[sel].any(axis=1)
        if apex.any():  # keep the nodes off the apex itself
            centre = (a + b + c)[:, None, :] / 3.0
            nodes = np.where(apex[:, None, None], nodes + 1e-6 * (centre - nodes), nodes)
        n1, n2 = (x.reshape(len(sel), -1) for x in surface_curvature(surf, nodes.reshape(-1, 3)))
        tk1.append(n1[:, sub].reshape(-1, 3))
        tk2.append(n2[:, sub].reshape(-1, 3))
        sub_cen = nodes[:, sub].mean(axis=2).reshape(-1, 3)
        s1, s2 = surface_curvature(surf, sub_cen)
        tc1.append(s1)
        tc2.append(s2)
        sub_corners = nodes[:, sub].reshape(-1, 3, 3)
        tm.append(_interpolation_miss(surf, sub_corners, tk1[-1], tk2[-1], s1, s2))
        ratio = _patch_ratio(surf, sub_cen, np.repeat(facet[sel], len(sub), axis=0))
        ta.append(np.repeat(facet_area[sel] / float(lv * lv), len(sub)) * ratio)
        pts.append(nodes.reshape(-1, 3))
        p1.append(n1.reshape(-1))
        p2.append(n2.reshape(-1))
    crit = _critical_points(surf, corners)
    if len(crit):
        c1, c2 = surface_curvature(surf, crit)
        pts.append(crit)
        p1.append(c1)
        p2.append(c2)
    tri_k1, tri_k2, tri_a = np.concatenate(tk1), np.concatenate(tk2), np.concatenate(ta)
    total = float(tri_a.sum())
    tri_a = tri_a * (area / total) if total > 0 else tri_a
    points = np.concatenate(pts)
    weight = np.zeros(len(points))
    weight[: len(cen)] = facet_area * (area / max(float(facet_area.sum()), 1e-300))
    c1, c2 = np.concatenate(tc1), np.concatenate(tc2)
    finite = np.isfinite(c1) & np.isfinite(c2)
    c1, c2 = np.where(finite, c1, tri_k1.mean(axis=1)), np.where(finite, c2, tri_k2.mean(axis=1))
    miss = np.concatenate(tm)
    miss = np.where(np.isfinite(miss), miss, 0.0)
    return CurvatureSamples(
        points,
        np.concatenate(p1),
        np.concatenate(p2),
        weight,
        np.full(len(points), fid, dtype=np.int64),
        True,
        tri_k1,
        tri_k2,
        tri_a,
        0.0,
        c1,
        c2,
        miss,
    )


def _interpolation_miss(
    surf: Any, corners: np.ndarray, k1c: np.ndarray, k2c: np.ndarray, k1m: np.ndarray, k2m: np.ndarray
) -> np.ndarray:
    """Per triangle, the largest gap between the exact k1, k2 and their linear interpolation, read at the centroid
    (k1m, k2m given) and at the three edge midpoints."""
    miss = np.maximum(np.abs(k1m - k1c.mean(axis=1)), np.abs(k2m - k2c.mean(axis=1)))
    for i, j in ((0, 1), (1, 2), (2, 0)):
        e1, e2 = surface_curvature(surf, 0.5 * (corners[:, i] + corners[:, j]))
        miss = np.maximum(miss, np.abs(e1 - 0.5 * (k1c[:, i] + k1c[:, j])))
        miss = np.maximum(miss, np.abs(e2 - 0.5 * (k2c[:, i] + k2c[:, j])))
    return miss


def _critical_points(surf: Any, corners: np.ndarray) -> np.ndarray:
    """Points on the face where the curvature takes a closed-form extreme: a cone's apex (rho 0) when the face
    reaches it; a torus's outer (v = 0) and inner (v = pi) equator where the face spans them."""
    prm = surf.prm
    if surf.kind not in ("cone", "torus"):
        return np.zeros((0, 3))
    d = prm["d"] / np.linalg.norm(prm["d"])
    flat = corners.reshape(-1, 3)
    rel = flat - prm["o"]
    h = rel @ d
    rad = rel - np.outer(h, d)
    rho = np.linalg.norm(rad, axis=1)
    if surf.kind == "cone":
        size = float(np.ptp(flat, axis=0).max()) or 1.0
        apex = np.flatnonzero(rho <= 1e-9 * size)
        return flat[apex[:1]] if len(apex) else np.zeros((0, 3))
    unit = rad / np.maximum(rho, 1e-300)[:, None]
    big, small = float(prm["R"]), float(prm["r"])
    w = flat - (prm["o"] + big * unit)
    v = np.arctan2(w @ d, np.einsum("ij,ij->i", w, unit)).reshape(-1, 3)
    out = []
    for target in (0.0, math.pi):
        wrapped = np.mod(v - target + math.pi, 2.0 * math.pi) - math.pi
        lo, hi = wrapped.min(axis=1), wrapped.max(axis=1)
        hit = np.flatnonzero((lo <= 1e-12) & (hi >= -1e-12) & (hi - lo < math.pi))
        if len(hit):
            k = int(hit[0])
            u = unit.reshape(-1, 3, 3)[k].mean(axis=0)
            u /= np.linalg.norm(u)
            out.append(prm["o"] + big * u + small * math.cos(target) * u)
    return np.asarray(out, dtype=np.float64).reshape(-1, 3)


def _uv_curvature_samples(model: BrepModel, face_ids: list[int], per_face: int = 400) -> CurvatureSamples:
    """Curvature samples on the exact faces: a UV grid of about per_face points per face (inside points only),
    weighted by the area element |Su x Sv| du dv (scaled to each face's area); abs_per_mm = half the largest jump
    of k1 or k2 between neighbouring grid points (how far a value between them may be off)."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_REVERSED

    faces = model.faces()
    pts, k1s, k2s, ws, labs = [], [], [], [], []
    n = max(2, math.ceil(math.sqrt(per_face)))
    jump = 0.0
    for fid in face_ids:
        grid: dict[tuple[int, int], tuple[float, float]] = {}
        first = len(ws)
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
                grid[(i, j)] = (k1s[-1], k2s[-1])
        for (i, j), (c1, c2) in grid.items():
            for nb in ((i + 1, j), (i, j + 1)):
                if nb in grid:
                    jump = max(jump, abs(grid[nb][0] - c1), abs(grid[nb][1] - c2))
        total = float(sum(ws[first:]))
        area = float(model.face_props(fid).area_mm2)
        if total > 0:
            ws[first:] = [w * area / total for w in ws[first:]]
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
        abs_per_mm=0.5 * jump,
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
