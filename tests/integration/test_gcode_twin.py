"""Integration (after the merge): the as-printed twin with other packages' real ops: a live OrcaSlicer slice of a
cube read back and checked by gcode.twin (skipped without OrcaSlicer), check.intent compiling no_seam and
solid_zone intents into the real gcode.seams and gcode.coverage, and report.card's slice group running gcode.twin."""

from __future__ import annotations

from typing import Any

import pytest

from cad_for_ai.kernel.model import Intent
from cad_for_ai.testing import call, fixture_model

pytestmark = pytest.mark.integration


def _orca_missing() -> str | None:
    from cad_for_ai.core.registry import requirement_missing

    try:
        return requirement_missing("tool:orca")
    except Exception as exc:  # noqa: BLE001 - no slicer adapter registered
        return str(exc)


@pytest.mark.slicer
def test_live_cube_slice_twin(ws: Any) -> None:
    """slice.run of a 20 mm cube (100 layers at 0.2 mm) hands gcode.read the plate transform; gcode.twin on its
    toolpath registers it on the cube with no offset and walls w/2 inside (residual <= 0.05 mm), and every
    judged layer extrudes at least 0.95 of the section (100 % infill shells and 15 % sparse core: only the
    solid shells are judged)."""
    missing = _orca_missing()
    if missing:
        pytest.skip(f"OrcaSlicer not available: {missing}")
    sliced = call("slice.run", model="fixture:cube:size_mm=20", compare_to="none")
    assert sliced.data["layers"] == 100
    toolpath = sliced.models["toolpath"]
    twin = call("gcode.twin", toolpath=toolpath, model="fixture:cube:size_mm=20")
    assert twin.data["registration_mm"] == pytest.approx(0.0, abs=0.05)
    assert twin.data["wall_residual_mm"] <= 0.05
    assert twin.data["extruded_vs_model_min_ratio"] is None or twin.data["extruded_vs_model_min_ratio"] >= 0.95


def test_check_intent_compiles_no_seam_to_gcode_seams(ws: Any) -> None:
    """check.intent with a no_seam intent on box.side[+x] and a toolpath whose walls start there: the compiled
    gcode.seams counts 20 seams on that face, so the intent does not pass; seams on side -x pass it."""
    box, _ = fixture_model("box", x_mm=20, y_mm=20, z_mm=4)
    model = box.evolve(intents=(Intent("front", "no_seam", ("box.side[+x]",), {}),))
    bad = call("check.intent", model=model, gcode="fixture:gcode_box:z_mm=4,seam=+x")
    good = call("check.intent", model=model, gcode="fixture:gcode_box:z_mm=4,seam=-x")
    assert bad.data["passed"] == 0 and (bad.data["failed"] + bad.data["near"]) >= 1
    assert good.data["passed"] == 1


def test_check_intent_compiles_solid_zone_to_gcode_coverage(ws: Any) -> None:
    """check.intent with a solid_zone intent (direction +y) on the bar: infill across the load fails
    min_along_ratio 0.7 through the real gcode.coverage; infill along the load passes."""
    bar, _ = fixture_model("box", x_mm=6, y_mm=20, z_mm=4)
    model = bar.evolve(intents=(Intent("bar_zone", "solid_zone", ("bodies()",), {"direction": [0, 1, 0]}),))
    across = call("check.intent", model=model, gcode="fixture:gcode_zone_bar:infill_along=x")
    along = call("check.intent", model=model, gcode="fixture:gcode_zone_bar:infill_along=y")
    assert across.data["passed"] == 0
    assert along.data["passed"] == 1


def test_report_card_slice_group_runs_the_twin(ws: Any) -> None:
    """report.card with gcode= runs gcode.twin in its slice group: the clean box's card has a slice row that is
    not incomplete."""
    card = call("report.card", model="fixture:box:x_mm=20,y_mm=20,z_mm=2", gcode="fixture:gcode_box")
    rows = [dict(zip(card.data["groups"]["cols"], row)) for row in card.data["groups"]["rows"]]
    slice_rows = [r for r in rows if r.get("op") == "gcode.twin"]
    assert slice_rows and slice_rows[0]["verdict"] in ("pass", "warn")
