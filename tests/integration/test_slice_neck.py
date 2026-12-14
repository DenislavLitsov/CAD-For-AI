"""Integration (after the merge, live OrcaSlicer 2.4.2): the hollow-neck lesson end to end (appendix A). A 5.6 mm
round neck with a solid_zone intent sliced with zones="intents" is printed solid (gcode.coverage fill >= 0.9);
without the zone it is a two-wall shell around sparse infill when automatic solid fill is off."""

from __future__ import annotations

from typing import Any

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.slicer]


def _need_orca() -> None:
    from cad_for_ai.core.registry import requirement_missing

    try:
        missing = requirement_missing("tool:orca")
    except Exception as exc:  # noqa: BLE001 - the adapter is not registered in this tree
        missing = str(exc)
    if missing:
        pytest.skip(f"OrcaSlicer not available: {missing}")


def test_solid_zone_fills_the_neck(ws: Any, neck_volume: str, sparse_core: dict[str, str]) -> None:
    """fixture:neck (d 5.6 mm, 64-gon) with a solid_zone intent on neck.wall: print.zones makes the modifier part,
    slice.run passes it to the slicer as 100 % infill, and gcode.coverage measures fill >= 0.9 in the zone; the same
    neck without zones measures around 0.6 (two walls of 0.42 + 0.45 mm and 15 % infill: check.fdm predicts
    0.597)."""
    _need_orca()
    from cad_for_ai.testing import call, envelope

    tagged = envelope(
        "model.intent",
        model="fixture:neck",
        kind="solid_zone",
        targets=["neck.wall"],
        params={"direction": [0, 0, 1]},
        id="neck_solid",
    )
    part = tagged["models"]["out"]
    zoned = call("slice.run", model=part, zones="intents", compare_to="none", overrides=sparse_core)
    covered = call("gcode.coverage", toolpath=zoned.models["toolpath"], model=part, zones="intents")
    assert covered.data["fill_min_ratio"] >= 0.9
    plain = call("slice.run", model=part, zones="none", compare_to="none", overrides=sparse_core)
    for result, low, high in ((plain, 0.40, 0.70), (zoned, 0.90, 1.0)):
        neck = call("gcode.coverage", toolpath=result.models["toolpath"], model=part, zones=[neck_volume])
        assert neck.data["zones"]["rows"][0][-1] == 30
        assert low <= neck.data["fill_min_ratio"] <= high
