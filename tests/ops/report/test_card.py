"""Acceptance tests of report.card (section 8.15) with every check op stubbed."""

from __future__ import annotations

import threading
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.result import Check
from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
from cad_for_ai.kernel.model import Intent
from cad_for_ai.testing import call, envelope, fixture_model, stub_op

_PASS = {
    "check.solid": {"valid": True},
    "check.fdm": {"islands": 0},
    "check.intent": {"passed": 1, "failed": 0, "near": 0, "unchecked": 0},
    "measure.thickness": {"min_mm": 2.0},
    "asm.interference": {"min_gap_mm": 0.5},
    "asm.sweep": {"min_gap_mm": 0.4},
    "gcode.twin": {"registration_mm": 0.01},
    "check.regress": {"failed": 0},
}


def _stubs(stack: ExitStack, **overrides: Any) -> dict[str, list[dict[str, Any]]]:
    calls = {}
    for name, data in _PASS.items():
        kwargs = overrides.get(name, {"returns": data})
        calls[name] = stack.enter_context(stub_op(name, **kwargs))
    return calls


def _groups(res: Any) -> list[list[Any]]:
    return [r[:3] for r in res.data["groups"]["rows"]]


def test_fdm_without_gcode_lists_slice_run(ws: Any) -> None:
    """process fdm without gcode: validity, process, intent and walls run (min wall 0.8 mm of the generic FDM
    printer); the card lists slice.run as missing evidence and its verdict is incomplete."""
    with ExitStack() as stack:
        calls = _stubs(stack)
        res = call("report.card", model="fixture:cube", process="fdm")
    assert _groups(res) == [
        ["validity", "check.solid", "pass"],
        ["process", "check.fdm", "pass"],
        ["intent", "check.intent", "pass"],
        ["walls", "measure.thickness", "pass"],
    ]
    assert res.data["incomplete"] == {"cols": ["missing", "op"], "rows": [["toolpath (gcode)", "slice.run"]]}
    assert res.verdict == "incomplete" and res.data["checks_run"] == 4
    assert calls["measure.thickness"][0]["limit_mm"] == pytest.approx(0.8)
    assert (
        calls["check.intent"][0] == {"model": "fixture:cube", "run_fe": False}
        or calls["check.intent"][0]["run_fe"] is False
    )


def test_a_passing_card_shows_what_it_rests_on(ws: Any) -> None:
    """Every group was judged and holds, and nothing is missing."""
    held = {name: {"returns": data, "checks": [Check("x.problems", 0, 0)]} for name, data in _PASS.items()}
    with ExitStack() as stack:
        _stubs(stack, **held)
        reply = envelope("report.card", model="fixture:cube", process="fdm", gcode="fixture:gcode_box")
    groups = len(reply["data"]["groups"]["rows"])
    assert reply["verdict"] == "pass" and groups == 5
    assert reply["checks"]["rows"][0][:4] == ["card.groups_passed", "pass", groups, groups]


def test_failing_check_fdm_fails_the_card(ws: Any) -> None:
    """A stubbed check.fdm whose islands check fails (2 > 0) fails its group and the card (fail beats incomplete);
    the repaired check passes and the card is back to incomplete (slice.run still missing)."""
    failing = {"returns": {"islands": 2}, "checks": [Check("fdm.islands", 2, 0, "<=")]}
    with ExitStack() as stack:
        _stubs(stack, **{"check.fdm": failing})
        res = call("report.card", model="fixture:cube", process="fdm")
    assert ["process", "check.fdm", "fail"] in _groups(res) and res.verdict == "fail"
    with ExitStack() as stack:
        _stubs(stack, **{"check.fdm": {"returns": {"islands": 0}, "checks": [Check("fdm.islands", 0, 0, "<=")]}})
        assert call("report.card", model="fixture:cube", process="fdm").verdict == "incomplete"


def test_groups_run_in_parallel(monkeypatch: pytest.MonkeyPatch) -> None:
    """With two workers (CADFORAI_MAX_WORKERS=2) at least two group calls of 0.3 s overlap in time."""
    monkeypatch.delenv("CADFORAI_WORKERS", raising=False)
    spans: list[tuple[float, float]] = []
    lock = threading.Lock()

    def slow(data: dict[str, Any]) -> Any:
        def fn(**params: Any) -> dict[str, Any]:
            t0 = time.perf_counter()
            time.sleep(0.3)
            with lock:
                spans.append((t0, time.perf_counter()))
            return data

        return fn

    with ExitStack() as stack:
        _stubs(stack, **{name: {"fn": slow(data)} for name, data in _PASS.items()})
        res = call("report.card", model="fixture:cube", process="fdm")
    assert len(spans) == 4
    spans.sort()
    assert any(spans[i + 1][0] < spans[i][1] for i in range(len(spans) - 1)), spans
    assert res.verdict == "incomplete"


def test_motion_slice_strength_and_regressions(ws: Any) -> None:
    """An assembly with a revolute joint (range 0..90 deg) adds asm.interference and asm.sweep; a toolpath adds
    gcode.twin (no slice.run row); load intents without run_fe add a missing fe.voxel_static row; a checks file
    adds check.regress. Without an assembly, joint intents name asm.create; run_fe without load intents names
    model.intent."""
    cube, _ = fixture_model("cube")
    h = ws.save(cube, "lid", op="test", result=None).hash
    parts = {"base": PartRef(h, "lid@v1"), "lid": PartRef(h, "lid@v1")}
    joint = Joint("hinge", "revolute", "base", "lid", (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), range=(0.0, 90.0))
    asm_ref = str(ws.save(AsmModel(parts=parts, joints=(joint,)), "box", op="test", result=None))
    loaded = cube.evolve(intents=(Intent("push", "load", ("cube.top",), {"force_n": [0, 0, -5]}),))
    model_ref = str(ws.save(loaded, "part", op="test", result=None))
    (Path(ws.root) / "checks.cadforai.json").write_text('{"cadforai": 1, "cases": []}', encoding="utf-8")
    with ExitStack() as stack:
        calls = _stubs(stack)
        res = call("report.card", model=model_ref, asm=asm_ref, gcode="fixture:cube", process="fdm")
    groups = {(g, op) for g, op, _ in _groups(res)}
    assert {("motion", "asm.interference"), ("motion", "asm.sweep"), ("slice", "gcode.twin")} <= groups
    assert ("regressions", "check.regress") in groups
    assert calls["asm.sweep"][0]["joint"] == "hinge" and list(calls["asm.sweep"][0]["range_deg"]) == [0.0, 90.0]
    assert res.data["incomplete"]["rows"] == [["FE evidence for the load intents", "fe.voxel_static"]]
    jointed = cube.evolve(
        intents=(Intent("swing", "stop", ("cube.top", "cube.bottom"), {"joint": "hinge", "at_deg": 90}),)
    )
    jointed_ref = str(ws.save(jointed, "swinging", op="test", result=None))
    with ExitStack() as stack:
        _stubs(stack)
        res = call("report.card", model=jointed_ref, gcode="fixture:cube", run_fe=True)
    missing = {tuple(r) for r in res.data["incomplete"]["rows"]}
    assert ("assembly for the joint intents", "asm.create") in missing
    assert ("load and fixture intents for FE", "model.intent") in missing


def test_assembly_model_checks_each_part(ws: Any) -> None:
    """report.card on an assembly: check.solid, check.fdm and measure.thickness run on each part's own model (a
    mesh, not the assembly), rows say which part; check.intent and asm.interference get the assembly."""
    cube, _ = fixture_model("cube")
    box, _ = fixture_model("box")
    base = ws.save(cube, "base", op="test", result=None)
    lid = ws.save(box, "lid", op="test", result=None)
    parts = {"base": PartRef(base.hash, str(base)), "lid": PartRef(lid.hash, str(lid))}
    asm_ref = str(ws.save(AsmModel(parts=parts), "pair", op="test", result=None))
    with ExitStack() as stack:
        calls = _stubs(stack)
        res = call("report.card", model=asm_ref, process="fdm")
    assert sorted(c["model"] for c in calls["check.solid"]) == ["base@v1", "lid@v1"]
    assert sorted(c["model"] for c in calls["check.fdm"]) == ["base@v1", "lid@v1"]
    assert sorted(c["model"] for c in calls["measure.thickness"]) == ["base@v1", "lid@v1"]
    assert calls["check.intent"][0]["model"] == asm_ref and calls["asm.interference"][0]["asm"] == asm_ref
    validity = [r for r in res.data["groups"]["rows"] if r[0] == "validity"]
    assert [r[3].split(":", 1)[0] for r in validity] == ["base", "lid"]
    assert res.data["checks_run"] == 8 and res.verdict == "incomplete"


def test_a_warning_that_its_check_resolved_is_not_repeated(ws: Any) -> None:
    """check.solid reports open edges of its input and says that they no longer matter: the card repeats the same code
    only for the group where it is still true."""
    from cad_for_ai.kernel import guards

    def solid(**params: Any) -> Any:
        guards.warn("W_NOT_SOLID", "3 open edges", resolved="closed before the check")
        return {"valid": True}

    def walls(**params: Any) -> Any:
        guards.warn("W_NOT_SOLID", "3 open edges")
        return {"min_mm": 2.0}

    with ExitStack() as stack:
        _stubs(stack, **{"check.solid": {"fn": solid}, "measure.thickness": {"fn": walls}})
        env = envelope("report.card", detail="full", model="fixture:cube", process="fdm")
    assert [w["msg"] for w in env["warn"] if w["code"] == "W_NOT_SOLID"] == ["walls: 3 open edges"]


def test_missing_op(ws: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """A process check op that is not installed here (E_OP_UNKNOWN, found by the serial lookup before the groups
    fan out) makes its group incomplete with a row naming that op, never fail; a group whose op errors
    (check.solid raising E_GEOM_OP_FAILED) is error, which leaves the card incomplete; the real check.intent on a
    model without intents is incomplete, the card names model.intent and repeats its W_NO_INTENTS warning."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.lib.intent import card as card_lib

    monkeypatch.setitem(card_lib.PROCESS_CHECKS, "fdm", ("x.cardtest.absent", "printer", "model"))

    def broken(**params: Any) -> Any:
        raise CadError("E_GEOM_OP_FAILED", "the solid check failed", "repair the mesh")

    with ExitStack() as stack:
        stack.enter_context(stub_op("check.solid", fn=broken))
        stack.enter_context(stub_op("measure.thickness", returns={"min_mm": 2.0}))
        env = envelope("report.card", detail="full", model="fixture:cube", process="fdm")
    groups = {r[0]: r for r in env["data"]["groups"]["rows"]}
    assert groups["process"][1:3] == ["x.cardtest.absent", "incomplete"]
    assert groups["validity"][2] == "error" and groups["validity"][3].startswith("E_GEOM_OP_FAILED")
    assert groups["intent"][2] == "incomplete"
    missing = {tuple(r) for r in env["data"]["incomplete"]["rows"]}
    assert ("process check (E_OP_UNKNOWN)", "x.cardtest.absent") in missing
    assert ("design intents of the model", "model.intent") in missing
    assert env["verdict"] == "incomplete" and env["data"]["checks_run"] == 3
    assert "W_NO_INTENTS" in [w["code"] for w in env["warn"]]


def test_walls_near(ws: Any) -> None:
    """The walls group applies the near band of 4.6: a 72-gon tube wall of 0.8 mm measures (R - r) cos(pi/72) =
    0.8 x 0.999048 = 0.79924 mm with accuracy abs_mm 0.001; |margin| 0.00076 <= 0.001 is near (warn), not fail.
    A wall of 0.79 mm (|margin| 0.01 > 0.001) fails."""
    from cad_for_ai.core.result import Result

    def thickness(value: float) -> Any:
        return lambda **params: Result(data={"min_mm": value}, accuracy={"abs_mm": 0.001})

    for value, expected, verdict in ((0.79924, "warn", "incomplete"), (0.79, "fail", "fail")):
        with ExitStack() as stack:
            _stubs(stack, **{"measure.thickness": {"fn": thickness(value)}})
            res = call("report.card", model="fixture:cube", process="fdm")
        assert ["walls", "measure.thickness", expected] in _groups(res), value
        assert res.verdict == verdict
