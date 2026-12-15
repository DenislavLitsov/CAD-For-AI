"""Integration (run after merge): sketches from WP-sketch extruded and revolved by WP-mesh (ARCHITECTURE.md 8.3 shape
ops, 8.5 mesh.extrude and mesh.revolve). Arcs become polygons at settings.tess_tol_mm, so volumes are within
perimeter-of-arcs x tess_tol x height of the exact profile's (polygon-exact for straight outlines)."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.integration


def test_extrude_a_rounded_rectangle(ws: object) -> None:
    """sketch.rect 60 x 40 with r 5 corners extruded by 10: (2400 - (4 - pi) 25) x 10 = 23785.40, short by at most the
    arcs' length 10 pi x tol 0.01 x 10 (inscribed polygons); one body, start and end faces."""
    sk = call("sketch.rect", w_mm=60, h_mm=40, corner_r_mm=5).models["out"]
    res = call("mesh.extrude", profile=sk, height_mm=10, feature="plate")
    exact = (2400 - (4 - math.pi) * 25) * 10
    assert 0 <= exact - res.data["volume_mm3"] <= 10 * math.pi * 0.01 * 10
    names = res.models["out"].names.names()
    assert "plate.start" in names and "plate.end" in names
    assert res.models["out"].bodies() == 1


def test_extrude_a_clockwise_polygon(ws: object) -> None:
    """sketch.polygon given clockwise extrudes to the counter-clockwise volume: 10 x 10 x 5 = 500 (regression
    R-core-0001's lesson for meshes)."""
    sk = call("sketch.polygon", points_mm=[[0, 0], [0, 10], [10, 10], [10, 0]]).models["out"]
    assert call("mesh.extrude", profile=sk, height_mm=5).data["volume_mm3"] == approx(500.0)


def test_extrude_nearly_retraced_polygon(ws: object) -> None:
    """Close but distinct edges must give the same filled area in sketch inspection and mesh extrusion."""
    pts = [[0, 0], [20, 0], [0, 20], [10, -5], [-10, 10], [15, 1.5e-6]]
    for outline in (pts, pts[::-1]):
        polygon = call("sketch.polygon", points_mm=outline)
        sketch = polygon.models["out"]
        info = call("sketch.info", sketch=sketch)
        volume = call("mesh.extrude", profile=sketch, height_mm=10).data["volume_mm3"]
        assert volume == approx(1666.666705444441, rel=1e-9)
        assert polygon.data["area_mm2"] == approx(volume / 10, rel=1e-9)
        assert info.data["area_mm2"] == approx(volume / 10, rel=1e-9)


def test_revolve_an_offset_circle_into_a_torus(ws: object) -> None:
    """sketch.circle r 2 at (10, 0) on plane xz revolved 360 deg in 128 segments: about 2 pi^2 R r^2 = 789.57 (Pappus),
    within 1 % (both the circle and the turn are polygons)."""
    sk = call("sketch.circle", r_mm=2, center_mm=[10, 0], plane="xz").models["out"]
    res = call("mesh.revolve", profile=sk, segments=128)
    assert res.data["volume_mm3"] == approx(2 * math.pi**2 * 10 * 4, rel=0.01)
