"""Acceptance tests of sketch.path (ARCHITECTURE.md 8.3): SVG path data in mm with true arcs."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call


def test_rect_path() -> None:
    """ "M0 0 H60 V40 H0 Z" is a 60 x 40 rectangle: A = 2400.000, P = 200, one loop, no open end; the relative form
    "m0 0 h60 v40 h-60 z" and scale 0.5 (A / 4 = 600) agree."""
    res = call("sketch.path", d="M0 0 H60 V40 H0 Z")
    assert res.data["area_mm2"] == approx(2400.0, rel=1e-12)
    assert res.data["perimeter_mm"] == approx(200.0, rel=1e-12)
    assert res.data["loops"] == 1 and res.data["open_ends"] == 0
    rel = call("sketch.path", d="m0 0 h60 v40 h-60 z")
    assert rel.data["area_mm2"] == approx(2400.0, rel=1e-12)
    half = call("sketch.path", d="M0 0 H60 V40 H0 Z", scale=0.5)
    assert half.data["area_mm2"] == approx(600.0, rel=1e-12)


def test_true_arc() -> None:
    """ "M0 0 A 10 10 0 0 1 20 0 Z": a half circle of r 10 about (10, 0) closed by its diameter keeps a true arc
    entity (r 10, sweep 180 deg) and the exact area pi 10^2 / 2 = 157.0796, perimeter 10 pi + 20."""
    res = call("sketch.path", d="M0 0 A 10 10 0 0 1 20 0 Z")
    arc = next(e for e in res.models["out"].entities if e["type"] == "arc")
    assert arc["r"] == approx(10.0, rel=1e-12) and list(arc["c"]) == approx([10.0, 0.0], abs=1e-12)
    assert (arc["a1_deg"] - arc["a0_deg"]) % 360 == approx(180.0, abs=1e-9)
    assert res.data["area_mm2"] == approx(50 * math.pi, rel=1e-12)
    assert res.data["perimeter_mm"] == approx(10 * math.pi + 20, rel=1e-12)


def test_curves_and_open_ends() -> None:
    """A cubic Bezier is a spline entity whose fit points lie within tess_tol_mm (0.01) of the curve: the closed
    shape "M0 0 C0 10 10 10 10 0 Z" encloses the Bezier area 3/10 x 10 x 10 x 2 = 60 (for control heights h: the
    area under B(t) is 3 h w / 5 with w 10, h 10) within the polyline's chord error; an unclosed "M0 0 L10 0 L10 10"
    has 2 open ends and no loop (negative control of the closed path)."""
    res = call("sketch.path", d="M0 0 C0 10 10 10 10 0 Z")
    assert any(e["type"] == "spline" for e in res.models["out"].entities)
    assert res.data["area_mm2"] == approx(60.0, abs=10 * 0.01)
    open_ = call("sketch.path", d="M0 0 L10 0 L10 10")
    assert open_.data["open_ends"] == 2 and open_.data["loops"] == 0
    assert [f.code for f in open_.findings] == ["SKETCH_OPEN_END", "SKETCH_OPEN_END"]


def test_syntax_error() -> None:
    """A path that does not start with M, or has a stray letter, is E_PARAM_TYPE naming the column."""
    with pytest.raises(CadError) as err:
        call("sketch.path", d="L10 0")
    assert err.value.code == "E_PARAM_TYPE" and err.value.param == "d" and "column 1" in err.value.msg
    with pytest.raises(CadError) as err:
        call("sketch.path", d="M0 0 L10 x")
    assert "column 10" in err.value.msg


def test_crossing_outlines_are_even_odd() -> None:
    """Crossing outlines enclose what mesh.extrude fills (even-odd), with a SKETCH_SELF_INTERSECTION finding at each
    crossing: the bow-tie "M0 0 L60 40 L60 0 L0 40 Z" is two triangles of 60 x 20 / 2 each (1200, crossing at
    (30, 20)); a 40 x 40 square and a 40 x 20 rectangle overlapping in 10 x 20 give 1600 + 800 - 2 x 200 = 2000 (the
    overlap is inside both, so empty), crossing at (40, 10) and (40, 30)."""
    bow = call("sketch.path", d="M0 0 L60 40 L60 0 L0 40 Z")
    assert bow.data["area_mm2"] == approx(1200.0, rel=1e-12) and bow.data["loops"] == 2
    assert [f.at for f in bow.findings if f.code == "SKETCH_SELF_INTERSECTION"] == [approx((30.0, 20.0, 0.0))]
    two = call("sketch.path", d="M0 0 H40 V40 H0 Z M30 10 H70 V30 H30 Z")
    assert two.data["area_mm2"] == approx(2000.0, rel=1e-12)
    hits = sorted(f.at for f in two.findings if f.code == "SKETCH_SELF_INTERSECTION")
    assert hits == [approx((40.0, 10.0, 0.0)), approx((40.0, 30.0, 0.0))]
    assert two.method == "analytic"


def test_curves_are_tess() -> None:
    """Bezier curves are fit-point splines, so the result is method tess within tess_tol_mm per mm of outline: the
    S-curve "M0 0 Q5 10 10 0 T20 0 Z" closed by its chord crosses the chord at (10, 0) and is two lobes of 2/3 x
    (10 x 10 / 2) = 33.333 (a parabolic segment is 2/3 of its control triangle), 66.667 in all; a path of lines and
    circular arcs only stays analytic (negative control)."""
    s = call("sketch.path", d="M0 0 Q5 10 10 0 T20 0 Z")
    assert s.method == "tess" and s.data["loops"] == 2
    assert s.data["area_mm2"] == approx(200 / 3, abs=0.01 * s.data["perimeter_mm"])
    assert [f.at for f in s.findings if f.code == "SKETCH_SELF_INTERSECTION"] == [approx((10.0, 0.0, 0.0))]
    assert call("sketch.path", d="M0 0 A 10 10 0 0 1 20 0 Z").method == "analytic"
