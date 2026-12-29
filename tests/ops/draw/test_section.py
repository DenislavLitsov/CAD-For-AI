"""Acceptance tests of draw.section (ARCHITECTURE.md 8.3)."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.testing import approx, call


def test_box_section() -> None:
    """The 10 x 20 x 30 box cut by xz (the front plane, through y = 0): a 10 x 30 rectangle of 300 mm2, one region,
    drawn in the plane's frame (x right, z up: x -5..5, v 0..30)."""
    res = call("draw.section", model="fixture:box", plane="xz")
    assert res.data == {"area_mm2": approx(300.0, rel=1e-12), "regions": 1}
    outline = res.models["out"].layers["SECTION"]
    pts = [p for e in outline for p in e["pts"]]
    assert min(p[0] for p in pts) == approx(-5.0) and max(p[1] for p in pts) == approx(30.0)


def test_hatch_spacing() -> None:
    """45 deg hatch lines 2 mm apart on a grid through the origin over the 10 x 30 section: lines x - y = c with c a
    multiple of 2 sqrt 2 crossing the rectangle; the total hatch length equals area / spacing (300 / 2 = 150) up to
    the partial strips at the ends (within one diagonal, 10 sqrt 2)."""
    res = call("draw.section", model="fixture:box", plane="xz", hatch_mm=2)
    hatch = res.models["out"].layers["HATCH"]
    total = sum(math.dist(e["p0"], e["p1"]) for e in hatch)
    assert abs(total - 150.0) <= 10 * math.sqrt(2)
    for e in hatch:
        (x0, y0), (x1, y1) = e["p0"], e["p1"]
        assert abs(abs((y1 - y0) / (x1 - x0)) - 1.0) <= 1e-9
        c = (x0 - y0) / (2 * math.sqrt(2))
        assert abs(c - round(c)) <= 1e-9


@pytest.mark.brep
def test_brep_arcs() -> None:
    """The B-rep plate_holes (80 x 20 x 5, four d5 holes) at mid-thickness: exact area 1600 - 4 pi 2.5^2 and the
    holes as true circles on the SECTION layer."""
    res = call("draw.section", model="fixture:plate_holes:kernel=brep", plane="plane:z=2.5")
    assert res.data["area_mm2"] == approx(1600 - 25 * math.pi, rel=1e-9)
    circles = [e for e in res.models["out"].layers["SECTION"] if e["type"] == "circle"]
    assert len(circles) == 4 and all(c["r"] == approx(2.5) for c in circles)


@pytest.mark.brep
@pytest.mark.parametrize("kernel", ["brep", "mesh"])
def test_at_a_step_the_whole_outline_is_drawn(kernel: str) -> None:
    """A plate 60 x 40 with a boss d 20, cut at its top: the outline is the plate's rectangle alone, and the hatching
    runs through under the boss: lines 2 mm apart over 2400 mm2 are 1200 mm long, within half a line per side."""
    from build123d import Box, Cylinder, Pos

    from cad_for_ai.kernel.brep import BrepModel

    model = BrepModel.from_shape(Box(60, 40, 8) + Pos(12, -4, 10) * Cylinder(10, 12), feature="plate")
    model = model if kernel == "brep" else model.tessellate(0.001, 1.0)
    res = call("draw.section", model=model, plane="plane:z=4", hatch_mm=2)
    assert res.data == {"area_mm2": approx(2400.0, rel=1e-9), "regions": 1}
    (outline,) = res.models["out"].layers["SECTION"]
    assert sorted(tuple(round(v, 6) for v in p) for p in outline["pts"]) == [(-30, -20), (-30, 20), (30, -20), (30, 20)]
    total = sum(math.dist(e["p0"], e["p1"]) for e in res.models["out"].layers["HATCH"])
    assert abs(total - 1200) < 60
