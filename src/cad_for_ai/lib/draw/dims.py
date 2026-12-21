"""Dimensions of 2D drawings (section 8.3, draw.dims): overall extents per view, hole diameters and hole centre
distances, as dimension entities {"type": "dim", "p0", "p1", "value_mm"} for a DIM layer.

Views: layers VISIBLE_<v> and HIDDEN_<v> form view <v>; every other layer except DIM, HATCH and TEXT is a view of
its own (CUT, SECTION, ...). Overall dimensions span the view's bounding box (width below it, height left of it,
DIM_OFFSET_MM away). Holes are circle entities and closed chains of at least 8 straight segments whose vertices lie
on a circle (rms below 1e-6 x the radius + 1e-9 mm, as mesh views draw holes), on the view's visible layers, except
a circle spanning the whole view along x or y (the outline of a disc or tube, which the overall sizes give); each
hole gets its diameter and the distance from its centre to its nearest neighbour (each pair once, none between
concentric holes). Values are true sizes: drawn sizes divided by the drawing scale.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from cad_for_ai.lib.draw.hlr import bbox_of

__all__ = ["ANNOTATION_LAYERS", "DIM_OFFSET_MM", "dimension", "view_groups"]

ANNOTATION_LAYERS = ("DIM", "HATCH", "TEXT", "TITLE", "FRAME", "CENTER", "GDT", "ANNOTATIONS")
DIM_OFFSET_MM = 5.0


def view_groups(layers: Mapping[str, Sequence[Mapping[str, Any]]]) -> dict[str, dict[str, list[Mapping[str, Any]]]]:
    """view -> {"all": entities, "visible": entities} (sorted by view name)."""
    out: dict[str, dict[str, list[Mapping[str, Any]]]] = {}
    for name in sorted(layers):
        if name in ANNOTATION_LAYERS:
            continue
        if name.startswith(("VISIBLE_", "HIDDEN_")):
            view = name.split("_", 1)[1]
            hidden = name.startswith("HIDDEN_")
        else:
            view, hidden = name, False
        grp = out.setdefault(view, {"all": [], "visible": []})
        grp["all"].extend(layers[name])
        if not hidden:
            grp["visible"].extend(layers[name])
    return out


def _chains(ents: Sequence[Mapping[str, Any]], eps: float) -> list[np.ndarray]:
    """Closed chains of line and polyline entities (vertices, first not repeated)."""
    segs: list[tuple[tuple[float, float], tuple[float, float]]] = []
    for e in ents:
        if e.get("type") == "line":
            segs.append((tuple(e["p0"]), tuple(e["p1"])))  # type: ignore[arg-type]
        elif e.get("type") == "polyline":
            pts = [tuple(p) for p in e["pts"]]
            if e.get("closed") and len(pts) > 2:
                pts.append(pts[0])
            segs.extend(itertools.pairwise(pts))  # type: ignore[arg-type]
    q = max(eps, 1e-12)

    def key(p: tuple[float, float]) -> tuple[int, int]:
        return (round(p[0] / q), round(p[1] / q))

    at: dict[tuple[int, int], list[int]] = {}
    for i, (a, b) in enumerate(segs):
        at.setdefault(key(a), []).append(i)
        at.setdefault(key(b), []).append(i)
    used = [False] * len(segs)
    loops = []
    for i in range(len(segs)):
        if used[i]:
            continue
        a, b = segs[i]
        if len(at[key(a)]) != 2 or len(at[key(b)]) != 2:
            continue
        used[i] = True
        pts = [a, b]
        cur = b
        ok = False
        while True:
            nxt = [j for j in at[key(cur)] if not used[j]]
            if not nxt:
                ok = key(cur) == key(pts[0])
                break
            j = nxt[0]
            if len(at[key(segs[j][0])]) != 2 or len(at[key(segs[j][1])]) != 2:
                break
            used[j] = True
            s0, s1 = segs[j]
            cur = s1 if key(s0) == key(cur) else s0
            pts.append(cur)
        if ok and len(pts) >= 4:
            loops.append(np.asarray(pts[:-1], dtype=float))
    return loops


def _holes(ents: Sequence[Mapping[str, Any]], eps: float) -> list[tuple[tuple[float, float], float]]:
    from cad_for_ai.kernel.fitting import fit_circle2d

    found: list[tuple[tuple[float, float], float]] = []
    for e in ents:
        if e.get("type") == "circle":
            found.append(((float(e["c"][0]), float(e["c"][1])), float(e["r"])))
    for loop in _chains(ents, eps):
        if len(loop) < 8:
            continue
        (cx, cy), r, rms = fit_circle2d(loop)
        if r > 0 and rms <= 1e-6 * r + 1e-9:
            found.append(((float(cx), float(cy)), float(r)))
    unique: list[tuple[tuple[float, float], float]] = []
    for c, r in found:
        if not any(math.dist(c, c2) <= eps and abs(r - r2) <= eps for c2, r2 in unique):
            unique.append((c, r))
    unique.sort(key=lambda h: (round(h[0][0], 6), round(h[0][1], 6), h[1]))
    return unique


def dimension(
    layers: Mapping[str, Sequence[Mapping[str, Any]]], style: str, scale: float = 1.0
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(rows {kind, value_mm, at_mm, ref}, dim entity bodies) for style overall | holes | both."""
    rows: list[dict[str, Any]] = []
    bodies: list[dict[str, Any]] = []

    def add(kind: str, p0: Sequence[float], p1: Sequence[float], value: float, ref: str) -> None:
        at = [(p0[0] + p1[0]) / 2 + 0.0, (p0[1] + p1[1]) / 2 + 0.0]
        rows.append({"kind": kind, "value_mm": value, "at_mm": at, "ref": ref})
        bodies.append(
            {"type": "dim", "p0": [float(p0[0]), float(p0[1])], "p1": [float(p1[0]), float(p1[1])], "value_mm": value}
        )

    for view, grp in view_groups(layers).items():
        box = bbox_of(grp["all"])
        if box is None:
            continue
        x0, y0, x1, y1 = box
        size = max(1.0, math.hypot(x1 - x0, y1 - y0))
        eps = 1e-6 * size
        if style in ("overall", "both"):
            add("width", (x0, y0 - DIM_OFFSET_MM), (x1, y0 - DIM_OFFSET_MM), (x1 - x0) / scale, view)
            add("height", (x0 - DIM_OFFSET_MM, y0), (x0 - DIM_OFFSET_MM, y1), (y1 - y0) / scale, view)
        if style in ("holes", "both"):
            holes = [
                ((cx, cy), r)
                for (cx, cy), r in _holes(grp["visible"], eps)
                if not (abs(cx - r - x0) <= eps and abs(cx + r - x1) <= eps)
                and not (abs(cy - r - y0) <= eps and abs(cy + r - y1) <= eps)
            ]
            for (cx, cy), r in holes:
                add("diameter", (cx - r, cy), (cx + r, cy), 2.0 * r / scale, view)
            pairs: set[tuple[int, int]] = set()
            for i, (ci, _ri) in enumerate(holes):
                others = [
                    (math.dist(ci, cj), j) for j, (cj, _rj) in enumerate(holes) if j != i and math.dist(ci, cj) > eps
                ]
                if others:
                    _d, j = min(others)
                    pairs.add((min(i, j), max(i, j)))
            for i, j in sorted(pairs):
                ci, cj = holes[i][0], holes[j][0]
                add("distance", ci, cj, math.dist(ci, cj) / scale, view)
    return rows, bodies
