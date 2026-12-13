"""Bounding boxes and planar hull geometry (section 8.9 measure.bbox, measure.section, measure.stability).

- Axis-aligned boxes of point sets.
- Oriented boxes: the smallest box over candidate frames, one per candidate direction n (the normals of the convex
  hull's faces, the largest by area first, and the three PCA axes): the points are projected on the plane normal to
  n and the minimum-area rectangle of that projection (rotating calipers: one side flush with a hull edge) gives the
  other two axes. A box whose face lies on a hull face is found exactly (a rotated box gives its own dimensions); the
  search is a heuristic (the true minimum-volume box need not have a face on the hull), but it turns with the part,
  so the result does not depend on its pose. B-reps: the axes are chosen this way on the vertices of the
  tessellation and the extents along them are exact (the B-rep's optimal box in that frame); OCCT's Bnd_OBB is not
  used, as its box changes with the pose of the part (a cone: 7382 to 8470 mm3 against 6981).
- Axis order: the three axes are matched to the world axes x, y, z (largest |cosine| first) and sign-normalised;
  when the axis-aligned box is as small (within 1e-9), it is the answer, so an axis-aligned part (or a sphere) gets
  the identity and obb_size_mm equals size_mm.
- 2D: convex hulls (monotone chain, counter-clockwise), the minimum-area rectangle and the width (the smallest
  distance between two parallel lines enclosing the points; rotating calipers on the hull edges).
"""

from __future__ import annotations

import itertools
from typing import Any

import numpy as np

__all__ = [
    "aabb",
    "brep_obb",
    "exact_box",
    "hull2d",
    "min_area_rect",
    "obb_points",
    "order_axes",
    "polygon_area",
    "width2d",
]

_MAX_CANDIDATES = 64
_AXES_ANGLE_DEG = 5.0  # angular deflection of the tessellation B-rep box axes are picked on


def _a(word: object) -> str:
    """The word with its indefinite article ("an other face", "a cyl face")."""
    text = str(word)
    return ("an " if text[:1].lower() in "aeiou" else "a ") + text


def aabb(points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(min corner, max corner) of points (n, 3)."""
    p = np.asarray(points, dtype=float).reshape(-1, 3)
    return p.min(axis=0), p.max(axis=0)


def hull2d(points: np.ndarray) -> np.ndarray:
    """The convex hull of 2D points, counter-clockwise, without repeated or collinear points (Andrew's monotone
    chain); fewer than three distinct points are returned as they are (sorted)."""
    raw = np.asarray(points, dtype=float).reshape(-1, 2)
    if len(raw) > 64:  # Qhull: counter-clockwise vertices in 2D
        from scipy.spatial import ConvexHull, QhullError

        try:
            hull = raw[ConvexHull(raw).vertices]
            start = int(np.lexsort((hull[:, 1], hull[:, 0]))[0])  # the monotone chain's first point
            return np.roll(hull, -start, axis=0)
        except (QhullError, ValueError):
            pass
    p = np.unique(raw, axis=0)
    if len(p) < 3:
        return p

    def cross(o: np.ndarray, a: np.ndarray, b: np.ndarray) -> float:
        return float((a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]))

    lower: list[np.ndarray] = []
    for q in p:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], q) <= 0:
            lower.pop()
        lower.append(q)
    upper: list[np.ndarray] = []
    for q in p[::-1]:
        while len(upper) >= 2 and cross(upper[-2], upper[-1], q) <= 0:
            upper.pop()
        upper.append(q)
    hull = np.array(lower[:-1] + upper[:-1])
    return hull if len(hull) >= 3 else p


def polygon_area(poly: np.ndarray) -> float:
    """Signed area of a closed 2D polygon (counter-clockwise positive; first point not repeated)."""
    p = np.asarray(poly, dtype=float).reshape(-1, 2)
    if len(p) < 3:
        return 0.0
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))


def _edge_frames(hull: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Unit direction and inward normal of every hull edge (counter-clockwise hull)."""
    e = np.roll(hull, -1, axis=0) - hull
    lengths = np.linalg.norm(e, axis=1)
    keep = lengths > 0
    u = e[keep] / lengths[keep][:, None]
    return u, np.column_stack([-u[:, 1], u[:, 0]])


def min_area_rect(points: np.ndarray) -> tuple[float, np.ndarray, np.ndarray, np.ndarray]:
    """(area, unit direction u of the first side, extents (along u, along its normal), centre) of the
    minimum-area rectangle enclosing 2D points (one side flush with a hull edge). Ties go to the direction with
    the smallest angle to +x."""
    hull = hull2d(points)
    if len(hull) < 3:
        lo, hi = hull.min(axis=0), hull.max(axis=0)
        if len(hull) == 2 and float(np.linalg.norm(hull[1] - hull[0])) > 0:
            u = (hull[1] - hull[0]) / float(np.linalg.norm(hull[1] - hull[0]))
            v = np.array([-u[1], u[0]])
            pu, pv = hull @ u, hull @ v
            ext = np.array([pu.max() - pu.min(), pv.max() - pv.min()])
            centre = u * (pu.max() + pu.min()) / 2 + v * (pv.max() + pv.min()) / 2
            return 0.0, u, ext, centre
        return 0.0, np.array([1.0, 0.0]), hi - lo, (lo + hi) / 2
    u, v = _edge_frames(hull)
    pu, pv = hull @ u.T, hull @ v.T  # (n points, n edges)
    ext_u = pu.max(axis=0) - pu.min(axis=0)
    ext_v = pv.max(axis=0) - pv.min(axis=0)
    area = ext_u * ext_v
    best = float(area.min())
    cands = np.flatnonzero(area <= best * (1 + 1e-12) + 1e-300)
    angles = np.mod(np.arctan2(u[cands, 1], u[cands, 0]), np.pi / 2)
    k = int(cands[np.argmin(np.round(angles, 12))])
    centre = u[k] * (pu[:, k].max() + pu[:, k].min()) / 2 + v[k] * (pv[:, k].max() + pv[:, k].min()) / 2
    return best, u[k], np.array([ext_u[k], ext_v[k]]), centre


def width2d(points: np.ndarray) -> tuple[float, np.ndarray]:
    """(width, unit normal of the supporting lines) of 2D points: the smallest distance between two parallel lines
    enclosing them (attained with one line along a hull edge). Fewer than three hull points: 0."""
    hull = hull2d(points)
    if len(hull) < 3:
        return 0.0, np.array([0.0, 1.0])
    _u, v = _edge_frames(hull)
    pv = hull @ v.T
    widths = pv.max(axis=0) - pv.min(axis=0)
    k = int(np.argmin(widths))
    return float(widths[k]), v[k]


def order_axes(axes: np.ndarray, sizes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Axes (rows) matched to the world axes x, y, z (the permutation with the largest sum of |cosines|; ties to
    the identity) and sign-normalised (largest component positive); sizes follow their axes."""
    from cad_for_ai.lib.measure.massprops import sign_normalised

    a = np.asarray(axes, dtype=float).reshape(3, 3)
    s = np.asarray(sizes, dtype=float).reshape(3)
    best, best_perm = -1.0, (0, 1, 2)
    for perm in itertools.permutations(range(3)):
        score = sum(abs(float(a[perm[k], k])) for k in range(3))
        if score > best + 1e-12:
            best, best_perm = score, perm
    out = np.array([sign_normalised(a[i]) for i in best_perm])
    return out, s[list(best_perm)]


def _box_in_frame(p: np.ndarray, axes: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """(centre, extents, volume) of the box of points p in the frame of `axes` (rows)."""
    q = p @ axes.T
    lo, hi = q.min(axis=0), q.max(axis=0)
    ext = hi - lo
    return ((lo + hi) / 2) @ axes, ext, float(np.prod(ext))


def _perp_basis(n: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    helper = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(n, helper)
    u /= np.linalg.norm(u)
    return u, np.cross(n, u)


def obb_points(points: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(centre, axes as rows, sizes) of the minimum-volume oriented box of points over the candidate frames of the
    module docstring, in the axis order of order_axes. Flat point sets get a zero size along their normal."""
    p = np.unique(np.asarray(points, dtype=float).reshape(-1, 3), axis=0)
    if len(p) == 0:
        return np.zeros(3), np.eye(3), np.zeros(3)
    centre0 = p.mean(axis=0)
    q = p - centre0
    _u, sv, vt = np.linalg.svd(q, full_matrices=False) if len(q) > 1 else (None, np.zeros(3), np.eye(3))
    pca: list[np.ndarray] = [vt[i] for i in range(min(3, len(vt)))]
    cands: list[np.ndarray] = []
    hull_pts = p
    scale = float(np.linalg.norm(p.max(axis=0) - p.min(axis=0))) or 1.0
    flat = len(p) < 4 or (len(sv) == 3 and float(sv[-1]) <= 1e-12 * scale * max(1.0, np.sqrt(len(p))))
    if not flat:
        from scipy.spatial import ConvexHull, QhullError

        try:
            hull = ConvexHull(p)
            hull_pts = p[hull.vertices]
            normals = hull.equations[:, :3]
            tris = p[hull.simplices]
            areas = 0.5 * np.linalg.norm(np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1)
            # one candidate per distinct plane direction, the largest total area first
            canon = np.array([n if n[int(np.argmax(np.abs(n)))] > 0 else -n for n in normals])
            key = np.round(canon, 9)
            uniq, inv = np.unique(key, axis=0, return_inverse=True)
            total = np.bincount(inv.reshape(-1), weights=areas)
            order = np.lexsort((*uniq.T[::-1], -np.round(total, 9)))
            for i in order[:_MAX_CANDIDATES]:
                n = uniq[i] / np.linalg.norm(uniq[i])
                cands.append(n)
        except (QhullError, ValueError):
            flat = True
    cands += pca  # after the hull faces, so an exact face direction wins a tie
    best: tuple[float, np.ndarray, np.ndarray, np.ndarray] | None = None
    for n in cands:
        n = n / np.linalg.norm(n)
        u, w = _perp_basis(n)
        p2 = np.column_stack([hull_pts @ u, hull_pts @ w])
        _area, d2, _ext, _c = min_area_rect(p2)
        a1 = d2[0] * u + d2[1] * w
        a1 /= np.linalg.norm(a1)
        axes = np.array([n, a1, np.cross(n, a1)])
        centre, ext, vol = _box_in_frame(hull_pts, axes)
        if flat:
            vol = float(np.prod(np.sort(ext)[1:]))  # area of the flat box
        key = round(vol, 9)
        if best is None or key < round(best[0], 9) - 1e-12 * max(1.0, abs(best[0])):
            best = (vol, centre, axes, ext)
    assert best is not None
    _vol, centre, axes, ext = best
    axes, ext = order_axes(axes, ext)
    centre, ext, _vol = _box_in_frame(p, axes)
    a_centre, a_ext, _a_vol = _box_in_frame(p, np.eye(3))
    if _measure(a_ext, flat) <= _measure(ext, flat) * (1 + 1e-9) + 1e-300:
        return a_centre, np.eye(3), a_ext  # the axis-aligned box is as small: the canonical answer
    return centre, axes, ext


def _measure(ext: np.ndarray, flat: bool) -> float:
    return float(np.prod(np.sort(ext)[1:])) if flat else float(np.prod(ext))


def exact_box(shape: Any, axes: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(centre in the world frame, extents along the rows of `axes`) of the exact box of a B-rep shape in the frame
    of orthonormal `axes` (BRepBndLib.AddOptimal on the shape turned into that frame, no triangulation)."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.TopLoc import TopLoc_Location

    from cad_for_ai.lib.measure.distance import _gp_trsf

    rot = np.asarray(axes, dtype=float).reshape(3, 3).copy()
    flip = float(np.linalg.det(rot)) < 0
    if flip:  # a location must be a rotation: turn by the right-handed frame, extents are the same
        rot[2] = -rot[2]
    moved = shape
    if not np.allclose(rot, np.eye(3), atol=0.0, rtol=0.0):
        m = np.eye(4)
        m[:3, :3] = rot
        moved = shape.Moved(TopLoc_Location(_gp_trsf(m)))
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(moved, box, False, False)
    lo, hi = box.CornerMin(), box.CornerMax()
    q_lo, q_hi = np.array([lo.X(), lo.Y(), lo.Z()]), np.array([hi.X(), hi.Y(), hi.Z()])
    return ((q_lo + q_hi) / 2) @ rot, q_hi - q_lo


def brep_obb(model: Any, *, tol_mm: float = 0.01, angle_deg: float = 2.0) -> tuple[np.ndarray, ...]:
    """(centre, axes as rows, sizes, chord tolerance) of a B-rep's oriented box: the axes obb_points picks on the
    vertices of its tessellation (chord tolerance as kernel.convert scales it, at least _AXES_ANGLE_DEG per facet:
    the axes only need the hull's directions, and a 2 deg torus takes 25 s to mesh), the exact extents along them
    (exact_box); the exact axis-aligned box when it is as small (within 1e-9). The axes depend on the tessellation
    within the chord tolerance, which is the band of obb_size_mm and obb_center_mm (a cone r10 h20: 6981.349 mm3 at
    2 deg, 6981.882 at 5 deg)."""
    from cad_for_ai.kernel.convert import chord_tolerance

    shape = model.solid()
    tol = chord_tolerance(model, tol_mm)
    pts = np.asarray(model.tessellate(tol, max(float(angle_deg), _AXES_ANGLE_DEG)).arrays()[0], dtype=float)
    _c, axes, _sizes = obb_points(pts)
    centre, sizes = exact_box(shape, axes)
    a_centre, a_sizes = exact_box(shape, np.eye(3))
    if float(np.prod(a_sizes)) <= float(np.prod(sizes)) * (1 + 1e-9):
        return a_centre, np.eye(3), a_sizes, tol  # the axis-aligned box is as small: the canonical answer
    return centre, axes, sizes, tol


# --- boxes of any model kind -----------------------------------------------------------------------------------------


def _sketch_extremes(model: Any, frame: Any = None) -> np.ndarray:
    """Points of a sketch or flat model whose bounding box is the exact box of its entities: segment ends, arc ends
    and the points of every arc where a world coordinate is extreme (cos/sin extremes within the arc's range)."""
    import math

    from cad_for_ai.lib.measure.distance import Item, _sketch_entities, plane_of, sketch_prims

    o, x, y = plane_of(model)
    if model.kind == "sketch":
        ids = tuple(int(str(e.get("id"))[1:]) for e in model.entities)
    else:
        ids = tuple(range(sum(len(v) for v in model.layers.values())))
    item = Item(model=model, kind="entity", ids=ids, names=tuple("" for _ in ids))
    pts: list[np.ndarray] = []
    for ent, ref in _sketch_entities(item):
        for prim in sketch_prims(ent, ref):
            pts.extend(prim.ends())
            if prim.kind == "arc":
                for k in range(3):
                    base = math.atan2(float(y[k]), float(x[k]))
                    for ang in (base, base + math.pi):
                        if prim.on_arc(ang % (2 * math.pi)):
                            pts.append(prim.at(ang))
                if prim.sweep >= 2 * math.pi - 1e-15:
                    pts.append(prim.at(0.0))
    if not pts:
        return np.zeros((0, 3))
    p2 = np.array(pts, dtype=float).reshape(-1, 2)
    p3 = o + p2[:, :1] * x + p2[:, 1:2] * y
    if frame is not None:
        m = np.asarray(frame, dtype=float)
        p3 = p3 @ m[:3, :3].T + m[:3, 3]
    return p3


def model_points(model: Any, frame: Any = None, *, tol_mm: float = 0.01, angle_deg: float = 2.0) -> np.ndarray:
    """Points whose hull bounds a model (in the world frame when `frame` is given): mesh and surface vertices,
    point clouds, B-rep tessellation vertices (chord tolerance as kernel.convert scales it), sketch entities sampled
    at 1e-4 mm, toolpath move ends."""
    kind = model.kind
    if kind == "mesh":
        p = np.asarray(model.arrays()[0], dtype=float)
    elif kind == "surface":
        p = np.asarray(model.verts, dtype=float)
    elif kind == "pointcloud":
        p = np.asarray(model.points, dtype=float)
    elif kind == "brep":
        from cad_for_ai.kernel.convert import chord_tolerance

        mesh = model.tessellate(chord_tolerance(model, tol_mm), angle_deg)
        p = np.asarray(mesh.arrays()[0], dtype=float)
    elif kind in ("sketch", "flat"):
        from cad_for_ai.lib.measure.distance import SAMPLE_SAGITTA_MM, Item, _sample2, _sketch_entities, plane_of
        from cad_for_ai.lib.measure.distance import sketch_prims as prims_of

        o, x, y = plane_of(model)
        if kind == "sketch":
            ids = tuple(int(str(e.get("id"))[1:]) for e in model.entities)
        else:
            ids = tuple(range(sum(len(v) for v in model.layers.values())))
        item = Item(model=model, kind="entity", ids=ids, names=tuple("" for _ in ids))
        chunks = [_sample2(pr, SAMPLE_SAGITTA_MM) for e, r in _sketch_entities(item) for pr in prims_of(e, r)]
        p2 = np.vstack(chunks) if chunks else np.zeros((0, 2))
        p = o + p2[:, :1] * x + p2[:, 1:2] * y
    elif kind == "toolpath":
        c = model.cols
        p = np.vstack(
            [
                np.column_stack([c["x0_mm"], c["y0_mm"], c["z0_mm"]]),
                np.column_stack([c["x1_mm"], c["y1_mm"], c["z1_mm"]]),
            ]
        ).astype(float)
    else:
        from cad_for_ai.core.errors import CadError

        raise CadError("E_KERNEL_MISMATCH", f"{_a(kind)} model has no geometry to bound", "pass a geometric model")
    if frame is not None:
        m = np.asarray(frame, dtype=float)
        p = p @ m[:3, :3].T + m[:3, 3]
    return p


def model_aabb(model: Any, frame: Any = None) -> tuple[np.ndarray, np.ndarray, bool]:
    """(min corner, max corner, exact) of a model's axis-aligned box in the world frame: B-reps exactly
    (BRepBndLib.AddOptimal on the placed shape), sketches and flats exactly (extreme points of lines and arcs),
    meshes, surfaces, point clouds and toolpaths from their points (exact)."""
    kind = model.kind
    if kind == "brep":
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib

        from cad_for_ai.lib.measure.distance import moved

        box = Bnd_Box()
        BRepBndLib.AddOptimal_s(moved(model.solid(), frame), box, False, False)
        lo, hi = box.CornerMin(), box.CornerMax()
        return np.array([lo.X(), lo.Y(), lo.Z()]), np.array([hi.X(), hi.Y(), hi.Z()]), True
    if kind in ("sketch", "flat"):
        p = _sketch_extremes(model, frame)
        if len(p) == 0:
            o = np.asarray(model.bbox()[0], dtype=float)
            return o, o, True
        return p.min(axis=0), p.max(axis=0), True
    p = model_points(model, frame)
    return p.min(axis=0), p.max(axis=0), True
