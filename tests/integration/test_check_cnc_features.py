"""Integration (after the merge): check.cnc finds holes through WP-measure-b's real measure.features (8.11, 8.10:
"a plate with 4 x d5 through holes gives 4 holes of d 5.000")."""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.brep]


def test_cnc_reads_the_holes_of_a_plate(ws: object) -> None:
    """fixture:plate_holes (B-rep): 4 through holes d 5 in a 5 mm plate. measure.features finds them; d 5 is a jobber
    drill and 5 / 5 = 1 x d deep: deep_holes 0, nonstandard_drills 0. With d 5.05 (no jobber size, no listed
    drill) all 4 are nonstandard: CNC_DRILL_SIZE x 4, check warn."""
    from cad_for_ai.testing import call

    ok = call("check.cnc", model="fixture:plate_holes:kernel=brep")
    assert ok.data["deep_holes"] == 0 and ok.data["nonstandard_drills"] == 0
    odd = call("check.cnc", model="fixture:plate_holes:kernel=brep,d_mm=5.05")
    assert odd.data["nonstandard_drills"] == 4
    assert len([f for f in odd.findings if f.code == "CNC_DRILL_SIZE"]) == 4
    assert next(c for c in odd.checks if c.id == "cnc.nonstandard_drills").status == "warn"
