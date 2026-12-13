"""Integration (run after merge): part.hole and part.thread through the real WP-std ops (ARCHITECTURE.md 8.4, 8.8).
std.hole_spec gives ISO 273 clearance holes and ISO 2306-style tap drills; std.thread gives ISO 261/724 diameters
and pitches; WP-part's acceptance tests stub both."""

from __future__ import annotations

import math

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.brep]


def test_m6_medium_clearance_hole(ws: object) -> None:
    """part.hole spec="M6" fit="medium" drills the ISO 273 medium clearance 6.600 through the 8 mm plate of
    fixture:part_plate: volume removed = pi 3.3^2 x 8 = 273.699."""
    from cad_for_ai.api import call

    env = call(
        "part.hole",
        model="fixture:part_plate",
        face="plate.end",
        at_mm=[[0, 0]],
        spec="M6",
        fit="medium",
        feature="hole",
    )
    assert env.ok, env.error
    data = env.unwrap().data
    assert data["diameter_mm"] == pytest.approx(6.6, abs=1e-9)
    assert data["volume_removed_mm3"] == pytest.approx(math.pi * 3.3**2 * 8, rel=1e-6)
    assert "hole.wall[0]" in env.model().names.names()


def test_m6_tapped_hole_and_cosmetic_thread(ws: object) -> None:
    """A tapped M6 hole drills the tap drill d - P = 5.0 (ISO 724 coarse pitch 1); part.thread M6x1 on its wall
    reads d 6 and pitch 1 from std.thread and keeps the wall's name."""
    from cad_for_ai.api import call

    hole = call(
        "part.hole",
        model="fixture:part_plate",
        face="plate.end",
        at_mm=[[0, 0]],
        spec="M6",
        kind="tapped",
        feature="hole",
    )
    assert hole.ok, hole.error
    assert hole.unwrap().data["diameter_mm"] == pytest.approx(5.0, abs=1e-9)
    thread = call("part.thread", model=hole.models["out"], face="hole.wall[0]", spec="M6x1", feature="thr")
    assert thread.ok, thread.error
    data = thread.unwrap().data
    assert (data["d_mm"], data["pitch_mm"]) == (pytest.approx(6.0), pytest.approx(1.0))
    assert "hole.wall[0]" in thread.model().names.names()
