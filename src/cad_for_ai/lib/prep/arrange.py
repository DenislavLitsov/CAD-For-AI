"""Arranging several models on build plates (section 8.6, print.arrange): shelf packing of oriented rectangles.

Each model's footprint (its vertices projected on xy) gets its minimum-area bounding rectangle (rotating calipers
over the convex hull; among equal areas the smallest turn, in (-45, 45] deg, wins, so an axis-aligned part keeps its
orientation). That rectangle can lie along a slanted side and be too long although the part fits as it is: then the
smallest one that keeps the margin to the bed's edges counts, else the smallest one that fits the bed, and when none
does, the smallest turn of the part that fits (bed_rect). The parts are turned so that rectangle is axis-aligned, then
packed largest first (by rectangle area,
input order on ties) into shelves: a shelf is a row along x; a part goes into the first shelf of the first plate it
fits (x room and no taller than the shelf), else into a new shelf on the first plate with y room, else onto a new
plate. With `rotate` both 0 and 90 deg turns are tried: a shelf takes the turn that fits it, a new shelf the turn with
the lower height. Parts in a shelf and successive shelves are `gap_mm` apart, and the shelves fill the bed less a
margin of gap_mm / 2 on every side (room for a skirt or brim); each plate's layout is then centred on the bed. A
part that fits the bed but not inside the margin gets a plate of its own, centred. The reported point is the centre
of the part's turned footprint (slice.run's placement convention), the turn is about z through that centre.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field

import numpy as np

from cad_for_ai.kernel.bed import bed_fit, rotated_extent

__all__ = ["Item", "Packed", "bed_rect", "convex_hull", "min_area_rect", "pack"]

_TOL = 1e-9
Rect = tuple[float, float, float]  # turn_deg, width, depth


def convex_hull(points: np.ndarray) -> np.ndarray:
    """Counter-clockwise convex hull (Andrew's monotone chain) of (n, 2) points, without repeated or collinear
    points; fewer than three distinct points are returned as they are."""
    p = np.unique(np.round(np.asarray(points, dtype=np.float64)[:, :2], 12), axis=0)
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
    return np.array(lower[:-1] + upper[:-1])


def _rects(hull: np.ndarray) -> Iterator[Rect]:
    """(turn_deg, width, depth) of the bounding rectangles of a convex hull as given (turn 0) and along each of its
    sides, smallest |turn| first; turn_deg in (-45, 45]."""
    if len(hull) < 3:
        span = hull.max(axis=0) - hull.min(axis=0) if len(hull) else np.zeros(2)
        yield 0.0, float(span[0]), float(span[1])
        return
    edges = np.roll(hull, -1, axis=0) - hull
    angles = {0.0}
    for e in edges:
        a = -math.degrees(math.atan2(float(e[1]), float(e[0])))  # this turn makes the edge horizontal
        a -= 90.0 * math.floor((a + 45.0) / 90.0)  # rectangles repeat every 90 deg: [-45, 45)
        if a <= -45.0 + 1e-12:
            a += 90.0
        angles.add(round(a, 12) + 0.0)
    for a in sorted(angles, key=lambda x: (abs(x), x)):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        x = hull[:, 0] * c - hull[:, 1] * s
        y = hull[:, 0] * s + hull[:, 1] * c
        yield a, float(x.max() - x.min()), float(y.max() - y.min())


def _smallest(rects: Iterable[Rect]) -> Rect | None:
    best_area = math.inf
    best = None
    for a, w, d in rects:
        if w * d < best_area - 1e-9 * max(1.0, best_area if math.isfinite(best_area) else 1.0):
            best_area = w * d
            best = (a, w, d)
    return best


def min_area_rect(points: np.ndarray) -> Rect:
    """(turn_deg, width, depth) of the minimum-area bounding rectangle: turning the points by turn_deg about z makes
    the rectangle axis-aligned with x extent width and y extent depth; turn_deg in (-45, 45], smallest |turn| on ties."""
    return _smallest(_rects(convex_hull(points))) or (0.0, 0.0, 0.0)


def _bed_tol(bed_x: float, bed_y: float) -> float:
    """The band of kernel.bed.bed_fit, so a part that print.place accepts also fits here."""
    return _TOL * max(bed_x, bed_y, 1.0)


def bed_rect(points: np.ndarray, bed_x: float, bed_y: float, gap: float = 0.0, rotate: bool = True) -> Rect | None:
    """The rectangle a part is packed by, as (turn_deg, width, depth) like min_area_rect: the smallest one that fits
    inside the margin of gap / 2, so that other parts can share the plate, else the smallest one that fits the bed, also
    turned 90 deg with `rotate`. A part that fits along none of its sides (a bar longer than the bed) takes, with
    `rotate`, the smallest turn in 1 deg steps that fits, inside the margin if there is one. None when no turn fits."""
    hull = convex_hull(points)
    rects = list(_rects(hull))
    tol = _bed_tol(bed_x, bed_y)
    rooms = [(x, y) for x, y in ((bed_x - gap, bed_y - gap), (bed_x, bed_y)) if min(x, y) > 0]

    def fits(rect: Rect, x: float, y: float) -> bool:
        _, w, d = rect
        return (w <= x + tol and d <= y + tol) or (rotate and d <= x + tol and w <= y + tol)

    for x, y in rooms:
        best = _smallest(r for r in rects if fits(r, x, y))
        if best is not None:
            return best
    for room in rooms if rotate and len(hull) else []:
        turn = bed_fit(hull, room)[1]
        if turn is not None:
            return turn, *rotated_extent(hull, turn)
    return None


@dataclass
class Item:
    """A part to pack: its index in the input and its rectangle (after the alignment turn)."""

    index: int
    width: float
    depth: float
    turn_deg: float  # the alignment turn (min_area_rect)


@dataclass
class _Shelf:
    y: float
    height: float
    x: float = 0.0  # next free x (before the gap)
    count: int = 0


@dataclass
class _Plate:
    shelves: list[_Shelf] = field(default_factory=list)
    top: float = 0.0  # y after the last shelf (before the gap)
    alone: bool = False  # holds one part too large for the margin: takes no other part


@dataclass(frozen=True)
class Packed:
    """Where a part went: plate index (0-based), rectangle centre on the bed and the total turn about z."""

    index: int
    plate: int
    x: float
    y: float
    rotation_deg: float
    width: float  # placed rectangle x extent
    depth: float  # placed rectangle y extent


def _norm_turn(a: float) -> float:
    """An angle in (-180, 180], written without float noise."""
    a = (a + 180.0) % 360.0 - 180.0
    if a <= -180.0 + 1e-12:
        a += 360.0
    a = round(a, 9) + 0.0
    return 0.0 if abs(a) < 1e-9 else a


def pack(items: Sequence[Item], bed_x: float, bed_y: float, gap: float, rotate: bool = True) -> list[Packed]:
    """Shelf packing (module docstring); every item must fit the bed in one of its allowed turns (the caller checks
    first). Returns one Packed per item, in input order."""
    bed_tol = _bed_tol(bed_x, bed_y)
    order = sorted(items, key=lambda it: (-round(it.width * it.depth, 9), it.index))
    plates: list[_Plate] = []
    spots: dict[int, tuple[int, float, float, float, float, float]] = {}  # index -> plate, x0, y0, w, d, turn
    use_x, use_y = bed_x - gap, bed_y - gap  # the bed less gap / 2 on every side
    for it in order:
        options = [(it.width, it.depth, 0.0)]
        if rotate and abs(it.width - it.depth) > _TOL:
            options.append((it.depth, it.width, 90.0))
        options = [o for o in options if o[0] <= bed_x + bed_tol and o[1] <= bed_y + bed_tol]
        if not options:
            raise ValueError(f"item {it.index} does not fit the bed")
        inside = [o for o in options if o[0] <= use_x + _TOL and o[1] <= use_y + _TOL]
        if not inside:  # too large for the margin: a plate of its own
            w, d, extra = min(options, key=lambda o: (o[1], o[0]))
            plates.append(_Plate(alone=True))
            spots[it.index] = (len(plates) - 1, 0.0, 0.0, w, d, it.turn_deg + extra)
            continue
        placed = _into_shelf(plates, inside, use_x, gap)
        if placed is None:
            placed = _new_shelf(plates, inside, use_x, use_y, gap)
        if placed is None:
            plates.append(_Plate())
            placed = _new_shelf(plates[-1:], inside, use_x, use_y, gap, offset=len(plates) - 1)
        assert placed is not None  # an item that fits the margin fits an empty plate
        k, x0, y0, w, d, extra = placed
        spots[it.index] = (k, x0, y0, w, d, it.turn_deg + extra)
    # centre each plate's layout on the bed
    out: list[Packed] = []
    shift: dict[int, tuple[float, float]] = {}
    for k in range(len(plates)):
        rects = [s for s in spots.values() if s[0] == k]
        x_lo = min(s[1] for s in rects)
        y_lo = min(s[2] for s in rects)
        x_hi = max(s[1] + s[3] for s in rects)
        y_hi = max(s[2] + s[4] for s in rects)
        shift[k] = (bed_x / 2.0 - (x_lo + x_hi) / 2.0, bed_y / 2.0 - (y_lo + y_hi) / 2.0)
    for it in items:
        k, x0, y0, w, d, turn = spots[it.index]
        dx, dy = shift[k]
        out.append(
            Packed(
                index=it.index,
                plate=k,
                x=round(x0 + w / 2.0 + dx, 9) + 0.0,
                y=round(y0 + d / 2.0 + dy, 9) + 0.0,
                rotation_deg=_norm_turn(turn),
                width=w,
                depth=d,
            )
        )
    return out


def _into_shelf(
    plates: list[_Plate], options: Sequence[tuple[float, float, float]], bed_x: float, gap: float
) -> tuple[int, float, float, float, float, float] | None:
    for k, plate in enumerate(plates):
        if plate.alone:
            continue
        for shelf in plate.shelves:
            fitting = []
            for w, d, extra in options:
                x0 = shelf.x + (gap if shelf.count else 0.0)
                if x0 + w <= bed_x + _TOL and d <= shelf.height + _TOL:
                    fitting.append((shelf.height - d, w, x0, d, extra))
            if fitting:
                _, w, x0, d, extra = min(fitting, key=lambda f: (f[0], f[1]))
                shelf.x = x0 + w
                shelf.count += 1
                return k, x0, shelf.y, w, d, extra
    return None


def _new_shelf(
    plates: list[_Plate],
    options: Sequence[tuple[float, float, float]],
    bed_x: float,
    bed_y: float,
    gap: float,
    offset: int = 0,
) -> tuple[int, float, float, float, float, float] | None:
    for k, plate in enumerate(plates):
        if plate.alone:
            continue
        y0 = plate.top + (gap if plate.shelves else 0.0)
        fitting = [(d, w, extra) for w, d, extra in options if y0 + d <= bed_y + _TOL and w <= bed_x + _TOL]
        if not fitting:
            continue
        d, w, extra = min(fitting, key=lambda f: (f[0], f[1]))
        plate.shelves.append(_Shelf(y=y0, height=d, x=w, count=1))
        plate.top = y0 + d
        return k + offset, 0.0, y0, w, d, extra
    return None
