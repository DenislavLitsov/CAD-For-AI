"""Profiles of sketch entities (section 8.3): half-edge loop traversal, even-odd filling with normalised orientation,
exact areas, and the 2D region operations of the sketch and draw ops: offsets, fillets, booleans and hatching, plus
the analysis behind sketch.info (open ends, branch points, self-intersections, narrowest wall or gap).

Loops: when line segments already form exact closed chains, only roundoff is allowed when joining their
crossings. Otherwise entity end points within JOIN_MM are one vertex. Pieces are noded first: a piece lying on top of
another is kept once (duplicated DXF entities), and pieces are split where they cross, touch or overlap (those
points are reported as self-intersections). The half-edges leaving each vertex are sorted by tangent angle (then
curvature), and each face of the planar graph is traced by turning to the next edge clockwise from the twin, which
gives counter-clockwise bounded faces and one clockwise boundary walk per connected component; dangling edges
cancel out. Filling is even-odd, as mesh.extrude fills a sketch (CrossSection even_odd): a component's boundary
takes the parity of the face containing it (0 outside everything) and crossing any edge flips it, so a bow-tie is
two triangles and the overlap of two circles is empty. Where a component has an odd-degree vertex (a branch: three
pieces ending at one point, or a line ending on another) parity is ambiguous and every face of the drawing in it is
filled. A filled face keeps the boundaries of the components inside it as holes (clockwise). Areas are exact for
lines and arcs (Green's theorem). For outlines whose vertices join exactly two entities (the usual case) the loops
equal those of kernel.sketch, which part.extrude and mesh.extrude read; points where three or more entities end are
reported as branch points.

Offsets move every piece sideways (arcs change radius) and join corners exactly (round: an arc about the corner;
miter: the tangent lines' intersection, at most 5 x the distance; square: a cut at the distance from the corner);
when a moved outline would cross itself or another loop the region is offset by shapely instead (polylines at the
tolerance; `exact` False). Booleans run on finely discretised loops with shapely and rebuild exact lines and arcs by
snapping every result vertex to its source pieces (crossings recomputed analytically); when that fails the polylines
are kept (`exact` False).
"""

from __future__ import annotations

import itertools
import math
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.sketch.entities import (
    DEFAULT_TOL_MM,
    JOIN_MM,
    TWO_PI,
    Prim,
    entity_prims,
    intersect,
)

__all__ = [
    "JOIN_MM",
    "Graph",
    "Region",
    "boolean_regions",
    "buffer_loop",
    "build_graph",
    "dedupe",
    "fillet_loops",
    "hatch_segments",
    "loop_polyline",
    "min_feature",
    "nest",
    "node",
    "offset_loop",
    "offset_regions",
    "open_end_table",
    "region_polygons",
    "regions_from_polygons",
    "regions_of",
    "section_outline",
    "self_intersections",
    "vanishes",
]

MITER_LIMIT = 5.0  # a miter reaching further than this x |d| from the corner is cut there
_PI12 = round(math.pi, 12)


# --- regions ------------------------------------------------------------------------------------------------------


@dataclass
class Region:
    """An outer loop (counter-clockwise) with its holes (clockwise), as exact pieces."""

    outer: list[Prim]
    holes: list[list[Prim]]

    def loops(self) -> list[list[Prim]]:
        return [self.outer, *self.holes]

    def area(self) -> float:
        return loop_area(self.outer) + sum(loop_area(h) for h in self.holes)

    def perimeter(self) -> float:
        return sum(loop_length(lp) for lp in self.loops())


def _gaps(loop: Sequence[Prim]) -> Iterable[tuple[tuple[float, float], tuple[float, float]]]:
    """(end of a piece, start of the next) where the two differ: pieces whose ends were merged within JOIN_MM."""
    for i, p in enumerate(loop):
        q = loop[(i + 1) % len(loop)]
        if p.b != q.a:
            yield p.b, q.a


def loop_area(loop: Sequence[Prim]) -> float:
    """Signed exact area (positive counter-clockwise), summed about the loop's first point; gaps between pieces
    whose ends were merged within JOIN_MM are closed by straight segments, so the area does not depend on where
    the loop lies."""
    if not loop:
        return 0.0
    o = loop[0].a
    total = sum(p.green(o) for p in loop)
    for b, a in _gaps(loop):
        total += 0.5 * ((b[0] - o[0]) * (a[1] - o[1]) - (a[0] - o[0]) * (b[1] - o[1]))
    return float(total)


def loop_length(loop: Sequence[Prim]) -> float:
    """Length of the closed loop (the pieces and any gap below JOIN_MM between them)."""
    return float(sum(p.length() for p in loop) + sum(math.dist(b, a) for b, a in _gaps(loop)))


def reverse_loop(loop: Sequence[Prim]) -> list[Prim]:
    return [p.reversed() for p in reversed(loop)]


def loop_polyline(loop: Sequence[Prim], tol: float = DEFAULT_TOL_MM) -> tuple[np.ndarray, np.ndarray]:
    """(points (n, 2) of the closed polyline without the repeated first point, index of the source piece of each
    segment k from point k to k + 1)."""
    pts: list[np.ndarray] = []
    src: list[int] = []
    for i, prim in enumerate(loop):
        p = prim.points(tol)
        pts.append(p[:-1])
        src.extend([i] * (len(p) - 1))
    if not pts:
        return np.zeros((0, 2)), np.zeros(0, dtype=np.int64)
    return np.vstack(pts), np.asarray(src, dtype=np.int64)


# --- the planar graph ---------------------------------------------------------------------------------------------


@dataclass
class Graph:
    """The planar graph of the pieces, noded (split where pieces cross, touch or overlap) with repeated pieces kept
    once: its bounded faces (counter-clockwise loops), the filled regions, open chain ends, branch points (three or
    more pieces end there), the points where pieces cross, touch or overlap away from a shared end, the entity ids
    of pieces that lie on no face (dangling), and whether every filled region follows the even-odd rule (False
    where a branch made a component ambiguous: there every face of the drawing is filled)."""

    loops: list[list[Prim]]
    open_ends: list[tuple[float, float]]
    branch_points: list[tuple[float, float]]
    dangling: list[str]
    regions: list[Region] = field(default_factory=list)
    crossings: list[tuple[float, float]] = field(default_factory=list)
    even_odd: bool = True

    @property
    def crossing_hint(self) -> str:
        if not self.even_odd:
            return (
                "Ambiguous fill. Branched faces are filled and repeated edges count once. "
                "Trim overlaps or split branches before extruding."
            )
        return "Split crossings into simple loops before part.extrude. Repeated edges may change the extruded area."


class _Vertices:
    def __init__(self, tol: float) -> None:
        self.tol = tol
        self.pts: list[tuple[float, float]] = []
        self.grid: dict[tuple[int, int], list[int]] = {}

    def id(self, p: tuple[float, float]) -> int:
        gx, gy = math.floor(p[0] / self.tol), math.floor(p[1] / self.tol)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for k in self.grid.get((gx + dx, gy + dy), ()):
                    if math.dist(self.pts[k], p) <= self.tol:
                        return k
        self.pts.append(p)
        self.grid.setdefault((gx, gy), []).append(len(self.pts) - 1)
        return len(self.pts) - 1


def _ends_of(p: Prim) -> tuple[tuple[float, float], ...]:
    """The end points of a piece (none for a full circle)."""
    return () if p.closed else (p.a, p.b)


def _same(p: Prim, q: Prim) -> bool:
    """Two pieces with the same end vertices (or two full circles) that are the same curve."""
    if p.kind != q.kind:
        return False
    if p.kind == "line":
        return True
    if math.dist(p.c, q.c) > 4 * JOIN_MM or abs(p.r - q.r) > 4 * JOIN_MM:
        return False
    return p.closed == q.closed and (p.closed or math.dist(p.point_at(0.5), q.point_at(0.5)) <= 4 * JOIN_MM)


def dedupe(prims: Iterable[Prim]) -> list[Prim]:
    """The pieces with repeats removed: a piece lying exactly on an earlier one (same end points within JOIN_MM,
    same curve; either direction) is dropped, as duplicated DXF entities are."""
    return _dedupe_masked(list(prims), None)[0]


def _dedupe_masked(
    prims: Sequence[Prim], masks: Sequence[int] | None, xor: bool = False, *, tol: float = JOIN_MM
) -> tuple[list[Prim], list[int]]:
    """dedupe() that also merges the operand masks of the repeats: OR (a repeated profile piece counts once), or XOR
    for booleans, whose operands are region sets each bounded once (a piece of both operands gets both bits; the
    edge two regions of one operand share cancels, as it bounds neither)."""
    verts = _Vertices(tol)
    groups: dict[tuple[Any, ...], list[int]] = {}
    out: list[Prim] = []
    out_masks: list[int] = []
    for i, p in enumerate(prims):
        if p.length() <= 1e-12:
            continue
        m = 1 if masks is None else masks[i]
        if p.closed:
            key: tuple[Any, ...] = ("circle",)
        else:
            u, v = verts.id(p.a), verts.id(p.b)
            key = (p.kind, min(u, v), max(u, v))
        group = groups.setdefault(key, [])
        k = next((k for k in group if _same(p, out[k])), None)
        if k is not None:
            out_masks[k] = out_masks[k] ^ m if xor else out_masks[k] | m
            continue
        group.append(len(out))
        out.append(p)
        out_masks.append(m)
    return out, out_masks


def _candidate_pairs(pieces: Sequence[Prim], pad: float) -> Iterator[tuple[int, int]]:
    """Index pairs of pieces whose bounding boxes (grown by pad) overlap: a sweep along x."""
    n = len(pieces)
    if n < 2:
        return
    boxes = np.array([p.bbox() for p in pieces])
    order = np.argsort(boxes[:, 0], kind="stable")
    xmins = boxes[order, 0]
    for oi in range(n):
        i = int(order[oi])
        bi = boxes[i]
        hi = int(np.searchsorted(xmins, bi[2] + pad, side="right"))
        if hi <= oi + 1:
            continue
        cand = order[oi + 1 : hi]
        cb = boxes[cand]
        keep = (cb[:, 1] <= bi[3] + pad) & (cb[:, 3] >= bi[1] - pad)
        for j in cand[keep]:
            yield i, int(j)


def _cocircular(p: Prim, q: Prim) -> bool:
    return p.is_arc and q.is_arc and math.dist(p.c, q.c) <= JOIN_MM and abs(p.r - q.r) <= JOIN_MM


def _collinear(p: Prim, q: Prim, tol: float) -> bool:
    if p.kind != "line" or q.kind != "line":
        return False
    d = (p.b[0] - p.a[0], p.b[1] - p.a[1])
    ln = math.hypot(*d)
    return all(abs((e[0] - p.a[0]) * d[1] - (e[1] - p.a[1]) * d[0]) / ln <= tol for e in (q.a, q.b))


def _arc_span(p: Prim) -> tuple[float, float]:
    """(start angle, positive span) of an arc traversed counter-clockwise."""
    if p.closed:
        return 0.0, TWO_PI
    start = p.phi0() if p.sweep > 0 else math.atan2(p.b[1] - p.c[1], p.b[0] - p.c[0])
    return start, abs(p.sweep)


def _overlap_mid(p: Prim, q: Prim, tol: float) -> tuple[float, float] | None:
    """The middle of the longest stretch where two collinear lines or two co-circular arcs overlap (None when they
    only touch)."""
    if p.kind == "line":
        return _collinear_overlap(p, q, tol)
    s1, w1 = _arc_span(p)
    s2, w2 = _arc_span(q)
    d = (s2 - s1) % TWO_PI
    best: tuple[float, float] | None = None
    for shift in (d, d - TWO_PI):
        lo, hi = max(0.0, shift), min(w1, shift + w2)
        if hi - lo > JOIN_MM / p.r and (best is None or hi - lo > best[1] - best[0]):
            best = (lo, hi)
    if best is None:
        return None
    ang = s1 + (best[0] + best[1]) / 2
    return (p.c[0] + p.r * math.cos(ang), p.c[1] + p.r * math.sin(ang))


def _meet(
    p: Prim, q: Prim, tol: float
) -> tuple[list[tuple[float, float]], list[tuple[float, float]], list[tuple[float, float]]]:
    """(cut points inside p, cut points inside q, reported points) where p and q cross, touch or overlap other than
    at an end they share: crossings and tangent touches, an end of one lying on the other (T-junctions, overlap
    ends). Overlaps are reported once, at their middle."""
    ep, eq = _ends_of(p), _ends_of(q)
    shared = [e for e in ep if any(math.dist(e, f) <= tol for f in eq)]
    straight = p.kind == "line" and q.kind == "line"
    overlap = _collinear(p, q, tol) if straight else _cocircular(p, q)
    if straight and shared and not overlap:
        return [], [], []  # two lines meet at most once: at the end they share
    pts = [e for e in eq if p.distance(e) <= tol] + [e for e in ep if q.distance(e) <= tol]
    # Ends first: a crossing within tolerance of an end is that end. Two lines meet at most once, so an end of
    # one lying on the other is their meeting: the crossing computed from the unsnapped end lies beside it (an end
    # 6e-8 off a side crossed it 1.0e-6 further on, and the two cuts made a doubled sliver piece, kept once, whose
    # odd-degree ends made the whole drawing's parity ambiguous)
    if not overlap and not (straight and pts):
        scale = 1.0 + max(abs(v) for v in (*p.a, *p.b, *q.a, *q.b))
        pts.extend(intersect(p, q, tol=min(tol, 1e-9 * scale) if straight else 1e-9 * scale))
    cut_p: list[tuple[float, float]] = []
    cut_q: list[tuple[float, float]] = []
    report: list[tuple[float, float]] = []
    seen: list[tuple[float, float]] = []
    for x in pts:
        if any(math.dist(x, s) <= tol for s in (*shared, *seen)):
            continue
        seen.append(x)
        if not any(math.dist(x, e) <= tol for e in ep):
            cut_p.append(x)
        if not any(math.dist(x, e) <= tol for e in eq):
            cut_q.append(x)
        if not overlap:
            report.append(x)
    if overlap:
        mid = _overlap_mid(p, q, tol)
        if mid is not None:
            report.append(mid)
    return cut_p, cut_q, report


def _split(p: Prim, cuts: Sequence[tuple[float, float]], tol: float) -> list[Prim]:
    """p split at the cut points (which lie on it, away from its ends); the pieces share the cut points exactly. A
    full circle with one cut is also cut opposite it, so that it joins the graph at the cut."""
    if p.closed:
        sign = 1.0 if p.sweep > 0 else -1.0
        p0 = p.phi0()
        at = {(sign * (math.atan2(x[1] - p.c[1], x[0] - p.c[0]) - p0)) % TWO_PI: x for x in cuts}
        angs = sorted(at.items())
        if len(angs) == 1:
            t, x = angs[0]
            opp = p0 + sign * (t + math.pi)
            angs.append(((t + math.pi) % TWO_PI, (p.c[0] + p.r * math.cos(opp), p.c[1] + p.r * math.sin(opp))))
            angs.sort()
        out = []
        for k, (t, x) in enumerate(angs):
            t2, x2 = angs[(k + 1) % len(angs)]
            span = (t2 - t) % TWO_PI
            if span > 0:
                out.append(Prim("arc", x, x2, p.c, p.r, sign * span, p.src, p.key))
        return out
    ts = sorted((p.param_of(x), x) for x in cuts)
    pts = [(0.0, p.a)]
    for t, x in ts:
        if 0.0 < t < 1.0 and math.dist(x, pts[-1][1]) > tol:
            pts.append((t, x))
    pts.append((1.0, p.b))
    out = []
    for (t0, a), (t1, b) in itertools.pairwise(pts):
        if math.dist(a, b) <= 0.0:
            continue
        if p.kind == "line":
            out.append(Prim("line", a, b, src=p.src, key=p.key))
        else:
            out.append(Prim("arc", a, b, p.c, p.r, (t1 - t0) * p.sweep, p.src, p.key))
    return out


def _simple_ring(prims: Sequence[Prim]) -> bool:
    """A single entity whose ordered segments already form a simple closed polygon.

    Snapping a corner to a nearby side of the same ring can turn a narrow tip into a doubled edge. Check the
    topology before applying any join tolerance. Crossings, overlaps and assemblies of separate edges still need
    the general noding and face walk.
    """
    if len(prims) < 3 or any(
        p.kind != "line" or p.src != prims[0].src or p.a != prims[i - 1].b for i, p in enumerate(prims)
    ):
        return False
    from shapely.geometry import Polygon

    return bool(Polygon([p.a for p in prims]).is_valid)


def _node_profile(
    prims: Sequence[Prim], join: float
) -> tuple[list[Prim], list[Prim], list[tuple[float, float]], float]:
    """Keep distinct crossings of closed line chains even when they lie within the end-joining tolerance.

    Two close cuts merged on a third side can turn two different segments into one apparent duplicate.
    Dropping it then creates odd-degree vertices, changing the fill of whole faces. Exact chains need no
    gap repair, so use a roundoff allowance throughout noding, deduplication and face traversal. Retain
    the usual tolerance for open ends, odd-degree branches, open arcs and repeated DXF entities. A full
    circle has no ends to join and may be present alongside the straight outlines.
    """
    base = dedupe(prims)
    if len(base) == len(prims) and all(p.kind == "line" or p.closed for p in prims):
        ends = Counter(point for p in prims for point in _ends_of(p))
        if ends and all(n % 2 == 0 for n in ends.values()):
            scale = max(abs(v) for point in ends for v in point)
            join = min(join, max(1e-12, 32 * math.ulp(scale)))
    pieces, _masks, found = _node_masked(prims, None, tol=join)
    return base, pieces, found, join


def node(prims: Sequence[Prim]) -> tuple[list[Prim], list[tuple[float, float]]]:
    """(the pieces split wherever they cross, touch or overlap one another, with repeats removed; the points where
    that happens, overlaps once at their middle). Pieces that meet only at shared ends are returned unchanged."""
    if _simple_ring(prims):
        return list(prims), []
    _base, pieces, found, _tol = _node_profile(prims, JOIN_MM)
    return pieces, found


def _node_masked(
    prims: Sequence[Prim], masks: Sequence[int] | None, xor: bool = False, *, tol: float = JOIN_MM
) -> tuple[list[Prim], list[int], list[tuple[float, float]]]:
    """node() carrying an operand mask per piece (split pieces keep it; repeats merge it, see _dedupe_masked)."""
    keep = [i for i, p in enumerate(prims) if p.length() > 1e-12]  # repeats too: they are reported as overlaps
    pieces = [prims[i] for i in keep]
    marks = [1 if masks is None else masks[i] for i in keep]
    cuts: list[list[tuple[float, float]]] = [[] for _ in pieces]
    found: list[tuple[float, float]] = []
    for i, j in _candidate_pairs(pieces, tol):
        cp, cq, rep = _meet(pieces[i], pieces[j], tol)
        cuts[i].extend(cp)
        cuts[j].extend(cq)
        found.extend(rep)
    out: list[Prim] = []
    out_marks: list[int] = []
    for p, m, xs in zip(pieces, marks, cuts, strict=True):
        parts = _split(p, xs, tol) if xs else [p]
        out.extend(parts)
        out_marks.extend([m] * len(parts))
    pieces, marks = _dedupe_masked(out, out_marks, xor, tol=tol)
    return pieces, marks, _unique(found, tol)


def _unique(points: Sequence[tuple[float, float]], tol: float) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for x in points:
        if not any(math.dist(x, y) <= tol for y in out):
            out.append((float(x[0]), float(x[1])))
    return out


class _Faces:
    """Faces of a noded planar graph: every closed walk that turns to the next edge clockwise from the twin.
    Bounded faces come out counter-clockwise; the outside of each connected component is one clockwise walk (its
    boundary). Dangling trees cancel out of the walks."""

    def __init__(self, pieces: Sequence[Prim], tol: float, masks: Sequence[int] | None = None) -> None:
        self.verts = _Vertices(tol)
        half: list[tuple[int, int, Prim]] = []
        self.mask: list[int] = []  # operand bits of each half-edge's piece (1 for a plain profile)
        self.free: list[Prim] = []  # full circles that touch nothing
        self.free_mask: list[int] = []
        for i, prim in enumerate(pieces):
            m = 1 if masks is None else masks[i]
            if prim.closed:
                self.free.append(prim if prim.sweep > 0 else prim.reversed())
                self.free_mask.append(m)
                continue
            u, v = self.verts.id(prim.a), self.verts.id(prim.b)
            if u == v:
                if prim.is_arc and abs(prim.sweep) > math.pi:  # an arc closing on itself within the join tolerance
                    self.free.append(Prim("arc", prim.a, prim.a, prim.c, prim.r, TWO_PI, prim.src, prim.key))
                    self.free_mask.append(m)
                continue
            half.append((u, v, prim))
            half.append((v, u, prim.reversed()))
            self.mask.extend((m, m))
        self.half = half
        out: dict[int, list[int]] = {}
        for h, (u, _v, _p) in enumerate(half):
            out.setdefault(u, []).append(h)

        def key(h: int) -> tuple[float, float]:
            """Counter-clockwise order of the edges leaving a vertex: tangent angle in (-pi, pi] (an edge leaving
            along -x is at pi, never -pi, so the curvature tie-break below works there too), then curvature (an
            edge curving right lies clockwise of one going straight on the same tangent)."""
            tx, ty = half[h][2].tangent_start()
            ang = round(math.atan2(ty, tx), 12)
            return (_PI12 if ang <= -_PI12 else ang, half[h][2].curvature())

        for lst in out.values():
            lst.sort(key=key)
        pos = {h: i for lst in out.values() for i, h in enumerate(lst)}
        self.degree = {u: len(lst) for u, lst in out.items()}
        self.cyc = [-1] * len(half)
        self.walks: list[list[int]] = []
        seen = [False] * len(half)
        for start in range(len(half)):
            if seen[start]:
                continue
            walk: list[int] = []
            h = start
            while not seen[h]:
                seen[h] = True
                walk.append(h)
                lst = out[half[h][1]]
                h = lst[(pos[h ^ 1] - 1) % len(lst)]
            stack: list[int] = []
            for g in walk:
                if stack and stack[-1] == g ^ 1:
                    stack.pop()
                else:
                    stack.append(g)
            while len(stack) >= 2 and stack[0] == stack[-1] ^ 1:
                stack.pop(0)
                stack.pop()
            if stack:
                for g in stack:
                    self.cyc[g] = len(self.walks)
                self.walks.append(stack)
        parent = list(range(len(self.verts.pts)))

        def find(a: int) -> int:
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        for u, v, _p in half:
            ru, rv = find(u), find(v)
            if ru != rv:
                parent[ru] = rv
        self.comp_of = [find(half[w[0]][0]) for w in self.walks]
        self.pieces: dict[int, list[tuple[Prim, int]]] = {}  # component -> (piece, mask), each piece once
        degree: dict[tuple[int, int], int] = {}  # (vertex, operand bit) -> half-edges leaving it
        for h in range(0, len(half), 2):
            self.pieces.setdefault(find(half[h][0]), []).append((half[h][2], self.mask[h]))
        for h, (u, _v, _p) in enumerate(half):
            for bit in _bits(self.mask[h]):
                degree[(u, bit)] = degree.get((u, bit), 0) + 1
        self.odd: dict[int, int] = {}  # component -> operand bits with an odd-degree vertex (no consistent parity)
        for (u, bit), d in degree.items():
            if d % 2:
                c = find(u)
                self.odd[c] = self.odd.get(c, 0) | bit

    def prims(self, w: int) -> list[Prim]:
        return [self.half[g][2] for g in self.walks[w]]


def _bits(mask: int) -> list[int]:
    """The single bits of an operand mask."""
    return [1 << i for i in range(mask.bit_length()) if mask >> i & 1]


@dataclass
class _Cells:
    """The cycles of traced faces: their pieces and signed areas, the bounded faces, the boundary walks (with the
    bounded face that contains each component, None at top level), the operand bits inside each cycle (a boundary
    walk has its container's), the cycle ids of each lone circle (disc, outside), and whether every component
    had a consistent parity."""

    loops: list[list[Prim]]
    area: list[float]
    faces: list[int]
    bounds: list[int]
    container: dict[int, int | None]
    parity: dict[int, int]
    free: list[tuple[int, int]]
    even_odd: bool


def _scale_of(faces: _Faces) -> float:
    """The size of the drawing (>= 1 mm), for area and probe tolerances."""
    if not faces.verts.pts and not faces.free:
        return 1.0
    pts = np.asarray(faces.verts.pts + [c.c for c in faces.free])
    ext = [c.r for c in faces.free] or [0.0]
    return max(1.0, float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0))) + 2 * max(ext))


def _classify(faces: _Faces, scale: float) -> _Cells:
    """The parity of every cycle, per operand bit (one bit for a profile).

    A component's boundary walk takes the parity of the face that contains the component (0 outside everything),
    and crossing an edge flips the bits of its piece's mask. Where merging ends within JOIN_MM made the walk order
    locally inconsistent (a crossing next to a tangency), the bits whose edges have even degree everywhere come from
    counting crossings of a ray from inside each face instead; a bit with an odd-degree vertex (a branch, a bridge)
    has no consistent parity: every face of the component flips it from the container (the faces of the drawing are
    all filled), and even_odd is False."""
    eps = 1e-10 * scale * scale
    loops: list[list[Prim]] = []
    area: list[float] = []
    comp: list[Any] = []
    adj: list[list[tuple[int, int]]] = []  # cycle -> (cycle across each edge, the edge's mask)
    for w in range(len(faces.walks)):
        loop = faces.prims(w)
        loops.append(loop)
        area.append(loop_area(loop))
        comp.append(faces.comp_of[w])
        adj.append([(faces.cyc[g ^ 1], faces.mask[g]) for g in faces.walks[w]])
    free: list[tuple[int, int]] = []
    for k, circle in enumerate(faces.free):  # a lone circle: its disc and its outside
        disc = len(loops)
        free.append((disc, disc + 1))
        for loop, other in (([circle], disc + 1), ([circle.reversed()], disc)):
            loops.append(loop)
            area.append(loop_area(loop))
            comp.append(("free", k))
            adj.append([(other, faces.free_mask[k])])
    face_ids = [c for c in range(len(loops)) if area[c] > eps]
    bound_ids = [c for c in range(len(loops)) if area[c] < -eps]
    polys = {c: loop_polyline(loops[c], DEFAULT_TOL_MM / 100.0)[0] for c in face_ids}
    boxes = {c: (polys[c].min(axis=0), polys[c].max(axis=0)) for c in face_ids}
    container: dict[int, int | None] = {}
    for b in bound_ids:
        piece = max(loops[b], key=lambda p: p.length())
        probe = np.asarray(piece.point_at(0.381966011250105))
        best: int | None = None
        for f in face_ids:
            if comp[f] == comp[b] or abs(area[f]) <= abs(area[b]) * (1 - 1e-12):
                continue
            lo, hi = boxes[f]
            if np.any(probe < lo) or np.any(probe > hi) or not _inside(probe, polys[f]):
                continue
            if best is None or area[f] < area[best]:
                best = f
        container[b] = best
    members: dict[Any, list[int]] = {}
    for c in range(len(loops)):
        members.setdefault(comp[c], []).append(c)
    outer_of = {k: next((container[c] for c in cs if c in container), None) for k, cs in members.items()}
    parity: dict[int, int] = {}
    even_odd = True
    pending = list(members)
    while pending:
        ready = [k for k in pending if outer_of[k] is None or outer_of[k] in parity]
        if not ready:  # a containment cycle cannot happen; treat the rest as top level
            ready = pending[:1]
            outer_of[ready[0]] = None
        for k in ready:
            pending.remove(k)
            f = outer_of[k]
            p_out = parity[f] if f is not None else 0
            got: dict[int, int] = {c: p_out for c in members[k] if area[c] < -eps}
            queue = list(got)
            ok = bool(queue)
            while queue:
                c = queue.pop()
                for d, m in adj[c]:
                    if d < 0:
                        continue
                    want = got[c] ^ m
                    if d not in got:
                        got[d] = want
                        queue.append(d)
                    elif got[d] != want:
                        ok = False
            if not ok or any(c not in got for c in members[k]):
                pieces = faces.pieces.get(k, [])
                odd = faces.odd.get(k, 0)
                every = 0
                for _p, m in pieces:
                    every |= m
                got = {c: p_out for c in members[k] if area[c] < -eps}
                for c in members[k]:
                    if c in got:
                        continue
                    point = _inner_point(loops[c], scale)
                    bits = p_out
                    for bit in _bits(every):
                        if odd & bit:
                            bits ^= bit  # no consistent parity: every face of the drawing flips it
                        elif _ray_crossings(point, [p for p, m in pieces if m & bit]) % 2:
                            bits ^= bit
                    got[c] = bits
                if odd:
                    even_odd = False
            parity.update(got)
    return _Cells(loops, area, face_ids, bound_ids, container, parity, free, even_odd)


def _fill(faces: _Faces, scale: float) -> tuple[list[list[Prim]], list[Region], bool]:
    """(bounded face loops, filled regions, even-odd everywhere) of the traced faces of a profile: the faces with
    parity 1, each keeping the boundaries of the components inside it as holes (see _classify)."""
    cells = _classify(faces, scale)
    regions = [
        Region(outer=cells.loops[f], holes=[cells.loops[b] for b in cells.bounds if cells.container.get(b) == f])
        for f in cells.faces
        if cells.parity.get(f, 0) & 1
    ]
    regions.sort(key=lambda r: (-r.area(), _loop_key(r.outer)))
    return [cells.loops[f] for f in cells.faces], regions, cells.even_odd


def _inner_point(loop: Sequence[Prim], scale: float) -> tuple[float, float]:
    """A point just inside a counter-clockwise loop: on its longest piece (at the golden section, away from any
    vertex), moved 1e-7 x scale to the left."""
    piece = max(loop, key=lambda p: p.length())
    t = 0.381966011250105
    (x, y), (tx, ty) = piece.point_at(t), piece.tangent_at(t)
    d = 1e-7 * scale
    return (x - d * ty, y + d * tx)


def _ray_crossings(point: tuple[float, float], pieces: Iterable[Prim]) -> int:
    """How often the ray from point towards +x crosses the exact pieces (lines half-open in y; arcs where the ray
    meets their circle within their sweep)."""
    px, py = point
    n = 0
    for p in pieces:
        if p.kind == "line":
            (ax, ay), (bx, by) = p.a, p.b
            if (ay > py) != (by > py) and ax + (py - ay) * (bx - ax) / (by - ay) > px:
                n += 1
            continue
        dy = py - p.c[1]
        if abs(dy) >= p.r:
            continue
        h = math.sqrt(p.r * p.r - dy * dy)
        for x in (p.c[0] - h, p.c[0] + h):
            if x > px and p._within(math.atan2(dy, x - p.c[0])):
                n += 1
    return n


def build_graph(prims: Sequence[Prim], tol: float = JOIN_MM) -> Graph:
    """The noded planar graph of the pieces with its faces, filled regions (even-odd) and the outline analysis."""
    if _simple_ring(prims):
        outer = list(prims) if loop_area(prims) > 0 else reverse_loop(prims)
        return Graph(loops=[outer], open_ends=[], branch_points=[], dangling=[], regions=[Region(outer, [])])
    base, pieces, crossings, tol = _node_profile(prims, tol)
    faces = _Faces(pieces, tol)
    ends: dict[int, int] = {}
    for p in base:
        for e in _ends_of(p):
            k = faces.verts.id(e)
            ends[k] = ends.get(k, 0) + 1
    scale = _scale_of(faces)
    loops, regions, even_odd = _fill(faces, scale)
    on_face = {p.src for lp in loops for p in lp}
    open_ends = [faces.verts.pts[w] for w, d in sorted(faces.degree.items()) if d == 1]
    branches = [faces.verts.pts[w] for w, n in sorted(ends.items()) if n >= 3]
    dangling = sorted({p.src for p in base if p.src not in on_face}, key=_id_order)
    return Graph(
        loops=loops,
        open_ends=open_ends,
        branch_points=branches,
        dangling=dangling,
        regions=regions,
        crossings=crossings,
        even_odd=even_odd,
    )


def _id_order(eid: str) -> tuple[int, str]:
    return (int(eid[1:]), eid) if eid[:1] == "e" and eid[1:].isdigit() else (1 << 30, eid)


def _inside(point: Sequence[float], poly: np.ndarray) -> bool:
    x, y = float(point[0]), float(point[1])
    xs, ys = poly[:, 0], poly[:, 1]
    xj, yj = np.roll(xs, 1), np.roll(ys, 1)
    cond = (ys > y) != (yj > y)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        xint = (xj - xs) * (y - ys) / (yj - ys) + xs
    return bool(np.count_nonzero(cond & (x < xint)) % 2)


def _probe(poly: np.ndarray) -> np.ndarray:
    """A point just inside a closed polyline, next to the midpoint of its longest edge."""
    nxt = np.roll(poly, -1, axis=0)
    k = int(np.argmax(np.linalg.norm(nxt - poly, axis=1)))
    a, b = poly[k], nxt[k]
    mid = (a + b) / 2
    d = b - a
    normal = np.array([-d[1], d[0]]) / (np.linalg.norm(d) or 1.0)
    nudge = normal * 1e-7 * (1.0 + float(np.abs(poly).max()))
    return mid + nudge if _inside(mid + nudge, poly) else mid - nudge


def nest(loops: Sequence[Sequence[Prim]], tol: float = DEFAULT_TOL_MM) -> list[Region]:
    """Even-odd nesting of loops of any orientation: outer loops counter-clockwise, their direct children holes
    (clockwise). Loops of zero area are dropped."""
    items = [list(lp) for lp in loops if abs(loop_area(lp)) > 0.0]
    polys = [loop_polyline(lp, tol)[0] for lp in items]
    areas = [abs(loop_area(lp)) for lp in items]
    probes = [_probe(p) if len(p) >= 3 else np.zeros(2) for p in polys]
    n = len(items)
    depth = [0] * n
    parent: list[int | None] = [None] * n
    for i in range(n):
        containers = [j for j in range(n) if j != i and areas[j] > areas[i] and _inside(probes[i], polys[j])]
        depth[i] = len(containers)
        parent[i] = min(containers, key=lambda j: areas[j]) if containers else None
    regions: list[Region] = []
    for i in range(n):
        if depth[i] % 2:
            continue
        outer = items[i] if loop_area(items[i]) > 0 else reverse_loop(items[i])
        holes = []
        for j in range(n):
            if parent[j] == i and depth[j] == depth[i] + 1:
                holes.append(items[j] if loop_area(items[j]) < 0 else reverse_loop(items[j]))
        regions.append(Region(outer=outer, holes=holes))
    regions.sort(key=lambda r: (-r.area(), _loop_key(r.outer)))
    return regions


def _loop_key(loop: Sequence[Prim]) -> tuple[float, float]:
    xs = [p.a[0] for p in loop]
    ys = [p.a[1] for p in loop]
    return (round(min(xs), 9), round(min(ys), 9))


def regions_of(entities: Sequence[Mapping[str, Any]]) -> tuple[list[Region], Graph]:
    """(filled regions, graph) of the profile entities of a sketch or flat layer (see build_graph)."""
    graph = build_graph([p for e in entities for p in entity_prims(e)])
    return graph.regions, graph


def open_end_table(graph: Graph) -> list[dict[str, Any]]:
    """[{at_mm, gap_mm}] of the open chain ends; gap_mm is the distance to the nearest other open end (None when
    there is no other)."""
    ends = graph.open_ends
    rows = []
    for i, p in enumerate(ends):
        others = [math.dist(p, q) for j, q in enumerate(ends) if j != i]
        rows.append({"at_mm": [p[0], p[1]], "gap_mm": min(others) if others else None})
    return rows


# --- shapely bridges ----------------------------------------------------------------------------------------------


def region_polygons(regions: Sequence[Region], tol: float = DEFAULT_TOL_MM) -> Any:
    """The regions as one shapely geometry (polylines at sagitta tol)."""
    from shapely.geometry import MultiPolygon, Polygon
    from shapely.ops import unary_union

    polys = []
    for reg in regions:
        outer = loop_polyline(reg.outer, tol)[0]
        holes = [loop_polyline(h, tol)[0] for h in reg.holes]
        if len(outer) < 3:
            continue
        poly = Polygon(outer, [h for h in holes if len(h) >= 3])
        if not poly.is_valid:
            from shapely.validation import make_valid

            poly = make_valid(poly)
        polys.append(poly)
    if not polys:
        return MultiPolygon()
    return unary_union(polys)


def _polygons(geom: Any) -> list[Any]:
    from shapely.geometry import MultiPolygon, Polygon

    if geom is None or geom.is_empty:
        return []
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    return [g for part in getattr(geom, "geoms", ()) for g in _polygons(part)]


def regions_from_polygons(geom: Any) -> list[Region]:
    """Regions of line pieces from a shapely (multi)polygon."""
    regions = []
    for poly in _polygons(geom):
        rings = [poly.exterior, *poly.interiors]
        loops = []
        for ring in rings:
            pts = [tuple(map(float, c[:2])) for c in ring.coords[:-1]]
            loop = [
                Prim("line", pts[i], pts[(i + 1) % len(pts)])  # type: ignore[arg-type]
                for i in range(len(pts))
                if math.dist(pts[i], pts[(i + 1) % len(pts)]) > 0
            ]
            if loop:
                loops.append(loop)
        if not loops:
            continue
        outer = loops[0] if loop_area(loops[0]) > 0 else reverse_loop(loops[0])
        holes = [h if loop_area(h) < 0 else reverse_loop(h) for h in loops[1:]]
        regions.append(Region(outer=outer, holes=holes))
    regions.sort(key=lambda r: (-r.area(), _loop_key(r.outer)))
    return regions


def _simple_and_disjoint(loops: Sequence[Sequence[Prim]], tol: float) -> bool:
    from shapely import STRtree
    from shapely.geometry import LinearRing

    rings = []
    for lp in loops:
        pts = loop_polyline(lp, tol)[0]
        if len(pts) < 3:
            return False
        ring = LinearRing(pts)
        if not ring.is_simple:
            return False
        rings.append(ring)
    if len(rings) > 1:
        tree = STRtree(rings)
        a, b = tree.query(rings, predicate="intersects")
        if np.any(a != b):
            return False
    return True


# --- offsets ------------------------------------------------------------------------------------------------------


def _right(t: tuple[float, float]) -> tuple[float, float]:
    return (t[1], -t[0])


def _line_through(p: tuple[float, float], t: tuple[float, float]) -> Prim:
    return Prim("line", p, (p[0] + t[0], p[1] + t[1]))


def _join(
    corner: tuple[float, float],
    a: tuple[float, float],
    b: tuple[float, float],
    t_in: tuple[float, float],
    t_out: tuple[float, float],
    d: float,
    turn: float,
    join: str,
    sources: tuple[str, str] = ("", ""),
) -> list[Prim]:
    """The pieces closing the gap between a (end of the moved incoming piece) and b (start of the moved outgoing
    piece) at a corner. sources: the entities of the two, which run on to a corner that is not round."""
    if join == "round":
        return [Prim("arc", a, b, corner, abs(d), turn)]
    if join == "miter" and abs(turn) < math.pi - 1e-9:
        m = intersect(_line_through(a, t_in), _line_through(b, t_out), extend=True)
        if m and math.dist(m[0], corner) <= MITER_LIMIT * abs(d):
            pieces = [Prim("line", a, m[0], src=sources[0]), Prim("line", m[0], b, src=sources[1])]
            return [p for p in pieces if p.length() > 1e-12]
    # square: cut at |d| from the corner, perpendicular to the bisector of the two offset normals; a miter longer
    # than MITER_LIMIT x |d| is cut the same way at that distance (as GEOS clips it, so the polyline fallback agrees)
    reach = MITER_LIMIT * abs(d) if join == "miter" else abs(d)
    n1 = _right(t_in)
    n2 = _right(t_out)
    bx, by = (n1[0] + n2[0]) * d, (n1[1] + n2[1]) * d
    nb = math.hypot(bx, by)
    if nb < 1e-12:
        bx, by, nb = t_in[0], t_in[1], 1.0
    bx, by = bx / nb, by / nb
    q = (corner[0] + reach * bx, corner[1] + reach * by)
    cut = _line_through(q, (-by, bx))
    ia = intersect(_line_through(a, t_in), cut, extend=True)
    ib = intersect(_line_through(b, t_out), cut, extend=True)
    if not ia or not ib:
        return [Prim("line", a, b)]
    pieces = [
        Prim("line", a, ia[0], src=sources[0]),
        Prim("line", ia[0], ib[0]),
        Prim("line", ib[0], b, src=sources[1]),
    ]
    return [p for p in pieces if p.length() > 1e-12]


def _offset_loop(loop: Sequence[Prim], d: float, join: str) -> list[Prim] | None:
    """The exact offset of one loop to the right by d (outward from material on the left), or None when a piece
    collapses or a trimmed piece would turn back."""
    if len(loop) == 1 and loop[0].closed:
        moved = loop[0].offset(d)
        return [moved] if moved is not None else None
    offs: list[Prim | None] = [p.offset(d) for p in loop]
    if any(o is None for o in offs):
        return None
    moved: list[Prim] = [o for o in offs if o is not None]
    n = len(loop)
    joins: list[list[Prim]] = [[] for _ in range(n)]
    for i in range(n):
        j = (i + 1) % n
        corner = loop[i].b
        t_in, t_out = loop[i].tangent_end(), loop[j].tangent_start()
        cross = t_in[0] * t_out[1] - t_in[1] * t_out[0]
        dot = t_in[0] * t_out[0] + t_in[1] * t_out[1]
        turn = math.atan2(cross, dot)
        if abs(turn) < 1e-9:
            mid = ((moved[i].b[0] + moved[j].a[0]) / 2, (moved[i].b[1] + moved[j].a[1]) / 2)
            moved[i] = moved[i].with_ends(b=mid)
            moved[j] = moved[j].with_ends(a=mid)
            continue
        if (turn > 0) == (d > 0):
            sources = tuple(p.src if p.kind == "line" else "" for p in (loop[i], loop[j]))
            joins[i] = _join(corner, moved[i].b, moved[j].a, t_in, t_out, d, turn, join, sources)
        else:
            cands = intersect(moved[i], moved[j], extend=True)
            if not cands:
                return None
            x = min(cands, key=lambda q: math.dist(q, corner))
            moved[i] = moved[i].with_ends(b=x)
            moved[j] = moved[j].with_ends(a=x)
    for orig, new in zip(loop, moved, strict=True):
        if new.length() <= 1e-12:
            return None
        if new.kind == "line":
            o = orig.tangent_start()
            if (new.b[0] - new.a[0]) * o[0] + (new.b[1] - new.a[1]) * o[1] <= 0:
                return None
        elif abs(new.sweep) > abs(orig.sweep) + 1e-9 or new.sweep * orig.sweep <= 0:
            return None
    out: list[Prim] = []
    for i in range(n):
        out.append(moved[i])
        out.extend(joins[i])
    return out


def _quad_segs(radius: float, tol: float) -> int:
    if radius <= tol:
        return 2
    step = 2.0 * math.acos(1.0 - tol / radius)
    return max(2, math.ceil((math.pi / 2) / step))


def offset_regions(
    regions: Sequence[Region], d: float, join: str = "round", tol: float = DEFAULT_TOL_MM
) -> tuple[list[Region], bool]:
    """(the regions offset by d (> 0 grows the material, < 0 shrinks it), exact). Exact pieces when every moved
    loop stays simple, keeps its orientation and meets no other; a loop that closes up completely (a hole narrower
    than 2 d when growing, a region narrower than 2 |d| when shrinking, with its holes) is dropped and the rest stays
    exact; otherwise shapely's buffer at sagitta tol."""
    if d == 0:
        return [Region(list(r.outer), [list(h) for h in r.holes]) for r in regions], True
    moved: list[list[Prim]] = []
    ok = True
    for reg in regions:
        outer = _offset_loop(reg.outer, d, join)
        if outer is None or loop_area(outer) <= 0:
            if d < 0 and vanishes(reg.outer, abs(d), tol):
                continue  # the whole region closes up, its holes with it
            ok = False
            break
        moved.append(outer)
        for hole in reg.holes:
            got = _offset_loop(hole, d, join)
            if got is None or loop_area(got) >= 0:
                if d > 0 and vanishes(hole, d, tol):
                    continue
                ok = False
                break
            moved.append(got)
        if not ok:
            break
    if ok and (not moved or _simple_and_disjoint(moved, tol)):
        return nest(moved, tol), True
    geom = region_polygons(regions, tol / 10.0)
    style = {"round": "round", "miter": "mitre", "square": "mitre"}[join]
    limit = MITER_LIMIT if join == "miter" else 1.0
    buffered = geom.buffer(d, quad_segs=_quad_segs(abs(d), tol), join_style=style, mitre_limit=limit)
    out = _with_sources(regions_from_polygons(buffered), regions, d, tol)
    return out, not out  # an empty result (the region vanished) is exact


def _with_sources(moved: Sequence[Region], regions: Sequence[Region], d: float, tol: float) -> list[Region]:
    """The pieces of regions that shapely offset by d with the entity each comes from: the nearest one, |d| away. A piece
    of a round corner is as far from both of its neighbours and comes from none."""
    import shapely

    old = [p for reg in regions for loop in reg.loops() for p in loop]
    lines = np.array([shapely.LineString(p.points(tol / 10.0)) for p in old])
    tree = shapely.STRtree(lines)
    pieces = [p for reg in moved for loop in reg.loops() for p in loop]
    source = np.full(len(pieces), -1)
    for t in (0.5, 0.25, 0.75):  # its middle can be beyond the end of the entity, on the way to a mitred corner
        todo = np.flatnonzero(source < 0)
        if not len(todo):
            break
        points = shapely.points([pieces[k].point_at(t) for k in todo])
        (k, _), dist = tree.query_nearest(points, max_distance=abs(d) + tol, return_distance=True)
        reach = np.zeros(len(todo))
        reach[k] = dist + 1e-9  # as near as the nearest one but for the last digits is as near
        k, i = tree.query(shapely.buffer(points, reach))
        near = shapely.distance(points[k], lines[i]) <= reach[k]
        k, i = k[near], i[near]
        alone = np.bincount(k, minlength=len(todo))[k] == 1
        source[todo[k[alone]]] = i[alone]
    named = iter([replace(p, src=old[i].src if i >= 0 else "") for p, i in zip(pieces, source.tolist())])
    loops = [[[next(named) for _ in loop] for loop in reg.loops()] for reg in moved]
    return [Region(outer, holes) for outer, *holes in loops]


def offset_loop(loop: Sequence[Prim], d: float, join: str = "round") -> list[Prim] | None:
    """One loop moved d to its right (outward for a counter-clockwise outer loop, into a clockwise hole) with exact
    joins, or None when it cannot stay a simple loop of the same orientation (a piece collapses or turns back)."""
    got = _offset_loop(loop, d, join)
    if got is None or (loop_area(got) > 0) != (loop_area(loop) > 0):
        return None
    return got


def buffer_loop(loop: Sequence[Prim], d: float, tol: float = DEFAULT_TOL_MM) -> list[list[Prim]]:
    """The outer rings (counter-clockwise line pieces at sagitta tol) of the area a loop encloses grown by d (> 0)
    or shrunk by -d (< 0), by shapely: the fallback where offset_loop fails (a slot narrower than 2 |d| closes,
    a hole pinches into several)."""
    from shapely.geometry import Polygon

    pts = loop_polyline(loop, tol / 10.0)[0]
    if len(pts) < 3:
        return []
    geom = Polygon(pts).buffer(d, quad_segs=_quad_segs(abs(d), tol))
    return [reg.outer for reg in regions_from_polygons(geom)]


def vanishes(loop: Sequence[Prim], d: float, tol: float = DEFAULT_TOL_MM) -> bool:
    """True when the area a loop encloses disappears once shrunk by d > 0 (it is nowhere wider than 2 d), within
    the sagitta tol / 10 of its arcs."""
    from shapely.geometry import Polygon

    pts = loop_polyline(loop, tol / 10.0)[0]
    if len(pts) < 3:
        return True
    return bool(Polygon(pts).buffer(-d, quad_segs=_quad_segs(d, tol)).is_empty)


# --- fillets ------------------------------------------------------------------------------------------------------


def _foot(prim: Prim, p: tuple[float, float]) -> tuple[float, float]:
    """The foot of p on the full line or circle of prim."""
    if prim.kind == "line":
        dx, dy = prim.b[0] - prim.a[0], prim.b[1] - prim.a[1]
        dd = dx * dx + dy * dy
        t = ((p[0] - prim.a[0]) * dx + (p[1] - prim.a[1]) * dy) / dd
        return (prim.a[0] + t * dx, prim.a[1] + t * dy)
    vx, vy = p[0] - prim.c[0], p[1] - prim.c[1]
    n = math.hypot(vx, vy) or 1.0
    return (prim.c[0] + prim.r * vx / n, prim.c[1] + prim.r * vy / n)


@dataclass
class FilletFailure(Exception):
    """A fillet that does not fit: the corner and the largest radius that fits there (0 when unknown)."""

    at: tuple[float, float]
    max_radius_mm: float


def _fillet_corner(p: Prim, q: Prim, radius: float) -> tuple[Prim, Prim, Prim] | None:
    """(p trimmed, fillet arc, q trimmed) at the corner p.b == q.a, or None when the corner is smooth."""
    t_in, t_out = p.tangent_end(), q.tangent_start()
    cross = t_in[0] * t_out[1] - t_in[1] * t_out[0]
    dot = t_in[0] * t_out[0] + t_in[1] * t_out[1]
    turn = math.atan2(cross, dot)
    if abs(turn) < 1e-9:
        return None
    side = -radius if turn > 0 else radius  # the centre lies inside the turn
    po, qo = p.offset(side), q.offset(side)
    if po is None or qo is None:
        raise FilletFailure(p.b, 0.0)
    cands = intersect(po, qo, extend=True)
    if not cands:
        raise FilletFailure(p.b, 0.0)
    centre = min(cands, key=lambda c: math.dist(c, p.b))
    t1, t2 = _foot(p, centre), _foot(q, centre)
    a1 = math.atan2(t1[1] - centre[1], t1[0] - centre[0])
    a2 = math.atan2(t2[1] - centre[1], t2[0] - centre[0])
    sweep = (a2 - a1 + math.pi) % TWO_PI - math.pi
    if sweep * turn <= 0:
        raise FilletFailure(p.b, 0.0)
    eps = 1e-9 * (1.0 + max(abs(v) for v in (*p.a, *p.b, *q.b)))
    if math.dist(t1, p.a) <= eps and p.kind == "line":
        t1 = p.a  # the line is used up exactly (a radius at its limit)
    if math.dist(t2, q.b) <= eps and q.kind == "line":
        t2 = q.b
    pn, qn = p.with_ends(b=t1), q.with_ends(a=t2)
    for orig, new in ((p, pn), (q, qn)):
        if new.length() > orig.length() + eps:
            raise FilletFailure(p.b, 0.0)
        if new.length() <= eps:
            if new.kind == "line":
                continue  # dropped by the caller
            raise FilletFailure(p.b, 0.0)
        if new.kind == "line":
            o = orig.tangent_start()
            if (new.b[0] - new.a[0]) * o[0] + (new.b[1] - new.a[1]) * o[1] <= 0:
                raise FilletFailure(p.b, 0.0)
        elif new.sweep * orig.sweep <= 0:
            raise FilletFailure(p.b, 0.0)
    return pn, Prim("arc", t1, t2, centre, radius, sweep), qn


def _turn(p: Prim, q: Prim) -> float:
    t_in, t_out = p.tangent_end(), q.tangent_start()
    return math.atan2(t_in[0] * t_out[1] - t_in[1] * t_out[0], t_in[0] * t_out[0] + t_in[1] * t_out[1])


def fillet_loops(
    loops: Sequence[Sequence[Prim]], radius: float, picked: Iterable[tuple[float, float]] | None
) -> tuple[list[list[Prim]], int, list[tuple[float, float]]]:
    """(loops with circular fillets of `radius` at the picked corners (all corners when None), corners filleted,
    picked points that matched no corner). Raises FilletFailure for a radius that does not fit: a line keeps a
    positive length only while radius x (tan(turn/2) at its filleted ends) <= its length, which gives the largest
    radius reported for line-line corners."""
    want = None if picked is None else [tuple(map(float, p)) for p in picked]
    matched: set[int] = set()
    out: list[list[Prim]] = []
    count = 0
    for loop in loops:
        cur = list(loop)
        n = len(cur)
        if n == 1:
            out.append(cur)
            continue
        corners = []
        for i in range(n):
            if abs(_turn(cur[i], cur[(i + 1) % n])) < 1e-9:
                continue
            v = cur[i].b
            if want is None:
                corners.append(i)
                continue
            for k, w in enumerate(want):
                if math.dist(v, w) <= 1e-6:
                    corners.append(i)
                    matched.add(k)
                    break
        chosen = set(corners)
        cap, cap_at = math.inf, cur[0].a
        for i, prim in enumerate(cur):
            if prim.kind != "line":
                continue
            tans = [math.tan(abs(_turn(cur[k], cur[(k + 1) % n])) / 2) for k in ((i - 1) % n, i) if k in chosen]
            if sum(tans) > 0 and prim.length() / sum(tans) < cap:
                cap, cap_at = prim.length() / sum(tans), prim.point_at(0.5)
        if radius > cap + 1e-12:
            raise FilletFailure(cap_at, cap)
        arcs: dict[int, Prim] = {}
        for i in corners:
            j = (i + 1) % n
            got = _fillet_corner(cur[i], cur[j], radius)
            if got is None:
                continue
            cur[i], arc, cur[j] = got
            arcs[i] = arc
            count += 1
        new: list[Prim] = []
        for i in range(n):
            if cur[i].length() > 1e-9 * (1.0 + max(abs(v) for v in (*cur[i].a, *cur[i].b))):
                new.append(cur[i])
            if i in arcs:
                new.append(arcs[i])
        if _self_crossing(new):
            raise FilletFailure(new[0].a, 0.0)
        out.append(new)
    missing = [] if want is None else [w for k, w in enumerate(want) if k not in matched]
    return out, count, missing


def _self_crossing(loop: Sequence[Prim]) -> bool:
    from shapely.geometry import LinearRing

    pts = loop_polyline(loop, DEFAULT_TOL_MM)[0]
    return len(pts) >= 3 and not LinearRing(pts).is_simple


# --- booleans -----------------------------------------------------------------------------------------------------


def boolean_regions(a: Sequence[Region], b: Sequence[Region], op: str) -> tuple[list[Region], bool]:
    """(regions of a op b, exact) for op union | cut | intersect, on the exact pieces: both operands are noded
    together (true crossings of lines and arcs; pieces they share, such as a corner arc and the same circle, merge
    into one), every face of the arrangement gets the bits inside a (1) and inside b (2) (see _classify), and the
    result is bounded by the pieces whose two sides differ in op(inside a, inside b); those are traced again into
    regions. No discretisation, so no slivers and no snapping."""
    rule = {"union": lambda m: m & 3 != 0, "cut": lambda m: m & 3 == 1, "intersect": lambda m: m & 3 == 3}.get(op)
    if rule is None:
        raise CadError("E_PARAM_RANGE", f"op {op!r}", "use union, cut or intersect", param="op")
    pa = [p for reg in a for lp in reg.loops() for p in lp]
    pb = [p for reg in b for lp in reg.loops() for p in lp]
    pieces, masks, _found = _node_masked([*pa, *pb], [1] * len(pa) + [2] * len(pb), xor=True)
    faces = _Faces(pieces, JOIN_MM, masks)
    cells = _classify(faces, _scale_of(faces))

    def filled(c: int) -> bool | None:
        return None if c < 0 or c not in cells.parity else rule(cells.parity[c])

    out: list[Prim] = []
    for h in range(0, len(faces.half), 2):
        left, right = filled(faces.cyc[h]), filled(faces.cyc[h + 1])
        if left is not None and right is not None and left != right:
            out.append(faces.half[h][2])
    for k, (disc, outside) in enumerate(cells.free):
        if filled(disc) != filled(outside):
            out.append(faces.free[k])
    return build_graph(out).regions, True


# --- hatching -----------------------------------------------------------------------------------------------------


def hatch_segments(
    regions: Sequence[Region], spacing: float, angle_deg: float = 45.0, tol: float = DEFAULT_TOL_MM
) -> list[tuple[tuple[float, float], tuple[float, float]]]:
    """Parallel hatch lines at angle_deg, `spacing` apart (on a grid through the origin), clipped to the regions."""
    from shapely.geometry import LineString, MultiLineString

    geom = region_polygons(regions, tol)
    if geom.is_empty:
        return []
    ang = math.radians(angle_deg)
    u = (math.cos(ang), math.sin(ang))
    nrm = (-u[1], u[0])
    minx, miny, maxx, maxy = geom.bounds
    corners = [(minx, miny), (minx, maxy), (maxx, miny), (maxx, maxy)]
    s_vals = [c[0] * nrm[0] + c[1] * nrm[1] for c in corners]
    t_vals = [c[0] * u[0] + c[1] * u[1] for c in corners]
    t0, t1 = min(t_vals) - 1.0, max(t_vals) + 1.0
    out = []
    for k in range(math.ceil(min(s_vals) / spacing), math.floor(max(s_vals) / spacing) + 1):
        s = k * spacing
        base = (s * nrm[0], s * nrm[1])
        line = LineString([(base[0] + t0 * u[0], base[1] + t0 * u[1]), (base[0] + t1 * u[0], base[1] + t1 * u[1])])
        cut = line.intersection(geom)
        parts = [cut] if isinstance(cut, LineString) else list(cut.geoms) if isinstance(cut, MultiLineString) else []
        for part in parts:
            cs = list(part.coords)
            if len(cs) >= 2 and math.dist(cs[0], cs[-1]) > 1e-9:
                out.append(((float(cs[0][0]), float(cs[0][1])), (float(cs[-1][0]), float(cs[-1][1]))))
    return out


# --- analysis -----------------------------------------------------------------------------------------------------


def self_intersections(prims: Sequence[Prim]) -> list[tuple[float, float]]:
    """Crossings and touches away from shared ends, using the same join rules as build_graph.

    Collinear or co-circular overlaps, repeated pieces included, count once at the overlap's middle.
    """
    return node(prims)[1]


def _collinear_overlap(p: Prim, q: Prim, tol: float = JOIN_MM) -> tuple[float, float] | None:
    """The middle of the stretch where two lines on one straight line (within tol) overlap; None when they do not
    overlap by more than tol."""
    d = (p.b[0] - p.a[0], p.b[1] - p.a[1])
    ln = math.hypot(*d)
    u = (d[0] / ln, d[1] / ln)
    for pt in (q.a, q.b):
        off = (pt[0] - p.a[0]) * u[1] - (pt[1] - p.a[1]) * u[0]
        if abs(off) > tol:
            return None
    s = sorted([0.0, ln])
    t = sorted(
        [(q.a[0] - p.a[0]) * u[0] + (q.a[1] - p.a[1]) * u[1], (q.b[0] - p.a[0]) * u[0] + (q.b[1] - p.a[1]) * u[1]]
    )
    lo, hi = max(s[0], t[0]), min(s[1], t[1])
    if hi - lo <= tol:
        return None
    m = (lo + hi) / 2
    return (p.a[0] + m * u[0], p.a[1] + m * u[1])


def min_feature(regions: Sequence[Region], tol: float = DEFAULT_TOL_MM) -> float | None:
    """The narrowest wall or gap of the regions (arcs at sagitta tol / 10): from boundary samples (at most 0.5 mm apart, at least
    perimeter / 4000), rays along the inward normal (walls) and the outward normal (gaps to other material) to the
    first boundary they reach, counted when the two boundaries face each other within 45 deg, so corners blunter
    than 45 deg are not features (sharper spikes are). None when no ray qualifies (e.g. no regions)."""
    loops = [lp for reg in regions for lp in reg.loops()]
    if not loops:
        return None
    seg_a, seg_b = [], []
    for lp in loops:
        pts = loop_polyline(lp, tol / 10.0)[0]
        seg_a.append(pts)
        seg_b.append(np.roll(pts, -1, axis=0))
    a = np.vstack(seg_a)
    b = np.vstack(seg_b)
    e = b - a
    ln = np.linalg.norm(e, axis=1)
    good = ln > 1e-12
    a, b, e, ln = a[good], b[good], e[good], ln[good]
    t_unit = e / ln[:, None]
    left = np.column_stack([-t_unit[:, 1], t_unit[:, 0]])  # into the material (outer CCW, holes CW)
    perimeter = float(ln.sum())
    step = max(min(0.5, perimeter / 200.0), perimeter / 4000.0)
    counts = np.maximum(1, np.ceil(ln / step).astype(int))
    seg_idx = np.repeat(np.arange(len(a)), counts)
    frac = np.concatenate([(np.arange(c) + 0.5) / c for c in counts])
    origins = a[seg_idx] + e[seg_idx] * frac[:, None]
    normals = left[seg_idx]
    cos45 = math.cos(math.radians(45.0))
    eps = 1e-9 * (1.0 + float(np.abs(a).max()))
    lo, hi = np.minimum(a, b), np.maximum(a, b)

    def nearest(o: np.ndarray, dv: np.ndarray, own: np.ndarray, cand: np.ndarray, sign: float) -> float:
        """The shortest qualifying hit of rays (o, dv) on the candidate segments (inf when none)."""
        ec, ac, lc = e[cand], a[cand], left[cand]
        den = dv[:, None, 0] * ec[None, :, 1] - dv[:, None, 1] * ec[None, :, 0]
        wx = ac[None, :, 0] - o[:, None, 0]
        wy = ac[None, :, 1] - o[:, None, 1]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (wx * ec[None, :, 1] - wy * ec[None, :, 0]) / den
            u = (wx * dv[:, None, 1] - wy * dv[:, None, 0]) / den
        facing = (lc[None, :, 0] * dv[:, None, 0] + lc[None, :, 1] * dv[:, None, 1]) * (-sign)
        ok = (np.abs(den) > 1e-15) & (t > eps) & (u >= -1e-12) & (u <= 1 + 1e-12)
        ok &= cand[None, :] != own[:, None]
        t = np.where(ok, t, np.inf)
        first = np.argmin(t, axis=1)
        rows = np.arange(len(t))
        tmin = t[rows, first]
        valid = np.isfinite(tmin) & (facing[rows, first] > cos45)
        return float(tmin[valid].min()) if np.any(valid) else math.inf

    every = np.arange(len(a))
    # an upper bound from a spread subset of the samples (all segments), then every sample against only the segments
    # within that distance of its block: a hit further away cannot be the narrowest (exact pruning)
    sub = np.unique(np.linspace(0, len(origins) - 1, min(len(origins), 256)).astype(int))
    best = min(nearest(origins[sub], normals[sub] * sg, seg_idx[sub], every, sg) for sg in (1.0, -1.0))
    order = np.lexsort((origins[:, 1], np.floor(origins[:, 0] / max(step * 64, 1e-9))))
    block = 256
    for s0 in range(0, len(order), block):
        idx = order[s0 : s0 + block]
        o, own = origins[idx], seg_idx[idx]
        reach = best if math.isfinite(best) else math.inf
        omin, omax = o.min(axis=0) - reach, o.max(axis=0) + reach
        near = (
            np.flatnonzero(np.all(hi >= omin, axis=1) & np.all(lo <= omax, axis=1)) if math.isfinite(reach) else every
        )
        if len(near) == 0:
            continue
        for sign in (1.0, -1.0):  # walls (into the material), gaps (out of it)
            for c0 in range(0, len(near), max(1, 2_000_000 // max(1, len(o)))):
                best = min(
                    best, nearest(o, normals[idx] * sign, own, near[c0 : c0 + 2_000_000 // max(1, len(o))], sign)
                )
    return None if not math.isfinite(best) else best


# --- op helpers ---------------------------------------------------------------------------------------------------


@dataclass
class Summary:
    """Profile metrics of a set of entities (exact for lines and arcs)."""

    regions: list[Region]
    graph: Graph
    area_mm2: float
    perimeter_mm: float
    profiles: int
    holes: int
    loops: int
    open_ends: int


def summarise(entities: Sequence[Mapping[str, Any]]) -> Summary:
    """Regions, graph, area, perimeter and counts of the profile entities."""
    regions, graph = regions_of(entities)
    holes = sum(len(r.holes) for r in regions)
    return Summary(
        regions=regions,
        graph=graph,
        area_mm2=float(sum(r.area() for r in regions)),
        perimeter_mm=float(sum(r.perimeter() for r in regions)),
        profiles=len(regions),
        holes=holes,
        loops=len(regions) + holes,
        open_ends=len(graph.open_ends),
    )


def regions_to_entities(regions: Sequence[Region], start: int = 0) -> list[dict[str, Any]]:
    """Entity dicts (ids e<start>, ...) of every piece of the regions, outer loops first, then their holes."""
    out: list[dict[str, Any]] = []
    for reg in regions:
        for loop in reg.loops():
            for prim in loop:
                out.append(prim.to_entity(f"e{start + len(out)}"))
    return out


def section_entities(loops: Sequence[np.ndarray], arcs: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Sketch entities of a planar section (kernel.sections.Section2D): exact arcs and circles where the section
    has them, each run of straight segments between them as a line (one segment) or an open polyline; a loop
    without arcs is one closed polyline."""
    out: list[dict[str, Any]] = []

    def add(body: dict[str, Any]) -> None:
        out.append({"id": f"e{len(out)}", **body})

    for k, loop in enumerate(loops):
        pts = np.asarray(loop, dtype=float)
        n = len(pts)
        if n < 3:
            continue
        spans = sorted((a for a in arcs if int(a["loop"]) == k), key=lambda a: int(a["span"][0]))
        if not spans:
            add({"type": "polyline", "pts": [[float(x), float(y)] for x, y in pts], "closed": True})
            continue
        owner = [-1] * n
        for i, a in enumerate(spans):
            s, e = int(a["span"][0]), int(a["span"][1])
            for seg in range(s, e):
                owner[seg % n] = i
        first = next((i for i in range(n) if owner[i] != owner[i - 1]), 0)
        order = [(first + i) % n for i in range(n)]
        run: list[int] = []
        done: set[int] = set()
        for seg in order:
            o = owner[seg]
            if o < 0:
                run.append(seg)
                continue
            _flush(run, pts, add)
            run = []
            if o in done:
                continue
            done.add(o)
            a = spans[o]
            a0, a1 = float(a["a0_deg"]), float(a["a1_deg"])
            lo, hi = (a0, a1) if a1 >= a0 else (a1, a0)
            if hi - lo >= 360.0 - 1e-9:
                add({"type": "circle", "c": [float(a["c"][0]), float(a["c"][1])], "r": float(a["r"])})
            else:
                body = {"type": "arc", "c": [float(a["c"][0]), float(a["c"][1])], "r": float(a["r"])}
                add({**body, "a0_deg": lo, "a1_deg": hi})
        _flush(run, pts, add)
    return out


def section_outline(sec: Any) -> tuple[list[dict[str, Any]], Summary]:
    """The entities of a planar section (kernel.sections.Section2D) with their summary. A reply takes its numbers from
    here, because these entities are what is saved and extruded; they have to enclose the area of the section."""
    ents = section_entities(sec.loops, sec.arcs)
    s = summarise(ents)
    whole = sec.outline_area_mm2()
    if abs(s.area_mm2 - whole) > JOIN_MM * (whole + s.perimeter_mm):
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"the outline of the section encloses {s.area_mm2:.6g} mm2, the section has {whole:.6g} mm2",
            "measure.section has its numbers; for an outline, section the mesh (model.convert to=mesh), or part what touches "
            "in a point, like two holes side by side",
        )
    return ents, s


def _flush(segs: list[int], pts: np.ndarray, add: Any) -> None:
    """A run of straight section segments as a line (one segment) or an open polyline."""
    if not segs:
        return
    n = len(pts)
    idx = [*segs, (segs[-1] + 1) % n]
    q = [[float(pts[j][0]), float(pts[j][1])] for j in idx]
    if len(q) == 2:
        add({"type": "line", "p0": q[0], "p1": q[1]})
    else:
        add({"type": "polyline", "pts": q, "closed": False})
