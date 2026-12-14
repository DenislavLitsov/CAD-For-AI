"""Integration (after the merge): check.molding reads draft from WP-measure-b's real measure.draft (8.11)."""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.integration]


def test_box_and_drafted_box(ws: object) -> None:
    """fixture:box 10 x 20 x 30 has vertical sides: area_below_draft = 2 (10 + 20) 30 = 1800 mm2. fixture:draft_box
    drafted 1 deg passes a 1 deg rule (0) and fails a 1.5 deg rule (its four drafted sides, side_area_mm2)."""
    from cad_for_ai.testing import call, fixture_model

    box = call("check.molding", model="fixture:box")
    assert box.data["area_below_draft_mm2"] == pytest.approx(1800.0, rel=1e-6)
    model, exact = fixture_model("draft_box", draft_deg=1.0)
    ok = call("check.molding", model=model, min_draft_deg=1.0)
    assert ok.data["area_below_draft_mm2"] == pytest.approx(0.0, abs=1e-6)
    assert next(c for c in ok.checks if c.id == "mold.area_below_draft_mm2").status == "pass"
    bad = call("check.molding", model=model, min_draft_deg=1.5)
    assert bad.data["area_below_draft_mm2"] == pytest.approx(exact["side_area_mm2"], rel=1e-6)
    assert next(c for c in bad.checks if c.id == "mold.area_below_draft_mm2").status == "fail"
