"""Which triangles belong together where the bodies of a file share corners (section 4.10.3).

A list of triangles (STL) is joined by the positions of its corners. Where two bodies touch, or one is there twice,
they have edges in common, and such an edge is used four times or more. The kernel then pairs the triangles in the
order they come in: the top of a plate with the top of the pin in its hole, and the wall of the hole with the wall of
the pin. That leaves one body too few and a shell that encloses nothing, and a body that is there twice becomes one
that encloses twice its volume.

`apart` pairs them by what they enclose, and each body then gets corners of its own:

1. Going round an edge, a triangle where material begins belongs to one where it ends. Two that lie on each other are
   the faces of two bodies that touch. Where every other way to pair would join two of these, the pairs are certain.
2. A body begins at each edge as often as it ends there, so what hangs together by certain pairs decides about others.
3. What touches at an edge with certain pairs is two bodies, which no other edge may tie. So are two pieces of surface
   with the same rim and hardly any air between them: the sides of a contact, each with its own facets of a curved face.
   (With hardly any material between them they can also be a thin body.)
4. What is open then is guessed edge by edge, the clearest first, and after each guess comes what it decides about
   others. Bodies that touch in a curved face miss each other by some degrees at its edges (on a thread by up to 60), so
   a thin wedge of material or of air is hardly a body. Of the ways that leave none, the one with the narrower wedges is
   right: bodies that touch do not overlap.
5. A needle does not tell where it looks. It ties its long side to the two short ones on the same line, so the
   triangles beyond it are compared along that line, piece by piece.
6. A body that is inside out begins where a good one would end. Around an edge both can look the same, so where
   something had to be guessed the other sense is tried as well, and the better result stays.
"""

from __future__ import annotations

from collections import defaultdict, deque
from itertools import combinations, pairwise, permutations
from typing import Any, NamedTuple

import manifold3d
import numpy as np

from cad_for_ai.kernel.mesh import _canonical_merge, _min_rotation, _u64

__all__ = ["KERNEL", "apart", "rounding"]

KERNEL = 1e-12  # x the largest coordinate: what is closer together is one point for the kernel
_UNITS = (1.0, 25.4, 1000.0, 10.0, 304.8)  # what the numbers of a file are multiplied by to get mm
_ON = 1e-3  # triangles round an edge that differ by less (radians) lie on each other
_NEEDLE_MM = 2e-3  # a triangle that is lower than this and than a thousandth of its length is a needle
# what speaks against a pair: the logarithm of its wedge, the width of it, and the turn of material round the edge
_WIDE = 0.5  # radians: a wedge that is wider is not thin
_WIDTH = 0.3  # for each radian
_TURN = 3.0  # for a whole turn
_EVEN = 0.01  # a way that is better by less is as good as the other one
_NEVER = 1e3  # against a pair that would tie two bodies: more than all wedges of an edge together
_GAP = 0.1  # x the size of its facets: a thinner gap between two pieces of surface is one of a contact
_ALL_WAYS = 4  # so many bodies at an edge are paired in every possible way
_LINE = 500  # sides: what has more on one line is a face of needles, as far from the origin in float32 numbers
_AT_ONCE = 100_000  # edges


def rounding(verts: np.ndarray, reach: np.ndarray) -> np.ndarray:
    """How far coordinates as large as `reach` (any shape) may be off: half the last digit of a float32 where all of
    `verts` are such numbers (STL, PLY, glTF, in any unit), else what the kernel cannot tell apart."""

    def short(v: np.ndarray, unit: float) -> bool:
        v = v / unit
        with np.errstate(over="ignore", invalid="ignore"):
            return bool((np.abs(v - v.astype(np.float32)) <= 1e-15 * np.abs(v)).all())

    some = verts[:: max(1, len(verts) // 1000)]
    for unit in _UNITS:
        if short(some, unit) and short(verts, unit):
            last = np.spacing((reach / unit).astype(np.float32)).astype(np.float64)
            return np.maximum(KERNEL * reach.max(), 0.5 * unit * last)
    return np.full_like(reach, KERNEL * reach.max())


def apart(mesh: Any) -> Any | None:
    """A Mesh64 in which the bodies that share corners have corners of their own, None when none do (or when the
    triangles are not closed). Triangles of one body that lie on each other, a sheet folded onto itself, go as the
    kernel lets them go."""
    verts = np.asarray(mesh.vert_properties, dtype=np.float64)
    tris = np.asarray(mesh.tri_verts, dtype=np.int64)
    corners = _canonical_merge(mesh)[tris]
    rows = np.flatnonzero((corners != np.roll(corners, 1, axis=1)).all(axis=1))
    found = _pairs(verts[:, :3], corners[rows])
    if found is None or not len(found[1]):
        return None
    while (folded := _folded(corners[rows], found[0])).any():
        rows = rows[~folded]
        found = _pairs(verts[:, :3], corners[rows])
        if found is None:  # nothing is left
            return None
    mate, shared = found
    # the triangles round a corner that follow each other by their pairs are one fan: a corner of one body
    of = corners[rows].reshape(-1)
    split = np.flatnonzero(np.isin(of, shared))
    after = mate + np.where(mate % 3 == 2, -2, 1)
    place = np.empty(len(of), dtype=np.int64)
    place[split] = np.arange(len(split))
    fan = np.array(of)
    fan[split] = len(verts) + _joined(len(split), np.arange(len(split)), place[after[split]])
    # one vertex per fan and vertex of the file (whose colours it has), merged within the fan
    old = tris[rows].reshape(-1)
    order = np.lexsort((old, fan))
    new = np.r_[True, (fan[order][1:] != fan[order][:-1]) | (old[order][1:] != old[order][:-1])]
    index = np.empty(len(order), dtype=np.int64)
    index[order] = np.cumsum(new) - 1
    source, group = old[order][new], fan[order][new]
    first = _starts(group)[np.cumsum(np.r_[True, group[1:] != group[:-1]]) - 1]
    merged = np.flatnonzero(first != np.arange(len(group)))
    face = np.asarray(mesh.face_id)
    return manifold3d.Mesh64(
        vert_properties=np.ascontiguousarray(verts[source]),
        tri_verts=np.ascontiguousarray(index.reshape(-1, 3).astype(np.uint64)),
        merge_from_vert=_u64(merged),
        merge_to_vert=_u64(first[merged]),
        face_id=_u64(face[rows]) if len(face) == len(tris) else None,
    )


def _joined(n: int, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """The groups of n things that the links a[k] - b[k] make, counted from 0."""
    if not n:
        return np.zeros(0, dtype=np.int64)
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    links = coo_matrix((np.ones(len(a), dtype=np.int8), (a, b)), shape=(n, n))
    return np.asarray(connected_components(links, directed=False)[1], dtype=np.int64)


def _starts(sorted_: np.ndarray) -> np.ndarray:
    """Where each value of a sorted list begins."""
    return np.flatnonzero(np.r_[True, sorted_[1:] != sorted_[:-1]]) if len(sorted_) else np.zeros(0, dtype=np.int64)


def _folded(t: np.ndarray, mate: np.ndarray) -> np.ndarray:
    """Which triangles go because another one of the same body lies on them and faces the other way."""
    n = len(t)
    body = _joined(n, np.arange(3 * n) // 3, mate // 3)
    low = np.sort(t, axis=1)
    up = (_min_rotation(t) == low).all(axis=1)
    order = np.lexsort((up, body, *low.T))  # those with the same corners side by side, first those that face down
    same = (low[order][1:] == low[order][:-1]).all(axis=1) & (body[order][1:] == body[order][:-1])
    group = np.cumsum(np.r_[True, ~same]) - 1
    ups = np.bincount(group, weights=up[order]).astype(np.int64)
    downs = np.bincount(group) - ups
    rank = np.arange(n) - _starts(group)[group]
    out = np.zeros(n, dtype=bool)
    out[order] = np.where(up[order], rank - downs[group], rank) < np.minimum(ups, downs)[group]
    return out


def _pairs(at: np.ndarray, t: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """(for each side of a triangle that of its neighbour, the corners of the edges that more than two triangles use);
    None when the triangles are not closed. Side 3 i + k leads from corner k of triangle i to the next one."""
    if not len(t):
        return None
    start, end = t.reshape(-1), np.roll(t, -1, axis=1).reshape(-1)
    up = start < end
    low, high = np.where(up, start, end), np.where(up, end, start)
    key = low * (int(high.max()) + 1) + high
    order = np.argsort(key, kind="stable")
    first = _starts(key[order])
    count = np.diff(np.r_[first, len(order)])
    if (np.add.reduceat(up[order].astype(np.int64), first) * 2 != count).any():
        return None
    mate = np.full(len(order), -1, dtype=np.int64)
    plain = np.repeat(count == 2, count)
    _pair_up(mate, order[plain][::2], order[plain][1::2])
    side = order[~plain]
    if len(side):
        edge = np.empty(len(order), dtype=np.int64)
        edge[order] = np.repeat(np.arange(len(count)), count)
        _Shared(at, t, mate, edge).pair(side)
    return mate, np.unique(np.r_[low[side], high[side]])


def _pair_up(mate: np.ndarray, a: np.ndarray, b: np.ndarray) -> None:
    mate[a], mate[b] = b, a


class _Sides(NamedTuple):
    """Sides of triangles on a line, seen by one who goes round it like a screw that is driven along it."""

    begins: np.ndarray  # material begins at this triangle; else it ends there
    angle: np.ndarray
    blind: np.ndarray  # a needle: its angle says nothing
    third: np.ndarray  # the corner of the triangle that is not on this side

    def some(self, which: np.ndarray) -> _Sides:
        return _Sides(*(x[which] for x in self))


class _Knot(NamedTuple):
    """Sides on an edge, or on a piece of a line, that are not paired yet."""

    begins: list[int]
    ends: list[int]
    against: np.ndarray  # what speaks against each pair of them, but for the turn
    turn: np.ndarray  # round the line from each begin to each end, 1: once round
    lead: float  # how much better the best way to pair them is than the next
    edge: bool  # the pairs are those of an edge; on a piece of a line they only tell what is one body
    dark: bool  # with needles


def _against(begins: _Sides, ends: _Sides) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """What speaks against each pair of the sides of n edges (n x k each): how thin a wedge of material or air it leaves
    (n x k begins x k ends), how wide that is, and the turn round the edge from the begin to the end (1: once round)."""
    turn = (ends.angle[:, None, :] - begins.angle[:, :, None]) % (2.0 * np.pi)
    wedge = np.minimum(turn, 2.0 * np.pi - turn)
    blind = begins.blind[:, :, None] | ends.blind[:, None, :]
    turn[blind], wedge[blind] = np.pi, np.pi / 2.0  # nobody knows
    thin = np.clip(wedge, 1e-9, _WIDE)
    thin[begins.third[:, :, None] == ends.third[:, None, :]] = 1e-9  # the same three corners
    return -np.log(thin), _WIDTH * wedge, turn / (2.0 * np.pi)


def _best_way(thin: np.ndarray, rest: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(the end for each begin in the best way to pair those of n edges, how much better it is than the next, whether
    each other way joins two triangles that lie on each other)."""
    n, k, _ = thin.shape
    against = thin + rest
    if k <= _ALL_WAYS:
        ways = np.array(list(permutations(range(k))))
        total = against[:, np.arange(k), ways].sum(axis=2)
        folds = (thin > -np.log(_ON))[:, np.arange(k), ways].any(axis=2)
        best = np.argmin(total, axis=1)
        least = total[np.arange(n), best]
        total[np.arange(n), best] = np.inf
        sure = ~folds[np.arange(n), best] & (folds.sum(axis=1) == len(ways) - 1)
        return ways[best], total.min(axis=1) - least, sure
    from scipy.optimize import linear_sum_assignment

    way, lead = np.empty((n, k), dtype=np.int64), np.empty(n)
    for i, one in enumerate(against):
        way[i] = linear_sum_assignment(one)[1]
        others = []
        for j in range(k):  # the next best way lacks at least one of these pairs
            other = one.copy()
            other[j, way[i, j]] = 1e6
            others.append(other[linear_sum_assignment(other)].sum())
        lead[i] = min(others) - one[np.arange(k), way[i]].sum()
    return way, lead, np.zeros(n, dtype=bool)


class _Shared:
    """The edges that more than two triangles use. edge: the number of the edge of each side."""

    def __init__(self, at: np.ndarray, t: np.ndarray, mate: np.ndarray, edge: np.ndarray) -> None:
        self.at, self.t, self.mate, self.edge = at, t, mate, edge
        self.start, self.end = t.reshape(-1), np.roll(t, -1, axis=1).reshape(-1)
        self.third = np.roll(t, 1, axis=1).reshape(-1)
        self.off = float(np.linalg.norm(rounding(at, np.abs(at).max(axis=0))))
        self.blind = self._needles()
        self.touch: list[np.ndarray] = []  # n x k, edges with certain pairs: a triangle of each body there

    def _seen(self, side: np.ndarray, p: np.ndarray, q: np.ndarray) -> _Sides:
        """Sides along the lines from p to q (points, one for each side)."""
        along = q - p
        along /= np.maximum(np.linalg.norm(along, axis=1), 1e-300)[:, None]
        x = np.cross(along, np.eye(3)[np.argmin(np.abs(along), axis=1)])
        x /= np.maximum(np.linalg.norm(x, axis=1), 1e-300)[:, None]
        out = self.at[self.third[side]] - p
        u, v = (np.einsum("ij,ij->i", out, d) for d in (x, np.cross(along, x)))
        back = np.einsum("ij,ij->i", self.at[self.end[side]] - self.at[self.start[side]], along) < 0
        return _Sides(back, np.arctan2(v, u), self.blind[side], self.third[side])

    def _height(self, length: Any) -> Any:
        """Up to which height a triangle of this length is a needle."""
        return np.maximum(12.0 * self.off, np.minimum(_NEEDLE_MM, 1e-3 * length))

    def _needles(self) -> np.ndarray:
        """The sides of the needles."""
        long = np.linalg.norm(self.at[self.end] - self.at[self.start], axis=1).reshape(-1, 3).max(axis=1)
        a, b, c = (self.at[self.t[:, k]] for k in range(3))
        return np.repeat(np.linalg.norm(np.cross(b - a, c - a), axis=1) <= self._height(long) * long, 3)

    def pair(self, side: np.ndarray) -> None:
        """Pairs the sides at these edges, which come edge by edge."""
        low, high = np.minimum(self.start, self.end)[side], np.maximum(self.start, self.end)[side]
        seen = self._seen(side, self.at[low], self.at[high])
        kind, copy = _copies(self.t, side // 3)
        order = np.lexsort((copy, kind, seen.begins, self.edge[side]))
        first = _starts(self.edge[side])
        bodies = np.diff(np.r_[first, len(side)]) // 2
        knots: list[_Knot] = []
        for k in np.unique(bodies).tolist():
            rows = order[first[bodies == k][:, None] + np.arange(2 * k)]
            ends, begins = rows[:, :k], rows[:, k:]
            alike = (np.ptp(kind[ends], axis=1) == 0) & (np.ptp(kind[begins], axis=1) == 0)  # one body, k times
            _pair_up(self.mate, side[begins[alike]].reshape(-1), side[ends[alike]].reshape(-1))
            left = np.flatnonzero(~alike)
            for some in np.split(left, range(_AT_ONCE, len(left), _AT_ONCE)):
                knots += self._certain(side, seen, begins[some], ends[some])
        if knots:
            knots += self._pieces(knots)
            a, b, c = (self.at[self.t[:, k]] - self.at[self.t[0, 0]] for k in range(3))
            volume = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0  # over each triangle
            area = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2.0
            paired = np.flatnonzero(self.mate >= 0)
            body = _joined(len(self.t), paired // 3, self.mate[paired] // 3)
            two, gaps = [body[rows] for rows in self.touch], self._gaps(body, volume, area)
            inwards = bool(volume.sum() < 0)
            mate, guessed = self._settled(knots, body, [*two, gaps[inwards]], inwards=inwards)
            if guessed:
                other, _ = self._settled(knots, body, [*two, gaps[not inwards]], inwards=not inwards)
                mate = other if _better(other, mate, volume, self.off * float(area.sum())) else mate
            self.mate[:] = mate

    def _certain(self, side: np.ndarray, seen: _Sides, begins: np.ndarray, ends: np.ndarray) -> list[_Knot]:
        """Pairs what is certain at the edges with these sides (rows of `side` and `seen`, one line per edge); the
        others."""
        thin, wide, turn = _against(seen.some(begins), seen.some(ends))
        way, lead, sure = _best_way(thin, wide + _TURN * turn)
        dark = self.blind[side[begins]].any(axis=1) | self.blind[side[ends]].any(axis=1)
        sure &= ~dark
        mates = np.take_along_axis(ends[sure], way[sure], axis=1)
        _pair_up(self.mate, side[begins[sure]].reshape(-1), side[mates].reshape(-1))
        self.touch.append(side[begins[sure]] // 3)
        left = np.flatnonzero(~sure)
        sides = side[begins[left]].tolist(), side[ends[left]].tolist()
        found = zip(*sides, (thin + wide)[left], turn[left], lead[left].tolist(), dark[left].tolist())
        return [_Knot(*one[:5], edge=True, dark=one[5]) for one in found]

    def _pieces(self, knots: list[_Knot]) -> list[_Knot]:
        """The lines through the edges with needles that are not paired yet, piece by piece between their corners: the
        sides that cover each piece and are no needles, whichever edge they are on."""
        dark = np.flatnonzero(self.blind)
        open_ = np.unique(self.edge[[one.begins[0] for one in knots if one.dark]])
        if not len(open_):
            return []
        edges, index = np.unique(self.edge[dark], return_inverse=True)
        index = index.reshape(-1)
        same = np.flatnonzero(dark[1:] // 3 == dark[:-1] // 3)  # two sides of one needle
        line = _joined(len(edges), index[same], index[same + 1])
        wanted = np.isin(line, line[np.searchsorted(edges, open_)])
        line_of = np.full(int(self.edge.max()) + 1, -1, dtype=np.int64)
        line_of[edges[wanted]] = line[wanted]
        sides = np.flatnonzero(line_of[self.edge] >= 0)
        sides = sides[np.argsort(line_of[self.edge[sides]], kind="stable")]
        out: list[_Knot] = []
        for mine in np.split(sides, _starts(line_of[self.edge[sides]])[1:]):
            if len(mine) > _LINE:
                continue
            start, end = self.at[self.start[mine]], self.at[self.end[mine]]
            far = int(np.argmax(np.linalg.norm(end - start, axis=1)))
            p, q = start[far], end[far]
            length = float(np.linalg.norm(q - p))
            looks = ~self.blind[mine]
            mine = mine[looks]
            a, b = ((x[looks] - p) @ (q - p) / length for x in (start, end))
            seen = self._seen(mine, np.tile(p, (len(mine), 1)), np.tile(q, (len(mine), 1)))
            stops = np.unique(np.r_[a, b])
            for lo, hi in pairwise(stops):
                middle = (lo + hi) / 2.0
                here = (np.minimum(a, b) < middle) & (np.maximum(a, b) > middle)
                begins, ends = np.flatnonzero(here & seen.begins), np.flatnonzero(here & ~seen.begins)
                if len(begins) != len(ends) or not len(begins):
                    continue
                thin, wide, turn = _against(seen.some(begins[None]), seen.some(ends[None]))
                lead = _best_way(thin, wide + _TURN * turn)[1][0]
                sides = mine[begins].tolist(), mine[ends].tolist()
                out.append(_Knot(*sides, (thin + wide)[0], turn[0], float(lead), edge=False, dark=False))
        return out

    def _gaps(self, body: np.ndarray, volume: np.ndarray, area: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The pieces of surface, of those that hang together so far (body), that have a thin gap between them (n x 2): for
        bodies that face outwards, and for those that are inside out. volume, area: over each triangle, of each triangle."""
        n = int(body.max()) + 1
        free = np.flatnonzero(self.mate < 0)
        # the sum of a number for each side of its rim tells one rim from another; the same one the other way round: minus it
        number = np.random.default_rng(0).integers(1, 2**63, int(self.edge.max()) + 1, dtype=np.uint64)[self.edge[free]]
        rim = np.zeros(n, dtype=np.uint64)
        np.add.at(rim, body[free // 3], np.where(self.start[free] < self.end[free], number, np.uint64(0) - number))
        looks = np.bincount(body, weights=~self.blind[::3], minlength=n) > 0  # needles alone tell nothing
        some = np.flatnonzero(looks & (rim != 0))
        order = some[np.argsort(rim[some], kind="stable")]
        lo, hi = (np.searchsorted(rim[order], np.uint64(0) - rim[some], side=side) for side in ("left", "right"))
        count = hi - lo
        one = np.repeat(some, count)
        other = order[np.repeat(lo - np.cumsum(count) + count, count) + np.arange(len(one))]
        between, around, tris = (
            x[one] + x[other] for x in (np.bincount(body, weights=w, minlength=n) for w in (volume, area, None))
        )
        thin = 2.0 * np.abs(between) / around < _GAP * np.sqrt(around / tris)
        pairs = np.column_stack([one, other])
        return pairs[thin & (between < 0)], pairs[thin & (between > 0)]

    def _settled(
        self, knots: list[_Knot], body: np.ndarray, two: list[np.ndarray], *, inwards: bool
    ) -> tuple[np.ndarray, bool]:
        """(the sides with all pairs, whether some are a guess): first where what is known leaves no choice, then the
        clearest knot, and what that decides about others. body: what hangs together so far, of each triangle; two: rows of
        such bodies that are different ones. inwards: as if the bodies were inside out."""
        mate = self.mate.copy()
        of = [tuple(body[np.array(sides) // 3].tolist() for sides in (one.begins, one.ends)) for one in knots]
        known = _Known(of, two)

        def settle(i: int, *, guess: bool) -> bool:
            one = knots[i]
            begins, ends = ([known.root(x) for x in sides] for sides in of[i])
            left, alone = list(ends), []
            for x in begins:
                if x in left:
                    left.remove(x)
                else:
                    alone.append(x)
            open_ = len(left) > 1 and not guess
            # there is more than one way unless one of them has a single partner
            if open_ and all(sum(y not in known.two.get(x, ()) for y in left) != 1 for x in alone):
                return False
            never = [[y in known.two.get(x, ()) for y in ends] for x in begins]
            against = one.against + _TURN * (1.0 - one.turn if inwards else one.turn)
            against += _NEVER * np.array(never) - 1e6 * np.equal.outer(begins, ends)
            b, e = (np.clip([known.votes[x] for x in sides], -1.0, 1.0) for sides in (begins, ends))
            against += _EVEN * (np.add.outer(b, e) * one.turn - np.multiply.outer(b, e))
            way, lead, _ = _best_way(against[None], np.zeros((1, *against.shape)))
            pairs = list(enumerate(way[0].tolist()))
            if open_ and (lead[0] < _NEVER / 2 or any(never[j][k] for j, k in pairs)):
                return False
            for j, k in pairs:
                if one.edge:
                    mate[one.begins[j]], mate[one.ends[k]] = one.ends[k], one.begins[j]
                known.tie(begins[j], ends[k], 0.5 - float(one.turn[j, k]))
            return True

        # those with needles tell less than the others, and two ways that are equal nothing
        order = sorted(range(len(knots)), key=lambda i: (knots[i].lead < _EVEN, knots[i].dark, -knots[i].lead, i))
        known.again.extend(order)
        done, guessed = [False] * len(knots), False
        for i in order:
            while known.again:
                k = known.again.popleft()
                done[k] = done[k] or settle(k, guess=False)
            if not done[i]:
                done[i] = guessed = settle(i, guess=True)
        return mate, guessed


class _Known:
    """What is known to be one body and what to be two while the knots are settled. of: the bodies at the begins and at the
    ends of each knot; two: rows (n x k) of bodies that are different ones."""

    def __init__(self, of: list[tuple[list[int], ...]], two: list[np.ndarray]) -> None:
        self.parent: dict[int, int] = {}
        # Where a body that is inside out touches a good one, their common face is there twice and looks the same way.
        # The good one lies behind it (the smaller turn), the other one before it, at each of its edges. So bodies
        # remember their turns, and these decide between ways that are equal: good ones take small turns and each other.
        self.votes: defaultdict[int, float] = defaultdict(float)
        self.knots: defaultdict[int, set[int]] = defaultdict(set)  # where each body takes part
        self.again: deque[int] = deque()  # the knots at which something new is known
        self.two: defaultdict[int, set[int]] = defaultdict(set)
        for i, sides in enumerate(of):
            for x in (*sides[0], *sides[1]):
                self.knots[x].add(i)
        for at in two:
            for j, k in combinations(range(at.shape[1]), 2):
                pairs = at[at[:, j] != at[:, k]][:, [j, k]]  # else it touches itself
                for x, y in np.unique(pairs, axis=0).tolist():
                    self.two[x].add(y)
                    self.two[y].add(x)

    def root(self, x: int) -> int:
        """The body that x is a part of."""
        while (up := self.parent.get(x, x)) != x:
            self.parent[x] = self.parent.get(up, up)
            x = up
        return x

    def tie(self, x: int, y: int, vote: float) -> None:
        """x and y are one body."""
        x, y = self.root(x), self.root(y)
        if x != y:
            if len(self.knots[x]) > len(self.knots[y]):
                x, y = y, x
            self.parent[x] = y
            self.votes[y] += self.votes[x]
            self.again.extend(self.knots[x])
            self.knots[y] |= self.knots.pop(x)
            for z in self.two.pop(x, ()):
                self.two[z].discard(x)
                if z != y and z not in self.two[y]:
                    self.two[y].add(z)
                    self.two[z].add(y)
                    self.again.extend(self.knots[y] & self.knots[z])
        self.votes[y] += vote


def _better(mate: np.ndarray, other: np.ndarray, volume: np.ndarray, off: float) -> bool:
    """Whether the pairs `mate` of the sides make more bodies than `other`, or as many that overlap less, as bodies that touch
    do not. volume: over each triangle, off: how much of all of it the rounding of the corners can make."""

    def seen(sides: np.ndarray) -> tuple[int, float]:
        body = _joined(len(volume), np.arange(len(sides)) // 3, sides // 3)
        whole = np.abs(np.bincount(body, weights=volume))
        return int((whole > 1e-9 * whole.sum()).sum()), float(whole.sum())

    (n, whole), (n_other, whole_other) = seen(mate), seen(other)
    return n > n_other or (n == n_other and whole < whole_other - max(off, 1e-5 * whole_other))


def _copies(t: np.ndarray, tri: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(a number for the corners and the sense of each triangle `tri`, the how many-th triangle with these it is)."""
    which, at = np.unique(tri, return_inverse=True)
    form = _min_rotation(t[which])
    order = np.lexsort(form.T)
    new = np.r_[True, (form[order][1:] != form[order][:-1]).any(axis=1)]
    kind, copy = np.empty(len(which), dtype=np.int64), np.empty(len(which), dtype=np.int64)
    kind[order] = np.cumsum(new) - 1
    copy[order] = np.arange(len(order)) - np.flatnonzero(new)[np.cumsum(new) - 1]
    return kind[at.reshape(-1)], copy[at.reshape(-1)]
