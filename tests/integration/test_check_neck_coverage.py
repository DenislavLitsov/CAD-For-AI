"""Integration (after the merge, with OrcaSlicer): check.fdm's predicted fill of the neck fixture agrees with the
fill WP-gcode measures on WP-slice's real slice (8.11: within 10 % of gcode.coverage, about 0.55)."""

from __future__ import annotations

from typing import Any

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.slicer]


def _orca_missing() -> str | None:
    from cad_for_ai.core.registry import requirement_missing

    try:
        return requirement_missing("tool:orca")
    except Exception as exc:  # noqa: BLE001 - no slicer adapter registered yet
        return str(exc)


def test_predicted_fill_matches_the_slice(ws: Any) -> None:
    """fixture:neck at 2 walls and 15 % infill: check.fdm predicts 0.597; slicing it without zones and measuring the
    neck with gcode.coverage gives the printed fill (about 0.55); the two agree within 10 %."""
    missing = _orca_missing()
    if missing:
        pytest.skip(f"OrcaSlicer not available: {missing}")
    from cad_for_ai.testing import call

    predicted = call("check.fdm", model="fixture:neck").data["predicted_fill_min_ratio"]
    sliced = call("slice.run", model="fixture:neck", zones="none", compare_to="none")
    measured = call("gcode.coverage", toolpath=sliced.models["toolpath"], model="fixture:neck", zones=["neck.wall"])
    fill = measured.data["fill_min_ratio"]
    assert fill == pytest.approx(predicted, rel=0.10)
