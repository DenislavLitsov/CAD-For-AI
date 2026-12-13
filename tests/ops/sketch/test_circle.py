"""Acceptance tests of sketch.circle (ARCHITECTURE.md 8.3)."""

from __future__ import annotations

import math

from cad_for_ai.testing import approx, call


def test_circle_area() -> None:
    """r 5 at (3, 4): A = 25 pi (exact, not the area of the discretised polygon), P = 10 pi; one circle keyed c."""
    res = call("sketch.circle", r_mm=5, center_mm=[3, 4])
    assert res.data["area_mm2"] == approx(25 * math.pi, rel=1e-12)
    assert res.data["perimeter_mm"] == approx(10 * math.pi, rel=1e-12)
    (ent,) = res.models["out"].entities
    assert ent["type"] == "circle" and ent["key"] == "c" and list(ent["c"]) == [3.0, 4.0]
