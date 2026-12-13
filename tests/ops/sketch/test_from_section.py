"""Acceptance tests of sketch.from_section (ARCHITECTURE.md 8.3): sections of fixtures with polygon-exact (mesh)
and exact (B-rep, true arcs) areas."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call, fixture_model, polygon


def test_box_mesh() -> None:
    """The 10 x 20 x 30 box cut at z = 15: one 10 x 20 region (200 mm2) on the plane z = 15; a plane above the box
    cuts nothing (E_GEOM_EMPTY, negative control)."""
    res = call("sketch.from_section", model="fixture:box", plane="plane:z=15")
    assert res.data == {"area_mm2": approx(200.0, rel=1e-12), "regions": 1, "holes": 0}
    assert res.models["out"].plane[0] == (0.0, 0.0, 15.0)
    with pytest.raises(CadError) as err:
        call("sketch.from_section", model="fixture:box", plane="plane:z=40")
    assert err.value.code == "E_GEOM_EMPTY"


def test_plate_holes() -> None:
    """fixture:plate_holes (80 x 20 x 5, four d5 holes as n-gons, n from the fixture) cut at mid-thickness: one
    region with 4 holes, area 80 x 20 - 4 P(n, 2.5) (polygon-exact, P = n/2 r^2 sin(2 pi / n))."""
    _model, exact = fixture_model("plate_holes")
    n = int(exact["segments"])
    res = call("sketch.from_section", model="fixture:plate_holes", plane="plane:z=2.5")
    assert res.data["regions"] == 1 and res.data["holes"] == 4
    assert res.data["area_mm2"] == approx(1600 - 4 * polygon(n).area_mm2(2.5), rel=1e-9)


@pytest.mark.brep
def test_brep_arcs() -> None:
    """The B-rep plate_holes at mid-thickness: the exact area 1600 - 4 pi 2.5^2 = 1521.460, and each hole is a true
    circle entity of r 2.5 in the sketch (the arcs of the B-rep section)."""
    res = call("sketch.from_section", model="fixture:plate_holes:kernel=brep", plane="plane:z=2.5")
    assert res.data["area_mm2"] == approx(1600 - 25 * math.pi, rel=1e-9)
    circles = [e for e in res.models["out"].entities if e["type"] == "circle"]
    assert len(circles) == 4 and all(c["r"] == approx(2.5, rel=1e-12) for c in circles)
    assert res.method == "exact_brep"
