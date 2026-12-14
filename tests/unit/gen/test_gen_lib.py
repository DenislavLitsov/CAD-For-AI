"""Unit tests of lib/gen: bracket profiles and enclosure plans."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.gen import bracket, enclosure
from cad_for_ai.testing import approx


def _shoelace(points: tuple[tuple[float, float], ...]) -> float:
    return 0.5 * sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]))


def test_bracket_profiles_are_counter_clockwise_and_exact() -> None:
    """Each profile is counter-clockwise with area t (a + b - t) (shoelace), one key per edge; the corner gusset is
    the right triangle of legs 0.75 (min(a, b) - t) in the inner corner."""
    for kind in ("L", "T", "corner"):
        p = bracket.plan(kind, 3.0, 30.0, 40.0, 20.0)
        assert _shoelace(p.points) == approx(3.0 * (30 + 40 - 3)) and len(p.keys) == len(p.points)
    corner = bracket.plan("corner", 3.0, 30.0, 40.0, 20.0)
    assert corner.gusset == ((3.0, 3.0), (23.25, 3.0), (3.0, 23.25)) and corner.gusset_y == (8.5, 11.5)
    assert corner.volume_mm3 == approx(4020.0 + 3.0 * 20.25**2 / 2)
    with pytest.raises(CadError):
        bracket.plan("Z", 3.0, 30.0, 40.0, 20.0)


def test_enclosure_plans() -> None:
    """Screw: square corner posts of side tap + 2 w = 6.5 centred 3.25 from both inner walls (their wall round the
    tapped hole is w = 2, and 2 w to the outside), four lip pieces clear of them (each starts 6.5 + clearance from the
    wall); thinnest wall w. Snap: a ring lip and two beads w + 0.5 + 0.2 = 2.7 below the rim (the groove's top a wall
    below it), thinnest wall w - 0.5. Slide: grooves w/2 deep under a w/2 rim, the end cut, outer z = 20 + 2.5 w +
    0.2 = 25.2, only the -x edges rounded, thinnest wall w/2. The min_wall limit is the thinnest wall less 0.025.
    The lid is turned over onto the rim: z -> 24 - z, y -> 34 - y."""
    screw = enclosure.plan((50.0, 30.0, 20.0), 2.0, "screw", 0.2, tap_drill=2.5, corner_r=2.0)
    assert screw.post_size == approx(6.5) and screw.posts[0] == (approx(5.25), approx(5.25))
    assert screw.lip_rects[0][0] == approx(2.0 + 6.5 + 0.2) and screw.lip_h == 4.0
    assert screw.thinnest_wall == 2.0 and screw.min_wall_mm == 1.975 and len(screw.round_edges) == 4
    assert screw.lid_place[1] == (0.0, -1.0, 0.0, 34.0) and screw.lid_place[2] == (0.0, 0.0, -1.0, 24.0)
    snap = enclosure.plan((50.0, 30.0, 20.0), 2.0, "snap", 0.2)
    assert snap.lip_ring is not None and len(snap.beads) == 2 and snap.beads[0][1] == approx(2.7)
    assert snap.thinnest_wall == 1.5 and snap.round_edges == ()
    slide = enclosure.plan((50.0, 30.0, 20.0), 2.0, "slide", 0.2, corner_r=2.0)
    assert slide.outer == (54.0, 34.0, approx(25.2)) and slide.groove_z == (approx(21.8), approx(24.2))
    assert slide.thinnest_wall == 1.0 and slide.end_cut is not None and slide.round_edges == ("-x+y", "-x-y")
    with pytest.raises(CadError):
        enclosure.plan((50.0, 30.0, 20.0), 2.0, "screw", 0.2, tap_drill=None)
