"""Integration (after the merge, with OrcaSlicer): check.fdm's predicted fill of the neck fixture agrees with the
fill WP-gcode measures on WP-slice's real slice with sparse infill (8.11: within 10 %)."""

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


def test_predicted_fill_matches_the_slice(ws: Any, neck_volume: str, sparse_core: dict[str, str]) -> None:
    """fixture:neck at 2 walls and 15 % infill: check.fdm predicts 0.597; slicing it without zones and measuring the
    neck with gcode.coverage gives the printed fill. The two agree within 10 %."""
    missing = _orca_missing()
    if missing:
        pytest.skip(f"OrcaSlicer not available: {missing}")
    from cad_for_ai.testing import call

    predicted = call("check.fdm", model="fixture:neck").data["predicted_fill_min_ratio"]
    sliced = call("slice.run", model="fixture:neck", zones="none", compare_to="none", overrides=sparse_core)
    measured = call("gcode.coverage", toolpath=sliced.models["toolpath"], model="fixture:neck", zones=[neck_volume])
    assert measured.data["zones"]["rows"][0][-1] == 30  # 6 mm at 0.2 mm per layer
    fill = measured.data["fill_min_ratio"]
    assert fill == pytest.approx(predicted, rel=0.10)

    # Also exercise the actual preset. Its small-area rule fills the core even without a modifier.
    default = call("slice.run", model="fixture:neck", zones="none", compare_to="none")
    solid = call("gcode.coverage", toolpath=default.models["toolpath"], model="fixture:neck", zones=[neck_volume])
    assert solid.data["fill_min_ratio"] >= 0.9
