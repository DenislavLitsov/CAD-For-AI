"""Static stability on a flat floor (section 8.9 measure.stability).

The floor is the plane normal to `up` through the lowest point of the model along up. The support polygon is the
convex hull of the contact points within 0.01 mm of that plane (the contact patch). The part stands when its centre
of mass projects strictly inside the polygon. The tip angle is the smallest tilt that brings the centre of mass over
an edge of the polygon: atan(distance from the projected centre of mass to the edge / height of the centre of mass)
over the hull edges, and the tip edge is that edge's midpoint. Outside the polygon the angle is negative:
-atan(distance to the polygon / height), the tilt the part already has beyond its tipping point. Supports without
area (a point or a line of contact) are neutral at best: stable false, angle 0 when the centre of mass lies over
them.

Contact points. Meshes (polyhedra as given): their vertices. B-reps (exact, brep_support): a tessellation vertex
near the floor is not a contact point of the exact surface unless it lies on a flat face, so a curved bottom would
get a patch 2 sqrt(2 r 0.01) wide from the band alone (a cylinder r 5 on its side read as stable, 3 deg). Instead:
planar faces facing down whose whole extent lies within the band give their boundary (area contacts); every other
face gives its interior local minima of height (tessellation vertices polished by Newton steps on the exact surface:
the bottom point of a sphere, the bottom line of a cylinder on its side, the bottom circle of a torus lying flat);
edges and vertices count only at the floor itself (strict points: a seam 0.001 mm above the floor is no contact).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

__all__ = ["CONTACT_TOL_MM", "Stability", "brep_support", "stability"]

CONTACT_TOL_MM = 0.01
_STRICT_REL = 1e-9  # strict points count when within this fraction of the model size (+ 1e-7 mm) of the floor
_OUTLINE_SAGITTA_MM = 1e-5  # curved outlines of flat contact faces are sampled at this chord deviation


@dataclass(frozen=True)
class Stability:
    """The result of `stability` (lengths mm, angle deg, area mm2)."""

    stable: bool
    tip_angle_deg: float
    tip_edge_mm: np.ndarray
    com_height_mm: float
    support_area_mm2: float
    support_points: int
    support_perimeter_mm: float = 0.0


def _frame(up: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    helper = np.array([1.0, 0.0, 0.0]) if abs(up[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(up, helper)
    u /= np.linalg.norm(u)
    return u, np.cross(up, u)


def _segment_ends(pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The two extreme points of (nearly) collinear 2D points along their main direction (a sort by coordinates
    would follow rounding noise across the line)."""
    q = np.asarray(pts, dtype=float).reshape(-1, 2)
    centre = q.mean(axis=0)
    _u, _s, vt = np.linalg.svd(q - centre, full_matrices=False)
    along = (q - centre) @ vt[0]
    return q[int(np.argmin(along))], q[int(np.argmax(along))]


def stability(com: Any, points: Any, up: Any, tol_mm: float = CONTACT_TOL_MM, strict: Any = None) -> Stability:
    """Stand test of a body with centre of mass `com` whose surface points (n, 3) are given (mesh vertices, or the
    points of brep_support), on a floor normal to `up`. Points flagged in `strict` count only at the floor itself
    (within 1e-9 x the size + 1e-7 mm), the others within tol_mm of it."""
    from cad_for_ai.lib.measure.obb import hull2d, polygon_area

    up_v = np.asarray(up, dtype=float)
    up_v = up_v / np.linalg.norm(up_v)
    p = np.asarray(points, dtype=float).reshape(-1, 3)
    c = np.asarray(com, dtype=float)
    h = p @ up_v
    floor = float(h.min())
    scale = max(float(np.linalg.norm(p.max(axis=0) - p.min(axis=0))), 1e-9)
    near = h <= floor + tol_mm
    if strict is not None:
        exact = np.asarray(strict, dtype=bool).reshape(-1)
        near = np.where(exact, h <= floor + _STRICT_REL * scale + 1e-7, near)
    contact = p[near]
    u, w = _frame(up_v)
    c2 = np.array([c @ u, c @ w])
    height = float(c @ up_v) - floor
    pts2 = np.column_stack([contact @ u, contact @ w])
    hull = hull2d(pts2)
    base = floor * up_v

    def to3(q: np.ndarray) -> np.ndarray:
        return base + q[0] * u + q[1] * w

    area = polygon_area(hull) if len(hull) >= 3 else 0.0
    if len(hull) < 3 or area <= 1e-12 * scale * scale:
        # a point or a line of contact: neutral when the centre of mass lies over it
        if len(hull) >= 2:
            a, b = _segment_ends(pts2)
            ab = b - a
            t = min(1.0, max(0.0, float((c2 - a) @ ab) / max(float(ab @ ab), 1e-300)))
            foot = a + t * ab
            mid = (a + b) / 2
        else:
            foot = mid = hull[0] if len(hull) else c2
        off = float(np.linalg.norm(c2 - foot))
        angle = 0.0 if off <= 1e-9 * scale else -math.degrees(math.atan2(off, max(height, 1e-300)))
        return Stability(False, angle, to3(mid), height, 0.0, len(contact))
    e = np.roll(hull, -1, axis=0) - hull
    lengths = np.linalg.norm(e, axis=1)
    perimeter = float(lengths.sum())
    signed = (e[:, 0] * (c2[1] - hull[:, 1]) - e[:, 1] * (c2[0] - hull[:, 0])) / lengths  # > 0 inside (CCW)
    k = int(np.argmin(signed))
    margin = float(signed[k])
    if margin >= 0:
        stable = margin > 1e-9 * scale
        angle = math.degrees(math.atan2(margin, max(height, 1e-300)))
        edge_mid = (hull[k] + hull[(k + 1) % len(hull)]) / 2
        return Stability(stable, angle, to3(edge_mid), height, area, len(contact), perimeter)
    # outside: the distance to the polygon (the nearest edge), negative angle
    a, b = hull, np.roll(hull, -1, axis=0)
    ab = b - a
    t = np.clip(np.einsum("ij,ij->i", c2 - a, ab) / np.maximum(np.einsum("ij,ij->i", ab, ab), 1e-300), 0.0, 1.0)
    feet = a + ab * t[:, None]
    dist = np.linalg.norm(feet - c2, axis=1)
    k = int(np.argmin(dist))
    angle = -math.degrees(math.atan2(float(dist[k]), max(height, 1e-300)))
    return Stability(False, angle, to3((a[k] + b[k]) / 2), height, area, len(contact), perimeter)


# --- exact contact points of a B-rep (brep_support) ---------------------------------------------------------------


def brep_support(
    model: Any, up: Any, *, band_mm: float = CONTACT_TOL_MM, tol_mm: float = 0.01, angle_deg: float = 2.0
) -> tuple[np.ndarray, np.ndarray, float]:
    """(points (n, 3), strict flags (n,), chord tolerance) standing for a B-rep on a floor normal to `up`, in the
    model's frame (module docstring): tessellation vertices above the contact zone (they bound the part but never
    touch), boundary points of flat faces facing down (not strict), interior minima of the other faces (not
    strict), and minima of edges and the vertices near the floor (strict). Falls back to the zone's tessellation
    vertices (not strict) if no exact contact was found."""
    from cad_for_ai.kernel.convert import chord_tolerance

    up_v = np.asarray(up, dtype=float)
    up_v = up_v / np.linalg.norm(up_v)
    shape = model.solid()
    chord = chord_tolerance(model, tol_mm)
    verts = np.asarray(model.tessellate(chord, angle_deg).arrays()[0], dtype=float)
    h = verts @ up_v
    lo, hi = (np.asarray(v, dtype=float) for v in model.bbox())
    size = max(float(np.linalg.norm(hi - lo)), 1e-9)
    top = float(h.min()) + band_mm + 2.0 * chord + 1e-7  # every contact point lies below this height
    zone = h <= top
    seeds = verts[zone]
    found: list[np.ndarray] = []
    flags: list[bool] = []
    frame = _up_frame(up_v)
    for face in _faces(shape):
        if _lowest_corner(face, up_v) > top:  # a quick box first: most faces are far above the floor
            continue
        f_lo, f_hi = _height_range(face, frame)
        if f_lo > top:
            continue
        kind, normal = _surface_kind(face)
        if kind == "plane":
            if float(normal @ up_v) < 0 and f_hi - f_lo <= band_mm:
                for q in _edge_samples(face, _OUTLINE_SAGITTA_MM):  # a flat face facing down: an area contact
                    found.append(q)
                    flags.append(False)
            continue
        b_lo, b_hi = _aabb(face, 2.0 * chord + 1e-7)
        near = seeds[np.all((seeds >= b_lo) & (seeds <= b_hi), axis=1)]
        for q in _face_minima(face, near, up_v, chord, size):
            found.append(q)
            flags.append(False)
    for edge in _edges_near(shape, frame, top):
        for q in _edge_minima(edge, up_v, chord, size):
            found.append(q)
            flags.append(True)
    for q in _vertices_near(shape, up_v, top):
        found.append(q)
        flags.append(True)
    far = verts[~zone]
    if not found:  # no exact contact found (should not happen): the zone vertices, as on a mesh
        return verts, np.zeros(len(verts), dtype=bool), chord
    pts = np.vstack([far, np.array(found, dtype=float)])
    strict = np.concatenate([np.ones(len(far), dtype=bool), np.array(flags, dtype=bool)])
    return pts, strict, chord


def _up_frame(up: np.ndarray) -> np.ndarray:
    """A right-handed orthonormal frame (rows) whose third axis is `up`."""
    u, w = _frame(up)
    return np.array([u, w, up])


def _aabb(shape: Any, gap: float) -> tuple[np.ndarray, np.ndarray]:
    """A quick axis-aligned box of a sub-shape, enlarged by `gap`."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, False)
    lo, hi = box.CornerMin(), box.CornerMax()
    return _pnt(lo) - gap, _pnt(hi) + gap


def _faces(shape: Any) -> list[Any]:
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    out = []
    ex = TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        out.append(TopoDS.Face(ex.Current()))
        ex.Next()
    return out


def _height_range(shape: Any, frame: np.ndarray) -> tuple[float, float]:
    """(lowest, highest) height of a sub-shape along frame[2] (exact optimal box in the frame)."""
    from cad_for_ai.lib.measure.obb import exact_box

    centre, ext = exact_box(shape, frame)
    mid = float(centre @ frame[2])
    return mid - 0.5 * float(ext[2]), mid + 0.5 * float(ext[2])


def _surface_kind(face: Any) -> tuple[str, np.ndarray]:
    """("plane", outward normal) of a planar face, else ("curved", zeros)."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopAbs import TopAbs_REVERSED

    ad = BRepAdaptor_Surface(face, True)
    if ad.GetType() != GeomAbs_Plane:
        return "curved", np.zeros(3)
    d = ad.Plane().Axis().Direction()
    n = np.array([d.X(), d.Y(), d.Z()])
    return "plane", (-n if face.Orientation() == TopAbs_REVERSED else n)


def _edge_samples(face: Any, chord: float) -> list[np.ndarray]:
    """Points along the boundary of a face: line ends, curves at the given chord deviation."""
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    out: list[np.ndarray] = []
    ex = TopExp_Explorer(face, TopAbs_EDGE)
    while ex.More():
        ad, params = _edge_params(TopoDS.Edge(ex.Current()), chord)
        ex.Next()
        out.extend(_pnt(ad.Value(t)) for t in params)
    return out


def _edge_params(edge: Any, chord: float) -> tuple[Any, list[float]]:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.GeomAbs import GeomAbs_Line

    ad = BRepAdaptor_Curve(edge)
    u0, u1 = float(ad.FirstParameter()), float(ad.LastParameter())
    if ad.GetType() == GeomAbs_Line:
        return ad, [u0, u1]
    disc = GCPnts_QuasiUniformDeflection(ad, chord, u0, u1)
    params = [disc.Parameter(i) for i in range(1, disc.NbPoints() + 1)] if disc.IsDone() else []
    return ad, (params if len(params) >= 2 else list(np.linspace(u0, u1, 17)))


def _pnt(p: Any) -> np.ndarray:
    return np.array([p.X(), p.Y(), p.Z()], dtype=float)


def _vec(v: Any) -> np.ndarray:
    return np.array([v.X(), v.Y(), v.Z()], dtype=float)


def _face_minima(face: Any, seeds: np.ndarray, up: np.ndarray, chord: float, size: float) -> list[np.ndarray]:
    """Interior local minima of height on a curved face, from the seeds lying on it (within 2 chords): Newton steps
    on the exact surface (pseudo-inverse of the height's Hessian in u, v), kept when the slope vanishes in every
    direction, the surface is not concave there and the point lies inside the face."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt, gp_Pnt2d, gp_Vec
    from OCP.ShapeAnalysis import ShapeAnalysis_Surface
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON

    if len(seeds) == 0:
        return []
    ad = BRepAdaptor_Surface(face, True)
    projector = ShapeAnalysis_Surface(BRep_Tool.Surface_s(face))
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    p, du, dv, duu, dvv, duv = gp_Pnt(), gp_Vec(), gp_Vec(), gp_Vec(), gp_Vec(), gp_Vec()
    out: list[np.ndarray] = []
    seen: set[tuple[int, int, int]] = set()
    grid = 1e-9 * size
    for q in seeds:
        uv = projector.ValueOfUV(gp_Pnt(*map(float, q)), 1e-9)
        if projector.Gap() > 2.0 * chord + 1e-7:
            continue  # the seed lies on another face
        u, v = float(uv.X()), float(uv.Y())
        ok = False
        for _ in range(40):
            ad.D2(u, v, p, du, dv, duu, dvv, duv)
            su, sv = _vec(du), _vec(dv)
            g = np.array([su @ up, sv @ up])
            hess = np.array([[_vec(duu) @ up, _vec(duv) @ up], [_vec(duv) @ up, _vec(dvv) @ up]])
            w, basis = np.linalg.eigh(hess)
            step = np.zeros(2)
            ok = True
            for k in range(2):
                vk = basis[:, k]
                length = float(np.linalg.norm(vk[0] * su + vk[1] * sv))  # mm per unit of this parameter direction
                if length < 1e-12:
                    continue  # a degenerate direction (a pole)
                slope = float(vk @ g) / length
                curvature = float(w[k]) / (length * length)
                if curvature > 1e-9 / size:
                    step -= (float(vk @ g) / float(w[k])) * vk
                elif abs(slope) > 1e-9 or curvature < -1e-9 / size:
                    ok = False  # it descends along a straight or concave direction: no interior minimum here
            if not ok:
                break
            moved = float(np.linalg.norm(step[0] * su + step[1] * sv))
            limit = 0.25 * max(u1 - u0, v1 - v0, 1e-12)
            if float(np.linalg.norm(step)) > limit:
                step *= limit / float(np.linalg.norm(step))
            u, v = u + float(step[0]), v + float(step[1])
            if moved <= 1e-12 * size:
                break
        if not ok:
            continue
        u, v = _wrap(ad, u, v, u0, v0)
        state = BRepClass_FaceClassifier(face, gp_Pnt2d(u, v), 1e-7).State()
        if state not in (TopAbs_IN, TopAbs_ON):
            continue  # the face's lowest point is on its boundary: its edges and vertices give it
        point = _pnt(ad.Value(u, v))
        key = (round(float(point[0]) / grid), round(float(point[1]) / grid), round(float(point[2]) / grid))
        if key in seen:
            continue
        seen.add(key)
        out.append(point)
    return out


def _wrap(ad: Any, u: float, v: float, u0: float, v0: float) -> tuple[float, float]:
    """Parameters brought into the periods that start at the face's lower bounds."""
    if ad.IsUPeriodic():
        period = float(ad.UPeriod())
        u = u0 + (u - u0) % period
    if ad.IsVPeriodic():
        period = float(ad.VPeriod())
        v = v0 + (v - v0) % period
    return u, v


def _edges_near(shape: Any, frame: np.ndarray, top: float) -> list[Any]:
    """The non-degenerate edges of a shape that reach below the height `top`."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS

    from cad_for_ai.lib.measure.topology import _imap

    out = []
    for e in _imap(shape, TopAbs_EDGE):
        edge = TopoDS.Edge(e)
        if BRep_Tool.Degenerated_s(edge) or _lowest_corner(edge, frame[2]) > top:
            continue
        if _height_range(edge, frame)[0] <= top:
            out.append(edge)
    return out


def _lowest_corner(shape: Any, up: np.ndarray) -> float:
    """A lower bound of a sub-shape's height: the lowest corner of a quick axis-aligned box around it."""
    lo, hi = _aabb(shape, 0.0)
    corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    return float((corners @ up).min())


def _edge_minima(edge: Any, up: np.ndarray, chord: float, size: float) -> list[np.ndarray]:
    """The local minima of height along an edge (samples at the chord tolerance, interior minima refined by a
    bounded scalar search to 1e-12 of the edge's range); a horizontal run keeps all of its samples."""
    from scipy.optimize import minimize_scalar

    ad, params = _edge_params(edge, chord)
    t = np.array(params, dtype=float)
    hs = np.array([_pnt(ad.Value(x)) @ up for x in t])
    tight = 1e-12 * size
    out: list[np.ndarray] = []
    for i in range(len(t)):
        left = hs[i - 1] if i > 0 else np.inf
        right = hs[i + 1] if i + 1 < len(t) else np.inf
        if hs[i] > left + tight or hs[i] > right + tight:
            continue
        x = float(t[i])
        if 0 < i < len(t) - 1 and (hs[i] < left - tight or hs[i] < right - tight):
            res = minimize_scalar(
                lambda s: float(_pnt(ad.Value(s)) @ up),
                bounds=(float(t[i - 1]), float(t[i + 1])),
                method="bounded",
                options={"xatol": 1e-12 * max(abs(float(t[-1] - t[0])), 1e-12)},
            )
            x = float(res.x)
        out.append(_pnt(ad.Value(x)))
    return out


def _vertices_near(shape: Any, up: np.ndarray, top: float) -> list[np.ndarray]:
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    from OCP.TopoDS import TopoDS

    from cad_for_ai.lib.measure.topology import _imap

    out = []
    for v in _imap(shape, TopAbs_VERTEX):
        q = _pnt(BRep_Tool.Pnt_s(TopoDS.Vertex(v)))
        if float(q @ up) <= top:
            out.append(q)
    return out
