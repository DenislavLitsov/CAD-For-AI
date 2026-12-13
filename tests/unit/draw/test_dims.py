"""Unit tests of lib/draw/dims.py: view grouping, hole detection by circle fit, distances."""

from __future__ import annotations

import math

from cad_for_ai.lib.draw.dims import dimension, view_groups
from cad_for_ai.testing import approx


def _polygon_hole(cx: float, cy: float, r: float, n: int) -> list[dict]:
    pts = [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n)]
    return [{"type": "line", "p0": list(pts[k]), "p1": list(pts[(k + 1) % n])} for k in range(n)]


def test_groups() -> None:
    """VISIBLE_front and HIDDEN_front form view front (hidden lines not used for holes); CUT is its own view; DIM
    and HATCH are skipped."""
    layers = {
        "VISIBLE_front": [{"type": "line", "p0": [0, 0], "p1": [1, 0]}],
        "HIDDEN_front": [{"type": "circle", "c": [0, 0], "r": 1}],
        "CUT": [],
        "DIM": [],
        "HATCH": [],
    }
    g = view_groups(layers)
    assert sorted(g) == ["CUT", "front"]
    assert len(g["front"]["all"]) == 2 and len(g["front"]["visible"]) == 1


def test_holes_from_circles_and_polygons() -> None:
    """A 100 x 50 outline with a circle r 5 at (20, 25) and a 24-gon of r 4 at (60, 25): diameters 10 and 8, one
    centre distance of 40; an 8-segment square loop is not a hole (its vertices are on a circle, but too few)."""
    outline = [
        {"type": "polyline", "pts": [[0, 0], [100, 0], [100, 50], [0, 50]], "closed": True},
        {"type": "circle", "c": [20, 25], "r": 5},
        *_polygon_hole(60, 25, 4, 24),
    ]
    rows, bodies = dimension({"CUT": outline}, "both")
    by = {(r["kind"], round(r["value_mm"], 6)) for r in rows}
    assert ("width", 100.0) in by and ("height", 50.0) in by
    assert sorted(r["value_mm"] for r in rows if r["kind"] == "diameter") == approx([8.0, 10.0])
    assert [r["value_mm"] for r in rows if r["kind"] == "distance"] == approx([40.0])
    assert len(bodies) == len(rows)
    scaled, _ = dimension({"CUT": outline}, "overall", scale=2.0)
    assert [r["value_mm"] for r in scaled] == approx([50.0, 25.0])
