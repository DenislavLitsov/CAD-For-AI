"""Walls of a layer that are too thin to be pulled in (lib/pip/relieve).

An inset takes twice itself off the width of a wall. Where less than one printed line would be left, the wall would lose
its layer or stand on a strip that no nozzle prints: such a place keeps its full width. It is

- a separate island (a pin, a letter),
- a web that joins two parts of the layer (the bar of a grill, the material between two holes), or
- a wall that reaches more than one line beyond the outline the lines left stand for (a rib, a tongue in a slot).

Corners down to 29 deg and bumps lower than a line are ordinary outline: they are pulled in like the rest, and what no line
could print of them is left out. Distances are taken along the wall, never across a gap, so a tongue 0.3 mm from the
walls of its slot is as long as it is.

`middle` is where the middle of a line can run once the layer is pulled in: the outline offset by the inset and half a
line. All questions about many pieces at once (which piece does this belong to, how much of it lies there) take one
boolean and the pieces' boxes, so a plate with a thousand webs does not take a thousand booleans.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import manifold3d
import numpy as np

__all__ = ["Place", "largest_inset", "pull_in", "shares", "union", "untouched", "with_roots"]

Section = manifold3d.CrossSection
MITER, ROUND = manifold3d.JoinType.Miter, manifold3d.JoinType.Round
CORNER = 4.0  # miter limit: 1 / sin(half the angle) of the sharpest end that still counts as a corner, 29 deg
SLACK_MM = 0.01  # against the rounding of repeated offsets
HALO_MM = 0.2  # the empty space beside a kept wall that is left alone


@dataclass(frozen=True)
class Place:
    """A wall too thin for the inset: the region that keeps its width and, for a web, the strip of it that was looked at,
    where that strip meets the rest of the layer, and how much wider than the strip the web is."""

    region: Section
    strip: Section | None = None
    ends: tuple[Section, ...] = ()
    wider_mm: float = 0.0

    @property
    def core(self) -> Section:
        """The strip of a web, else the region: these are disjoint, the regions of webs can overlap at their ends."""
        return self.region if self.strip is None else self.strip

    def width_mm(self) -> float:
        """The narrowest width of a web, else the diameter of the largest circle in the region."""
        if self.strip is not None:
            sides = _sides(self.strip, self.ends)
            if len(sides) > 1:
                import shapely

                near = shapely.STRtree(sides).query_nearest(sides, exclusive=True, return_distance=True)[1]
                return float(near.min()) + self.wider_mm
        x0, y0, x1, y1 = self.region.bounds()
        low, high = 0.0, min(x1 - x0, y1 - y0) / 2.0
        while high - low > 1e-7:
            mid = (low + high) / 2.0
            low, high = (low, mid) if self.region.offset(-mid, MITER, 2.0).is_empty() else (mid, high)
        return 2.0 * low

    def point(self) -> tuple[float, float]:
        """A point in the middle of the region or near it, always on it."""
        at = _polygon(self.region).representative_point()
        return float(at.x), float(at.y)


def pull_in(footprint: Section, inset: float, line: float) -> tuple[Section, list[Place]]:
    """(what is left of a layer pulled in by `inset`, as far as it holds a line; the places too thin for that)."""
    half, inner, middle = _middle(footprint, inset, line)
    ends = _narrow(inner, middle, half)
    left = inner - union(ends) if ends else inner
    webs = _webs(footprint, middle, half, inset, line) if _cut_through(footprint, left) else []
    lost, beyond = _beyond(footprint, middle, half + inset, line)
    if not lost:
        return left, webs
    if webs:
        beyond = beyond - union([w.region for w in webs])
    return left, webs + [Place(p) for p, area in zip(lost, shares(lost, beyond)) if area > 1e-3]


def largest_inset(footprint: Section, inset: float, line: float) -> float:
    """The largest inset below `inset`, in steps of 0.01 mm, that every place can take; 0 when there is none."""

    def holds(value: float) -> bool:
        half, inner, middle = _middle(footprint, value, line)
        ends = _narrow(inner, middle, half)
        if _cut_through(footprint, inner - union(ends) if ends else inner):
            return False
        lost, beyond = _beyond(footprint, middle, half + value, line)
        return not any(area > 1e-3 for area in shares(lost, beyond))

    low, high = 0, math.ceil(inset * 100.0 - 1e-6)
    while high - low > 1:
        mid = (low + high) // 2
        low, high = (mid, high) if holds(mid / 100.0) else (low, mid)
    return low / 100.0


def with_roots(places: Sequence[Section], footprint: Section, left: Section, inset: float) -> Section:
    """The places with their roots, the strips of the outline between them and what is left of the rest. They grow in
    small steps inside the footprint, so that nothing across a gap is reached (mitred: round joins would add points at
    every step)."""
    reach = inset + 5.0 * SLACK_MM
    step = max(0.1, reach / 8.0)
    count = math.ceil(reach / step)

    def apart(zone: Section) -> list[Section]:
        pieces = zone.decompose()
        return [p for p, area in zip(pieces, shares(pieces, left)) if area == 0.0]

    zone = union(places)
    for _ in range(count):
        zone = zone.offset(step, MITER, 2.0) ^ footprint
    # an island has no root; that of a wall at a sharp corner is longer than the inset
    loose = apart(zone)
    for _ in range(3 * count):
        more = union(loose).offset(step, MITER, 2.0) ^ footprint
        if more.area() - sum(p.area() for p in loose) < 1e-6:
            break
        zone = zone + more
        loose = apart(more)
    return zone


def untouched(protected: Section, walls: Section, footprint: Section, left: Section, line: float) -> Section:
    """What the cutter leaves alone in a layer: the protected part of the outline, without the ends of roots in sharp
    notches (too narrow for a line) and with the specks between the roots of neighbouring walls (not worth a cut), and
    the empty space beside it, so that leaning walls are not shaved. Beside an edge that is cut there is none of that:
    a hair of a leaning wall would stay there."""
    half = line / 2.0 + 1e-3
    zone = protected ^ footprint
    whole = left + zone
    narrow = _narrow(whole, whole.offset(-half, MITER, CORNER), half)
    bits = [p for p, area in zip(narrow, shares(narrow, walls)) if area < half * half / 2.0]
    if bits:
        zone = zone - union(bits)
    cut = (footprint - left - zone).decompose()
    zone = zone + union([p for p in cut if p.area() < half * half])
    cut_away = union([p for p in cut if p.area() >= half * half])
    return zone + (zone.offset(HALO_MM, MITER, 2.0) - footprint - cut_away.offset(HALO_MM, MITER, 2.0))


def union(pieces: Sequence[Section]) -> Section:
    """The union of sections, empty for none."""
    if not pieces:
        return Section()
    return Section.batch_boolean(list(pieces), manifold3d.OpType.Add)


def shares(pieces: Sequence[Section], region: Section) -> list[float]:
    """The area of each of these disjoint pieces that lies in the region."""
    out = [0.0] * len(pieces)
    parts = (union(pieces) ^ region).decompose() if pieces and not region.is_empty() else []
    for k, part in zip(_owners(pieces, parts), parts):
        out[k] += float(part.area())
    return out


# --- one layer -------------------------------------------------------------------------------------------------------


def _middle(footprint: Section, inset: float, line: float) -> tuple[float, Section, Section]:
    """(half a line with its slack, the layer pulled in by `inset`, where the middle of a line can run in it)."""
    half = line / 2.0 + 1e-3
    inner = footprint.offset(-inset, MITER, 2.0)
    return half, inner, inner.offset(-half, MITER, CORNER)


def _narrow(section: Section, middle: Section, half: float) -> list[Section]:
    """The pieces of a section where no line of half-width `half` fits, without the specks at blunt corners (a little
    under half^2, from where check.fdm counts them); middle is where the middle of such a line can run in it."""
    opened = middle.offset(half + 2e-3, ROUND, 2.0, 32)
    return [p for p in (section - opened).decompose() if p.area() >= 0.9 * half * half]


def _beyond(footprint: Section, middle: Section, reach: float, line: float) -> tuple[list[Section], Section]:
    """(the pieces of the outline that the lines left do not stand for, the part of them more than a line away from where
    they join the rest); the lines left stand for all within `reach` of middle, corners included."""
    least = (line / 2.0 + 1e-3) ** 2
    drawn = middle.offset(reach + SLACK_MM, MITER, CORNER)
    lost = [p for p in (footprint - drawn).decompose() if p.area() > least]
    if not lost:
        return [], Section()
    walls = union(lost)
    roots = walls ^ middle.offset(reach + 3.0 * SLACK_MM, MITER, CORNER)
    return lost, walls - roots.offset(line, ROUND, 2.0, 32)


def _cut_through(footprint: Section, left: Section) -> bool:
    """Whether a piece of the layer falls into several or one of its holes opens. Counted piece by piece: an island that
    vanishes altogether would make up for a piece that falls in two."""
    pieces, rest = footprint.decompose(), left.decompose()
    owners = _owners(pieces, rest)
    if len(set(owners)) < len(owners):
        return True
    return any(pieces[k].num_contour() != part.num_contour() for k, part in zip(owners, rest))


def _webs(footprint: Section, middle: Section, half: float, inset: float, line: float) -> list[Place]:
    """The webs that the inset cuts through. Pulled in by a little less than the inset, such a web is a strip that joins
    two places where a line fits. A long one shows at full width, in a short neck the round ends of the lines left would
    meet; so the outline is looked at pulled in by 0, then by half and a quarter of a line less than the inset, and last
    by the whole inset."""
    found: list[Place] = []
    for less in (inset, line / 2.0, line / 4.0, 0.0):
        pulled = inset - less
        if pulled < 0.0:
            continue
        outline = footprint.offset(-pulled, MITER, 2.0) if pulled > 0.0 else footprint
        pieces = [
            p
            for p in (outline - middle.offset(half + less + SLACK_MM, ROUND, 2.0, 32)).decompose()
            if p.area() > 0.2 * half * half
        ]
        rims = (
            (union(pieces) ^ middle.offset(half + less + 3.0 * SLACK_MM, ROUND, 2.0, 32)).decompose() if pieces else []
        )
        ends: list[list[Section]] = [[] for _ in pieces]
        for k, rim in zip(_owners(pieces, rims), rims):
            ends[k].append(rim)
        webs = [
            Place(p.offset(pulled, ROUND, 2.0, 16) if pulled > 0.0 else p, p, tuple(e), 2.0 * pulled)
            for p, e in zip(pieces, ends)
            if len(e) > 1
        ]
        webs = [w for w in webs if w.region.area() >= half * half / 2.0]
        seen = shares([w.core for w in webs], union([w.region for w in found]))
        found += [w for w, area in zip(webs, seen) if area == 0.0]
    return found


# --- pieces ----------------------------------------------------------------------------------------------------------


def _owners(pieces: Sequence[Section], parts: Sequence[Section]) -> list[int]:
    """For each part, which lies in one of the disjoint pieces, the index of that piece."""
    if not parts:
        return []
    boxes = np.array([p.bounds() for p in pieces])
    size = np.prod(boxes[:, 2:] - boxes[:, :2], axis=1)
    out = []
    for part in parts:
        x0, y0, x1, y1 = part.bounds()
        meets = (boxes[:, 0] < x1) & (boxes[:, 1] < y1) & (boxes[:, 2] > x0) & (boxes[:, 3] > y0)
        inside = np.minimum(boxes[:, 2:], (x1, y1)) - np.maximum(boxes[:, :2], (x0, y0))
        near = np.flatnonzero(meets & (np.prod(inside, axis=1) >= 0.99 * (x1 - x0) * (y1 - y0)))
        if len(near) != 1:  # the smallest box first: the piece of a big one is slow to test
            near = near if len(near) else np.arange(len(pieces))
            near = near[np.argsort(size[near], kind="stable")]
            near = np.array([next((k for k in near if not (pieces[k] ^ part).is_empty()), near[0])])
        out.append(int(near[0]))
    return out


def _polygon(section: Section) -> Any:
    """A connected section as a shapely polygon."""
    import shapely

    rings = sorted((shapely.Polygon(p) for p in section.to_polygons()), key=lambda ring: -ring.area)
    return shapely.Polygon(rings[0].exterior, [ring.exterior for ring in rings[1:]])


def _sides(strip: Section, ends: Sequence[Section]) -> list[Any]:
    """The sides of a web: the border of its strip without the ends."""
    import shapely

    ring = _polygon(strip).boundary
    open_ends = shapely.union_all([_polygon(e).buffer(0.2 * SLACK_MM) for e in ends])
    sides = ring.difference(open_ends)
    merged = sides if sides.geom_type == "LineString" else shapely.line_merge(sides)
    return [s for s in shapely.get_parts(merged) if s.length > 2.0 * SLACK_MM]
