"""Integration (after the merge): WP-check's rule packs run through WP-pipeline's real check.rules (section 7.5) pass
clean parts: zero-limit areas are written round(x, 2) == 0, so an exact 0 is not "near" its 0 limit."""

from __future__ import annotations

import pytest

pytestmark = [pytest.mark.integration]


@pytest.mark.parametrize(
    ("pack", "model"),
    [
        ("fdm.basic", "fixture:cube"),
        ("molding.basic", "fixture:draft_box"),
        ("cnc.shop_basic", "fixture:pocket_block:depth_mm=30,corner_r_mm=2.5"),
    ],
)
def test_clean_part_passes_its_pack(ws: object, pack: str, model: str) -> None:
    """The 10 mm cube (FDM), the 1 deg drafted box (moulding, the real measure.draft: nothing under 1 deg) and the
    30 deep pocket with r 2.5 corners (CNC, the real measure.features: no holes) pass every rule: verdict pass,
    0 failed, no rule near."""
    from cad_for_ai.testing import call

    res = call("check.rules", model=model, pack=pack)
    rows = res.data["rules"]["rows"]
    assert res.data["failed"] == 0 and {row[1] for row in rows} == {"pass"}, rows
