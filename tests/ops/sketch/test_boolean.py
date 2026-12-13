"""Acceptance tests of sketch.boolean (ARCHITECTURE.md 8.3): exact lines and arcs rebuilt from the boolean."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call


def test_rect_and_circle() -> None:
    """The 40 x 20 rectangle (x -20..20) and a circle r 5 centred on its right edge (20, 0): union 800 + 25 pi / 2,
    cut 800 - 25 pi / 2, intersect 25 pi / 2 (half discs), each with one true arc; a circle inside (0, 0) cut out
    leaves a hole: 800 - 25 pi."""
    for op, area in (("union", 800 + 12.5 * math.pi), ("cut", 800 - 12.5 * math.pi), ("intersect", 12.5 * math.pi)):
        res = call("sketch.boolean", a="fixture:sketch_rect", b="fixture:sketch_circle:x_mm=20", op=op)
        assert res.data["area_mm2"] == approx(area, rel=1e-12), op
        assert res.data["regions"] == 1
        arcs = [e for e in res.models["out"].entities if e["type"] == "arc"]
        assert len(arcs) == 1 and arcs[0]["r"] == approx(5.0, rel=1e-12)
    holed = call("sketch.boolean", a="fixture:sketch_rect", b="fixture:sketch_circle", op="cut")
    assert holed.data["area_mm2"] == approx(800 - 25 * math.pi, rel=1e-12)
    assert any(e["type"] == "circle" for e in holed.models["out"].entities)


def test_lens() -> None:
    """Two r 5 circles 6 apart intersect in a lens of area 2 r^2 acos(d / 2r) - (d / 2) sqrt(4 r^2 - d^2) = 22.365;
    their union is 2 pi r^2 minus the lens; disjoint circles intersect in nothing: E_GEOM_EMPTY."""
    d, r = 6.0, 5.0
    lens = 2 * r * r * math.acos(d / (2 * r)) - d / 2 * math.sqrt(4 * r * r - d * d)
    res = call("sketch.boolean", a="fixture:sketch_circle", b="fixture:sketch_circle:x_mm=6", op="intersect")
    assert res.data["area_mm2"] == approx(lens, rel=1e-12)
    union = call("sketch.boolean", a="fixture:sketch_circle", b="fixture:sketch_circle:x_mm=6", op="union")
    assert union.data["area_mm2"] == approx(2 * math.pi * 25 - lens, rel=1e-12)
    with pytest.raises(CadError) as err:
        call("sketch.boolean", a="fixture:sketch_circle", b="fixture:sketch_circle:x_mm=30", op="intersect")
    assert err.value.code == "E_GEOM_EMPTY"


def test_other_plane() -> None:
    """Sketches on different planes cannot be combined (E_GEOM_OP_FAILED); one on the same plane in another frame
    (yz drawn with plane:x=0, which is the same frame) combines: the union of two identical circles is pi r^2."""
    a = call("sketch.circle", r_mm=5).models["out"]
    b = call("sketch.circle", r_mm=5, plane="plane:z=3").models["out"]
    with pytest.raises(CadError) as err:
        call("sketch.boolean", a=a, b=b, op="union")
    assert err.value.code == "E_GEOM_OP_FAILED"
    c = call("sketch.circle", r_mm=5, plane="yz").models["out"]
    d = call("sketch.circle", r_mm=5, plane="plane:x=0").models["out"]
    res = call("sketch.boolean", a=c, b=d, op="union")
    assert res.data["area_mm2"] == approx(25 * math.pi, rel=1e-12)


def test_shallow_lens_is_exact() -> None:
    """Two r 5 circles 9.999 apart overlap in a lens only 0.001 wide: its corners are the true crossings
    (d / 2, +-h) with h = sqrt(r^2 - d^2 / 4) = 0.0707 and its area is two circular segments of angle s = 2
    atan2(h, d / 2): r^2 (s - sin s) = 9.4279e-05 (the shapely-snapped boolean was 17 % low, at crossings 4e-3 mm
    off); the result is exact (method analytic)."""
    r, d = 5.0, 9.999
    h = math.sqrt(r * r - d * d / 4)
    s = 2 * math.atan2(h, d / 2)
    res = call("sketch.boolean", a="fixture:sketch_circle", b=f"fixture:sketch_circle:x_mm={d}", op="intersect")
    assert res.data["area_mm2"] == approx(r * r * (s - math.sin(s)), rel=1e-9) and res.method == "analytic"
    arcs = [e for e in res.models["out"].entities if e["type"] == "arc"]
    assert len(arcs) == 2 == len(res.models["out"].entities)
    tips = sorted(
        (
            round(a["c"][0] + a["r"] * math.cos(math.radians(t)), 12),
            round(a["c"][1] + a["r"] * math.sin(math.radians(t)), 12),
        )
        for a in arcs
        for t in (a["a0_deg"], a["a1_deg"])
    )
    assert tips[0] == approx((d / 2, -h), abs=1e-12) and tips[-1] == approx((d / 2, h), abs=1e-12)


def test_shared_arc_gives_one_region() -> None:
    """A 40 x 20 rectangle with r 5 corners minus the circle of its north-east corner arc (r 5 about (15, 5)): the
    arc and the circle are the same curve, so the cut is one region of 800 - (4 - pi) 25 - 25 pi = 700 whose bite
    is the circle's other three quarters (one arc of r 5 sweeping 270 deg); no slivers (the discretised boolean
    gave 125 regions)."""
    rr = call("sketch.rect", w_mm=40, h_mm=20, corner_r_mm=5).models["out"]
    res = call("sketch.boolean", a=rr, b="fixture:sketch_circle:x_mm=15,y_mm=5", op="cut")
    assert res.data["area_mm2"] == approx(700.0, rel=1e-12) and res.data["regions"] == 1
    bite = [e for e in res.models["out"].entities if e["type"] == "arc" and e["c"] == approx([15.0, 5.0])]
    assert len(bite) == 1 and (bite[0]["a1_deg"] - bite[0]["a0_deg"]) == approx(270.0)
    union = call("sketch.boolean", a=rr, b="fixture:sketch_circle:x_mm=15,y_mm=5", op="union")
    assert union.data["area_mm2"] == approx(800 - (4 - math.pi) * 25, rel=1e-12) and union.data["regions"] == 1
