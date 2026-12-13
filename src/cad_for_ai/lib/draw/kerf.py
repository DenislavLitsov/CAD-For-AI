"""Kerf compensation of 2D cut drawings (section 8.3, draw.kerf).

The tool path of a laser, plasma or water-jet cut runs half a kerf outside the part: outer contours grow by k/2 and
inner contours (holes) shrink by k/2, with round joins. Each contour is offset on its own (exact lines and arcs from
the sketch profiles), so contours closer than the kerf keep separate tool paths that overlap (reported: the strip
between them is cut away) instead of merging into one path that never cuts between them; a hole narrower than the
kerf cannot be cut and is left out of the tool path (reported with its width); a contour whose own exact offset
pinches (a slot narrower than the kerf) falls back to a polyline path. This module also holds the drawing-side
steps: the open-contour error (E_GEOM_EMPTY naming where the first open end is) and the replacement of the cut
layer in the flat's layers.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.sketch.entities import DEFAULT_TOL_MM, Prim
from cad_for_ai.lib.sketch.profiles import Region, buffer_loop, loop_area, loop_polyline, node, offset_loop, vanishes

__all__ = ["JOIN_MM", "KerfPaths", "check_closed", "kerf_paths", "open_contour_error", "open_ends", "replace_layer"]

JOIN_MM = 1e-6


def _ends(ent: Mapping[str, Any]) -> list[tuple[float, float]]:
    t = ent.get("type")
    if ent.get("construction"):
        return []
    if t == "line":
        return [tuple(map(float, ent["p0"])), tuple(map(float, ent["p1"]))]  # type: ignore[list-item]
    if t == "arc":
        (cx, cy), r = ent["c"], float(ent["r"])
        a0 = float(ent["a0_deg"])
        span = (float(ent["a1_deg"]) - a0) % 360.0
        if span == 0.0:
            return []
        a1 = a0 + span
        return [
            (cx + r * math.cos(math.radians(a0)), cy + r * math.sin(math.radians(a0))),
            (cx + r * math.cos(math.radians(a1)), cy + r * math.sin(math.radians(a1))),
        ]
    if t in ("polyline", "spline") and not ent.get("closed"):
        pts = ent.get("pts") or []
        if len(pts) >= 2 and math.dist(pts[0], pts[-1]) > JOIN_MM:
            return [tuple(map(float, pts[0])), tuple(map(float, pts[-1]))]  # type: ignore[list-item]
    return []


def open_ends(entities: Sequence[Mapping[str, Any]]) -> list[tuple[float, float]]:
    """End points used by exactly one entity end (the contour through them is open)."""
    pts: list[tuple[float, float]] = []
    counts: list[int] = []
    grid: dict[tuple[int, int], list[int]] = {}
    for ent in entities:
        for p in _ends(ent):
            gx, gy = math.floor(p[0] / JOIN_MM), math.floor(p[1] / JOIN_MM)
            hit = None
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for k in grid.get((gx + dx, gy + dy), ()):
                        if math.dist(p, pts[k]) <= JOIN_MM:
                            hit = k
            if hit is None:
                grid.setdefault((gx, gy), []).append(len(pts))
                pts.append(p)
                counts.append(1)
            else:
                counts[hit] += 1
    return [p for p, c in zip(pts, counts, strict=True) if c == 1]


def check_closed(entities: Sequence[Mapping[str, Any]], layer: str) -> None:
    """E_GEOM_EMPTY naming the first open end (and its gap to the nearest other open end) when a contour of the
    layer does not close (ends counted entity by entity)."""
    ends = open_ends(entities)
    if ends:
        raise open_contour_error(ends, layer)


def open_contour_error(ends: Sequence[tuple[float, float]], layer: str) -> CadError:
    """E_GEOM_EMPTY naming the first open end (lowest x, then y) and its gap to the nearest other open end."""
    p = min(ends)
    others = [math.dist(p, q) for q in ends if q != p]
    gap = f", {min(others):.4g} mm from the next open end" if others else ""
    return CadError(
        "E_GEOM_EMPTY",
        f"layer {layer}: an open contour ends at ({p[0]:.4g}, {p[1]:.4g}){gap}; {len(ends)} open ends",
        "close the contour (join its ends) or move open geometry to another layer",
        param="target",
    )


@dataclass
class KerfPaths:
    """Tool paths of a kerf compensation: around the parts (counter-clockwise) and inside holes (clockwise), whether
    all are exact lines and arcs, the holes left out (centre, width: narrower than the kerf), and where tool paths of
    different contours cross (point, gap between the two contours)."""

    outer: list[list[Prim]] = field(default_factory=list)
    inner: list[list[Prim]] = field(default_factory=list)
    exact: bool = True
    lost: list[tuple[tuple[float, float], float]] = field(default_factory=list)
    overlaps: list[tuple[tuple[float, float], float]] = field(default_factory=list)

    def area(self) -> float:
        """The area inside the tool paths: outer paths minus inner paths (overlaps counted per path)."""
        return float(sum(loop_area(lp) for lp in self.outer) + sum(loop_area(lp) for lp in self.inner))


def _widest(loop: Sequence[Prim], tol: float) -> tuple[tuple[float, float], float]:
    """(centre, diameter) of the largest circle inside a loop: exact for a circle, else shapely's polylabel on the
    loop at a sagitta of a thousandth of its size."""
    from shapely.geometry import Polygon
    from shapely.ops import polylabel

    if len(loop) == 1 and loop[0].closed:
        return (loop[0].c[0], loop[0].c[1]), 2.0 * loop[0].r
    rough = loop_polyline(loop, tol)[0]
    size = float(max(rough.max(axis=0) - rough.min(axis=0)))
    poly = Polygon(loop_polyline(loop, min(tol / 10.0, size / 1000.0))[0])
    centre = polylabel(poly, tolerance=size / 1000.0)
    return (float(centre.x), float(centre.y)), 2.0 * float(poly.exterior.distance(centre))


def kerf_paths(regions: Sequence[Region], half: float, tol: float = DEFAULT_TOL_MM) -> KerfPaths:
    """Each contour of the regions offset by half (= kerf / 2) on its own: outer loops outward, holes inward."""
    out = KerfPaths()
    sources: list[list[Prim]] = []  # the contour each tool path came from
    for reg in regions:
        got = offset_loop(reg.outer, half)
        rings = [got] if got is not None else buffer_loop(reg.outer, half, tol)
        out.exact &= got is not None
        out.outer.extend(rings)
        sources.extend([reg.outer] * len(rings))
        for hole in reg.holes:
            got = offset_loop(hole, half)
            if got is None and vanishes(hole, half, tol):
                out.lost.append(_widest(hole, tol))
                continue
            rings = [got] if got is not None else [_reverse(r) for r in buffer_loop(hole, -half, tol)]
            out.exact &= got is not None
            out.inner.extend(rings)
            sources.extend([hole] * len(rings))
    paths = out.outer + out.inner
    boxes = [_bbox(lp) for lp in paths]
    for i in range(len(paths)):
        for j in range(i + 1, len(paths)):
            if sources[i] is sources[j] or not _touch(boxes[i], boxes[j]):
                continue
            hits = node([*paths[i], *paths[j]])[1]
            if hits:
                gap = _ring(sources[i], tol).distance(_ring(sources[j], tol))
                out.overlaps.append((hits[0], float(gap)))
    return out


def _reverse(loop: Sequence[Prim]) -> list[Prim]:
    return [p.reversed() for p in reversed(loop)]


def _ring(loop: Sequence[Prim], tol: float) -> Any:
    """The loop as a closed shapely LineString (arcs at sagitta tol / 10)."""
    from shapely.geometry import LineString

    pts = loop_polyline(loop, tol / 10.0)[0]
    return LineString([*pts.tolist(), pts[0].tolist()])


def _bbox(loop: Sequence[Prim]) -> tuple[float, float, float, float]:
    boxes = [p.bbox() for p in loop]
    return (min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes))


def _touch(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def replace_layer(
    layers: Mapping[str, Sequence[Mapping[str, Any]]], layer: str, entities: Sequence[Mapping[str, Any]]
) -> dict[str, list[dict[str, Any]]]:
    """The layers with `layer` replaced by `entities` (other layers unchanged)."""
    out = {name: [dict(e) for e in ents] for name, ents in layers.items()}
    out[layer] = [dict(e) for e in entities]
    return out
