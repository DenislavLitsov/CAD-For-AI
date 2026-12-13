"""Integration (after the merge): check.intent and report.card on a hinge assembly compile to the real ops of the
other packages (asm.create, asm.sweep, asm.interference, measure.clearance, check.solid, check.fdm,
measure.thickness), written against their documented signatures (sections 8.7, 8.9-8.11)."""

from __future__ import annotations

from typing import Any

import pytest

from cad_for_ai.testing import envelope

pytestmark = pytest.mark.integration


def _ok(env: dict[str, Any]) -> dict[str, Any]:
    assert env["ok"], env.get("error")
    return env


def _hinge_assembly() -> str:
    """Two 20 x 10 x 4 leaves 0.5 mm apart along x, joined by a revolute joint on the gap's axis (0..90 deg), with
    a clearance intent over the joint, a stop and a static clearance at home."""
    base = _ok(envelope("model.tag", model="fixture:box:x_mm=20,y_mm=10,z_mm=4", name="leaf", select="all"))
    lid = _ok(envelope("model.tag", model="fixture:box:x_mm=20,y_mm=10,z_mm=4", name="leaf", select="all"))
    asm = _ok(
        envelope(
            "asm.create",
            parts={"base": base["models"]["out"], "lid": lid["models"]["out"]},
            placements={"lid": [[1, 0, 0, 20.5], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]},
            joints=[
                {
                    "name": "hinge",
                    "kind": "revolute",
                    "parent": "base",
                    "child": "lid",
                    "origin_mm": [10.25, 0, 4],
                    "axis": [0, 1, 0],
                    "range_deg": [0, 90],
                }
            ],
        )
    )
    ref = asm["models"]["out"]
    for kind, params in (
        ("clearance", {"min_gap_mm": 0.3, "joint": "hinge", "range_deg": [0, 90]}),
        ("clearance", {"min_gap_mm": 0.3}),
    ):
        ref = _ok(envelope("model.intent", model=ref, kind=kind, targets=["lid", "base"], params=params))["models"][
            "out"
        ]
    return str(ref)


def test_check_intent_compiles_to_real_ops(ws: Any) -> None:
    """Every intent is evaluated by a real op (no error and no unchecked rows): the joint clearance by asm.sweep,
    the home clearance by measure.clearance."""
    asm = _hinge_assembly()
    env = _ok(envelope("check.intent", model=asm, detail="full"))
    table = env["data"]["intents"]
    rows = [dict(zip(table["cols"], r)) for r in table["rows"]]
    ops = {r["intent"]: r["op"] for r in rows}
    assert set(ops.values()) == {"asm.sweep", "measure.clearance"}
    assert all(r["status"] in ("pass", "near", "warn", "fail") for r in rows), rows


def test_report_card_runs_the_real_groups(ws: Any) -> None:
    """report.card on the hinge assembly runs validity, process, intent and motion groups with real ops, and
    names slice.run as the missing evidence of an FDM part without a toolpath."""
    asm = _hinge_assembly()
    env = _ok(envelope("report.card", model=asm, process="fdm", detail="full"))
    groups = {(g, op) for g, op, *_ in env["data"]["groups"]["rows"]}
    assert ("intent", "check.intent") in groups
    assert ("motion", "asm.interference") in groups and ("motion", "asm.sweep") in groups
    assert ["toolpath (gcode)", "slice.run"] in env["data"]["incomplete"]["rows"]
    assert env["verdict"] in ("incomplete", "fail")
