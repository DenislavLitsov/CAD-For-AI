"""Entity geometry and distances (section 8.9): what a selection is in the world frame (assembly parts placed at a
pose), exact minimum and maximum distances, directions for angles, radii, point queries and ray casts.

Paths, most exact first (section 2.5 rule 1):
- B-rep entities and constructs (point, axis, plane): BRepExtrema_DistShapeShape on the exact shapes; bodies and
  whole models are solids, so a point or a solid inside another solid is at distance 0 (BRepClass3d).
- Sketch and flat entities in one plane: exact 2D geometry of lines, arcs and circles (closest points of every
  candidate pair: end points, feet of normals, centre lines, intersections).
- Everything else: triangles, segments and points ("soups") with exact point-triangle, segment-segment and
  segment-triangle primitives; candidates from a cKDTree within the best vertex distance found; meshes are
  polygon-exact, B-reps mixed with meshes are tessellated (method tess, accuracy = the chord tolerance) and sketch
  entities out of plane are sampled at 1e-4 mm. Bodies of meshes are solids (winding numbers).
- Maximum distances are attained at vertices of the convex hulls (B-reps through their tessellation).

Directions (measure.angle): planar faces give their outward normal (oriented), line edges and axes their direction,
circles their axis (unoriented), and Dir3 values themselves (oriented). Curved faces count by their surface normal,
which makes one angle with a direction only along the face's axis: a cylinder wall is at 90 deg to its axis, a cone
at 90 deg -+ its half angle (a 45 deg chamfer cone reads 45 deg against the bed). Radii: cylinders, cones (at the
centroid's height), spheres, tori (tube radius), circles and arcs; meshes through primitive fits.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError

__all__ = [
    "SAMPLE_SAGITTA_MM",
    "Circle",
    "Direction",
    "Distance",
    "Item",
    "Soup",
    "angle_between",
    "closest_on_segments",
    "closest_on_triangles",
    "direction_of",
    "items_of",
    "max_distance",
    "min_distance",
    "param_errors",
    "point_query",
    "radius_of",
    "ray_cast",
    "require_solid",
    "segment_segment",
    "sketch_prims",
    "tri_tri",
]

SAMPLE_SAGITTA_MM = 1e-4  # sketch and flat curves out of their plane are sampled at this chord deviation
_EPS = 1e-12


def _a(word: object) -> str:
    """The word with its indefinite article ("an other face", "a cyl face")."""
    text = str(word)
    return ("an " if text[:1].lower() in "aeiou" else "a ") + text


@contextmanager
def param_errors(name: str) -> Iterator[None]:
    """Name `param` on the parameter and ambiguous-reference errors raised inside that name none (section 4.8:
    parameter errors carry param)."""
    try:
        yield
    except CadError as err:
        if err.param is None and err.code in ("E_PARAM_TYPE", "E_PARAM_RANGE", "E_REF_AMBIGUOUS"):
            err.param = name
        raise


# --- vectorised exact primitives ---------------------------------------------------------------------------------


def _dot(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.einsum("ij,ij->i", a, b)


def closest_on_segments(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The closest point on each segment a-b to each point p (rows paired; works in 2D and 3D)."""
    ab = b - a
    den = _dot(ab, ab)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(den > 0, _dot(p - a, ab) / np.where(den > 0, den, 1.0), 0.0)
    t = np.clip(t, 0.0, 1.0)
    return a + ab * t[:, None]


def closest_on_triangles(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """The closest point on each triangle (a, b, c) to each point p (rows paired): Ericson's Voronoi-region test,
    vectorised; degenerate triangles fall back to their closest edge."""
    ab, ac, ap = b - a, c - a, p - a
    d1, d2 = _dot(ab, ap), _dot(ac, ap)
    bp = p - b
    d3, d4 = _dot(ab, bp), _dot(ac, bp)
    cp = p - c
    d5, d6 = _dot(ab, cp), _dot(ac, cp)
    vc = d1 * d4 - d3 * d2
    vb = d5 * d2 - d1 * d6
    va = d3 * d6 - d5 * d4
    out = np.empty_like(p)
    done = np.zeros(len(p), dtype=bool)

    def put(mask: np.ndarray, value: np.ndarray) -> None:
        m = mask & ~done
        out[m] = value[m]
        done[m] = True

    with np.errstate(divide="ignore", invalid="ignore"):
        put((d1 <= 0) & (d2 <= 0), a)
        put((d3 >= 0) & (d4 <= d3), b)
        v = d1 / (d1 - d3)
        put((vc <= 0) & (d1 >= 0) & (d3 <= 0), a + ab * v[:, None])
        put((d6 >= 0) & (d5 <= d6), c)
        w = d2 / (d2 - d6)
        put((vb <= 0) & (d2 >= 0) & (d6 <= 0), a + ac * w[:, None])
        w2 = (d4 - d3) / ((d4 - d3) + (d5 - d6))
        put((va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0), b + (c - b) * w2[:, None])
        den = va + vb + vc
        good = np.abs(den) > _EPS * np.maximum(1.0, np.abs(va) + np.abs(vb) + np.abs(vc))
        inside = a + ab * (vb / den)[:, None] + ac * (vc / den)[:, None]
        put(good, inside)
    rest = ~done
    if rest.any():  # degenerate triangles: the closest of their three edges
        q = p[rest]
        cands = [
            closest_on_segments(q, a[rest], b[rest]),
            closest_on_segments(q, b[rest], c[rest]),
            closest_on_segments(q, c[rest], a[rest]),
        ]
        dist = np.stack([np.linalg.norm(x - q, axis=1) for x in cands], axis=1)
        best = np.argmin(dist, axis=1)
        out[rest] = np.stack(cands, axis=1)[np.arange(len(q)), best]
    return out


def segment_segment(p1: np.ndarray, q1: np.ndarray, p2: np.ndarray, q2: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Closest points (c1 on p1-q1, c2 on p2-q2) of paired segments (Ericson 5.1.9, vectorised; 2D or 3D)."""
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a, e, f = _dot(d1, d1), _dot(d2, d2), _dot(d2, r)
    c, b = _dot(d1, r), _dot(d1, d2)
    tiny = _EPS * np.maximum(1.0, np.maximum(a, e))
    with np.errstate(divide="ignore", invalid="ignore"):
        den = a * e - b * b
        s = np.where(np.abs(den) > tiny * np.maximum(a, e), np.clip((b * f - c * e) / den, 0.0, 1.0), 0.0)
        t = np.where(e > tiny, (b * s + f) / e, 0.0)
        low, high = t < 0.0, t > 1.0
        t = np.clip(t, 0.0, 1.0)
        s = np.where(low, np.where(a > tiny, np.clip(-c / a, 0.0, 1.0), 0.0), s)
        s = np.where(high, np.where(a > tiny, np.clip((b - c) / a, 0.0, 1.0), 0.0), s)
        # a point-like first segment
        s = np.where(a <= tiny, 0.0, s)
        t = np.where(a <= tiny, np.where(e > tiny, np.clip(f / e, 0.0, 1.0), 0.0), t)
    return p1 + d1 * s[:, None], p2 + d2 * t[:, None]


def segment_hits_triangle(
    p: np.ndarray, q: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """(hit mask, hit point) of paired segments p-q crossing triangles (Moller-Trumbore on the segment; a segment
    lying in the triangle's plane is not a hit: its touching points are found as vertex or edge distances)."""
    d = q - p
    e1, e2 = b - a, c - a
    h = np.cross(d, e2)
    det = _dot(e1, h)
    scale = np.maximum(1.0, np.linalg.norm(d, axis=1) * np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1))
    ok = np.abs(det) > _EPS * scale
    with np.errstate(divide="ignore", invalid="ignore"):
        inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        s = p - a
        u = inv * _dot(s, h)
        qv = np.cross(s, e1)
        v = inv * _dot(d, qv)
        t = inv * _dot(e2, qv)
    tol = 1e-12
    hit = ok & (u >= -tol) & (v >= -tol) & (u + v <= 1 + tol) & (t >= -tol) & (t <= 1 + tol)
    return hit, p + d * np.clip(t, 0.0, 1.0)[:, None]


def _best(cands: Sequence[tuple[np.ndarray, np.ndarray]]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Row-wise the closest of several candidate point pairs: (distance, point a, point b)."""
    pa = np.stack([c[0] for c in cands], axis=1)
    pb = np.stack([c[1] for c in cands], axis=1)
    dist = np.linalg.norm(pa - pb, axis=2)
    k = np.argmin(dist, axis=1)
    rows = np.arange(len(k))
    return dist[rows, k], pa[rows, k], pb[rows, k]


def tri_tri(ta: np.ndarray, tb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Exact minimum distance of paired triangles (n, 3, 3): 0 where they intersect, else the closest of the six
    vertex-triangle and nine edge-edge pairs. Returns (distance, point on a, point on b)."""
    cands: list[tuple[np.ndarray, np.ndarray]] = []
    for i in range(3):
        cands.append((ta[:, i], closest_on_triangles(ta[:, i], tb[:, 0], tb[:, 1], tb[:, 2])))
        cands.append((closest_on_triangles(tb[:, i], ta[:, 0], ta[:, 1], ta[:, 2]), tb[:, i]))
    for i in range(3):
        for j in range(3):
            cands.append(segment_segment(ta[:, i], ta[:, (i + 1) % 3], tb[:, j], tb[:, (j + 1) % 3]))
    dist, pa, pb = _best(cands)
    for i in range(3):
        hit, at = segment_hits_triangle(ta[:, i], ta[:, (i + 1) % 3], tb[:, 0], tb[:, 1], tb[:, 2])
        dist, pa, pb = np.where(hit, 0.0, dist), np.where(hit[:, None], at, pa), np.where(hit[:, None], at, pb)
        hit, at = segment_hits_triangle(tb[:, i], tb[:, (i + 1) % 3], ta[:, 0], ta[:, 1], ta[:, 2])
        dist, pa, pb = np.where(hit, 0.0, dist), np.where(hit[:, None], at, pa), np.where(hit[:, None], at, pb)
    return dist, pa, pb


def _seg_tri(s: np.ndarray, t: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Exact minimum distance of paired segments (n, 2, 3) and triangles (n, 3, 3)."""
    cands = [
        (s[:, 0], closest_on_triangles(s[:, 0], t[:, 0], t[:, 1], t[:, 2])),
        (s[:, 1], closest_on_triangles(s[:, 1], t[:, 0], t[:, 1], t[:, 2])),
    ]
    for j in range(3):
        cands.append(segment_segment(s[:, 0], s[:, 1], t[:, j], t[:, (j + 1) % 3]))
    dist, pa, pb = _best(cands)
    hit, at = segment_hits_triangle(s[:, 0], s[:, 1], t[:, 0], t[:, 1], t[:, 2])
    return np.where(hit, 0.0, dist), np.where(hit[:, None], at, pa), np.where(hit[:, None], at, pb)


# --- soups: points, segments and triangles with refs ---------------------------------------------------------------


@dataclass
class Soup:
    """Points (n, 3), segments (n, 2, 3) and triangles (n, 3, 3) in the world frame, each with an index into `refs`;
    `inside` (when set) tells which points lie inside the solid the soup bounds (solid semantics)."""

    points: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))
    point_ref: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.int64))
    segs: np.ndarray = field(default_factory=lambda: np.zeros((0, 2, 3)))
    seg_ref: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.int64))
    tris: np.ndarray = field(default_factory=lambda: np.zeros((0, 3, 3)))
    tri_ref: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.int64))
    refs: list[str] = field(default_factory=list)
    inside: Callable[[np.ndarray], np.ndarray] | None = None

    def add(self, other: Soup) -> None:
        """Append another soup (refs re-indexed)."""
        off = len(self.refs)
        self.refs.extend(other.refs)
        self.points = np.vstack([self.points, other.points])
        self.point_ref = np.concatenate([self.point_ref, other.point_ref + off])
        self.segs = np.concatenate([self.segs, other.segs])
        self.seg_ref = np.concatenate([self.seg_ref, other.seg_ref + off])
        self.tris = np.concatenate([self.tris, other.tris])
        self.tri_ref = np.concatenate([self.tri_ref, other.tri_ref + off])
        if other.inside is not None:
            mine = self.inside
            if mine is None:
                self.inside = other.inside
            else:
                theirs = other.inside
                self.inside = lambda p: mine(p) | theirs(p)

    def vertices(self) -> tuple[np.ndarray, np.ndarray]:
        """Every vertex with the ref index of its primitive."""
        pts = [self.points, self.segs.reshape(-1, 3), self.tris.reshape(-1, 3)]
        refs = [self.point_ref, np.repeat(self.seg_ref, 2), np.repeat(self.tri_ref, 3)]
        return np.vstack(pts), np.concatenate(refs)

    def empty(self) -> bool:
        """True when the soup holds no primitive."""
        return len(self.points) + len(self.segs) + len(self.tris) == 0


def _atoms(s: Soup) -> list[tuple[str, np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
    """(kind, primitives, ref index, centre, radius) per primitive kind present."""
    out = []
    if len(s.points):
        out.append(("p", s.points, s.point_ref, s.points, np.zeros(len(s.points))))
    if len(s.segs):
        c = s.segs.mean(axis=1)
        out.append(("s", s.segs, s.seg_ref, c, np.linalg.norm(s.segs - c[:, None], axis=2).max(axis=1)))
    if len(s.tris):
        c = s.tris.mean(axis=1)
        out.append(("t", s.tris, s.tri_ref, c, np.linalg.norm(s.tris - c[:, None], axis=2).max(axis=1)))
    return out


def _pair(ka: str, xa: np.ndarray, kb: str, xb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Exact distances of paired primitives of kinds p (point), s (segment), t (triangle)."""
    if ka > kb:  # canonical order p < s < t; swap the result back
        d, pb, pa = _pair(kb, xb, ka, xa)
        return d, pa, pb
    if (ka, kb) == ("p", "p"):
        return np.linalg.norm(xa - xb, axis=1), xa, xb
    if (ka, kb) == ("p", "s"):
        pb = closest_on_segments(xa, xb[:, 0], xb[:, 1])
        return np.linalg.norm(xa - pb, axis=1), xa, pb
    if (ka, kb) == ("p", "t"):
        pb = closest_on_triangles(xa, xb[:, 0], xb[:, 1], xb[:, 2])
        return np.linalg.norm(xa - pb, axis=1), xa, pb
    if (ka, kb) == ("s", "s"):
        pa, pb = segment_segment(xa[:, 0], xa[:, 1], xb[:, 0], xb[:, 1])
        return np.linalg.norm(pa - pb, axis=1), pa, pb
    if (ka, kb) == ("s", "t"):
        return _seg_tri(xa, xb)
    return tri_tri(xa, xb)


@dataclass
class Distance:
    """A distance with its closest (or farthest) points and the refs of the entities they lie on."""

    distance_mm: float
    point_a: np.ndarray
    point_b: np.ndarray
    ref_a: str
    ref_b: str
    method: str
    abs_mm: float


def _pick(d: np.ndarray, pa: np.ndarray, pb: np.ndarray, ra: np.ndarray, rb: np.ndarray, scale: float) -> int:
    """The index of the smallest distance; ties (within 1e-9 x scale) go to the smallest point a, then b, rounded to
    1e-9 x scale, so the answer does not depend on the candidate order."""
    best = float(d.min())
    near = np.flatnonzero(d <= best + 1e-9 * scale)
    if len(near) == 1:
        return int(near[0])
    q = 1e-9 * scale
    keys = np.column_stack([np.round(pa[near] / q), np.round(pb[near] / q)])
    order = np.lexsort(keys.T[::-1])
    return int(near[order[0]])


def soup_min(a: Soup, b: Soup, *, upper: float | None = None) -> tuple[float, np.ndarray, np.ndarray, int, int]:
    """Exact minimum distance between two soups: (distance, point a, point b, ref index a, ref index b). Solid
    soups (with `inside`) contain the other soup's points: a vertex of b inside a (or of a inside b) gives 0 with
    ref index -1 for the containing side (the point lies on none of its faces). With `upper`, pairs farther apart
    than it are not examined: a result above `upper` is then only a bound."""
    from scipy.spatial import cKDTree

    va, ra = a.vertices()
    vb, rb = b.vertices()
    if len(va) == 0 or len(vb) == 0:
        raise CadError("E_REF_NOT_FOUND", "an entity set has no geometry to measure", "select faces, edges or points")
    lo = np.minimum(va.min(axis=0), vb.min(axis=0))
    hi = np.maximum(va.max(axis=0), vb.max(axis=0))
    scale = max(float(np.linalg.norm(hi - lo)), 1e-9)
    for solid, other, other_ref, rev in ((a, vb, rb, False), (b, va, ra, True)):
        if solid.inside is not None and len(other):
            # one vertex per entity of the other side: an entity inside the solid without crossing its surface lies
            # wholly inside; one that crosses it meets the surface (distance 0 from the primitives below)
            _, probe = np.unique(other_ref, return_index=True)
            inside = probe[np.flatnonzero(solid.inside(other[probe]))]
            if len(inside):
                # the point lies inside the other solid, on none of its faces: that side has no ref (-1)
                p = other[inside[0]]
                ref_other = other_ref[inside[0]]
                if rev:
                    return 0.0, p, p, int(ref_other), -1
                return 0.0, p, p, -1, int(ref_other)
    tree = cKDTree(vb)
    dv, iv = tree.query(va)
    ub = float(dv.min())
    if upper is not None:
        ub = min(ub, float(upper))
    best: tuple[np.ndarray, ...] | None = None
    atoms_b = _atoms(b)
    for ka, xa, refa, ca, rad_a in _atoms(a):
        for kb, xb, refb, cb, rad_b in atoms_b:
            tb = cKDTree(cb)
            reach = ub + rad_a + float(rad_b.max()) + 1e-9 * scale
            hits = tb.query_ball_point(ca, r=reach)
            ia = np.repeat(np.arange(len(ca)), [len(h) for h in hits])
            if len(ia) == 0:
                continue
            ib = np.concatenate([np.asarray(h, dtype=np.int64) for h in hits])
            keep = np.linalg.norm(ca[ia] - cb[ib], axis=1) <= ub + rad_a[ia] + rad_b[ib] + 1e-9 * scale
            ia, ib = ia[keep], ib[keep]
            for start in range(0, len(ia), 200_000):
                sa, sb = ia[start : start + 200_000], ib[start : start + 200_000]
                d, pa, pb = _pair(ka, xa[sa], kb, xb[sb])
                chunk = (d, pa, pb, refa[sa], refb[sb])
                best = chunk if best is None else tuple(np.concatenate([x, y]) for x, y in zip(best, chunk))  # type: ignore[assignment]
    if best is None:  # only vertex pairs (cannot happen with candidates found above, kept for safety)
        k = int(np.argmin(dv))
        return float(dv[k]), va[k], vb[iv[k]], int(ra[k]), int(rb[iv[k]])
    d, pa, pb, refa, refb = best
    k = _pick(d, pa, pb, refa, refb, scale)
    return float(d[k]), pa[k], pb[k], int(refa[k]), int(refb[k])


def _nearest_ref(s: Soup, p: np.ndarray) -> int:
    """The ref index of the primitive of a soup nearest to a point."""
    probe = Soup(points=p[None, :], point_ref=np.zeros(1, dtype=np.int64), refs=["p"])
    s2 = Soup(points=s.points, point_ref=s.point_ref, segs=s.segs, seg_ref=s.seg_ref, tris=s.tris, tri_ref=s.tri_ref)
    s2.refs = s.refs
    _d, _pa, _pb, ref, _rp = soup_min(s2, probe)
    return ref


def _hull_points(p: np.ndarray) -> np.ndarray:
    """The vertices of the convex hull of points (all points when there are few or they are flat)."""
    if len(p) <= 64:
        return p
    from scipy.spatial import ConvexHull, QhullError

    try:
        return p[ConvexHull(p).vertices]
    except (QhullError, ValueError):
        return np.unique(p, axis=0)


def farthest_pair(pa: np.ndarray, pb: np.ndarray) -> tuple[float, int, int]:
    """(max distance, index in pa, index in pb) over all point pairs, searched over hull vertices with a bound
    (|a - c_b| + R_b) that skips points which cannot win."""
    ia_all = np.arange(len(pa))
    ib_all = np.arange(len(pb))
    ha = _hull_points(pa)
    hb = _hull_points(pb)
    map_a = ia_all if len(ha) == len(pa) else _index_of(pa, ha)
    map_b = ib_all if len(hb) == len(pb) else _index_of(pb, hb)
    cb = hb.mean(axis=0)
    rb = float(np.linalg.norm(hb - cb, axis=1).max())
    bound = np.linalg.norm(ha - cb, axis=1) + rb
    order = np.argsort(-bound, kind="stable")
    best, bi, bj = -1.0, 0, 0
    for k in order:
        if bound[k] < best:
            break
        d = np.linalg.norm(hb - ha[k], axis=1)
        j = int(np.argmax(d))
        if d[j] > best + 1e-12:
            best, bi, bj = float(d[j]), int(k), j
    return best, int(map_a[bi]), int(map_b[bj])


def _index_of(full: np.ndarray, sub: np.ndarray) -> np.ndarray:
    lookup = {tuple(r): i for i, r in enumerate(full.tolist())}
    return np.array([lookup[tuple(r)] for r in sub.tolist()], dtype=np.int64)


# --- 2D exact geometry of sketch and flat entities -------------------------------------------------------------------


@dataclass(frozen=True)
class Prim2:
    """A 2D primitive: kind "seg" (p0, p1), "arc" (c, r, a0 rad, sweep rad, counter-clockwise; 2 pi = circle) or
    "pt" (p0); ref names the entity."""

    kind: str
    p0: tuple[float, float] = (0.0, 0.0)
    p1: tuple[float, float] = (0.0, 0.0)
    c: tuple[float, float] = (0.0, 0.0)
    r: float = 0.0
    a0: float = 0.0
    sweep: float = 0.0
    ref: str = ""

    def at(self, ang: float) -> np.ndarray:
        """The point of an arc at an angle (rad)."""
        return np.array([self.c[0] + self.r * math.cos(ang), self.c[1] + self.r * math.sin(ang)])

    def on_arc(self, ang: float) -> bool:
        """True when angle `ang` lies on the arc."""
        if self.sweep >= 2 * math.pi - 1e-15:
            return True
        return (ang - self.a0) % (2 * math.pi) <= self.sweep + 1e-12

    def ends(self) -> list[np.ndarray]:
        """The end points (a seg's two ends, an arc's two ends, none for a circle, the point of a pt)."""
        if self.kind == "seg":
            return [np.array(self.p0), np.array(self.p1)]
        if self.kind == "pt":
            return [np.array(self.p0)]
        if self.sweep >= 2 * math.pi - 1e-15:
            return []
        return [self.at(self.a0), self.at(self.a0 + self.sweep)]

    def length(self) -> float:
        """Exact length (seg, arc r x sweep, pt 0)."""
        if self.kind == "seg":
            return float(math.dist(self.p0, self.p1))
        if self.kind == "arc":
            return self.r * self.sweep
        return 0.0


def _closest2(prim: Prim2, q: np.ndarray) -> np.ndarray:
    if prim.kind == "pt":
        return np.array(prim.p0)
    if prim.kind == "seg":
        return closest_on_segments(q[None, :], np.array([prim.p0]), np.array([prim.p1]))[0]
    d = q - np.array(prim.c)
    ang = math.atan2(d[1], d[0]) if float(np.hypot(d[0], d[1])) > 0 else prim.a0
    if prim.on_arc(ang):
        return prim.at(ang)
    ends = prim.ends()
    return min(ends, key=lambda e: float(np.linalg.norm(e - q)))


def _farthest2(prim: Prim2, q: np.ndarray) -> np.ndarray:
    if prim.kind == "pt":
        return np.array(prim.p0)
    if prim.kind == "seg":
        ends = prim.ends()
        return max(ends, key=lambda e: float(np.linalg.norm(e - q)))
    d = q - np.array(prim.c)
    cands = prim.ends()
    ang = math.atan2(d[1], d[0]) + math.pi if float(np.hypot(d[0], d[1])) > 0 else prim.a0
    if prim.on_arc(ang % (2 * math.pi)):
        cands.append(prim.at(ang))
    return max(cands, key=lambda e: float(np.linalg.norm(e - q)))


def _intersections2(a: Prim2, b: Prim2) -> list[np.ndarray]:
    """Intersection points of two primitives (segments and arcs)."""
    out: list[np.ndarray] = []
    if a.kind == "pt" or b.kind == "pt":
        return out
    if a.kind == "arc" and b.kind == "seg":
        a, b = b, a
    if a.kind == "seg" and b.kind == "seg":
        p, q = segment_segment(np.array([a.p0]), np.array([a.p1]), np.array([b.p0]), np.array([b.p1]))
        if float(np.linalg.norm(p[0] - q[0])) <= 1e-12 * (1 + float(np.abs(p).max())):
            out.append(p[0])
        return out
    if a.kind == "seg":  # seg - arc: the line meets the circle
        p0, p1, c = np.array(a.p0), np.array(a.p1), np.array(b.c)
        d = p1 - p0
        f = p0 - c
        aa, bb, cc = float(d @ d), 2 * float(f @ d), float(f @ f) - b.r * b.r
        disc = bb * bb - 4 * aa * cc
        if aa == 0 or disc < 0:
            return out
        for t in {(-bb - math.sqrt(disc)) / (2 * aa), (-bb + math.sqrt(disc)) / (2 * aa)}:
            if -1e-12 <= t <= 1 + 1e-12:
                p = p0 + d * min(max(t, 0.0), 1.0)
                v = p - c
                if b.on_arc(math.atan2(v[1], v[0]) % (2 * math.pi)):
                    out.append(p)
        return out
    c1, c2 = np.array(a.c), np.array(b.c)
    d = float(np.linalg.norm(c2 - c1))
    if d == 0 or d > a.r + b.r or d < abs(a.r - b.r):
        return out
    x = (d * d + a.r * a.r - b.r * b.r) / (2 * d)
    h = math.sqrt(max(a.r * a.r - x * x, 0.0))
    u = (c2 - c1) / d
    n = np.array([-u[1], u[0]])
    for p in (c1 + u * x + n * h, c1 + u * x - n * h):
        va, vb = p - c1, p - c2
        if a.on_arc(math.atan2(va[1], va[0]) % (2 * math.pi)) and b.on_arc(math.atan2(vb[1], vb[0]) % (2 * math.pi)):
            out.append(p)
    return out


def _probe_points2(a: Prim2, b: Prim2) -> list[np.ndarray]:
    """Points of `a` where the distance to `b` can be extreme: its ends, the foot of b's centre (segments), the
    points of a's circle on the line through both centres (arcs)."""
    pts = a.ends()
    if a.kind == "seg" and b.kind == "arc":
        pts.append(closest_on_segments(np.array([b.c]), np.array([a.p0]), np.array([a.p1]))[0])
    if a.kind == "arc":
        if b.kind == "arc":
            other = np.array(b.c)
        elif b.kind == "pt":
            other = np.array(b.p0)
        else:
            other = closest_on_segments(np.array([a.c]), np.array([b.p0]), np.array([b.p1]))[0]
        v = other - np.array(a.c)
        if float(np.hypot(v[0], v[1])) > 0:
            ang = math.atan2(v[1], v[0])
            for t in (ang, ang + math.pi):
                if a.on_arc(t % (2 * math.pi)):
                    pts.append(a.at(t))
    if a.kind == "pt":
        pts = [np.array(a.p0)]
    return pts


def prim_min(a: Prim2, b: Prim2) -> tuple[float, np.ndarray, np.ndarray]:
    """Exact minimum distance of two 2D primitives with the closest points."""
    hits = _intersections2(a, b)
    if hits:
        p = min(hits, key=lambda h: (round(float(h[0]), 9), round(float(h[1]), 9)))
        return 0.0, p, p
    cands: list[tuple[float, np.ndarray, np.ndarray]] = []
    for p in _probe_points2(a, b):
        q = _closest2(b, p)
        cands.append((float(np.linalg.norm(p - q)), p, q))
    for q in _probe_points2(b, a):
        p = _closest2(a, q)
        cands.append((float(np.linalg.norm(p - q)), p, q))
    if not cands:  # two full circles without intersection or common normal (concentric)
        p = a.at(0.0)
        q = _closest2(b, p)
        cands.append((float(np.linalg.norm(p - q)), p, q))
    return min(cands, key=lambda c: (c[0], round(float(c[1][0]), 9), round(float(c[1][1]), 9)))


def prim_max(a: Prim2, b: Prim2) -> tuple[float, np.ndarray, np.ndarray]:
    """Exact maximum distance of two 2D primitives with the farthest points."""
    cands: list[tuple[float, np.ndarray, np.ndarray]] = []
    probes_a = _probe_points2(a, b) or [a.at(0.0)]
    probes_b = _probe_points2(b, a) or [b.at(0.0)]
    for p in probes_a:
        q = _farthest2(b, p)
        cands.append((float(np.linalg.norm(p - q)), p, q))
    for q in probes_b:
        p = _farthest2(a, q)
        cands.append((float(np.linalg.norm(p - q)), p, q))
    return max(cands, key=lambda c: (c[0], -round(float(c[1][0]), 9), -round(float(c[1][1]), 9)))


def sketch_prims(ent: Mapping[str, Any], ref: str) -> list[Prim2]:
    """The exact 2D primitives of a sketch or flat entity: line -> seg, arc -> arc (counter-clockwise from a0),
    circle -> full arc, polyline -> segs (closing seg when closed), spline -> segs through its fit points (the
    kernel's profile geometry), point -> pt; text and dimensions have none."""
    t = ent.get("type")
    if t in ("line", "dim"):
        if t == "dim":
            return []
        return [Prim2("seg", p0=_t2(ent["p0"]), p1=_t2(ent["p1"]), ref=ref)]
    if t == "arc":
        a0 = math.radians(float(ent["a0_deg"]))
        sweep = math.radians((float(ent["a1_deg"]) - float(ent["a0_deg"])) % 360.0 or 360.0)
        return [Prim2("arc", c=_t2(ent["c"]), r=float(ent["r"]), a0=a0 % (2 * math.pi), sweep=sweep, ref=ref)]
    if t == "circle":
        return [Prim2("arc", c=_t2(ent["c"]), r=float(ent["r"]), a0=0.0, sweep=2 * math.pi, ref=ref)]
    if t in ("polyline", "spline"):
        pts = [_t2(p) for p in ent.get("pts", [])]
        if ent.get("closed") and len(pts) > 2 and pts[0] != pts[-1]:
            pts.append(pts[0])
        return [Prim2("seg", p0=a, p1=b, ref=ref) for a, b in itertools.pairwise(pts)]
    if t == "point":
        return [Prim2("pt", p0=_t2(ent["p"]), ref=ref)]
    return []


def _t2(v: Any) -> tuple[float, float]:
    return (float(v[0]), float(v[1]))


def _sample2(prim: Prim2, sagitta: float) -> np.ndarray:
    """Points along a primitive (arcs with chord deviation <= sagitta)."""
    if prim.kind == "pt":
        return np.array([prim.p0])
    if prim.kind == "seg":
        return np.array([prim.p0, prim.p1])
    step = 2 * math.acos(max(-1.0, 1 - sagitta / prim.r)) if prim.r > sagitta else math.pi / 4
    n = max(2, math.ceil(prim.sweep / max(step, 1e-9)))
    angs = prim.a0 + np.linspace(0.0, prim.sweep, n + 1)
    return np.column_stack([prim.c[0] + prim.r * np.cos(angs), prim.c[1] + prim.r * np.sin(angs)])


# --- selections in the world frame ----------------------------------------------------------------------------------


@dataclass
class Item:
    """Entities of one model in the world (assembly) frame: kind face, edge, vertex, body, entity, point, axis or
    plane; `prefix` qualifies refs of assembly parts ("lid/")."""

    model: Any
    kind: str
    ids: tuple[int, ...]
    names: tuple[str, ...]
    frame: np.ndarray | None = None
    prefix: str = ""
    geometry: Mapping[str, Any] = field(default_factory=dict)

    def ref(self, i: int) -> str:
        """The pasteable ref of the i-th entity (a name, or a raw ref for unnamed ones), part-qualified."""
        name = self.names[i] if i < len(self.names) else ""
        if not name:
            from cad_for_ai.kernel.model import raw_ref

            name = raw_ref(self.model, self.kind, self.ids[i])
        return self.prefix + name

    def place(self, pts: np.ndarray) -> np.ndarray:
        """Model-frame points -> world frame."""
        if self.frame is None:
            return pts
        m = np.asarray(self.frame, dtype=float)
        return pts @ m[:3, :3].T + m[:3, 3]

    def turn(self, vec: np.ndarray) -> np.ndarray:
        """Model-frame directions -> world frame."""
        if self.frame is None:
            return vec
        return np.asarray(self.frame, dtype=float)[:3, :3] @ vec


def items_of(sel: Any, pose: Mapping[str, float | str] | None = None) -> list[Item]:
    """The Items of a Selection: assembly parts expand into the bodies of each part model placed at the pose;
    part-qualified selections keep their frame; constructs keep their (already placed) geometry."""
    kind = sel.kind
    if kind in ("point", "axis", "plane"):
        return [Item(model=None, kind=kind, ids=(), names=(), geometry=dict(sel.geometry))]
    model = sel.model
    if kind == "part":
        placed = model.pose(dict(pose or {}))
        names = sorted(model.parts)
        out = []
        for i in sel.ids:
            part = names[i]
            pm = model.part_model(part)
            out.extend(_whole(pm, np.asarray(placed[part], dtype=float), f"{part}/"))
        return out
    prefix = f"{sel.qual}/" if sel.qual and getattr(sel.model, "kind", "") != "flat" else ""
    return [Item(model=model, kind=kind, ids=tuple(sel.ids), names=tuple(sel.names), frame=sel.frame, prefix=prefix)]


def _whole(model: Any, frame: np.ndarray | None, prefix: str) -> list[Item]:
    """An Item for every body of a model (a whole part)."""
    from cad_for_ai.kernel.select import select

    sel = select(model, "all")
    if sel.kind == "part":  # a nested assembly: not supported as a part
        raise CadError("E_KERNEL_MISMATCH", "nested assemblies are not measured", "measure the inner assembly itself")
    return [Item(model=model, kind=sel.kind, ids=tuple(sel.ids), names=tuple(sel.names), frame=frame, prefix=prefix)]


# --- B-rep helpers ---------------------------------------------------------------------------------------------------


def _gp_trsf(frame: np.ndarray) -> Any:
    from OCP.gp import gp_Trsf

    m = np.asarray(frame, dtype=float)
    t = gp_Trsf()
    t.SetValues(*[float(m[r, c]) for r in range(3) for c in range(4)])
    return t


def moved(shape: Any, frame: np.ndarray | None) -> Any:
    """A shape placed by a rigid 4x4 frame (TopLoc_Location; the TShape is shared, so IsPartner still matches)."""
    if frame is None or np.allclose(np.asarray(frame, dtype=float), np.eye(4), atol=0.0, rtol=0.0):
        return shape
    from OCP.TopLoc import TopLoc_Location

    return shape.Moved(TopLoc_Location(_gp_trsf(frame)))


def _brep_bodies(model: Any) -> list[Any]:
    from cad_for_ai.lib.measure.massprops import brep_solids

    solid = model.solid()
    found = brep_solids(solid)
    if found:
        return found
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopExp import TopExp

    m = IndexedMap()
    TopExp.MapShapes_s(solid, TopAbs_SHELL, m)
    return [m.FindKey(i) for i in range(1, m.Extent() + 1)]


def brep_entries(item: Item) -> list[tuple[Any, str]]:
    """(shape in the world frame, ref) of each entity of a B-rep Item."""
    m = item.model
    if item.kind == "face":
        shapes = m.faces()
    elif item.kind == "edge":
        shapes = m.edges()
    elif item.kind == "vertex":
        shapes = m.vertices()
    elif item.kind == "body":
        shapes = _brep_bodies(m)
    else:
        raise CadError("E_PARAM_TYPE", f"a B-rep has no {item.kind} entities", "select faces, edges or bodies")
    return [(moved(shapes[i], item.frame), item.ref(k)) for k, i in enumerate(item.ids)]


def _sub_ref(item: Item, support: Any) -> str:
    """The name of the face, edge or vertex of an Item's model that a BRepExtrema support sub-shape is."""
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX

    m = item.model
    t = support.ShapeType()
    if t == TopAbs_FACE:
        for i, f in enumerate(m.faces()):
            if f.IsPartner(support):
                return item.prefix + (m.names.name(i) or _raw(m, "face", i))
    elif t == TopAbs_EDGE:
        for i, e in enumerate(m.edges()):
            if e.IsPartner(support):
                return item.prefix + (m.edge_name(i) or _raw(m, "edge", i))
    elif t == TopAbs_VERTEX:
        names = m.vertex_names()
        for i, v in enumerate(m.vertices()):
            if v.IsPartner(support):
                return item.prefix + (names[i] or _raw(m, "vertex", i))
    return ""


def _raw(model: Any, kind: str, i: int) -> str:
    from cad_for_ai.kernel.model import raw_ref

    return raw_ref(model, kind, i)


def _construct_shape(item: Item, reach: float) -> Any:
    """An exact OCC shape for a construct: a vertex, a line edge or a plane face `reach` mm around its point."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeVertex
    from OCP.gp import gp_Dir, gp_Lin, gp_Pln, gp_Pnt

    g = item.geometry
    if item.kind == "point":
        return BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, g["at_mm"]))).Vertex()
    if item.kind == "axis":
        line = gp_Lin(gp_Pnt(*map(float, g["point_mm"])), gp_Dir(*map(float, g["dir"])))
        return BRepBuilderAPI_MakeEdge(line, -reach, reach).Edge()
    pln = gp_Pln(gp_Pnt(*map(float, g["origin_mm"])), gp_Dir(*map(float, g["normal"])))
    return BRepBuilderAPI_MakeFace(pln, -reach, reach, -reach, reach).Face()


def _construct_ref(item: Item) -> str:
    g = item.geometry
    if item.kind == "point":
        x, y, z = (float(v) for v in g["at_mm"])
        return f"point({_num(x)},{_num(y)},{_num(z)})"
    return item.kind


def _num(x: float) -> str:
    text = f"{x:.6g}"
    return "0" if text in ("-0", "0") else text


def _compound(shapes: Iterable[Any]) -> Any:
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    comp = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(comp)
    for s in shapes:
        builder.Add(comp, s)
    return comp


def _classify_in(solids: Sequence[Any], p: np.ndarray) -> bool:
    """True when point p lies inside (or on) one of the solids (BRepClass3d_SolidClassifier)."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON, TopAbs_SOLID

    for s in solids:
        if s.ShapeType() != TopAbs_SOLID:
            continue
        state = BRepClass3d_SolidClassifier(s, gp_Pnt(*map(float, p)), 1e-7).State()
        if state in (TopAbs_IN, TopAbs_ON):
            return True
    return False


def _vec3(p: Any) -> np.ndarray:
    return np.array([p.X(), p.Y(), p.Z()], dtype=float)


def _size_of(items: Sequence[Item]) -> float:
    total = 0.0
    for it in items:
        if it.model is not None:
            lo, hi = it.model.bbox()
            total = max(total, float(math.dist(lo, hi)) + float(np.linalg.norm(it.place(np.array([lo]))[0])))
        else:
            for v in it.geometry.values():
                arr = np.asarray(v, dtype=float).reshape(-1)
                if arr.size == 3:
                    total = max(total, float(np.linalg.norm(arr)))
    return max(total, 1.0)


def _reach(a: Sequence[Item], b: Sequence[Item]) -> float:
    """Half the size of the finite stand-ins for unbounded constructs (axes, planes): 10 x the sizes and distances
    from the origin of both sides, so the closest points always lie well inside them."""
    return 10.0 * (_size_of(a) + _size_of(b))


def _brep_min(a: Sequence[Item], b: Sequence[Item]) -> Distance:
    """Exact minimum distance between B-rep entities and constructs (BRepExtrema), solids containing points or
    solids giving 0."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    reach = _reach(a, b)
    sides = []
    for items, side in ((a, "a"), (b, "b")):
        entries: list[tuple[Any, str, Item]] = []
        with param_errors(side):
            for it in items:
                if it.model is None:
                    entries.append((_construct_shape(it, reach), _construct_ref(it), it))
                else:
                    entries.extend((s, r, it) for s, r in brep_entries(it))
        sides.append(entries)
    ca, cb = _compound(s for s, _, _ in sides[0]), _compound(s for s, _, _ in sides[1])
    dist = BRepExtrema_DistShapeShape(ca, cb)
    if not dist.IsDone() or dist.NbSolution() == 0:
        raise CadError("E_GEOM_OP_FAILED", "the B-rep distance query failed", "check the models with measure.summary")
    sols = []
    for i in range(1, dist.NbSolution() + 1):
        pa, pb = _vec3(dist.PointOnShape1(i)), _vec3(dist.PointOnShape2(i))
        sols.append((tuple(np.round(pa, 9)), tuple(np.round(pb, 9)), i, pa, pb))
    sols.sort(key=lambda s: (s[0], s[1]))
    _ka, _kb, i, pa, pb = sols[0]
    value = float(dist.Value())
    ref_a = _support_ref(sides[0], dist.SupportOnShape1(i))
    ref_b = _support_ref(sides[1], dist.SupportOnShape2(i))
    if value > 0:  # solid semantics: a point or solid inside a solid is at distance 0
        # the point lies on a face of the inner side and inside the container, on none of its faces: no ref there
        solids_a = [s for s, _, it in sides[0] if it.kind == "body"]
        solids_b = [s for s, _, it in sides[1] if it.kind == "body"]
        if solids_b and _classify_in(solids_b, pa):
            return Distance(0.0, pa, pa, ref_a, "", "exact_brep", 1e-7)
        if solids_a and _classify_in(solids_a, pb):
            return Distance(0.0, pb, pb, "", ref_b, "exact_brep", 1e-7)
    return Distance(value, pa, pb, ref_a, ref_b, "exact_brep", 1e-7)


def _support_ref(entries: Sequence[tuple[Any, str, Item]], support: Any) -> str:
    """The ref of the entity a BRepExtrema support belongs to: the support itself when the model names it, else
    the selected entity containing it."""
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
    from OCP.TopExp import TopExp_Explorer

    for shape, ref, it in entries:
        if it.model is None:
            continue
        if shape.IsPartner(support):
            return ref
    for shape, ref, it in entries:
        if it.model is None:
            continue
        for kind in (TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX):
            ex = TopExp_Explorer(shape, kind)
            while ex.More():
                if ex.Current().IsPartner(support):
                    name = _sub_ref(it, support)
                    return name or ref
                ex.Next()
    for shape, ref, it in entries:
        if it.model is None:
            return ref
    return entries[0][1] if entries else ""


# --- soups of items --------------------------------------------------------------------------------------------------


@dataclass
class Tess:
    """Tessellation settings for B-reps that meet a mesh (chord tolerance and angle)."""

    tol_mm: float = 0.01
    angle_deg: float = 2.0
    cache: dict[int, Any] = field(default_factory=dict)

    def mesh(self, model: Any) -> Any:
        """The labelled tessellation of a B-rep (labels = face id + 1), cached per model object."""
        got = self.cache.get(id(model))
        if got is None:
            from cad_for_ai.kernel.convert import chord_tolerance

            tol = chord_tolerance(model, self.tol_mm)
            got = (model, model.tessellate(tol, self.angle_deg), tol)
            self.cache[id(model)] = got
        return got[1]

    def chord(self, model: Any) -> float:
        """The chord tolerance used for a B-rep (0 before it was tessellated)."""
        got = self.cache.get(id(model))
        return float(got[2]) if got is not None else 0.0


def _mesh_label_tris(mesh: Any, labels: Iterable[int]) -> tuple[np.ndarray, np.ndarray]:
    verts, tris, lab = mesh.arrays()
    groups = mesh.label_groups()
    idx = [groups[int(x)] for x in labels if int(x) in groups]
    if not idx:
        return np.zeros((0, 3, 3)), np.zeros(0, dtype=np.int64)
    sel = np.concatenate(idx)
    return verts[tris[sel].astype(np.int64)], lab[sel].astype(np.int64)


def _polyline_segs(poly: np.ndarray) -> np.ndarray:
    p = np.asarray(poly, dtype=float).reshape(-1, 3)
    if len(p) < 2:
        return np.zeros((0, 2, 3))
    return np.stack([p[:-1], p[1:]], axis=1)


def _edge_polyline(edge: Any, sagitta: float) -> np.ndarray:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.GeomAbs import GeomAbs_Line

    ad = BRepAdaptor_Curve(edge)
    u0, u1 = float(ad.FirstParameter()), float(ad.LastParameter())
    if ad.GetType() == GeomAbs_Line:
        params = [u0, u1]
    else:
        disc = GCPnts_QuasiUniformDeflection(ad, sagitta, u0, u1)
        params = [disc.Parameter(i) for i in range(1, disc.NbPoints() + 1)] if disc.IsDone() else [u0, u1]
    return np.array([_vec3(ad.Value(t)) for t in params])


def item_soup(item: Item, tess: Tess, *, solid: bool = True, reach: float = 1e4) -> tuple[Soup, str]:
    """The soup of an Item in the world frame and the method it is exact for (exact_mesh, tess, sampled): meshes
    that are tessellations of a B-rep (provenance.tess) are tess, like B-reps tessellated here; constructs are
    squares and segments `reach` mm around their point."""
    m = item.model
    if m is None:
        return _construct_soup(item, reach), "exact_mesh"
    kind = m.kind
    if kind == "brep":
        return _brep_soup(item, tess), "tess"
    if kind in ("sketch", "flat"):
        return _sketch_soup(item), "sampled"
    soup = Soup()
    refs: list[str] = []
    if item.kind == "face" and kind in ("mesh", "surface"):
        if kind == "mesh":
            tris, lab = _mesh_label_tris(m, item.ids)
        else:
            verts, t, lab_all = np.asarray(m.verts), np.asarray(m.tris, dtype=np.int64), np.asarray(m.labels)
            keep = np.isin(lab_all, np.asarray(item.ids))
            tris, lab = verts[t[keep]], lab_all[keep].astype(np.int64)
        names = {lbl: item.ref(k) for k, lbl in enumerate(item.ids)}
        uniq = sorted(set(lab.tolist()))
        refs = [names.get(x, "") for x in uniq]
        index = {x: i for i, x in enumerate(uniq)}
        soup.tris = item.place(tris.reshape(-1, 3)).reshape(-1, 3, 3)
        soup.tri_ref = np.array([index[x] for x in lab.tolist()], dtype=np.int64)
    elif item.kind == "edge" and kind == "mesh":
        polys = sorted(m.edge_names().items())
        segs, sref = [], []
        for k, i in enumerate(item.ids):
            s = _polyline_segs(polys[i][1])
            segs.append(s)
            sref.append(np.full(len(s), k, dtype=np.int64))
            refs.append(item.ref(k))
        soup.segs = item.place(np.concatenate(segs).reshape(-1, 3)).reshape(-1, 2, 3)
        soup.seg_ref = np.concatenate(sref)
    elif item.kind == "vertex":
        pts = {"mesh": lambda: m.arrays()[0], "surface": lambda: m.verts, "pointcloud": lambda: m.points}[kind]()
        arr = np.asarray(pts, dtype=float)[np.asarray(item.ids, dtype=np.int64)]
        soup.points = item.place(arr)
        soup.point_ref = np.arange(len(arr), dtype=np.int64)
        refs = [item.ref(k) for k in range(len(arr))]
    elif item.kind == "body" and kind == "mesh":
        bodies = m.body_manifolds()
        tri_list, ref_list = [], []
        label_names: dict[int, int] = {}
        for i in item.ids:
            mm = bodies[i].to_mesh64()
            v = np.asarray(mm.vert_properties, dtype=float)[:, :3]
            t = np.asarray(mm.tri_verts, dtype=np.int64).reshape(-1, 3)
            fid = np.asarray(mm.face_id, dtype=np.int64) if len(mm.face_id) == len(t) else np.zeros(len(t), np.int64)
            for x in np.unique(fid).tolist():
                if x not in label_names:
                    label_names[x] = len(refs)
                    nm = m.names.name(int(x)) if x else None
                    refs.append(item.prefix + (nm or _raw(m, "body", i)))
            tri_list.append(v[t])
            ref_list.append(np.array([label_names[x] for x in fid.tolist()], dtype=np.int64))
        soup.tris = item.place(np.concatenate(tri_list).reshape(-1, 3)).reshape(-1, 3, 3)
        soup.tri_ref = np.concatenate(ref_list)
        if solid:
            manifolds = [bodies[i] for i in item.ids]
            frame = item.frame

            def inside(p: np.ndarray, manifolds: list[Any] = manifolds, frame: Any = frame) -> np.ndarray:
                q = p if frame is None else (p - np.asarray(frame)[:3, 3]) @ np.asarray(frame)[:3, :3]
                q = np.ascontiguousarray(q, dtype=np.float64)
                hit = np.zeros(len(q), dtype=bool)
                for man in manifolds:
                    hit |= np.asarray(man.winding_number(q)) != 0
                return hit

            soup.inside = inside
    elif item.kind == "body" and kind == "surface":
        verts, t = np.asarray(m.verts, dtype=float), np.asarray(m.tris, dtype=np.int64)
        soup.tris = item.place(verts[t].reshape(-1, 3)).reshape(-1, 3, 3)
        soup.tri_ref = np.zeros(len(t), dtype=np.int64)
        refs = [item.prefix + "all"]
    else:
        raise CadError(
            "E_PARAM_TYPE", f"{item.kind} entities of a {kind} model cannot be measured here", "select faces or edges"
        )
    soup.refs = refs
    return soup, _mesh_method(m)


def _mesh_method(model: Any) -> str:
    """exact_mesh, or tess for a mesh or surface that is the tessellation of a B-rep (provenance.tess)."""
    return "tess" if getattr(getattr(model, "provenance", None), "tess", None) else "exact_mesh"


def _construct_soup(item: Item, reach: float = 1e4) -> Soup:
    g = item.geometry
    ref = [_construct_ref(item)]
    if item.kind == "point":
        return Soup(points=np.asarray(g["at_mm"], dtype=float)[None, :], point_ref=np.zeros(1, np.int64), refs=ref)
    if item.kind == "axis":
        p, d = np.asarray(g["point_mm"], dtype=float), np.asarray(g["dir"], dtype=float)
        seg = np.stack([p - reach * d, p + reach * d])[None, :, :]
        return Soup(segs=seg, seg_ref=np.zeros(1, np.int64), refs=ref)
    o, n = np.asarray(g["origin_mm"], dtype=float), np.asarray(g["normal"], dtype=float)
    helper = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(n, helper)
    u /= np.linalg.norm(u)
    w = np.cross(n, u)
    c = [o + reach * (su * u + sw * w) for su, sw in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    tris = np.array([[c[0], c[1], c[2]], [c[0], c[2], c[3]]])
    return Soup(tris=tris, tri_ref=np.zeros(2, np.int64), refs=ref)


def _brep_soup(item: Item, tess: Tess) -> Soup:
    m = item.model
    soup = Soup()
    if item.kind in ("face", "body"):
        mesh = tess.mesh(m)
        if item.kind == "face":
            labels = [i + 1 for i in item.ids]
            refs = [item.ref(k) for k in range(len(item.ids))]
        else:
            labels = _body_labels(m, item.ids, mesh)
            refs = [item.prefix + (m.names.name(x - 1) or _raw(m, "face", x - 1)) for x in labels]
        tris, lab = _mesh_label_tris(mesh, labels)
        index = {x: k for k, x in enumerate(labels)}
        soup.tris = item.place(tris.reshape(-1, 3)).reshape(-1, 3, 3)
        soup.tri_ref = np.array([index[x] for x in lab.tolist()], dtype=np.int64)
        soup.refs = refs
        if item.kind == "body":
            bodies = [moved(s, item.frame) for s in (_brep_bodies(m)[i] for i in item.ids)]
            soup.inside = lambda p: np.array([_classify_in(bodies, q) for q in p], dtype=bool)
        return soup
    if item.kind == "edge":
        edges = m.edges()
        segs, sref = [], []
        for k, i in enumerate(item.ids):
            s = _polyline_segs(_edge_polyline(edges[i], tess.tol_mm))
            segs.append(s)
            sref.append(np.full(len(s), k, dtype=np.int64))
        soup.segs = item.place(np.concatenate(segs).reshape(-1, 3)).reshape(-1, 2, 3)
        soup.seg_ref = np.concatenate(sref)
        soup.refs = [item.ref(k) for k in range(len(item.ids))]
        return soup
    pts = np.array([m.vertex_point(i) for i in item.ids], dtype=float)
    soup.points = item.place(pts)
    soup.point_ref = np.arange(len(pts), dtype=np.int64)
    soup.refs = [item.ref(k) for k in range(len(item.ids))]
    return soup


def _body_labels(model: Any, ids: Sequence[int], mesh: Any) -> list[int]:
    """Tessellation labels (face id + 1) of the faces of some bodies of a B-rep (sheets: every face)."""
    present = sorted(mesh.label_groups())
    bodies = _brep_bodies(model)
    if model.sheet is not None or len(bodies) <= 1:
        return present
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer

    faces = model.faces()
    wanted: set[int] = set()
    for i in ids:
        ex = TopExp_Explorer(bodies[i], TopAbs_FACE)
        while ex.More():
            f = ex.Current()
            wanted.update(k + 1 for k, g in enumerate(faces) if g.IsPartner(f))
            ex.Next()
    return [x for x in present if x in wanted]


def _sketch_entities(item: Item) -> list[tuple[Mapping[str, Any], str]]:
    """(entity dict, ref) of a sketch or flat Item."""
    m = item.model
    out = []
    if m.kind == "sketch":
        by_id = {str(e.get("id")): e for e in m.entities}
        for k, i in enumerate(item.ids):
            out.append((by_id[f"e{i}"], item.ref(k)))
        return out
    flat = [(layer, e) for layer in sorted(m.layers) for e in m.layers[layer]]
    for k, i in enumerate(item.ids):
        layer, e = flat[i]
        out.append((e, item.prefix + f"{layer}/{e.get('id')}"))
    return out


def plane_of(model: Any) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(origin, x_dir, y_dir) of a sketch's plane; flats lie in z = 0 with x along +x."""
    if model.kind == "sketch":
        o, x, n = (np.asarray(v, dtype=float) for v in model.plane)
        return o, x, np.cross(n, x)
    return np.zeros(3), np.array([1.0, 0.0, 0.0]), np.array([0.0, 1.0, 0.0])


def _sketch_soup(item: Item) -> Soup:
    o, x, y = plane_of(item.model)
    soup = Soup()
    segs, sref, pts, pref = [], [], [], []
    for k, (ent, ref) in enumerate(_sketch_entities(item)):
        soup.refs.append(ref)
        for prim in sketch_prims(ent, ref):
            p2 = _sample2(prim, SAMPLE_SAGITTA_MM)
            p3 = o + p2[:, :1] * x + p2[:, 1:2] * y
            if prim.kind == "pt":
                pts.append(p3)
                pref.append(np.full(len(p3), k, dtype=np.int64))
            else:
                s = _polyline_segs(p3)
                segs.append(s)
                sref.append(np.full(len(s), k, dtype=np.int64))
    if segs:
        soup.segs = item.place(np.concatenate(segs).reshape(-1, 3)).reshape(-1, 2, 3)
        soup.seg_ref = np.concatenate(sref)
    if pts:
        soup.points = item.place(np.concatenate(pts))
        soup.point_ref = np.concatenate(pref)
    return soup


def _planar_prims(items: Sequence[Item]) -> tuple[list[Prim2], tuple[np.ndarray, ...]] | None:
    """The exact 2D primitives of sketch or flat Items that share one plane (points in that plane included)."""
    frame = None
    prims: list[Prim2] = []
    for it in items:
        if it.model is not None and it.model.kind in ("sketch", "flat") and it.frame is None:
            f = plane_of(it.model)
            if frame is None:
                frame = f
            elif not all(np.allclose(a, b, atol=1e-12) for a, b in zip(frame, f)):
                return None
            for ent, ref in _sketch_entities(it):
                prims.extend(sketch_prims(ent, ref))
    if frame is None:
        return None
    o, x, y = frame
    n = np.cross(x, y)
    for it in items:
        if it.model is None and it.kind == "point":
            p = np.asarray(it.geometry["at_mm"], dtype=float)
            if abs(float((p - o) @ n)) > 1e-9 * (1.0 + float(np.abs(p).max())):
                return None
            prims.append(Prim2("pt", p0=(float((p - o) @ x), float((p - o) @ y)), ref=_construct_ref(it)))
        elif it.model is None or it.model.kind not in ("sketch", "flat") or it.frame is not None:
            return None
    return prims, frame


def _to3(frame: tuple[np.ndarray, ...], p2: np.ndarray) -> np.ndarray:
    o, x, y = frame
    return o + float(p2[0]) * x + float(p2[1]) * y


# --- min and max distance --------------------------------------------------------------------------------------------


def _all_brep(items: Sequence[Item]) -> bool:
    return all(it.model is None or it.model.kind == "brep" for it in items)


def min_distance(a: Sequence[Item], b: Sequence[Item], tess: Tess, *, upper: float | None = None) -> Distance:
    """The exact minimum distance between two entity sets (paths in the module docstring). With `upper` the mesh
    path stops looking beyond it (a result above `upper` is then only a bound)."""
    if not a or not b:
        raise CadError("E_REF_NOT_FOUND", "an entity set is empty", "check the selectors")
    pa2, pb2 = _planar_prims(a), _planar_prims(b)
    if pa2 is not None and pb2 is not None and all(np.allclose(u, v) for u, v in zip(pa2[1], pb2[1])):
        best = None
        for p in pa2[0]:
            for q in pb2[0]:
                d, x, y = prim_min(p, q)
                key = (d, round(float(x[0]), 9), round(float(x[1]), 9))
                if best is None or key < best[0]:
                    best = (key, x, y, p.ref, q.ref)
        if best is None:
            raise CadError(
                "E_PARAM_TYPE", "the sketch entities have no geometry", "select lines, arcs or circles", param="a"
            )
        (d, _, _), x, y, ra, rb = best
        frame = pa2[1]
        return Distance(float(d), _to3(frame, x), _to3(frame, y), ra, rb, "analytic", 1e-9)
    has_model = any(it.model is not None for it in (*a, *b))
    if has_model and _all_brep(a) and _all_brep(b) and any(it.model is not None for it in (*a, *b)):
        return _brep_min(a, b)
    if not has_model:
        return _constructs_min(a, b)
    soups, methods = [], []
    reach = _reach(a, b)
    for items, side in ((a, "a"), (b, "b")):
        s = Soup()
        with param_errors(side):
            for it in items:
                got, method = item_soup(it, tess, reach=reach)
                s.add(got)
                methods.append(method)
        soups.append(s)
    d, p, q, ra, rb = soup_min(soups[0], soups[1], upper=upper)
    method, acc = _soup_method(methods, [*a, *b], tess)
    ref_a = soups[0].refs[ra] if ra >= 0 else ""
    ref_b = soups[1].refs[rb] if rb >= 0 else ""
    return Distance(d, p, q, ref_a, ref_b, method, acc)


def _soup_method(methods: Sequence[str], items: Sequence[Item], tess: Tess) -> tuple[str, float]:
    """The method and abs_mm of a soup distance: tess (the largest chord tolerance of the B-reps tessellated here and
    of the tessellated meshes), sampled, or exact_mesh."""
    if "tess" in methods:
        from cad_for_ai.lib.measure.massprops import accuracy_of

        tols = [0.0]
        for it in items:
            m = it.model
            if m is None:
                continue
            if m.kind == "brep":
                tols.append(tess.chord(m))
            elif m.kind in ("mesh", "surface") and _mesh_method(m) == "tess":
                tols.append(float(accuracy_of(m)[1].get("abs_mm", 0.0)))
        return "tess", max(max(tols), 1e-9)
    if "sampled" in methods:
        return "sampled", SAMPLE_SAGITTA_MM
    return "exact_mesh", 1e-9


def _constructs_min(a: Sequence[Item], b: Sequence[Item]) -> Distance:
    """Distances between constructs only: point-point, point-line, point-plane, line-line, line-plane, plane-plane."""
    if len(a) != 1 or len(b) != 1:
        raise CadError(
            "E_PARAM_TYPE",
            "select one construct per side",
            "pass one point, axis or plane each",
            param="a" if len(a) != 1 else "b",
        )
    x, y = a[0], b[0]
    flip = False
    order = {"point": 0, "axis": 1, "plane": 2}
    if order[x.kind] > order[y.kind]:
        x, y, flip = y, x, True
    gx, gy = x.geometry, y.geometry
    if x.kind == "point":
        p = np.asarray(gx["at_mm"], dtype=float)
        if y.kind == "point":
            q = np.asarray(gy["at_mm"], dtype=float)
        elif y.kind == "axis":
            o, d = np.asarray(gy["point_mm"], float), _unit(gy["dir"])
            q = o + ((p - o) @ d) * d
        else:
            o, n = np.asarray(gy["origin_mm"], float), _unit(gy["normal"])
            q = p - ((p - o) @ n) * n
    elif x.kind == "axis":
        o1, d1 = np.asarray(gx["point_mm"], float), _unit(gx["dir"])
        if y.kind == "axis":
            o2, d2 = np.asarray(gy["point_mm"], float), _unit(gy["dir"])
            cr = np.cross(d1, d2)
            if float(np.linalg.norm(cr)) < 1e-12:
                p = o1
                q = o2 + ((o1 - o2) @ d2) * d2
            else:
                w = o1 - o2
                b_, c_, d_, e_ = d1 @ d2, d1 @ w, d2 @ w, 1.0 - (d1 @ d2) ** 2
                s, t = (b_ * d_ - c_) / e_, (d_ - b_ * c_) / e_
                p, q = o1 + s * d1, o2 + t * d2
        else:
            o, n = np.asarray(gy["origin_mm"], float), _unit(gy["normal"])
            if abs(float(d1 @ n)) > 1e-12:
                t = float((o - o1) @ n) / float(d1 @ n)
                p = q = o1 + t * d1
            else:
                p = o1
                q = p - ((p - o) @ n) * n
    else:
        o1, n1 = np.asarray(gx["origin_mm"], float), _unit(gx["normal"])
        o2, n2 = np.asarray(gy["origin_mm"], float), _unit(gy["normal"])
        d = np.cross(n1, n2)
        if float(np.linalg.norm(d)) > 1e-12:
            # planes that are not parallel meet along a line: distance 0 at its point nearest to the first origin
            rows = np.array([n1, n2, d])
            p = q = np.linalg.solve(rows, np.array([float(n1 @ o1), float(n2 @ o2), float(d @ o1)]))
        else:
            p = o1
            q = p - ((p - o2) @ n2) * n2
    ra, rb = _construct_ref(x), _construct_ref(y)
    if flip:
        p, q, ra, rb = q, p, rb, ra
    return Distance(float(np.linalg.norm(p - q)), p, q, ra, rb, "analytic", 1e-9)


def _unit(v: Any) -> np.ndarray:
    a = np.asarray(v, dtype=float)
    return a / np.linalg.norm(a)


def max_distance(a: Sequence[Item], b: Sequence[Item], tess: Tess) -> Distance:
    """The maximum distance between two entity sets: exact for sketch entities in one plane, over hull vertices
    otherwise (polygon-exact on meshes; B-reps through their tessellation, accuracy = chord tolerance). Lines and
    planes are unbounded: the farthest point of the other side from them."""
    if not a or not b:
        raise CadError("E_REF_NOT_FOUND", "an entity set is empty", "check the selectors")
    pa2, pb2 = _planar_prims(a), _planar_prims(b)
    if pa2 is not None and pb2 is not None and all(np.allclose(u, v) for u, v in zip(pa2[1], pb2[1])):
        best = None
        for p in pa2[0]:
            for q in pb2[0]:
                d, x, y = prim_max(p, q)
                if best is None or d > best[0] + 1e-12:
                    best = (d, x, y, p.ref, q.ref)
        if best is None:
            raise CadError(
                "E_PARAM_TYPE", "the sketch entities have no geometry", "select lines, arcs or circles", param="a"
            )
        d, x, y, ra, rb = best
        return Distance(float(d), _to3(pa2[1], x), _to3(pa2[1], y), ra, rb, "analytic", 1e-9)
    unbounded_a = [it for it in a if it.model is None and it.kind in ("axis", "plane")]
    unbounded_b = [it for it in b if it.model is None and it.kind in ("axis", "plane")]
    if unbounded_a or unbounded_b:
        single_a = len(a) == 1 and bool(unbounded_a)
        single_b = len(b) == 1 and bool(unbounded_b)
        if (unbounded_a and unbounded_b) or not (single_a or single_b):
            raise CadError(
                "E_PARAM_TYPE",
                "the maximum distance to an unbounded line or plane is infinite unless the other side is bounded",
                "measure one axis or plane against bounded entities, or use mode=min",
                param="mode",
                retry={"mode": "min"},
            )
        line_side_a = single_a
        cons = a[0] if line_side_a else b[0]
        other = b if line_side_a else a
        with param_errors("b" if line_side_a else "a"):
            pts, refs, method, acc = _points_of(other, tess)
        g = cons.geometry
        if cons.kind == "axis":
            o, d = np.asarray(g["point_mm"], float), _unit(g["dir"])
            foot = o + np.outer((pts - o) @ d, d)
        else:
            o, n = np.asarray(g["origin_mm"], float), _unit(g["normal"])
            foot = pts - np.outer((pts - o) @ n, n)
        dist = np.linalg.norm(pts - foot, axis=1)
        k = int(np.argmax(dist))
        if line_side_a:
            return Distance(float(dist[k]), foot[k], pts[k], _construct_ref(cons), refs[k], method, acc)
        return Distance(float(dist[k]), pts[k], foot[k], refs[k], _construct_ref(cons), method, acc)
    with param_errors("a"):
        pa, ra, ma, acc_a = _points_of(a, tess)
    with param_errors("b"):
        pb, rb, mb, acc_b = _points_of(b, tess)
    d, i, j = farthest_pair(pa, pb)
    method = "tess" if "tess" in (ma, mb) else ("sampled" if "sampled" in (ma, mb) else ma)
    return Distance(d, pa[i], pb[j], ra[i], rb[j], method, max(acc_a, acc_b))


def _points_of(items: Sequence[Item], tess: Tess) -> tuple[np.ndarray, list[str], str, float]:
    """Every vertex of a side's soup with its ref, the method and the accuracy (mm)."""
    pts, refs, methods = [], [], []
    for it in items:
        soup, method = item_soup(it, tess, solid=False)
        v, r = soup.vertices()
        pts.append(v)
        refs.extend(soup.refs[int(k)] for k in r)
        methods.append(method)
    method, acc = _soup_method(methods, items, tess)
    return np.vstack(pts), refs, method, acc


# --- directions (measure.angle) --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Direction:
    """The direction an entity contributes to an angle: `vec` (unit), `oriented` (normals and Dir3 values) or not
    (lines, axes, circles); curved faces (kind cyl or cone) give their axis in `vec` and the constant normal
    component along it in `axial` (cyl 0; cone -+ sin(half angle)), valid only against directions along the axis.
    Mesh fits carry their rms and the extent of the fitted points (span_mm): the direction is good to about
    atan(2 rms / span)."""

    vec: np.ndarray
    oriented: bool
    kind: str  # normal, line, cyl, cone, dir
    ref: str
    rms_mm: float | None = None
    axial: float | None = None
    span_mm: float | None = None  # meshes: extent of the points the direction was fitted to


def _single(item: Item, what: str, param: str | None = None) -> int:
    """The one entity id of an Item; E_REF_AMBIGUOUS with up to 5 candidate rows (section 4.8) otherwise."""
    if len(item.ids) == 1:
        return item.ids[0]
    candidates: tuple[dict[str, Any], ...] = ()
    if item.ids:
        from cad_for_ai.kernel.model import Selection

        qual = item.prefix[:-1] if item.prefix.endswith("/") else None
        sel = Selection(model=item.model, kind=item.kind, ids=item.ids, names=item.names, qual=qual, frame=item.frame)
        try:
            sel.one()
        except CadError as err:
            candidates = err.candidates
    raise CadError(
        "E_REF_AMBIGUOUS",
        f"{what} needs one entity; the selection holds {len(item.ids)}",
        "narrow the selector to a single face or edge (one of the candidate names, or near=)",
        param=param,
        candidates=candidates,
    )


def direction_of(item: Item, param: str | None = None) -> Direction:
    """The Direction of one entity (rules in the module docstring); E_PARAM_TYPE (naming `param`) for entities
    without one."""
    with param_errors(param or "a"):
        return _direction_of(item, param)


def _direction_of(item: Item, param: str | None) -> Direction:
    if item.model is None:
        g = item.geometry
        if item.kind == "axis":
            return Direction(_unit(g["dir"]), False, "line", "axis")
        if item.kind == "plane":
            return Direction(_unit(g["normal"]), True, "normal", "plane")
        raise CadError("E_PARAM_TYPE", "a point has no direction", "pass a face, edge, axis(...) or direction")
    m = item.model
    if item.kind == "face":
        i = _single(item, "an angle", param)
        p = m.face_props(i)
        ref = item.ref(0)
        rms = p.fit_rms_mm
        span = _face_span(m, i) if rms is not None else None
        if p.type == "plane" and p.normal is not None:
            return Direction(item.turn(_unit(p.normal)), True, "normal", ref, rms, span_mm=span)
        if p.type == "cyl" and p.axis is not None:
            return Direction(item.turn(_unit(p.axis)), False, "cyl", ref, rms, axial=0.0, span_mm=span)
        if p.type == "cone" and p.axis is not None:
            axis = _unit(p.axis)
            axial = _cone_axial(m, i, axis)
            return Direction(item.turn(axis), False, "cone", ref, rms, axial=axial, span_mm=span)
        raise CadError(
            "E_PARAM_TYPE",
            f"{ref} is {_a(p.type)} face: its normal makes no single angle with another direction",
            "measure a planar face, a cylinder or cone along its axis, or axis(<face>)",
        )
    if item.kind == "edge":
        i = _single(item, "an angle", param)
        ref = item.ref(0)
        if m.kind == "brep":
            p = m.edge_props(i)
            if p.dir is not None and p.type in ("line", "circle", "ellipse"):
                kind = "line" if p.type == "line" else "normal"
                return Direction(item.turn(_unit(p.dir)), False, kind, ref)
            raise CadError("E_PARAM_TYPE", f"{ref} is {_a(p.type)} edge without one direction", "pick a line or circle")
        poly = np.asarray(sorted(m.edge_names().items())[i][1], dtype=float)
        span = float(np.linalg.norm(poly.max(axis=0) - poly.min(axis=0))) if len(poly) else 0.0
        line = _line_fit(poly)
        if line is not None:
            return Direction(item.turn(line[0]), False, "line", ref, line[1], span_mm=span)
        circ = _circle_fit3(poly)
        if circ is not None:
            return Direction(item.turn(circ[1]), False, "normal", ref, circ[3], span_mm=span)
        raise CadError("E_PARAM_TYPE", f"{ref} is neither straight nor circular", "pick a straight or circular edge")
    if item.kind == "entity":
        _single(item, "an angle", param)
        ent, ref = _sketch_entities(item)[0]
        _o, x, y = plane_of(m)
        t = ent.get("type")
        if t == "line":
            d2 = np.asarray(ent["p1"], float) - np.asarray(ent["p0"], float)
            return Direction(item.turn(_unit(d2[0] * x + d2[1] * y)), False, "line", ref)
        if t in ("arc", "circle"):
            return Direction(item.turn(_unit(np.cross(x, y))), False, "normal", ref)
        raise CadError("E_PARAM_TYPE", f"{ref} is {_a(t)} entity without a direction", "pick a line, arc or circle")
    raise CadError(
        "E_PARAM_TYPE", f"{_a(item.kind)} has no direction", "pass a face, an edge, axis(...) or a direction"
    )


def _face_span(model: Any, i: int) -> float:
    """The extent (box diagonal) of the vertices of a mesh face (label group)."""
    if model.kind != "mesh":
        return 0.0
    verts, tris, _lab = model.arrays()
    group = model.label_groups().get(int(i))
    if group is None or len(group) == 0:
        return 0.0
    pts = verts[np.unique(tris[group].astype(np.int64))]
    return float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0)))


def _cone_axial(model: Any, i: int, axis: np.ndarray) -> float:
    """The constant component along `axis` of a cone face's outward normal: B-rep from the normal at a point of the
    face; meshes from the cone fit (opening direction and half angle) and the side the facets face."""
    if model.kind == "brep":
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.BRepTools import BRepTools
        from OCP.gp import gp_Pnt, gp_Vec
        from OCP.TopAbs import TopAbs_REVERSED

        face = model.faces()[i]
        u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
        ad = BRepAdaptor_Surface(face, True)
        p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
        ad.D1(0.5 * (u0 + u1), 0.5 * (v0 + v1), p, du, dv)
        n = _unit(_vec3(du.Crossed(dv)))
        if face.Orientation() == TopAbs_REVERSED:
            n = -n
        return float(n @ axis)
    from cad_for_ai.kernel.fitting import fit_cone

    verts, tris, _lab = model.arrays()
    t = tris[model.label_groups()[i]].astype(np.int64)
    a, b, c = verts[t[:, 0]], verts[t[:, 1]], verts[t[:, 2]]
    cr = np.cross(b - a, c - a)
    normals = cr / np.maximum(np.linalg.norm(cr, axis=1), 1e-300)[:, None]
    apex, opening, half, _rms = fit_cone(verts[np.unique(t)], normals)
    o = _unit(opening)
    cent = ((a + b + c) / 3.0 - np.asarray(apex)) @ o
    radial = (a + b + c) / 3.0 - np.asarray(apex) - np.outer(cent, o)
    convex = float(np.einsum("ij,ij->i", normals, radial).sum()) > 0
    s = math.sin(math.radians(half))
    along = -s if convex else s  # outward normal . opening direction
    return float(along * (o @ axis))


def _line_fit(poly: np.ndarray, tol: float = 0.02) -> tuple[np.ndarray, float] | None:
    if len(poly) < 2 or np.allclose(poly[0], poly[-1]):
        return None
    c = poly.mean(axis=0)
    _u, _s, vt = np.linalg.svd(poly - c, full_matrices=False)
    d = vt[0]
    off = poly - c
    dev = np.linalg.norm(off - np.outer(off @ d, d), axis=1)
    rms = float(np.sqrt(np.mean(dev**2)))
    if float(dev.max()) > tol:
        return None
    from cad_for_ai.lib.measure.massprops import sign_normalised

    return sign_normalised(d), rms


def _circle_fit3(poly: np.ndarray, tol: float = 0.02) -> tuple[np.ndarray, np.ndarray, float, float] | None:
    """(centre, unit normal, radius, rms) of a circle through 3D points (plane fit, then a 2D circle fit)."""
    from cad_for_ai.kernel.fitting import fit_circle2d, fit_plane
    from cad_for_ai.lib.measure.massprops import sign_normalised

    p = poly[:-1] if len(poly) > 3 and np.allclose(poly[0], poly[-1]) else poly
    if len(p) < 3:
        return None
    try:
        c0, n, plane_rms = fit_plane(p)
    except ValueError:
        return None
    n = np.asarray(n)
    helper = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(n, helper)
    u /= np.linalg.norm(u)
    w = np.cross(n, u)
    q = p - np.asarray(c0)
    try:
        (cx, cy), r, rms2 = fit_circle2d(np.column_stack([q @ u, q @ w]))
    except ValueError:
        return None
    rms = math.hypot(plane_rms, rms2)
    if rms > tol or r <= 0:
        return None
    return np.asarray(c0) + cx * u + cy * w, sign_normalised(n), float(r), float(rms)


def angle_between(a: Direction, b: Direction) -> float:
    """The angle in deg between two Directions: oriented pairs 0..180, else 0..90; a cylinder or cone face against
    a direction along its axis gives the angle of its outward normal (E_PARAM_TYPE otherwise)."""
    if a.kind in ("cyl", "cone") and b.kind in ("cyl", "cone"):
        raise CadError(
            "E_PARAM_TYPE",
            f"the normals of two curved faces ({a.ref}, {b.ref}) make no single angle",
            "compare their axes: axis(<face>)",
        )
    if b.kind in ("cyl", "cone"):
        a, b = b, a
    if a.kind in ("cyl", "cone"):
        dot = float(a.vec @ b.vec)
        tol = 1e-6 if a.rms_mm is None else 1e-4  # mesh fits: the axis of a fitted cylinder or cone
        if abs(abs(dot) - 1.0) > tol:
            raise CadError(
                "E_PARAM_TYPE",
                f"the normal of {a.ref} varies against a direction off its axis",
                f"measure against its axis direction, or use axis({a.ref})",
            )
        cos = float(a.axial or 0.0) * (1.0 if dot > 0 else -1.0)
        ang = math.degrees(math.acos(max(-1.0, min(1.0, cos))))
        return ang if b.oriented else min(ang, 180.0 - ang)
    cos = float(a.vec @ b.vec)
    if a.oriented and b.oriented:
        return math.degrees(math.acos(max(-1.0, min(1.0, cos))))
    return math.degrees(math.acos(max(-1.0, min(1.0, abs(cos)))))


# --- radii (measure.radius) ------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Circle:
    """A radius: kind (cyl cone sphere torus circle arc), radius, centre, axis (None for spheres), fit rms (meshes)."""

    kind: str
    radius_mm: float
    center_mm: np.ndarray
    axis: np.ndarray | None
    rms_mm: float | None
    ref: str


def radius_of(item: Item, param: str = "entity") -> Circle:
    """The radius of one entity; E_PARAM_TYPE (naming `param`) for entities without one."""
    with param_errors(param):
        return _radius_of(item, param)


def _radius_of(item: Item, param: str) -> Circle:
    if item.model is None:
        raise CadError("E_PARAM_TYPE", f"{_a(item.kind)} has no radius", "select a cylinder, sphere, circle or arc")
    m = item.model
    i = _single(item, "a radius", param)
    ref = item.ref(0)
    if item.kind == "face":
        p = m.face_props(i)
        if p.type in ("cyl", "cone", "sphere", "torus") and p.radius_mm is not None and p.axis_point_mm is not None:
            axis = None if p.axis is None else item.turn(_unit(p.axis))
            center = item.place(np.asarray(p.axis_point_mm, dtype=float)[None, :])[0]
            return Circle(p.type, float(p.radius_mm), center, axis, p.fit_rms_mm, ref)
        raise CadError("E_PARAM_TYPE", f"{ref} is {_a(p.type)} face without a radius", "select a round face")
    if item.kind == "edge":
        if m.kind == "brep":
            p = m.edge_props(i)
            if p.type == "circle" and p.radius_mm is not None:
                from OCP.BRepAdaptor import BRepAdaptor_Curve

                circ = BRepAdaptor_Curve(m.edges()[i]).Circle()
                center = item.place(_vec3(circ.Location())[None, :])[0]
                kind = "circle" if m.edge_closed(i) else "arc"
                axis = item.turn(_unit(np.asarray(p.dir, dtype=float))) if p.dir is not None else None
                return Circle(kind, float(p.radius_mm), center, axis, None, ref)
            raise CadError("E_PARAM_TYPE", f"{ref} is {_a(p.type)} edge without a radius", "select a circular edge")
        poly = np.asarray(sorted(m.edge_names().items())[i][1], dtype=float)
        fit = _circle_fit3(poly)
        if fit is None:
            raise CadError("E_PARAM_TYPE", f"{ref} is not circular", "select a circular edge")
        closed = len(poly) > 3 and np.allclose(poly[0], poly[-1])
        return Circle(
            "circle" if closed else "arc", fit[2], item.place(fit[0][None, :])[0], item.turn(fit[1]), fit[3], ref
        )
    if item.kind == "entity":
        ent, ref = _sketch_entities(item)[0]
        if ent.get("type") in ("arc", "circle"):
            o, x, y = plane_of(m)
            c = np.asarray(ent["c"], dtype=float)
            center = item.place((o + c[0] * x + c[1] * y)[None, :])[0]
            from cad_for_ai.lib.measure.massprops import sign_normalised

            axis = item.turn(sign_normalised(np.cross(x, y)))
            return Circle(str(ent.get("type")), float(ent["r"]), center, axis, None, ref)
        raise CadError("E_PARAM_TYPE", f"{ref} is {_a(ent.get('type'))} entity without a radius", "select an arc")
    raise CadError("E_PARAM_TYPE", f"{_a(item.kind)} has no radius", "select a cylinder, sphere, circle or arc")


# --- point queries and rays ------------------------------------------------------------------------------------------


_SOLID_FIX = {
    "asm": "measure one part of the assembly: <asm>::<part>/all, or the part model itself",
    "pointcloud": "make a solid of the points first (e.g. mesh.hull points_mm=...)",
    "surface": "repair the open or non-manifold surface into a solid with mesh.repair",
    "sketch": "make a solid of the profile first (part.extrude or mesh.extrude)",
    "flat": "make a solid of the profile first (part.extrude or mesh.extrude)",
}


def require_solid(model: Any, what: str) -> None:
    """Nothing for a mesh or a B-rep made of closed, outward solids; E_MODEL_INVALID for a B-rep that holds no
    closed solid (an open shell) or an inside-out one (massprops.closed_solids); E_KERNEL_MISMATCH for every other
    kind, with a fix for that kind (a surface, point cloud or assembly has no `what`)."""
    kind = str(getattr(model, "kind", type(model).__name__))
    if kind == "mesh":
        return
    if kind == "brep":
        from cad_for_ai.lib.measure.massprops import closed_solids

        closed_solids(model)
        return
    article = "an" if kind[:1] in "aeiou" else "a"
    raise CadError(
        "E_KERNEL_MISMATCH",
        f"{article} {kind} model is not a closed solid, so it has no {what}",
        _SOLID_FIX.get(kind, "pass a solid (a B-rep or a mesh)"),
        param="model",
    )


def point_query(model: Any, p: Sequence[float]) -> tuple[bool, float, np.ndarray, str]:
    """(inside, distance to the surface, nearest surface point, ref of the face it lies on) of a point and a solid
    (B-rep: BRepClass3d and BRepExtrema on solid(); meshes: winding number and exact point-triangle distances)."""
    require_solid(model, "inside")
    q = np.asarray(p, dtype=float)
    if model.kind == "brep":
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from OCP.gp import gp_Pnt

        solid = model.solid()
        bodies = _brep_bodies(model)
        inside = _classify_in(bodies, q)
        faces_shape = _faces_of(solid)
        dist = BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, q))).Vertex(), faces_shape)
        if not dist.IsDone() or dist.NbSolution() == 0:
            raise CadError("E_GEOM_OP_FAILED", "the point query failed", "check the model with measure.summary")
        sols = sorted((tuple(np.round(_vec3(dist.PointOnShape2(i)), 9)), i) for i in range(1, dist.NbSolution() + 1))
        i = sols[0][1]
        nearest = _vec3(dist.PointOnShape2(i))
        return inside, float(dist.Value()), nearest, _face_ref_near(model, nearest)
    verts, tris, labels = model.arrays()
    tri3 = verts[tris.astype(np.int64)]
    soup = Soup(tris=tri3, tri_ref=np.arange(len(tri3), dtype=np.int64), refs=[""] * len(tri3))
    probe = Soup(points=q[None, :], point_ref=np.zeros(1, np.int64), refs=["p"])
    d, nearest, _pp, k, _r = soup_min(soup, probe)
    label = int(labels[k])
    ref = model.names.name(label) or _raw(model, "face", label)
    inside = bool(model.winding(q[None, :])[0] != 0) or d <= 1e-9 * max(1.0, _diag(model))
    return inside, d, nearest, ref


def _diag(model: Any) -> float:
    lo, hi = model.bbox()
    return float(math.dist(lo, hi))


def _faces_of(shape: Any) -> Any:
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer

    ex = TopExp_Explorer(shape, TopAbs_FACE)
    faces = []
    while ex.More():
        faces.append(ex.Current())
        ex.Next()
    return _compound(faces)


def _face_ref_near(model: Any, p: np.ndarray) -> str:
    """The name of the model face nearest to a point (sheets: the reference shell's faces)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt

    v = BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, p))).Vertex()
    best, best_d = -1, math.inf
    for i, f in enumerate(model.faces()):
        dist = BRepExtrema_DistShapeShape(v, f)
        if dist.IsDone() and dist.Value() < best_d - 1e-12:
            best, best_d = i, float(dist.Value())
    if best < 0:
        return ""
    return model.names.name(best) or _raw(model, "face", best)


def ray_cast(model: Any, origin: Sequence[float], direction: Sequence[float], max_mm: float) -> list[dict[str, Any]]:
    """Every surface hit of a ray from `origin` along `direction` within max_mm, nearest first: distance, point,
    ref of the face and its outward normal (B-rep: IntCurvesFace_ShapeIntersector on solid(), exact; meshes:
    Manifold.ray_cast). Hits at one point (a ray through an edge) are reported once."""
    require_solid(model, "entering and leaving hits")
    o = np.asarray(origin, dtype=float)
    d = _unit(direction)
    hits: list[dict[str, Any]] = []
    if model.kind == "brep":
        from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
        from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector

        inter = IntCurvesFace_ShapeIntersector()
        inter.Load(model.solid(), 1e-7)
        inter.Perform(gp_Lin(gp_Pnt(*map(float, o)), gp_Dir(*map(float, d))), 0.0, float(max_mm))
        for i in range(1, inter.NbPnt() + 1):
            face = inter.Face(i)
            at = _vec3(inter.Pnt(i))
            normal = _brep_normal(face, inter.UParameter(i), inter.VParameter(i))
            item = Item(model=model, kind="face", ids=(), names=())
            ref = _sub_ref(item, face) if model.sheet is None else _face_ref_near(model, at)
            hits.append({"distance_mm": float(inter.WParameter(i)), "at_mm": at, "ref": ref, "normal": normal})
    else:
        rh = model.ray_hits(o[None, :], d[None, :], float(max_mm))
        for k in range(len(rh.distance_mm)):
            label = int(rh.label[k])
            ref = model.names.name(label) or _raw(model, "face", label)
            n = np.asarray(rh.normal[k], dtype=float)
            hits.append(
                {
                    "distance_mm": float(rh.distance_mm[k]),
                    "at_mm": np.asarray(rh.at_mm[k], dtype=float),
                    "ref": ref,
                    "normal": n / max(float(np.linalg.norm(n)), 1e-300),
                }
            )
    hits.sort(key=lambda h: (h["distance_mm"], h["ref"]))
    out: list[dict[str, Any]] = []
    scale = max(1.0, float(max_mm)) * 1e-9
    for h in hits:
        if out and abs(h["distance_mm"] - out[-1]["distance_mm"]) <= scale:
            continue
        out.append(h)
    return out


def _brep_normal(face: Any, u: float, v: float) -> np.ndarray:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TopAbs import TopAbs_REVERSED

    ad = BRepAdaptor_Surface(face, True)
    p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
    ad.D1(u, v, p, du, dv)
    n = _vec3(du.Crossed(dv))
    norm = float(np.linalg.norm(n))
    n = n / norm if norm > 0 else n
    return -n if face.Orientation() == TopAbs_REVERSED else n


_TOKENS = {
    "+x": (1.0, 0.0, 0.0),
    "-x": (-1.0, 0.0, 0.0),
    "+y": (0.0, 1.0, 0.0),
    "-y": (0.0, -1.0, 0.0),
    "+z": (0.0, 0.0, 1.0),
    "-z": (0.0, 0.0, -1.0),
}


def as_direction(value: Any, param: str = "dir") -> np.ndarray:
    """A unit vector from a Dir3 value (a token +x ... -z, or three numbers); E_PARAM_RANGE for a zero vector."""
    if isinstance(value, str):
        if value.strip() not in _TOKENS:
            raise CadError(
                "E_PARAM_TYPE",
                f"{param}: {value!r} is not a direction",
                "pass +x -x +y -y +z -z or [x,y,z]",
                param=param,
                allowed=tuple(_TOKENS),
            )
        return np.array(_TOKENS[value.strip()])
    v = np.asarray(value, dtype=float).reshape(-1)
    n = float(np.linalg.norm(v)) if v.size == 3 else 0.0
    if v.size != 3 or not math.isfinite(n) or n == 0.0:
        raise CadError(
            "E_PARAM_RANGE", f"{param} must be a non-zero direction", "pass e.g. +z or [0, 0, 1]", param=param
        )
    return v / n


def direction_text(v: np.ndarray) -> str:
    """A direction as a token when it is one (+x ... -z), else three rounded numbers."""
    for token, t in _TOKENS.items():
        if np.allclose(v, t, atol=1e-12):
            return token
    return "[" + ",".join(_num(float(x)) for x in v) + "]"
