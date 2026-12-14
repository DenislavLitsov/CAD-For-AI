"""Unit tests of the report-card plan (lib/intent/card): groups, profile parameters, missing evidence, verdicts."""

from __future__ import annotations

from typing import Any

from cad_for_ai.kernel.asm import Coupling, Joint
from cad_for_ai.kernel.model import Intent
from cad_for_ai.lib.intent.card import Missing, card_verdict, group_verdict, plan_card


class _Model:
    kind = "mesh"

    def __init__(self, intents: tuple[Intent, ...] = ()) -> None:
        self.intents = intents


class _Asm:
    kind = "asm"

    def __init__(self, joints: tuple[Joint, ...]) -> None:
        self.joints = joints
        self.intents = ()


def _ops(plan: Any) -> list[tuple[str, str]]:
    return [(c.group, c.op) for c in plan.calls]


def test_process_groups_and_profiles() -> None:
    """Each process runs its check with the profile under its kind's parameter; check.laser takes the model as
    target; walls run only with a minimum wall and never for sheet or laser."""
    plan = plan_card(model=_Model(), model_ref="m", process="cnc", profile="machine:m1", min_wall_mm=1.0)
    assert _ops(plan) == [
        ("validity", "check.solid"),
        ("process", "check.cnc"),
        ("intent", "check.intent"),
        ("walls", "measure.thickness"),
    ]
    assert plan.calls[1].params == {"model": "m", "machine": "machine:m1"}
    assert plan.calls[3].params == {"model": "m", "limit_mm": 1.0} and plan.calls[3].min_wall_mm == 1.0
    assert plan.missing == []
    laser = plan_card(model=_Model(), model_ref="m", process="laser", profile="cut2d:x", min_wall_mm=1.0)
    assert laser.calls[1].params == {"target": "m", "cut2d": "cut2d:x"}
    assert ("walls", "measure.thickness") not in _ops(laser)


def test_missing_evidence_rows() -> None:
    """FDM without a toolpath misses slice.run; load intents without run_fe miss fe.voxel_static; joint intents
    without an assembly miss asm.create; run_fe without load intents misses model.intent."""
    loads = _Model((Intent("l", "load", ("t",), {"force_n": [0, 0, -1]}),))
    plan = plan_card(model=loads, model_ref="m", process="fdm")
    assert [(m.group, m.op) for m in plan.missing] == [("slice", "slice.run"), ("strength", "fe.voxel_static")]
    joints = _Model((Intent("s", "stop", ("a", "b"), {"joint": "h", "at_deg": 90}),))
    plan = plan_card(model=joints, model_ref="m", process="sla", run_fe=True)
    assert [(m.group, m.op) for m in plan.missing] == [("motion", "asm.create"), ("strength", "model.intent")]
    plan = plan_card(model=loads, model_ref="m", process="fdm", gcode="tp", run_fe=True)
    assert plan.missing == [] and plan.strength is True


def test_motion_slice_and_regressions() -> None:
    """An assembly adds asm.interference and one asm.sweep per ranged revolute or prismatic joint; a toolpath adds
    gcode.twin and gcode.compare with the previous slice; a checks file adds check.regress."""
    joints = (
        Joint("hinge", "revolute", "a", "b", (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), range=(0.0, 90.0)),
        Joint("slide", "prismatic", "a", "c", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), range=(0.0, 5.0)),
        Joint("fixed", "fixed", "a", "d", (0.0, 0.0, 0.0)),
    )
    plan = plan_card(
        model=_Model(),
        model_ref="m",
        process="fdm",
        asm_ref="box@v1",
        asm=_Asm(joints),
        gcode="tp@v2",
        checks_file="checks.cadforai.json",
        last_toolpath="tp@v1",
    )
    ops = _ops(plan)
    assert ("motion", "asm.interference") in ops and ops.count(("motion", "asm.sweep")) == 2
    sweeps = [c.params for c in plan.calls if c.op == "asm.sweep"]
    assert sweeps == [
        {"asm": "box@v1", "joint": "hinge", "range_deg": [0.0, 90.0]},
        {"asm": "box@v1", "joint": "slide", "range_mm": [0.0, 5.0]},
    ]
    assert ("slice", "gcode.compare") in ops and ("regressions", "check.regress") in ops
    assert plan.calls[2].params == {"model": "m", "run_fe": False, "gcode": "tp@v2", "asm": "box@v1"}
    assert plan.missing == []


def test_motion_sweeps_only_independent_coordinates() -> None:
    assembly = _Asm(
        (
            Joint("gear", "revolute", "case", "pinion", (0, 0, 0), range=(0, 90)),
            Joint("rack", "prismatic", "case", "slide", (0, 0, 0), range=(0, 9)),
        )
    )
    assembly.couplings = (Coupling("gear", "rack", 0.1),)
    plan = plan_card(model=_Model(), model_ref="m", process="fdm", asm_ref="machine", asm=assembly)
    assert [c.params["joint"] for c in plan.calls if c.op == "asm.sweep"] == ["gear"]


def test_verdicts() -> None:
    """Group: an op that cannot run here (E_OP_UNKNOWN, E_DEP_MISSING, E_TOOL_MISSING, E_NOT_IMPLEMENTED) is
    incomplete and any other error envelope is error, never a failing design; walls judge min_mm >= min_wall_mm by
    the rule of 4.6 with the op's accuracy: 0.7 vs 0.8 fails, 0.8 passes without an accuracy, and 0.79924 vs 0.8
    with abs_mm 0.001 is near (|margin| 0.00076 <= 0.001), so warn. Else the op's verdict (null = pass).
    Card: fail > incomplete (missing evidence, an incomplete or errored group) > warn > pass."""
    assert group_verdict(False, None, code="E_OP_UNKNOWN") == "incomplete"
    assert group_verdict(False, None, code="E_NOT_IMPLEMENTED") == "incomplete"
    assert group_verdict(False, None, code="E_GEOM_OP_FAILED") == "error"
    assert group_verdict(False, None) == "error"
    assert group_verdict(True, None, min_mm=0.7, min_wall_mm=0.8) == "fail"
    assert group_verdict(True, None, min_mm=0.8, min_wall_mm=0.8) == "pass"
    assert group_verdict(True, None, min_mm=0.79924, min_wall_mm=0.8, accuracy={"abs_mm": 0.001}) == "warn"
    assert group_verdict(True, None, min_mm=0.79924, min_wall_mm=0.8) == "fail"
    assert group_verdict(True, "warn") == "warn" and group_verdict(True, None) == "pass"
    missing = [Missing("slice", "toolpath", "slice.run")]
    assert card_verdict(["pass", "fail"], missing) == "fail"
    assert card_verdict(["pass", "warn"], missing) == "incomplete"
    assert card_verdict(["pass", "incomplete"], []) == "incomplete"
    assert card_verdict(["pass", "error"], []) == "incomplete"
    assert card_verdict(["pass", "error", "fail"], []) == "fail"
    assert card_verdict(["pass", "warn"], []) == "warn"
    assert card_verdict(["pass"], []) == "pass"


def test_assembly_parts_get_part_level_groups() -> None:
    """An assembly model: validity, process and walls run once per part on the part's model; check.intent and the
    motion group run on the assembly itself."""
    asm = _Asm((Joint("hinge", "revolute", "base", "lid", (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), range=(0.0, 90.0)),))
    plan = plan_card(
        model=asm,
        model_ref="box@v1",
        process="fdm",
        min_wall_mm=0.8,
        gcode="tp@v1",
        parts={"base": "base@v2", "lid": "lid@v3"},
    )
    rows = [(c.group, c.op, c.part, c.params.get("model") or c.params.get("asm")) for c in plan.calls]
    assert rows == [
        ("validity", "check.solid", "base", "base@v2"),
        ("validity", "check.solid", "lid", "lid@v3"),
        ("process", "check.fdm", "base", "base@v2"),
        ("process", "check.fdm", "lid", "lid@v3"),
        ("intent", "check.intent", None, "box@v1"),
        ("walls", "measure.thickness", "base", "base@v2"),
        ("walls", "measure.thickness", "lid", "lid@v3"),
        ("motion", "asm.interference", None, "box@v1"),
        ("motion", "asm.sweep", None, "box@v1"),
        ("slice", "gcode.twin", None, "box@v1"),
    ]
