"""Acceptance tests of report.regress (section 8.15): stored result + assertions -> a case check.regress re-runs."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope


def _tag_result() -> str:
    env = envelope("model.tag", model="fixture:cube", name="lid", select="faces(normal=+z)")
    assert env["ok"]
    return str(env["id"])


def test_writes_a_case_that_check_regress_reruns(ws: Any) -> None:
    """The case holds the result's op (model.tag) and params, the assertions and near_policy fail; check.regress
    re-runs it: matched == 1 passes."""
    rid = _tag_result()
    res = call("report.regress", from_result=rid, asserts=["matched == 1"], title="a cube's top is one face")
    assert res.data["id"] == "R-0001" and res.data["file"] == "checks.cadforai.json"
    assert res.data["cases"] == 1 and res.data["holds"] is True
    doc = json.loads((Path(ws.root) / "checks.cadforai.json").read_text(encoding="utf-8"))
    (case,) = doc["cases"]
    assert case["op"] == "model.tag" and case["near_policy"] == "fail"
    assert case["with"]["model"] == "fixture:cube" and case["with"]["select"] == "faces(normal=+z)"
    verify = call("check.regress")
    assert verify.data["cases"]["rows"][0][:2] == ["R-0001", "pass"] and verify.verdict == "pass"


def test_ids_append_and_near_policy_default(ws: Any) -> None:
    """A second case appends R-0002 to the same file; source and near_policy warn are kept; an assertion that does
    not hold yet is written with holds false."""
    rid = _tag_result()
    call("report.regress", from_result=rid, asserts=["matched == 1"], title="first")
    res = call(
        "report.regress",
        from_result=rid,
        asserts=["matched >= 2"],
        title="second",
        source="review finding",
        near_policy="warn",
    )
    assert res.data["id"] == "R-0002" and res.data["cases"] == 2 and res.data["holds"] is False
    doc = json.loads((Path(ws.root) / "checks.cadforai.json").read_text(encoding="utf-8"))
    assert [c["id"] for c in doc["cases"]] == ["R-0001", "R-0002"]
    assert doc["cases"][1]["source"] == "review finding" and doc["cases"][1]["near_policy"] == "warn"


def test_errors(ws: Any) -> None:
    """An unknown result is E_REF_NOT_FOUND, a broken assertion E_EXPR_INVALID, no assertion E_PARAM_RANGE."""
    with pytest.raises(CadError) as info:
        call("report.regress", from_result="r:00000000", asserts=["ok"], title="x")
    assert info.value.code == "E_REF_NOT_FOUND"
    rid = _tag_result()
    with pytest.raises(CadError) as info:
        call("report.regress", from_result=rid, asserts=["matched =="], title="x")
    assert info.value.code == "E_EXPR_INVALID"
    with pytest.raises(CadError) as info:
        call("report.regress", from_result=rid, asserts=[], title="x")
    assert info.value.code == "E_PARAM_RANGE"
