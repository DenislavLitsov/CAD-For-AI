"""Acceptance tests of sketch.rect (ARCHITECTURE.md 8.3): exact area and perimeter, edge keys, rounded corners."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call


def test_rect_area() -> None:
    """40 x 20: A = 800, P = 120; lines e0..e3 keyed n e s w; the north edge lies at y = +10 (centred)."""
    res = call("sketch.rect", w_mm=40, h_mm=20)
    assert res.data["area_mm2"] == approx(800.0) and res.data["perimeter_mm"] == approx(120.0)
    ents = {e["id"]: e for e in res.models["out"].entities}
    assert [ents[f"e{k}"]["key"] for k in range(4)] == ["n", "e", "s", "w"]
    assert ents["e0"]["p0"][1] == approx(10.0) and ents["e0"]["p1"][1] == approx(10.0)
    assert res.models["out"].solve["status"] == "well"


def test_rounded_rect() -> None:
    """40 x 20 with r 2 corners: A = w h - (4 - pi) r^2 = 796.566, P = 2 (w + h) - 8 r + 2 pi r = 116.566; four
    corner arcs keyed ne nw se sw; centred at (5, 5) the bounding box is x 5 +- 20, y 5 +- 10."""
    res = call("sketch.rect", w_mm=40, h_mm=20, corner_r_mm=2, center_mm=[5, 5])
    assert res.data["area_mm2"] == approx(800 - 4 * (4 - math.pi), rel=1e-12)
    assert res.data["perimeter_mm"] == approx(120 - 16 + 4 * math.pi, rel=1e-12)
    keys = sorted(e["key"] for e in res.models["out"].entities if e["type"] == "arc")
    assert keys == ["ne", "nw", "se", "sw"]
    lo, hi = res.models["out"].bbox()
    assert lo[:2] == approx((-15.0, -5.0), abs=1e-9) and hi[:2] == approx((25.0, 15.0), abs=1e-9)


def test_radius_too_big() -> None:
    """corner_r_mm above half the shorter side (10) is E_PARAM_RANGE with the retry corner_r_mm 10 (negative
    control); r = 10 itself gives a slot-like outline 20 x 20 + pi 10^2 = 714.159 without the zero-length sides."""
    with pytest.raises(CadError) as err:
        call("sketch.rect", w_mm=40, h_mm=20, corner_r_mm=11)
    assert err.value.code == "E_PARAM_RANGE" and err.value.retry == {"corner_r_mm": 10.0}
    ok = call("sketch.rect", w_mm=40, h_mm=20, corner_r_mm=10)
    assert ok.data["area_mm2"] == approx(400 + 100 * math.pi, rel=1e-12)
    assert sorted(e["key"] for e in ok.models["out"].entities if e["type"] == "line") == ["n", "s"]


def test_radius_below_join_tolerance_is_sharp() -> None:
    """A corner radius of 5e-7 mm (below the 1e-6 mm join tolerance, where an arc's two ends are one vertex) gives
    sharp corners: four lines and no arcs, A = 40 x 20 = 800 (the rounded area differs by (4 - pi) r^2 ~ 2e-13),
    wherever the rectangle lies (centre at (1000, -2000))."""
    res = call("sketch.rect", w_mm=40, h_mm=20, corner_r_mm=5e-7, center_mm=[1000, -2000])
    assert [e["type"] for e in res.models["out"].entities] == ["line"] * 4
    assert res.data["area_mm2"] == approx(800.0, rel=1e-12) and res.data["perimeter_mm"] == approx(120.0, rel=1e-12)
