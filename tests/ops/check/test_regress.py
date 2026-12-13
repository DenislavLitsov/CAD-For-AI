"""Acceptance tests of check.regress (section 8.15): regression files of a workspace re-run."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.testing import call, envelope, fixture_model, stub_op


def _write(ws: Any, cases: list[dict[str, Any]], name: str = "checks.cadforai.json") -> None:
    (Path(ws.root) / name).write_text(json.dumps({"cadforai": 1, "cases": cases}), encoding="utf-8")


def _tag_case(cid: str, asserts: list[str]) -> dict[str, Any]:
    return {
        "id": cid,
        "title": "the top of a cube is one face",
        "op": "model.tag",
        "with": {"model": "fixture:cube", "name": "lid", "select": "faces(normal=+z)"},
        "assert": asserts,
    }


def test_cases_pass_and_fail(ws: Any) -> None:
    """A cube's top is one face (matched == 1 passes, matched == 2 fails): 2 cases, 1 failed, verdict fail."""
    _write(ws, [_tag_case("R-0001", ["matched == 1"]), _tag_case("R-0002", ["matched == 2", "ok"])])
    res = call("check.regress")
    rows = {r[0]: r for r in res.data["cases"]["rows"]}
    assert rows["R-0001"][1] == "pass" and rows["R-0002"][1] == "fail" and rows["R-0002"][2:] == [1, 2]
    assert res.data["failed"] == 1 and res.verdict == "fail"
    assert {c.id for c in res.checks} == {"regress.R-0001", "regress.R-0002[0]", "regress.R-0002[1]"}


def test_near_policy_defaults_to_fail(ws: Any) -> None:
    """A gap of 0.344 against min 0.35 with accuracy 0.01 (margin -0.006, inside the band): the default near_policy
    fail fails the case; near_policy warn makes it near (verdict warn)."""

    def gap(**params: Any) -> Result:
        return Result(data={"min_gap_mm": 0.344}, accuracy={"abs_mm": 0.01})

    base = {"title": "printed gap", "op": "x.regtest.gap", "with": {}, "assert": ["min_gap_mm >= 0.35"]}
    _write(ws, [dict(base, id="strict"), dict(base, id="lenient", near_policy="warn")])
    with stub_op("x.regtest.gap", fn=gap):
        res = call("check.regress")
        strict = call("check.regress", ids=["strict"])
        lenient = call("check.regress", ids=["lenient"])
    rows = {r[0]: r for r in res.data["cases"]["rows"]}
    assert rows["strict"][1] == "fail" and rows["lenient"][1] == "near"
    assert strict.verdict == "fail" and lenient.verdict == "warn"
    assert res.summary == "FAIL 2 cases: 0 pass, 1 near, 1 fail (strict)"  # near is never counted as pass
    (check,) = strict.checks
    assert check.margin == pytest.approx(-0.006) and check.tol == pytest.approx(0.01)


def test_error_envelope_cases_and_ids(ws: Any) -> None:
    """A case may assert on an error envelope (ok == False, error.code); ids select cases; an unknown id is
    E_PARAM_RANGE; a malformed file is E_SCHEMA_INVALID."""
    err_case = {
        "id": "R-0003",
        "title": "a selector matching nothing names it",
        "op": "model.tag",
        "with": {"model": "fixture:cube", "name": "holes", "select": "faces(type=cyl)"},
        "assert": ["ok == False", "error.code == 'E_REF_NOT_FOUND'"],
    }
    _write(ws, [_tag_case("R-0001", ["matched == 1"]), err_case])
    res = call("check.regress", ids=["R-0003"])
    assert [r[:2] for r in res.data["cases"]["rows"]] == [["R-0003", "pass"]] and res.verdict == "pass"
    with pytest.raises(CadError) as info:
        call("check.regress", ids=["R-0009"])
    assert info.value.code == "E_PARAM_RANGE"
    (Path(ws.root) / "bad.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": [{"id": "x"}]}), "utf-8")
    with pytest.raises(CadError) as info:
        call("check.regress", file="bad.cadforai.json")
    assert info.value.code == "E_SCHEMA_INVALID"


def test_missing_default_file_is_empty(ws: Any) -> None:
    """Without checks.cadforai.json there is nothing to verify (0 cases, no verdict); a named file that does not
    exist is E_REF_NOT_FOUND."""
    res = call("check.regress")
    assert res.data["cases"]["rows"] == [] and res.data["failed"] == 0 and res.verdict is None
    with pytest.raises(CadError) as info:
        call("check.regress", file="other.cadforai.json")
    assert info.value.code == "E_REF_NOT_FOUND"


def test_r_pipe_0001_strength_versus_fit(ws: Any) -> None:
    """Regression R-pipe-0001 (appendix A: fit and motion passed while strength failed): the case file runs through
    check.regress with measure.clearance stubbed (gap 0.5 >= 0.35 passes); the load intent has no FE evidence, so
    check.intent is incomplete, the pipeline's verdict is incomplete and the case passes; were the clearance to
    fail (0.2), the step's assertions fail and so does the case."""
    source = Path(__file__).resolve().parents[2] / "regression" / "cases" / "R-pipe-0001.json"
    (Path(ws.root) / "checks.cadforai.json").write_bytes(source.read_bytes())
    with stub_op("measure.clearance", returns={"min_gap_mm": 0.5, "interference_mm3": 0.0}) as gaps:
        res = call("check.regress")
    assert res.data["cases"]["rows"][0][:2] == ["R-pipe-0001", "pass"] and res.verdict == "pass"
    assert len(gaps) == 1
    with stub_op("measure.clearance", returns={"min_gap_mm": 0.2, "interference_mm3": 0.0}):
        res = call("check.regress", ids=["R-pipe-0001"])
    assert res.data["cases"]["rows"][0][1] == "fail"


def test_reverify_after_the_model_changed(ws: Any) -> None:
    """check.regress (cadforai verify) re-runs its cases every time: its own cache key cannot see the models its
    cases read (section 4.12). The case tags the top of workspace model "part": a cube has one top face
    (matched == 1 passes); after "part" is saved as two_boxes (two top faces, box_a.top and box_b.top) the same
    verify fails, never a cached pass (each case's own call is cached by its own key, which pins part@vN)."""
    cube, _ = fixture_model("cube")
    pair, _ = fixture_model("two_boxes")
    ws.save(cube, "part", op="test", result=None)
    case = dict(
        _tag_case("R-0001", ["matched == 1"]),
        **{"with": {"model": "part", "name": "lid", "select": "faces(normal=+z)"}},
    )
    _write(ws, [case])
    first = envelope("check.regress", detail="full")
    ws.save(pair, "part", op="test", result=None)
    second = envelope("check.regress", detail="full")
    assert first["verdict"] == "pass" and second["verdict"] == "fail"
    assert second["data"]["cases"]["rows"][0][:3] == ["R-0001", "fail", 2]
    assert not second["meta"].get("cached")
    from cad_for_ai.core.registry import active

    assert active().get("check.regress").cacheable is False
