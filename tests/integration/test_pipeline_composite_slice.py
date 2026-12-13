"""Integration (after the merge): a composite op whose steps call slice.run and gcode.coverage registers through
the op loader and runs end to end (section 7.5); skipped without OrcaSlicer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.testing import envelope

pytestmark = [pytest.mark.integration, pytest.mark.slicer]


def _orca_missing() -> str | None:
    from cad_for_ai.core.registry import requirement_missing

    try:
        return requirement_missing("tool:orca")
    except Exception as exc:  # noqa: BLE001 - no slicer adapter registered yet
        return str(exc)


def test_composite_slice_and_coverage(ws: Any) -> None:
    """x.joint_check.printed slices a part with its solid_zone intent as a zone and measures the printed fill of
    the zone with gcode.coverage; the composite returns fill_min_ratio in [0, 1]."""
    missing = _orca_missing()
    if missing:
        pytest.skip(f"OrcaSlicer not available: {missing}")
    plugins = Path(ws.root) / "cadforai_plugins"
    plugins.mkdir()
    composite = {
        "cadforai": 1,
        "op": {"name": "x.joint_check.printed", "version": "0.1.0", "summary": "Printed fill of a part's solid zone"},
        "inputs": {
            "part": {"type": "ref", "kinds": ["mesh", "brep"], "doc": "the part with a solid_zone intent"},
            "zone": {"type": "str", "doc": "the zone's region (tag or selector)"},
        },
        "steps": {
            "slice": {"op": "slice.run", "with": {"model": "$inputs.part", "zones": "intents"}},
            "beads": {
                "op": "gcode.coverage",
                "with": {"toolpath": "$slice.models.toolpath", "model": "$inputs.part", "zones": ["$inputs.zone"]},
            },
        },
        "returns": {"fill_min_ratio": {"from": "$beads.data.fill_min_ratio", "unit": "ratio"}},
    }
    (plugins / "joint.cadforai.json").write_text(json.dumps(composite), encoding="utf-8")
    from cad_for_ai.plugins.loader import load_plugins

    records = load_plugins(workspace=Path(ws.root))
    assert any(r.name == "x.joint_check.printed" and r.status == "ok" for r in records), records
    part = envelope(
        "model.intent",
        model="fixture:cylinder:r_mm=2.8,h_mm=20",
        kind="solid_zone",
        targets=["all"],
        params={"direction": [0, 0, 1]},
    )
    assert part["ok"], part
    env = envelope("x.joint_check.printed", part=part["models"]["out"], zone="all")
    assert env["ok"], env.get("error")
    assert 0.0 <= env["data"]["fill_min_ratio"] <= 1.0
