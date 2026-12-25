"""How far the largest stress that a tetrahedral solve reads can lie below the real one, why, and what helps.

The stresses are read at the integration points, inside the elements, so a steep rise towards the surface is cut off.
What is missing goes with the element size over the wall thickness (bending) and over the radius of a hole or an inner
fillet, and both add up. The shares below cover 443 of 450 solves of plates with holes, shoulders, brackets, notches,
slots, lugs, shafts and cross holes in both meshers, compared with fine meshes and Peterson's factors. Three of the
others miss 1 % more. Four have a radius below a fifth of the element size, where SINGULAR_BAND ends the rule up to 6 %
too early, and 9 % at a hole of a twentieth. At a held face and in a sharp inner corner the stress has no finite value,
and no radius gets more than such a corner: leaving a fillet out must not help.
"""

from __future__ import annotations

import math

import numpy as np

from cad_for_ai.core.units import format_number
from cad_for_ai.lib.fe.bend import Bends
from cad_for_ai.lib.fe.grid import min_wall_mm
from cad_for_ai.lib.fe.recover import BANDS, SINGULAR_BAND
from cad_for_ai.lib.fe.tetra import MAX_CELLS, MAX_NODES, Tetrahedra

__all__ = ["peak_band"]

_WALL = 0.4  # share missed per element size over the wall: 33 % with one element across it, 15 % with two
_ROUND = 0.2  # share missed on top of that at a hole or an inner fillet with the radius of the element size


def peak_band(grid: Tetrahedra, vm: np.ndarray, fixed: np.ndarray) -> tuple[float, str, str]:
    """Relative accuracy of the largest reading in `vm` (elements, integration points), what limits it and what to do
    about it. `fixed` marks the held displacements."""
    top = vm.max(axis=1)
    peak = int(top.argmax())
    held = fixed.reshape(-1, 3).any(axis=1)[grid.cells].any(axis=1)
    if held[peak]:
        why = "because the peak stress sits at a held face, where it grows as size_mm shrinks,"
        return SINGULAR_BAND, why, "Compare a second size_mm and read the stress away from the support (files.field)."

    wall, least = min_wall_mm(grid.source), BANDS[0][1]

    def hidden(radius: float) -> float:
        return min(SINGULAR_BAND, max(least, _missed(grid.size, wall, radius))) if radius else SINGULAR_BAND

    # Every face counts at its highest reading, away from held places: coarse elements can hide a stress at a small hole
    # or in a sharp corner that is higher than the one they show elsewhere.
    surface, touch = Bends(grid.source), 0.02 + 0.02 * grid.size  # simplified and tessellated outlines lie that far off
    free = np.where(held, 0.0, top)
    rising = np.argsort(free, kind="stable")
    around = np.zeros(len(grid.xyz), dtype=np.int64)  # the element with the highest reading at every node: written last
    around[grid.cells[rising, :4]] = rising[:, None]
    highest = {peak}
    for label in np.unique(grid.labels):
        beside = around[grid.faces[grid.labels == label, :3]]
        highest.add(int(beside.flat[free[beside].argmax()]))
    places = []  # reading, radius of the hollow there (0: a sharp inner corner), node
    for element in highest:
        if free[element] > top[peak] * (1 - SINGULAR_BAND):
            nodes = grid.cells[element, :4]
            radii, corners = zip(*(surface.at(xyz, touch) for xyz in grid.xyz[nodes]))
            tightest, nearest = int(np.argmin(radii)), int(vm[element].argmax())  # a corner lies next to each reading
            # In a round the place of the reading decides, else the element only has to touch the edge.
            sharp = corners[nearest] or (radii[tightest] == math.inf and any(corners))
            node = nodes[(nearest if corners[nearest] else corners.index(True)) if sharp else tightest]
            places.append((top[element], 0.0 if sharp else radii[tightest], int(node)))

    reading, radius, node = max(places, key=lambda place: (place[0] / (1 - hidden(place[1])), -place[1]))
    share = math.ceil(100 * (1 - top[peak] / reading * (1 - hidden(radius))) - 0.05) / 100
    if share <= least:
        return least, "for the peak stress", ""
    at_peak = reading == top[peak]
    where = "[{:.4g}, {:.4g}, {:.4g}]".format(*grid.xyz[node])
    if not radius:
        why = f"because of the sharp inner corner at {where}, where the stress grows as size_mm shrinks,"
        if at_peak:
            why = "because the peak stress sits at a sharp inner corner, where it grows as size_mm shrinks,"
        return share, why, "Give the corner its fillet, or compare variants at one size_mm."
    coarse = []
    if _WALL * grid.size / wall >= 0.1:
        coarse.append(f"a wall of {wall:.3g} mm")
    if _missed(grid.size, math.inf, radius) >= 0.01:
        place = "the peak" if at_peak else where
        coarse.append(f"the {radius:.3g} mm radius of the hole or inner fillet at {place}")
    why = f"because size_mm {grid.size:.3g} is coarse for {' and for '.join(coarse)}, which reads the stress too low,"
    enough, more = 0.0, grid.size
    while more - enough > 1e-9 * grid.size:
        middle = (enough + more) / 2
        enough, more = (middle, more) if _missed(middle, wall, radius) <= least else (enough, middle)
    return share, why, _advice(grid, enough)


def _missed(size: float, wall: float, radius: float) -> float:
    """Share of the stress that elements of this size miss at most. A round face of more than four element sizes is
    nearly straight for them."""
    return _WALL * size / wall + _ROUND * min(math.sqrt(size / radius), 2 * size / radius)


def _advice(grid: Tetrahedra, enough: float) -> str:
    """Name the size that is enough for the least band, and the one to try when the limits of the mesh forbid that."""
    text, least = _down(enough), f"{100 * BANDS[0][1]:g} %"
    # The number of elements goes with the cube of the size.
    finest = grid.size * max(len(grid.cells) / MAX_CELLS, len(grid.xyz) / MAX_NODES) ** (1 / 3)
    if enough >= finest:
        return f"Use size_mm <= {text}."
    # The estimate is not exact, and the general mesher adds a whole layer of elements at a time.
    fits = finest * (1.16 if grid.engine == "netgen" else 1.1)
    if fits < 0.9 * grid.size:
        return f"Try size_mm {fits:.3g}, about the finest within the element limit. {text} would leave {least}."
    return f"size_mm {text} would leave {least}, but the element limit allows no finer mesh."


def _down(x: float) -> str:
    """Three significant digits, rounded down."""
    step = 10.0 ** (math.floor(math.log10(x)) - 2)
    return format_number(float(f"{math.floor(x / step + 1e-5) * step:.5g}"))
