"""What a round cutter leaves uncut beside its path: the inner corners that it always rounds, told apart from the
places that it is too wide for.

Each uncut piece lies between the walls and the arc of the cutter where it got no further. Follow the walls from one
end of the arc to the other. In a corner they start and end along the arc, because the cutter touches both. At a step
lower than its radius the cutter hangs on the edge of the step, and the walls first turn away from it at that end. In a
slot, a gap or between two teeth they turn away at both ends, and the cutter does not enter however small the place is.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

__all__ = ["Leftover", "leftover"]

_EPS = 1e-3  # of the cutter radius: thinner films along the walls are rounding of the arcs
_AWAY = math.radians(15.0)  # walls that turn away from the cutter by more than this leave it hanging on an edge
_SHARPEST = math.radians(135.0)  # turn of a 45 deg corner; sharper ones count as wedges the cutter does not enter
_PIECE = 4e-3  # of the radius squared: 0.2 x 0.2 mm beside a 6 mm cutter, the roughness of a scanned outline
_TOTAL = 1e-2  # of the radius squared, all places together


@dataclass(frozen=True)
class Leftover:
    """Uncut area, the share of it that the cutter's radius explains, and the places that it does not explain as
    (x, y, area), largest first."""

    area_mm2: float
    corners_mm2: float
    places: list[tuple[float, float, float]] = field(default_factory=list)


def _corner(turn: float) -> float:
    """Area in a corner where the wall turns by `turn`, over the radius squared. A sharper wedge gets what two right
    angles get."""
    if turn > _SHARPEST:
        return 2 * _corner(math.pi / 2)
    return math.tan(turn / 2) - turn / 2


def _turns(steps: np.ndarray) -> np.ndarray:
    a, b = steps[:-1], steps[1:]
    return np.arctan2(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0], np.einsum("ij,ij->i", a, b))


def _explained(piece: Any, swept: Any, radius: float, gap: float) -> float:
    """The largest area that the radius of the cutter explains for one uncut piece (0: it does not enter there)."""
    import shapely

    if piece.interiors:
        return 0.0
    ring = np.asarray(shapely.geometry.polygon.orient(piece).exterior.coords)[:-1]
    arc = shapely.dwithin(swept, shapely.points(ring), gap * (1 + 1e-6))
    starts = np.flatnonzero(arc & ~np.roll(arc, 1))
    if len(starts) != 1:  # never reached, or a channel between two places that are
        return 0.0
    ring = np.roll(ring, -int(starts[0]), axis=0)
    n = int(arc.sum())
    if n < 2:
        return 0.0
    along = np.diff(ring[:n], axis=0)
    walls = np.diff(np.vstack([ring[n - 1 :], ring[:1]]), axis=0)
    # Direction of the walls against the end of the arc they start from. It ends at the angle the arc spans.
    heading = np.cumsum(_turns(np.vstack([-along[-1], walls])))
    low, high = float(heading.min()), float(heading.max())
    if min(-low, high + float(_turns(along).sum())) > _AWAY:
        return 0.0
    return _corner(high - low) * radius**2


def leftover(region: Any, swept: Any, radius: float) -> Leftover:
    """What of `region`, whose border are the walls, a cutter of `radius` that covers `swept` leaves."""
    import shapely

    eps = _EPS * radius
    area = float(region.difference(swept).area)
    swept = swept.simplify(eps / 4)
    shapely.prepare(swept)
    places = []
    for piece in shapely.get_parts(region.simplify(eps).difference(swept.buffer(2 * eps))):
        if piece.geom_type != "Polygon" or piece.area <= _PIECE * radius**2:
            continue
        more = piece.area - 1.05 * _explained(piece, swept, radius, 2 * eps)
        if more > _PIECE * radius**2:
            at = piece.representative_point()
            places.append((float(at.x), float(at.y), float(more)))
    beyond = math.fsum(place[2] for place in places)
    if beyond <= _TOTAL * radius**2:
        return Leftover(area, area)
    places.sort(key=lambda place: -place[2])
    return Leftover(area, max(0.0, area - beyond), places)
