"""Unit tests of intent compilation (lib/intent/compile): the op calls of every built-in kind, FE load cases,
evidence rules, plugin compile functions and running plans."""

from __future__ import annotations

import math
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.model import Intent, Provenance, register_intent_kind
from cad_for_ai.lib.intent.compile import (
    Subject,
    compile_intents,
    lineage_emitters,
    run_plans,
)

_REF = "part@v1"


class _Asm:
    kind = "asm"

    def __init__(self, parts: dict[str, Any]) -> None:
        self.parts = parts
        self.intents = ()


class _Part:
    def __init__(self, source: str) -> None:
        self.source = source


def _subject(**kw: Any) -> Subject:
    base: dict[str, Any] = {"ref": _REF, "model": object(), "model_arg": _REF}
    base.update(kw)
    return Subject(**base)


def _one(intent: Intent, **kw: Any) -> Any:
    (plan,) = compile_intents([intent], _subject(**kw))
    return plan


def test_kinds_compile_to_their_ops() -> None:
    """Section 4.10.1: each kind's op, params and checks."""
    plan = _one(Intent("c1", "clearance", ("a.top", "b.top"), {"min_gap_mm": 0.35}))
    call, checks = plan.steps[0]
    assert call.op == "measure.clearance" and call.params == {"a": "part@v1::a.top", "b": "part@v1::b.top"}
    assert (checks[0].metric, checks[0].cmp, checks[0].limit, checks[0].unit) == ("min_gap_mm", ">=", 0.35, "mm")
    assert plan.near_policy == "fail"  # the clearance kind's default
    plan = _one(Intent("w", "min_wall", ("rib",), {"min_mm": 1.2}))
    assert plan.steps[0][0].op == "measure.thickness"
    assert plan.steps[0][0].params == {"model": _REF, "limit_mm": 1.2, "region": "rib"}
    assert plan.near_policy == "warn"
    plan = _one(Intent("z", "z_gap_layers", ("a", "b"), {"min_layers": 2}))
    assert plan.steps[0][0].params == {"model": _REF, "between": ["a", "b"], "z_gap_layers": 2}
    plan = _one(Intent("f", "fit", ("hole", "shaft"), {"fit": "H7/g6"}))
    assert plan.steps[0][0].op == "fit.check" and [c.metric for c in plan.steps[0][1]] == ["hole_ok", "shaft_ok"]
    plan = _one(Intent("m", "max_mass", ("all",), {"max_g": 5, "material": "material:pla"}))
    assert plan.steps[0][0].params == {"model": _REF, "material": "material:pla"}
    plan = _one(Intent("d", "dimension", ("x",), {"nominal_mm": 10, "plus_mm": 0.1, "minus_mm": 0.2}))
    assert plan.steps[0][0].op == "measure.radius"
    assert [(c.cmp, c.limit) for c in plan.steps[0][1]] == [(">=", pytest.approx(9.8)), ("<=", pytest.approx(10.1))]
    plan = _one(Intent("e", "envelope", ("all",), {"max_size_mm": [10, None, 30]}))
    assert [c.metric for c in plan.steps[0][1]] == ["size_x_mm", "size_z_mm"]
    plan = _one(Intent("r", "min_radius", ("fillet",), {"min_mm": 1}))
    assert plan.steps[0][0].params == {"target": "part@v1::fillet"}
    plan = _one(Intent("dr", "draft", ("walls",), {"min_deg": 1.5, "pull": "+z"}))
    assert plan.steps[0][0].params == {"model": _REF, "min_draft_deg": 1.5, "pull": "+z"}
    plan = _one(Intent("ct", "contact", ("a", "b"), {}))
    assert [c.limit for c in plan.steps[0][1]] == [0.01, 0.0]
    plan = _one(Intent("bf", "bed_face", ("base",), {}))
    assert [s[0].op for s in plan.steps] == ["model.align", "check.fdm"]
    assert plan.steps[1][0].params == {"model": "$prev.out"}


def test_evidence_rules() -> None:
    """Missing evidence leaves a plan unchecked naming the op that supplies it: toolpath kinds -> slice.run, joint
    kinds -> asm.create, load kinds without run_fe -> fe.voxel_static; fixture intents are inputs."""
    zone = Intent("z", "solid_zone", ("neck",), {"direction": [0, 0, 1]})
    seam = Intent("s", "no_seam", ("face1",), {})
    stop = Intent("st", "stop", ("a", "b"), {"joint": "hinge", "at_deg": 90})
    swing = Intent("cl", "clearance", ("a", "b"), {"min_gap_mm": 0.3, "joint": "hinge"})
    load = Intent("ld", "load", ("tip",), {"force_n": [0, 0, -1]})
    fix = Intent("fx", "fixture", ("root",), {})
    plans = {p.intent.id: p for p in compile_intents([zone, seam, stop, swing, load, fix], _subject())}
    assert (plans["z"].status, plans["z"].missing) == ("unchecked", "slice.run")
    assert (plans["s"].status, plans["s"].missing) == ("unchecked", "slice.run")
    assert (plans["st"].status, plans["st"].missing) == ("unchecked", "asm.create")
    assert (plans["cl"].status, plans["cl"].missing) == ("unchecked", "asm.create")
    assert (plans["ld"].status, plans["ld"].missing) == ("unchecked", "fe.voxel_static")
    assert plans["fx"].status == "input"
    with_gcode = {p.intent.id: p for p in compile_intents([zone], _subject(gcode="tp@v1"))}
    assert with_gcode["z"].steps[0][0].params == {
        "toolpath": "tp@v1",
        "model": _REF,
        "zones": ["neck"],
        "load_dir": [0, 0, 1],
    }


def test_assembly_targets_and_joints() -> None:
    """On an assembly a bare part name is <part>/all; joint clearances sweep the joint over the parts' pair; a stop
    checks |first contact - at_deg| <= tol_deg."""
    asm = _Asm({"lid": _Part("lid@v1"), "base": _Part("base@v1")})
    subject = _subject(model=asm, asm_ref=_REF, asm=asm)
    (plan,) = compile_intents([Intent("cl", "clearance", ("lid", "base"), {"min_gap_mm": 0.3})], subject)
    assert plan.steps[0][0].params == {"a": "part@v1::lid/all", "b": "part@v1::base/all"}
    swing = Intent(
        "cl", "clearance", ("lid/knuckle", "base/knuckle"), {"min_gap_mm": 0.3, "joint": "h", "range_deg": [0, 90]}
    )
    (plan,) = compile_intents([swing], subject)
    call = plan.steps[0][0]
    assert call.op == "asm.sweep" and call.params["pairs"] == [["lid", "base"]] and call.params["range_deg"] == [0, 90]
    (plan,) = compile_intents(
        [Intent("st", "stop", ("lid", "base"), {"joint": "h", "at_deg": 90, "tol_deg": 0.5})], subject
    )
    check = plan.steps[0][1][0]
    assert check.value_fn({"data": {"first_contact_deg": 90.3}}) == pytest.approx(0.3)
    assert check.value_fn({"data": {"first_contact_deg": None}}) == math.inf
    (plan,) = compile_intents([Intent("k", "keep_out", ("lid",), {"min_gap_mm": 1})], subject)
    assert [s[0].params["b"] for s in plan.steps] == ["part@v1::base/all"]


def test_fe_load_cases() -> None:
    """One fe.voxel_static call per load case; case-less fixtures hold every case; max_deflection reads the same
    call; with a toolpath the FE runs on the printed beads."""
    intents = [
        Intent("fx", "fixture", ("root",), {}),
        Intent("l1", "load", ("tip",), {"force_n": [0, 0, -10], "case": "a"}),
        Intent("l2", "load", ("tip", "side"), {"pressure_mpa": 0.5, "case": "b"}),
        Intent("d1", "max_deflection", ("tip",), {"max_mm": 0.4, "case": "a"}),
    ]
    plans = {p.intent.id: p for p in compile_intents(intents, _subject(run_fe=True, gcode="tp@v1"))}
    call_a = plans["l1"].steps[0][0]
    assert plans["d1"].steps[0][0] is call_a
    assert call_a.params["fixtures"] == ["root"] and call_a.params["loads"] == [{"at": "tip", "force_n": [0, 0, -10]}]
    assert call_a.params["mode"] == "printed" and call_a.params["toolpath"] == "tp@v1"
    assert plans["l2"].steps[0][0].params["loads"] == [{"at": "tip+side", "pressure_mpa": 0.5}]
    no_fix = {p.intent.id: p for p in compile_intents(intents[1:2], _subject(run_fe=True))}
    assert (no_fix["l1"].status, no_fix["l1"].missing) == ("unchecked", "model.intent")


def test_fe_fixture_dofs() -> None:
    """The DOFs a fixture intent holds reach fe.voxel_static: a roller (dofs z) on two faces goes as one
    {"at": ref, "dofs": "z"} per face; a fixture naming no DOFs, or all three in any order, is the bare ref that
    holds x, y and z (a roller passed as a clamp would stiffen the part)."""
    intents = [
        Intent("fx", "fixture", ("root",), {}),
        Intent("roll", "fixture", ("foot", "heel"), {"dofs": "z"}),
        Intent("all", "fixture", ("wall",), {"dofs": "ZYX"}),
        Intent("l1", "load", ("tip",), {"force_n": [0, 0, -10]}),
    ]
    plans = {p.intent.id: p for p in compile_intents(intents, _subject(run_fe=True))}
    fixtures = plans["l1"].steps[0][0].params["fixtures"]
    assert fixtures == ["root", {"at": "foot", "dofs": "z"}, {"at": "heel", "dofs": "z"}, "wall"]


def test_plugin_kind_and_unknown_kind() -> None:
    """A plugin kind's compile function returns op calls; its checks map metric -> (cmp, limit). An unregistered
    kind is unchecked."""

    def compile_belt(intent: Any, model: Any, ctx: Any) -> list[dict[str, Any]]:
        return [{"op": "x.belt.length", "with": {"d_mm": 20}, "checks": {"length_mm": ("<=", intent.params["max_mm"])}}]

    register_intent_kind("x_belt_span", targets="0", params={"max_mm": "mm"}, doc="a belt span", compile=compile_belt)
    (plan,) = compile_intents([Intent("b", "x_belt_span", (), {"max_mm": 300})], _subject())
    call, checks = plan.steps[0]
    assert call.op == "x.belt.length" and (checks[0].metric, checks[0].limit, checks[0].unit) == (
        "length_mm",
        300,
        "mm",
    )
    (plan,) = compile_intents([Intent("u", "assert", (), {})], _subject())
    assert plan.status == "unchecked"


def test_run_plans_dedupes_calls_and_reports_errors() -> None:
    """Identical calls of several plans run once; an op error makes an error row with a failed check; $prev.out
    passes the previous call's out model; checks get the near band of the call's accuracy."""
    calls: list[tuple[str, dict[str, Any]]] = []

    def fake(op: str, params: dict[str, Any]) -> Result:
        calls.append((op, params))
        if op == "fe.voxel_static":
            return Result(data={"safety_factor": 2.0, "max_disp_mm": 0.3})
        if op == "measure.clearance":
            return Result(data={"min_gap_mm": 0.344, "interference_mm3": 0.0}, accuracy={"abs_mm": 0.01})
        if op == "model.align":
            return Result(models={"out": "aligned@v1"})
        if op == "check.fdm":
            return Result(checks=[])
        raise CadError("E_REF_NOT_FOUND", "nothing", "fix")

    intents = [
        Intent("fx", "fixture", ("root",), {}),
        Intent("l1", "load", ("tip",), {"force_n": [0, 0, -1]}),
        Intent("d1", "max_deflection", ("tip",), {"max_mm": 0.5}),
        Intent("cl", "clearance", ("a", "b"), {"min_gap_mm": 0.35}),
        Intent("w", "min_wall", ("rib",), {"min_mm": 1}),
        Intent("bf", "bed_face", ("base",), {}),
    ]
    rows = {r.intent.id: r for r in run_plans(compile_intents(intents, _subject(run_fe=True)), fake)}
    assert sum(1 for op, _ in calls if op == "fe.voxel_static") == 1
    assert rows["l1"].status == "pass" and rows["d1"].status == "pass" and rows["fx"].status == "input"
    assert rows["cl"].status == "fail" and rows["cl"].checks[0].margin == pytest.approx(-0.006)
    assert rows["w"].status == "error" and rows["w"].value == "E_REF_NOT_FOUND"
    assert rows["w"].checks[0].status == "fail"
    assert ("check.fdm", {"model": "aligned@v1"}) in calls and rows["bf"].status == "pass"


def test_lineage_emitters() -> None:
    """W_NO_INTENTS names the intent emitters in a model's lineage."""

    class M:
        provenance = Provenance(
            op="mesh.boolean@1.0.0", params_hash="", inputs=(), kernels={}, lineage=("print.pip_hinge", "mesh.boolean")
        )

    assert lineage_emitters(M()) == ["print.pip_hinge"]
    assert lineage_emitters(object()) == []


def test_part_level_kinds_run_on_the_part() -> None:
    """On an assembly, kinds measured on a solid run on the part every target lies in (its source ref) with
    part-local selectors; targets in two parts, or a solid-only kind without a part qualifier, stay unchecked;
    max_mass of the whole assembly measures the assembly (measure.mass takes assemblies)."""
    asm = _Asm({"lid": _Part("lid@v1"), "base": _Part("base@v1")})
    subject = _subject(model=asm, asm_ref=_REF, asm=asm, run_fe=True, gcode="tp@v1")
    intents = [
        Intent("w", "min_wall", ("lid/rib",), {"min_mm": 1.2}),
        Intent("m", "max_mass", ("lid/all",), {"max_g": 5}),
        Intent("all_m", "max_mass", ("all",), {"max_g": 50}),
        Intent("z", "z_gap_layers", ("lid/a", "base/b"), {"min_layers": 2}),
        Intent("w2", "min_wall", ("faces(type=plane)",), {"min_mm": 1}),
        Intent("fx", "fixture", ("base/root",), {}),
        Intent("ld", "load", ("base/tip",), {"force_n": [0, 0, -5]}),
        Intent("sz", "solid_zone", ("lid/neck",), {"direction": [0, 0, 1]}),
    ]
    plans = {p.intent.id: p for p in compile_intents(intents, subject)}
    assert plans["w"].steps[0][0].params == {"model": "lid@v1", "limit_mm": 1.2, "region": "rib"}
    assert plans["m"].steps[0][0].params == {"model": "lid@v1"}
    assert plans["all_m"].steps[0][0].params == {"model": _REF}
    assert plans["z"].status == "unchecked" and "different parts" in plans["z"].why
    assert plans["w2"].status == "unchecked" and "qualify" in plans["w2"].why
    fe = plans["ld"].steps[0][0]
    assert (fe.op, fe.params["model"], fe.params["fixtures"]) == ("fe.voxel_static", "base@v1", ["root"])
    assert fe.params["loads"] == [{"at": "tip", "force_n": [0, 0, -5]}]
    zone = plans["sz"].steps[0][0].params
    assert zone["model"] == "lid@v1" and zone["zones"] == ["neck"] and zone["toolpath"] == "tp@v1"


def test_large_clearances_widen_the_search() -> None:
    """measure.clearance reports gaps beyond search_mm (5 mm) as 5 mm, so a 4 mm clearance or keep_out searches
    2 x 4 = 8 mm; a 0.35 mm clearance keeps the default."""
    plan = _one(Intent("c", "clearance", ("a", "b"), {"min_gap_mm": 4.0}))
    assert plan.steps[0][0].params["search_mm"] == pytest.approx(8.0)
    assert "search_mm" not in _one(Intent("c", "clearance", ("a", "b"), {"min_gap_mm": 0.35})).steps[0][0].params
    asm = _Asm({"lid": _Part("lid@v1"), "base": _Part("base@v1")})
    (plan,) = compile_intents(
        [Intent("k", "keep_out", ("lid",), {"min_gap_mm": 3.0})], _subject(model=asm, asm_ref=_REF, asm=asm)
    )
    assert plan.steps[0][0].params["search_mm"] == pytest.approx(6.0)
