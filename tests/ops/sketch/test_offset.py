"""Acceptance tests of sketch.offset (ARCHITECTURE.md 8.3): exact offsets with true arcs."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call


def test_rect_round() -> None:
    """The 40 x 20 rectangle offset by 2 with round joins: (40 + 4)(20 + 4) - 4 (4 - pi) = 1052.566 (four quarter
    circles of r 2 at the corners, kept as true arcs), change +252.566."""
    res = call("sketch.offset", sketch="fixture:sketch_rect", distance_mm=2)
    assert res.data["area_mm2"] == approx(1056 - 4 * (4 - math.pi), rel=1e-12)
    assert round(res.data["area_mm2"], 3) == 1052.566
    assert res.data["area_change_mm2"] == approx(256 - 4 * (4 - math.pi), rel=1e-12)
    arcs = [e for e in res.models["out"].entities if e["type"] == "arc"]
    assert len(arcs) == 4 and all(e["r"] == approx(2.0) for e in arcs)
    assert res.method == "analytic"


def test_joins() -> None:
    """Miter joins keep sharp corners: 44 x 24 = 1056; square joins cut each corner at 2 mm from it along the
    diagonal: 1056 - 4 (2 sqrt 2 - 2)^2 = 1053.255."""
    miter = call("sketch.offset", sketch="fixture:sketch_rect", distance_mm=2, join="miter")
    assert miter.data["area_mm2"] == approx(1056.0, rel=1e-12)
    square = call("sketch.offset", sketch="fixture:sketch_rect", distance_mm=2, join="square")
    assert square.data["area_mm2"] == approx(1056 - 4 * (2 * math.sqrt(2) - 2) ** 2, rel=1e-12)


def test_inward_and_holes() -> None:
    """The 60 x 40 plate with a d10 hole shrunk by 1: (60 - 2)(40 - 2) - pi 6^2 (the hole grows to r 6) =
    2090.903; shrinking by 25 (more than half of 40) leaves nothing: E_GEOM_EMPTY (negative control)."""
    res = call("sketch.offset", sketch="fixture:sketch_plate", distance_mm=-1)
    assert res.data["area_mm2"] == approx(58 * 38 - 36 * math.pi, rel=1e-12)
    with pytest.raises(CadError) as err:
        call("sketch.offset", sketch="fixture:sketch_plate", distance_mm=-25)
    assert err.value.code == "E_GEOM_EMPTY"


def test_miter_limit_is_one_rule() -> None:
    """A miter longer than 5 x |d| is cut at 5 |d| from the corner (as GEOS clips it): the thin triangle (0,0)
    (100,0) (0,10) grown by 1 has two corners sharper than 2 asin(1/5) = 23 deg, and its area equals shapely's
    buffer with mitre_limit 5 (exact for straight sides, 721.319); the same triangle with a 1 mm notch in its long
    side has the same grown region (the notch closes) and goes through the polyline fallback, which now applies the
    same rule (the exact path once squared the corners at |d|: 714.506)."""
    from shapely.geometry import Polygon

    ref = Polygon([(0, 0), (100, 0), (0, 10)]).buffer(1.0, join_style="mitre", mitre_limit=5).area
    tri = call("sketch.polygon", points_mm=[[0, 0], [100, 0], [0, 10]]).models["out"]
    res = call("sketch.offset", sketch=tri, distance_mm=1, join="miter")
    assert res.method == "analytic" and res.data["area_mm2"] == approx(ref, rel=1e-12)
    notched = [[0, 0], [50, 0], [50, 1], [51, 1], [51, 0], [100, 0], [0, 10]]
    nt = call("sketch.polygon", points_mm=notched).models["out"]
    assert call("sketch.offset", sketch=nt, distance_mm=1, join="miter").data["area_mm2"] == approx(ref, abs=0.01)


def test_closing_hole_stays_exact() -> None:
    """The 60 x 40 plate with a d10 hole grown by 5 closes the hole exactly (r 5 - 5 = 0) and the rest stays exact:
    (60 + 10)(40 + 10) - (4 - pi) 25 = 3478.540 with four true corner arcs, method analytic (it once fell back to
    polylines, 0.05 mm2 off); grown by 4.99 a hole of r 0.01 remains: 69.98 x 49.98 - (4 - pi) 4.99^2 - pi 0.01^2."""
    res = call("sketch.offset", sketch="fixture:sketch_plate", distance_mm=5)
    assert res.method == "analytic" and res.data["area_mm2"] == approx(3500 - (4 - math.pi) * 25, rel=1e-12)
    assert len([e for e in res.models["out"].entities if e["type"] == "arc"]) == 4
    near = call("sketch.offset", sketch="fixture:sketch_plate", distance_mm=4.99)
    expect = 69.98 * 49.98 - (4 - math.pi) * 4.99**2 - math.pi * 0.01**2
    assert near.method == "analytic" and near.data["area_mm2"] == approx(expect, rel=1e-12)
