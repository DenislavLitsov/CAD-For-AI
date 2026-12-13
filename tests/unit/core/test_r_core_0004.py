"""Regression R-core-0004 (appendix A: a missing optional dependency crashed ray casts): an op importing a missing
optional module gives E_DEP_MISSING naming it, never a crash. Runs the case file with the regression-file format
of section 8.15 against the core's fake op (cad_for_ai.testing.fake_ops, activated by the runner hook
cad_for_ai.testing.case_context) and evaluates its assertions with the expression language of section 4.14."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.execute import execute
from cad_for_ai.core.expr import compile_expr, evaluate, explain
from cad_for_ai.testing import case_context, fake_ops

CASE_FILE = Path(__file__).resolve().parents[2] / "regression" / "cases" / "R-core-0004.json"
CASE_KEYS = {"id", "title", "op", "with", "assert", "near_policy", "source"}


def _cases() -> list[dict[str, Any]]:
    data = json.loads(CASE_FILE.read_text(encoding="utf-8"))
    assert data["cadforai"] == 1
    return list(data["cases"])


def test_case_file_has_the_regression_format() -> None:
    cases = _cases()
    assert cases
    for case in cases:
        assert set(case) == CASE_KEYS
        assert case["id"].startswith("R-core-0004")
        assert case["near_policy"] in ("warn", "fail")
        assert all(isinstance(a, str) and a for a in case["assert"])
        for text in case["assert"]:
            compile_expr(text)  # every assertion is a valid expression


@pytest.mark.parametrize("case", _cases(), ids=lambda c: c["id"])
def test_missing_optional_module_gives_e_dep_missing(case: dict[str, Any]) -> None:
    with case_context(case):  # the hook a generic regression runner enters around each case
        env = execute(case["op"], case["with"])
    rendered = env.to_dict()
    failed = []
    for text in case["assert"]:
        expr = compile_expr(text)
        if not evaluate(expr, rendered):
            failed.append(explain(expr, rendered))
    assert failed == [], rendered


def test_the_fake_op_imports_a_present_module() -> None:
    with fake_ops():
        env = execute("x.coretest.import_missing", {"module": "json"})
    assert env.ok
    assert env.data == {"imported": True}
