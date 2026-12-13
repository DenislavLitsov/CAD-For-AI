"""Integration (run after merge): a part.draft result read back by WP-measure-b's measure.draft (ARCHITECTURE.md
8.4 "a 1 deg draft on box sides gives measure.draft min 1.000 deg", 8.10)."""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.brep]


def test_one_degree_draft_reads_one_degree(ws: object) -> None:
    """part.draft tilts the four sides of the 10 mm cube by 1 deg about the bottom plane, opening toward pull +z
    (their normals gain +z sin 1 deg); measure.draft with pull +z then finds the smallest draft 1.000 deg on those
    faces, and nothing below the 1 deg limit."""
    from cad_for_ai.api import call

    drafted = call("part.draft", model="fixture:cube:kernel=brep", faces="faces(parallel=z)", angle_deg=1)
    assert drafted.ok, drafted.error
    env = call("measure.draft", model=drafted.models["out"], pull="+z", min_draft_deg=0.5)
    assert env.ok, env.error
    data = env.unwrap().data
    assert data["min_draft_deg"] == pytest.approx(1.0, abs=1e-3)
    assert data["area_below_mm2"] == pytest.approx(0.0, abs=1e-6)
