"""Acceptance tests of sketch.polygon (ARCHITECTURE.md 8.3): orientation independence, self-intersections, open
polylines."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call


def test_cw_and_ccw() -> None:
    """A 60 x 40 outline drawn counter-clockwise and clockwise both enclose 2400.000 mm2 (never the positive fill
    rule, appendix A), perimeter 200; sides e0..e3 and no crossings."""
    ccw = call("sketch.polygon", points_mm=[[0, 0], [60, 0], [60, 40], [0, 40]])
    cw = call("sketch.polygon", points_mm=[[0, 0], [0, 40], [60, 40], [60, 0]])
    for res in (ccw, cw):
        assert res.data["area_mm2"] == approx(2400.0, rel=1e-12)
        assert res.data["perimeter_mm"] == approx(200.0, rel=1e-12)
        assert res.data["self_intersections"] == 0
        assert [e["id"] for e in res.models["out"].entities] == ["e0", "e1", "e2", "e3"]


def test_bowtie() -> None:
    """The bow-tie (0,0) (10,10) (10,0) (0,10) crosses itself once at (5, 5) (negative control: the square above
    has none); its even-odd area is two triangles of 25 = 50 and its perimeter 2 x 10 sqrt 2 + 2 x 10."""
    res = call("sketch.polygon", points_mm=[[0, 0], [10, 10], [10, 0], [0, 10]])
    assert res.data["self_intersections"] == 1
    assert res.data["area_mm2"] == approx(50.0, rel=1e-12)
    assert res.data["perimeter_mm"] == approx(20 * 2**0.5 + 20, rel=1e-12)
    (f,) = res.findings
    assert f.code == "SKETCH_SELF_INTERSECTION" and f.at == approx((5.0, 5.0, 0.0))


def test_retraced_side_reports_ambiguous_fill() -> None:
    """Exact retracing leaves a branch when duplicate segments count once. Expose that distinction
    on creation and inspection so callers can resolve the geometry before extruding."""
    pts = [[0, 0], [20, 0], [0, 20], [10, -5], [-10, 10], [15, 0]]
    polygon = call("sketch.polygon", points_mm=pts)
    for result in (polygon, call("sketch.info", sketch=polygon.models["out"])):
        assert result.data["area_mm2"] == approx(178 + 1 / 3)
        warnings = [f for f in result.findings if f.code == "SKETCH_SELF_INTERSECTION"]
        assert warnings and all("Ambiguous fill" in f.hint for f in warnings)


def test_open_polyline() -> None:
    """closed=false keeps an open chain: area 0, length 10 + 10 = 20; a repeated point is E_PARAM_RANGE."""
    res = call("sketch.polygon", points_mm=[[0, 0], [10, 0], [10, 10]], closed=False)
    assert res.data["area_mm2"] == 0 and res.data["perimeter_mm"] == approx(20.0)
    with pytest.raises(CadError) as err:
        call("sketch.polygon", points_mm=[[0, 0], [10, 0], [10, 0], [0, 10]])
    assert err.value.code == "E_PARAM_RANGE" and err.value.param == "points_mm"
