"""Unit tests of lib/sketch/svgpath.py: the SVG path tokenizer and every command."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.sketch.profiles import summarise
from cad_for_ai.lib.sketch.svgpath import parse_path
from cad_for_ai.testing import approx


def _area(d: str) -> float:
    return summarise(parse_path(d)).area_mm2


def test_numbers_and_implicit_lines() -> None:
    """Compact SVG numbers ("-.5.5" is -0.5 and 0.5, "1e1" is 10) and the implicit lineto after a moveto: a
    10 x 10 square written "M0,0 10,0 1e1 1e1 0 10z" has area 100."""
    assert _area("M0,0 10,0 1e1 1e1 0 10z") == approx(100.0)
    ents = parse_path("M0 0L-.5.5")
    assert ents[0]["p1"] == [-0.5, 0.5]


def test_relative_commands() -> None:
    """h/v/l relative to the current point: "M5 5 h10 v10 l-10 0 z" is the square 5..15, area 100."""
    ents = parse_path("M5 5 h10 v10 l-10 0 z")
    assert ents[1]["p1"] == [15.0, 15.0] and _area("M5 5 h10 v10 l-10 0 z") == approx(100.0)


def test_arcs() -> None:
    """Arc flags: from (0,0) to (20,0) with r 10 the four flag pairs give the two half circles (large and small
    coincide when the chord is a diameter); radii too small are scaled up (SVG F.6.6): r 1 between points 20 apart
    becomes r 10; flags may be written without separators ("a10 10 0 0110 0" = flags 0 1, end (10, 0)); an
    elliptical arc becomes a spline."""
    up = parse_path("M0 0 A10 10 0 0 0 20 0")[0]
    down = parse_path("M0 0 A10 10 0 0 1 20 0")[0]
    assert up["type"] == down["type"] == "arc" and up["r"] == approx(10.0)
    mids = []
    for a in (up, down):
        m = math.radians((a["a0_deg"] + a["a1_deg"]) / 2)
        mids.append(a["c"][1] + a["r"] * math.sin(m))
    assert sorted(mids) == approx([-10.0, 10.0])
    assert parse_path("M0 0 A1 1 0 0 1 20 0")[0]["r"] == approx(10.0)
    compact = parse_path("M0 0 a10 10 0 0110 0")[0]
    assert compact["type"] == "arc" and compact["r"] == approx(10.0)
    assert parse_path("M0 0 A10 5 0 0 1 20 0")[0]["type"] == "spline"
    full = "M0 0 A5 5 0 0 1 10 0 A5 5 0 0 1 0 0 Z"
    assert _area(full) == approx(25 * math.pi, rel=1e-12)


def test_curves() -> None:
    """Quadratic and smooth curves: Q, T and S continue with reflected control points; a quadratic from (0,0)
    over (5,10) to (10,0) peaks at y 5 (half the control height) and closed by its chord encloses the parabolic
    segment 2/3 x 10 x 5 = 33.333, within the sagitta tolerance (0.01) times the curve's length (< 25)."""
    q = parse_path("M0 0 Q5 10 10 0 Z")
    assert q[0]["type"] == "spline"
    assert _area("M0 0 Q5 10 10 0 Z") == approx(100 / 3, abs=0.01 * 25)
    smooth = parse_path("M0 0 C0 5 5 5 5 0 S10 -5 10 0 T15 0")
    assert [e["type"] for e in smooth] == ["spline", "spline", "line"]  # T after S has no Q control: a line


def test_errors() -> None:
    """Data not starting with M, a missing number and Z followed by numbers are E_PARAM_TYPE with a column."""
    for d, col in (("L1 2", 1), ("M0 0 L5", 8), ("M0 0 Z 4 4", 8)):
        with pytest.raises(CadError) as err:
            parse_path(d)
        assert err.value.code == "E_PARAM_TYPE" and f"column {col}" in err.value.msg, (d, err.value.msg)
    with pytest.raises(CadError):
        parse_path("M0 0 L1 1", scale=0)
