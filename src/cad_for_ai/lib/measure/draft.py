"""Draft angles against a pull direction (measure.draft).

draft = 90 deg minus the angle between the outward normal and the pull direction = asin(n . pull): +90 on faces
facing the pull, 0 on walls parallel to it, -90 on faces facing away. Faces are classified as in a CAD draft
analysis: positive (draft >= the required minimum), negative (<= -minimum) and below (|draft| < minimum, the faces
that need draft).

Every face is read on triangles that cover it (a B-rep's tessellation, whose labels are face ids + 1, or a mesh's
label groups) with the exact normal of its surface anywhere on them, never raw facet normals: B-rep planes,
cylinders, cones, spheres and tori in closed form, other B-rep faces by OCCT projection; mesh label groups by the
kernel's primitive fit (plane, cylinder, cone, sphere), others by their facet normals (method tess). Normals point
outward (oriented by the facets). Per face, with f = n . pull:
- the draft range: f at every triangle corner, at the closed-form critical points of f on the surface that lie on
  the face (cylinder and cone rulings facing along or against the pull; sphere and torus points whose normal is
  +-pull) and, on B-rep faces, along each boundary edge (sampled on the exact curve, extremes refined by golden
  section). A face whose values take both signs reaches draft 0 exactly (a face is connected).
- areas: f is interpolated linearly on each triangle from its exact corner values; a triangle whose values come near
  a threshold is first cut into sub-triangles whose normals turn by at most SUB_DEG, then the area where f lies
  between two thresholds is integrated in closed form per triangle; a face's triangle areas are scaled to its exact
  area (B-rep: BRepGProp).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from cad_for_ai.lib.measure.deviation import _project_analytic, _segment_triangle_hits, tri_geometry

__all__ = [
    "DraftFaces",
    "Surface",
    "as_direction",
    "brep_draft",
    "bucket_edges",
    "draft_deg",
    "fraction_below",
    "mesh_draft",
]

_TOKENS = {
    "+x": (1.0, 0.0, 0.0),
    "-x": (-1.0, 0.0, 0.0),
    "+y": (0.0, 1.0, 0.0),
    "-y": (0.0, -1.0, 0.0),
    "+z": (0.0, 0.0, 1.0),
    "-z": (0.0, 0.0, -1.0),
}
SUB_DEG = 0.5  # sub-triangles near a threshold turn their normals by at most this much
MAX_LEVEL = 48  # at most this many cuts per triangle side
SNAP = 1e-11  # f values this close to a threshold (or 0) are taken as equal to it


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


def fraction_below(fv: np.ndarray, t: float, *, strict: bool = True) -> np.ndarray:
    """Per triangle, the fraction of its area where the linear function with corner values fv (k, 3) is below t
    (strict) or at most t: (t - f0)^2 / ((f2 - f0)(f1 - f0)) up to the middle value, 1 - (f2 - t)^2 / ((f2 - f0)
    (f2 - f1)) above it (f0 <= f1 <= f2). The two differ only on triangles where f is t everywhere."""
    f = np.sort(np.asarray(fv, dtype=np.float64).reshape(-1, 3), axis=1)
    f0, f1, f2 = f[:, 0], f[:, 1], f[:, 2]
    out = np.where(f2 < t, 1.0, 0.0)
    flat = (f0 == f2) & (f0 == t)
    out = np.where(flat, 0.0 if strict else 1.0, out)
    out = np.where((f2 == t) & (f0 < f2), 1.0, out)
    with np.errstate(divide="ignore", invalid="ignore"):
        low = (t - f0) ** 2 / ((f2 - f0) * (f1 - f0))
        high = 1.0 - (f2 - t) ** 2 / ((f2 - f0) * (f2 - f1))
    out = np.where((f0 < t) & (t <= f1) & (f1 > f0), low, out)
    out = np.where((f1 < t) & (t < f2), high, out)
    return np.clip(np.nan_to_num(out, nan=0.0), 0.0, 1.0)


# --- face surfaces ---------------------------------------------------------------------------------------------------


@dataclass
class Surface:
    """A face's exact surface for normals: kind (plane cyl cone sphere torus) and the parameters of
    deviation._project_analytic (o, n | d, r | r0, a | R, r), with the sign that makes its normals outward."""

    kind: str
    prm: dict[str, Any]
    sign: float = 1.0

    def raw(self, pts: np.ndarray) -> np.ndarray:
        got = _project_analytic(self.kind, self.prm, np.asarray(pts, dtype=np.float64).reshape(-1, 3))
        if got is None:
            raise ValueError(f"no closed form for {self.kind}")
        return got[1]

    def normals(self, pts: np.ndarray) -> np.ndarray:
        return self.sign * self.raw(pts)

    def orient(self, corners: np.ndarray, facet: np.ndarray) -> None:
        """Set the sign so the normals agree with the (outward) facet normals at the triangle centroids."""
        raw = self.raw(corners.mean(axis=1))
        self.sign = -1.0 if float(np.einsum("ij,ij->i", raw, facet).sum()) < 0 else 1.0


def mesh_surface(model: Any, label: int, corners: np.ndarray) -> Surface | None:
    """The primitive a mesh label group fits (kernel face_props), as a Surface; None when it fits none."""
    fp = model.face_props(label)
    if fp.type == "plane" and fp.normal is not None:
        return Surface("plane", {"o": np.asarray(fp.centroid_mm, dtype=np.float64), "n": np.asarray(fp.normal)})
    if fp.type in ("cyl", "cone", "sphere") and fp.axis_point_mm is not None:
        o = np.asarray(fp.axis_point_mm, dtype=np.float64)
        if fp.type == "sphere" and fp.radius_mm:
            return Surface("sphere", {"o": o, "r": float(fp.radius_mm)})
        if fp.axis is None:
            return None
        d = np.asarray(fp.axis, dtype=np.float64)
        d = d / np.linalg.norm(d)
        if fp.type == "cyl" and fp.radius_mm:
            return Surface("cyl", {"o": o, "d": d, "r": float(fp.radius_mm)})
        if fp.type == "cone":
            # the meridian rho = r0 + h tan(a) fitted to the corners (a < 0 where the cone narrows along d)
            pts = corners.reshape(-1, 3) - o
            h = pts @ d
            rho = np.linalg.norm(pts - np.outer(h, d), axis=1)
            if float(np.ptp(h)) <= 0:
                return None
            slope, r0 = np.polyfit(h, rho, 1)
            return Surface("cone", {"o": o, "d": d, "r0": float(r0), "a": math.atan(float(slope))})
    return None


def brep_surface(face: Any) -> Surface | None:
    """The analytic surface of a B-rep face (with its location), or None for other surfaces."""
    from cad_for_ai.lib.measure.deviation import _surface_params

    kind, prm = _surface_params(face)
    # OCCT's cone: rho = RefRadius + h tan(SemiAngle) along its axis, the meridian _project_analytic reads
    return None if kind == "other" else Surface(kind, prm)


# --- per-face draft --------------------------------------------------------------------------------------------------


@dataclass
class FaceDraft:
    """One face: the range of f = n . pull, its (sub)triangles' corner values and areas (scaled to the exact face
    area), whether its normals are exact, and how much the triangle areas had to be scaled."""

    id: int
    lo: float
    hi: float
    area: float
    tri_f: np.ndarray
    tri_area: np.ndarray
    exact: bool
    sampled_deg: float = 0.0  # > 0: the range is sampled to within this many degrees
    area_rel: float = 0.0  # |exact / tessellated area - 1|: how far the triangles' area distribution may be off


@dataclass
class DraftFaces:
    """Every face's draft, and what the op reports from them."""

    faces: list[FaceDraft] = field(default_factory=list)

    @property
    def exact(self) -> bool:
        return all(f.exact for f in self.faces)

    def tri_f(self) -> np.ndarray:
        return np.concatenate([f.tri_f for f in self.faces]) if self.faces else np.zeros((0, 3))

    def tri_area(self) -> np.ndarray:
        return np.concatenate([f.tri_area for f in self.faces]) if self.faces else np.zeros(0)


def _snap(values: np.ndarray, targets: Sequence[float]) -> np.ndarray:
    out = np.asarray(values, dtype=np.float64).copy()
    for t in targets:
        out[np.abs(out - t) < SNAP] = t
    return out


def _turn_deg(normals: np.ndarray) -> np.ndarray:
    """The largest angle between the three corner normals of each triangle (k, 3, 3)."""
    a, b, c = normals[:, 0], normals[:, 1], normals[:, 2]
    dots = np.stack([np.einsum("ij,ij->i", a, b), np.einsum("ij,ij->i", b, c), np.einsum("ij,ij->i", c, a)], axis=1)
    return np.degrees(np.arccos(np.clip(dots.min(axis=1), -1.0, 1.0)))


def _subdivision(level: int) -> tuple[np.ndarray, np.ndarray]:
    """(barycentric (s, t) of the nodes, node triples of the level^2 sub-triangles) of a triangle cut `level` times
    along each side."""
    nodes = [(i, j) for i in range(level + 1) for j in range(level + 1 - i)]
    index = {ij: k for k, ij in enumerate(nodes)}
    tris = []
    for i in range(level):
        for j in range(level - i):
            tris.append((index[(i, j)], index[(i + 1, j)], index[(i, j + 1)]))
            if i + j < level - 1:
                tris.append((index[(i + 1, j)], index[(i + 1, j + 1)], index[(i, j + 1)]))
    st = np.asarray(nodes, dtype=np.float64) / level
    return st, np.asarray(tris, dtype=np.int64)


def _near_threshold(fv: np.ndarray, mid: np.ndarray, thresholds: np.ndarray) -> np.ndarray:
    """Triangles whose values (corners fv (k, 3), edge midpoints and centroid mid (k, 4)) come within their own
    curvature margin of a threshold."""
    allv = np.concatenate([fv, mid], axis=1)
    lin = np.stack(
        [
            0.5 * (fv[:, 0] + fv[:, 1]),
            0.5 * (fv[:, 1] + fv[:, 2]),
            0.5 * (fv[:, 2] + fv[:, 0]),
            fv.mean(axis=1),
        ],
        axis=1,
    )
    margin = np.abs(mid - lin).max(axis=1) + SNAP
    lo, hi = allv.min(axis=1) - margin, allv.max(axis=1) + margin
    near = np.zeros(len(fv), dtype=bool)
    for t in thresholds:
        near |= (lo < t) & (t < hi)
    return near


def _analytic_face(
    fid: int,
    corners: np.ndarray,
    surf: Surface,
    pull: np.ndarray,
    thresholds: np.ndarray,
    area: float | None,
) -> FaceDraft:
    """A face with a closed-form surface: exact corner values, sub-triangles near thresholds, critical points. With
    the exact face area given (a B-rep), each triangle stands for the surface patch over it: its area times the mean
    of 1 / (n . facet normal) at its edge midpoints (the patch-to-facet area ratio, exact to second order), then all
    are scaled to the face area; a mesh's triangles are its surface."""
    facet, facet_area, _ = tri_geometry(corners.reshape(-1, 3), np.arange(len(corners) * 3).reshape(-1, 3))
    surf.orient(corners, facet)
    nv = surf.normals(corners.reshape(-1, 3)).reshape(-1, 3, 3)
    fv = _snap(nv @ pull, thresholds)
    mids = np.stack(
        [
            0.5 * (corners[:, 0] + corners[:, 1]),
            0.5 * (corners[:, 1] + corners[:, 2]),
            0.5 * (corners[:, 2] + corners[:, 0]),
            corners.mean(axis=1),
        ],
        axis=1,
    )
    nm = surf.normals(mids.reshape(-1, 3)).reshape(-1, 4, 3)
    fm = _snap(nm @ pull, thresholds)
    if area:
        cos = np.clip(np.einsum("ikj,ij->ik", nm[:, :3], facet), 0.1, 1.0)
        facet_area = facet_area * (1.0 / cos).mean(axis=1)
    lo, hi = float(min(fv.min(), fm.min())), float(max(fv.max(), fm.max()))
    near = _near_threshold(fv, fm, thresholds) if surf.kind != "plane" else np.zeros(len(fv), dtype=bool)
    keep_f, keep_a = [fv[~near]], [facet_area[~near]]
    if near.any():
        level = np.clip(np.ceil(_turn_deg(nv[near]) / SUB_DEG), 2, MAX_LEVEL).astype(np.int64)
        idx = np.flatnonzero(near)
        for lv in np.unique(level):
            sel = idx[level == lv]
            st, sub = _subdivision(int(lv))
            a, b, c = corners[sel, 0], corners[sel, 1], corners[sel, 2]
            nodes = (
                a[:, None, :] + st[None, :, 0, None] * (b - a)[:, None, :] + st[None, :, 1, None] * (c - a)[:, None, :]
            )
            fn = _snap(surf.normals(nodes.reshape(-1, 3)) @ pull, thresholds).reshape(len(sel), -1)
            lo, hi = min(lo, float(fn.min())), max(hi, float(fn.max()))
            keep_f.append(fn[:, sub].reshape(-1, 3))
            keep_a.append(np.repeat(facet_area[sel] / float(lv * lv), len(sub)))
    crit = _critical_values(surf, pull, corners)
    if crit:
        lo, hi = min(lo, min(crit)), max(hi, max(crit))
    tri_f, tri_a = np.concatenate(keep_f), np.concatenate(keep_a)
    tess = float(facet_area.sum())
    scale = area / tess if area and tess > 0 else 1.0
    # the area ratio varies inside a triangle by about as much as the face's scaling corrects on average: twice that
    # bounds how far area is misplaced between thresholds
    return FaceDraft(fid, lo, hi, area or tess, tri_f, tri_a * scale, True, 0.0, 2.0 * abs(scale - 1.0))


FACET_DEG = 0.5  # declared accuracy of faces read by their facet normals (a mesh group that fits no primitive)


def _facet_face(
    fid: int, corners: np.ndarray, pull: np.ndarray, thresholds: np.ndarray, area: float | None
) -> FaceDraft:
    """A face read by its facet normals (constant per triangle)."""
    facet, facet_area, _ = tri_geometry(corners.reshape(-1, 3), np.arange(len(corners) * 3).reshape(-1, 3))
    f = _snap(facet @ pull, thresholds)
    tess = float(facet_area.sum())
    scale = area / tess if area and tess > 0 else 1.0
    tri_f = np.repeat(f[:, None], 3, axis=1)
    return FaceDraft(
        fid, float(f.min()), float(f.max()), area or tess, tri_f, facet_area * scale, False, FACET_DEG, 0.0
    )


# --- critical points -------------------------------------------------------------------------------------------------


def _frame(d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    helper = np.array([1.0, 0.0, 0.0]) if abs(d[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    e1 = np.cross(d, helper)
    e1 /= np.linalg.norm(e1)
    return e1, np.cross(d, e1)


def _spans_angle(corners: np.ndarray, o: np.ndarray, d: np.ndarray, direction: np.ndarray) -> bool:
    """Whether some triangle covers the half-plane from the axis (o, d) through `direction` (its corner angles
    around the axis straddle that of `direction`, within half a turn)."""
    e1, e2 = _frame(d)
    rel = corners.reshape(-1, 3) - o
    ang = np.arctan2(rel @ e2, rel @ e1).reshape(-1, 3)
    phi = math.atan2(float(direction @ e2), float(direction @ e1))
    wrapped = np.mod(ang - phi + math.pi, 2.0 * math.pi) - math.pi
    lo, hi = wrapped.min(axis=1), wrapped.max(axis=1)
    return bool(np.any((lo <= 1e-12) & (hi >= -1e-12) & (hi - lo < math.pi)))


def _ray_hits(corners: np.ndarray, start: np.ndarray, end: np.ndarray) -> bool:
    """Whether the segment start-end pierces one of the triangles."""
    k = len(corners)
    hit, _ = _segment_triangle_hits(
        np.repeat(start[None, :], k, axis=0),
        np.repeat(end[None, :], k, axis=0),
        corners[:, 0],
        corners[:, 1],
        corners[:, 2],
    )
    return bool(hit.any())


def _critical_values(surf: Surface, pull: np.ndarray, corners: np.ndarray) -> list[float]:
    """Values of f at the interior critical points of n . pull that lie on the face (closed form per surface)."""
    p = pull / np.linalg.norm(pull)
    prm = surf.prm
    out: list[float] = []
    if surf.kind in ("cyl", "cone"):
        d = prm["d"] / np.linalg.norm(prm["d"])
        perp = p - float(p @ d) * d
        if float(np.linalg.norm(perp)) < 1e-12:
            return out
        r = perp / np.linalg.norm(perp)
        for direction in (r, -r):
            if _spans_angle(corners, prm["o"], d, direction):
                out.append(float(surf.normals((prm["o"] + direction)[None, :])[0] @ p))
    elif surf.kind == "sphere":
        span = 2.0 * float(prm["r"])
        for s in (1.0, -1.0):
            if _ray_hits(corners, prm["o"], prm["o"] + s * span * p):
                out.append(s * surf.sign)
    elif surf.kind == "torus":
        d = prm["d"] / np.linalg.norm(prm["d"])
        perp = p - float(p @ d) * d
        big, small = float(prm["R"]), float(prm["r"])
        if float(np.linalg.norm(perp)) < 1e-12:
            rel = corners.reshape(-1, 3).mean(axis=0) - prm["o"]
            radial = rel - float(rel @ d) * d
            nr = float(np.linalg.norm(radial))
            dirs = [] if nr <= 0 else [(radial / nr, s * d) for s in (1.0, -1.0)]
        else:
            r = perp / np.linalg.norm(perp)
            dirs = [(r, p), (-r, p), (-r, -p), (r, -p)]
        for radial, n in dirs:
            centre = prm["o"] + big * radial
            if _ray_hits(corners, centre, centre + 2.0 * small * n):
                out.append(float(surf.normals((centre + small * n)[None, :])[0] @ p))
    return out


# --- boundary extremes (B-rep) ---------------------------------------------------------------------------------------


def _edge_extremes(edges: Sequence[Any], f_at: Callable[[np.ndarray], np.ndarray], samples: int = 33) -> list[float]:
    """min and max of f along each edge curve: sampled, then refined by golden section between the neighbours of the
    best sample (degenerate edges skipped)."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.TopoDS import TopoDS

    out: list[float] = []
    for shape in edges:
        edge = TopoDS.Edge(shape)
        if BRep_Tool.Degenerated_s(edge):
            continue
        ad = BRepAdaptor_Curve(edge)
        t0, t1 = float(ad.FirstParameter()), float(ad.LastParameter())
        if not (math.isfinite(t0) and math.isfinite(t1)) or t1 <= t0:
            continue

        def value(ts: np.ndarray, ad: Any = ad) -> np.ndarray:
            pts = np.array([[q.X(), q.Y(), q.Z()] for q in (ad.Value(float(t)) for t in ts)])
            return f_at(pts)

        ts = np.linspace(t0, t1, samples)
        fs = value(ts)
        out += [float(fs.min()), float(fs.max())]
        for sign in (1.0, -1.0):
            k = int(np.argmax(sign * fs))
            a, b = ts[max(k - 1, 0)], ts[min(k + 1, samples - 1)]
            out.append(sign * _golden_max(lambda t, s=sign: s * float(value(np.array([t]))[0]), a, b))
    return out


def _golden_max(fn: Callable[[float], float], a: float, b: float, steps: int = 40) -> float:
    """The largest value of a unimodal function on [a, b] by golden-section search (also its ends)."""
    g = (math.sqrt(5.0) - 1.0) / 2.0
    c, d = b - g * (b - a), a + g * (b - a)
    fc, fd = fn(c), fn(d)
    best = max(fn(a), fn(b), fc, fd)
    for _ in range(steps):
        if fc > fd:
            b, d, fd = d, c, fc
            c = b - g * (b - a)
            fc = fn(c)
        else:
            a, c, fc = c, d, fd
            d = a + g * (b - a)
            fd = fn(d)
        best = max(best, fc, fd)
    return best


# --- models ----------------------------------------------------------------------------------------------------------


def _thresholds(min_draft_deg: float) -> np.ndarray:
    return np.array(sorted({math.sin(math.radians(e)) for e in bucket_edges(min_draft_deg)}))


def mesh_draft(model: Any, pull: np.ndarray, min_draft_deg: float) -> DraftFaces:
    """Draft of a mesh: every label group with its fitted primitive's normals (facet normals when none fits)."""
    verts, tris, _ = model.arrays()
    t = np.asarray(tris, dtype=np.int64)
    corners_all = np.asarray(verts, dtype=np.float64)[t]
    thresholds = _thresholds(min_draft_deg)
    out = DraftFaces()
    for label, idx in sorted(model.label_groups().items()):
        corners = corners_all[np.asarray(idx, dtype=np.int64)]
        surf = mesh_surface(model, int(label), corners)
        if surf is None:
            out.faces.append(_facet_face(int(label), corners, pull, thresholds, None))
        else:
            out.faces.append(_analytic_face(int(label), corners, surf, pull, thresholds, None))
    return out


def brep_draft(model: Any, mesh: Any, pull: np.ndarray, min_draft_deg: float) -> DraftFaces:
    """Draft of a B-rep read on its tessellation `mesh` (labels = face id + 1): analytic faces exact (closed-form
    normals, critical points, refined boundary extremes), other faces by OCCT normals at the triangle corners and
    along their edges (sampled); triangle areas scaled to each face's exact area."""
    from OCP.TopAbs import TopAbs_EDGE

    from cad_for_ai.lib.measure.deviation import _project_generic, shape_list

    verts, tris, labels = mesh.arrays()
    t = np.asarray(tris, dtype=np.int64)
    corners_all = np.asarray(verts, dtype=np.float64)[t]
    lab = np.asarray(labels, dtype=np.int64)
    order = np.argsort(lab, kind="stable")
    cuts = np.searchsorted(lab[order], np.arange(len(model.faces()) + 2))
    thresholds = _thresholds(min_draft_deg)
    faces = model.faces() if model.sheet is None else []
    out = DraftFaces()
    for fid in range(len(model.faces())):
        corners = corners_all[order[cuts[fid + 1] : cuts[fid + 2]]]
        if not len(corners):
            continue
        area = float(model.face_props(fid).area_mm2)
        surf = brep_surface(faces[fid]) if faces else None
        if not faces:
            out.faces.append(_facet_face(fid, corners, pull, thresholds, area))
            continue
        edges = shape_list(faces[fid], TopAbs_EDGE)
        if surf is not None:
            face = _analytic_face(fid, corners, surf, pull, thresholds, area)
            if surf.kind != "plane":
                ext = _edge_extremes(edges, lambda pts, s=surf: s.normals(pts) @ pull)
                if ext:
                    face.lo, face.hi = min(face.lo, min(ext)), max(face.hi, max(ext))
            out.faces.append(face)
            continue
        out.faces.append(_generic_face(fid, faces[fid], corners, edges, pull, thresholds, area, _project_generic))
    return out


def _generic_face(
    fid: int,
    face: Any,
    corners: np.ndarray,
    edges: Sequence[Any],
    pull: np.ndarray,
    thresholds: np.ndarray,
    area: float,
    project: Any,
) -> FaceDraft:
    """A face without a closed form (B-spline, offset, ...): OCCT normals at the triangle corners and along the
    edges, oriented by the facets; the range is sampled (sampled_deg: half the widest turn between the corner
    normals of a triangle)."""
    facet, facet_area, _ = tri_geometry(corners.reshape(-1, 3), np.arange(len(corners) * 3).reshape(-1, 3))
    flat = corners.reshape(-1, 3)
    _, nrm = project(face, flat)
    ref = np.repeat(facet, 3, axis=0)
    bad = ~np.all(np.isfinite(nrm), axis=1)
    nrm[bad] = ref[bad]
    nrm = np.where((np.einsum("ij,ij->i", nrm, ref) < 0)[:, None], -nrm, nrm)
    nv = nrm.reshape(-1, 3, 3)
    fv = _snap(nv @ pull, thresholds)
    lo, hi = float(fv.min()), float(fv.max())
    mean = facet.mean(axis=0)

    def f_at(pts: np.ndarray) -> np.ndarray:
        _, n = project(face, pts)
        ok = np.all(np.isfinite(n), axis=1)
        n = np.where(ok[:, None], n, mean)
        n = np.where((n @ mean < 0)[:, None], -n, n)
        return n @ pull

    ext = _edge_extremes(edges, f_at, samples=17)
    if ext:
        lo, hi = min(lo, min(ext)), max(hi, max(ext))
    tess = float(facet_area.sum())
    scale = area / tess if tess > 0 else 1.0
    turn = float(_turn_deg(nv).max()) if len(nv) else 0.0
    return FaceDraft(fid, lo, hi, area, fv, facet_area * scale, False, max(turn / 2.0, 1e-6), 2.0 * abs(scale - 1.0))
