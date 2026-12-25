"""The regression case runner (sections 7.8 and 8.15): files R-<pkg>-<nnnn>.json are validated, every case runs its
op inside testing.case_context(case) (the core's fake ops for x.coretest.* cases), assertions see the envelope
names of section 4.14, near_policy "warn" turns a near miss into a warning, and unknown ops are skipped."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import PosLength
from cad_for_ai.testing import contract as tc


@op(
    "x.regtest.gap",
    version="0.1.0",
    returns={"min_gap_mm": Metric("mm", "smallest gap")},
    examples=[{"params": {"gap_mm": 0.344}}],
)
def gap(gap_mm: PosLength = 0.4) -> Result:
    """Report a gap with a 0.01 mm accuracy band (regression-runner test op).

    Args:
        gap_mm: the gap to report.
    """
    return Result(
        data={"min_gap_mm": gap_mm},
        checks=[Check("asm.min_gap_mm", gap_mm, 0.35, ">=", unit="mm")],
        accuracy={"abs_mm": 0.01},
    )


def _case(**overrides: object) -> dict:
    case = {
        "id": "R-plug-0001",
        "title": "a gap",
        "op": "x.regtest.gap",
        "with": {"gap_mm": 0.4},
        "assert": [
            "min_gap_mm >= 0.35",
            "ok == True",
            "verdict == 'pass'",
            "checks['asm.min_gap_mm'].status == 'pass'",
        ],
        "near_policy": "fail",
        "source": "unit test",
    }
    case.update(overrides)
    return case


def test_a_passing_case() -> None:
    """0.4 >= 0.35: every assertion holds."""
    assert tc.run_case(_case()).status == "pass"


def test_near_policy() -> None:
    """0.344 >= 0.35 misses by 0.006 within the 0.01 band: fail by default (near_policy fail), a warning with
    near_policy warn; 0.30 misses by 0.05 and fails either way."""
    near = _case(**{"with": {"gap_mm": 0.344}, "assert": ["min_gap_mm >= 0.35"]})
    assert tc.run_case(near).status == "fail"
    warned = tc.run_case(dict(near, near_policy="warn"))
    assert warned.status == "warn" and warned.warnings
    far = dict(near, near_policy="warn", **{"with": {"gap_mm": 0.30}})
    assert tc.run_case(far).status == "fail"


def test_a_recipe_whose_step_did_not_run_is_no_pass() -> None:
    """The recipe answers although its step finds no model: `ok` alone does not make the case pass."""
    steps = {"size": {"op": "measure.volume", "with": {"model": "covr"}}}
    lost = _case(op="design.run", **{"with": {"steps": steps}, "assert": ["ok", "len(findings) == 0"]})
    out = tc.run_case(lost)
    assert out.status == "fail" and "step size: E_REF_NOT_FOUND" in out.failures[0], out
    assert tc.run_case(dict(lost, **{"assert": ["verdict == 'fail'"]})).status == "pass"


def test_failures_explain_both_sides() -> None:
    """A failed comparison names its two sides."""
    out = tc.run_case(_case(**{"assert": ["min_gap_mm >= 0.5"]}))
    assert out.status == "fail" and "lhs 0.4" in out.failures[0] and "rhs 0.5" in out.failures[0]


def test_a_call_that_failed_is_no_pass() -> None:
    """A wrong parameter: the answer has no verdict and no findings, so both assertions hold for it. The case fails and
    names the error, unless it says that it expects one."""
    wrong = _case(**{"with": {"gapp_mm": 0.4}, "assert": ["verdict != 'fail'", "len(findings) == 0"]})
    out = tc.run_case(wrong)
    assert out.status == "fail" and "E_PARAM_UNKNOWN" in " ".join(out.failures), out
    assert tc.run_case(dict(wrong, **{"assert": ["not ok", "len(findings) == 0"]})).status == "pass"


def test_unknown_op_is_skipped() -> None:
    """A case of an op that is not registered here is skipped with the reason."""
    out = tc.run_case(_case(op="kit.no_such_op"))
    assert out.status == "skip" and "kit.no_such_op" in str(out.reason)


def test_core_fake_ops_run_inside_case_context() -> None:
    """R-core-0004: x.coretest.import_missing needs testing.case_context; the runner enters it, and the case's
    assertions on the error envelope hold (E_DEP_MISSING naming the module, with a fix)."""
    cases = [c for _, c in tc.load_cases(Path(__file__).resolve().parents[2] / "regression" / "cases")]
    case = next(c for c in cases if c["id"] == "R-core-0004")
    assert tc.run_case(case).status == "pass"


def test_load_cases_validates_files(tmp_path: Path) -> None:
    """File names R-<pkg>-<nnnn>.json, ids <stem> or <stem>-<variant>, an op, a list of assertions and
    near_policy fail|warn; every problem is reported."""
    good = {"cadforai": 1, "cases": [_case(id="R-plug-0001"), _case(id="R-plug-0001-b")]}
    (tmp_path / "R-plug-0001.json").write_text(json.dumps(good), encoding="utf-8")
    assert [c["id"] for _, c in tc.load_cases(tmp_path)] == ["R-plug-0001", "R-plug-0001-b"]
    bad = {
        "cadforai": 1,
        "cases": [_case(id="R-plug-0003"), _case(id="R-plug-0002-x", near_policy="maybe", **{"assert": []})],
    }
    (tmp_path / "R-plug-0002.json").write_text(json.dumps(bad), encoding="utf-8")
    (tmp_path / "R-Plug-1.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError) as info:
        tc.load_cases(tmp_path)
    text = str(info.value)
    assert "R-plug-0003" in text and "near_policy" in text and "assert" in text and "R-Plug-1.json" in text


def test_case_names_of_an_error_envelope() -> None:
    """Assertions see ok, error (its object) and warn (codes) of an error envelope."""
    from cad_for_ai.core.execute import execute

    env = execute("x.regtest.gap", {"gap_mm": -1})
    names = tc.case_names(env)
    assert names["ok"] is False and names["error"]["code"] == "E_PARAM_RANGE" and names["data"] == {}


def test_duplicate_ids_and_lenient_loading(tmp_path: Path) -> None:
    """An id used in two files is a problem; strict=False still returns the cases of every file that parses, and
    case_file_problems lists what load_cases would raise."""
    first = {"cadforai": 1, "cases": [_case(id="R-plug-0001"), _case(id="R-plug-0001-b")]}
    (tmp_path / "R-plug-0001.json").write_text(json.dumps(first), encoding="utf-8")
    second = {"cadforai": 1, "cases": [_case(id="R-plug-0001-b")]}  # a stray copy under another file name
    (tmp_path / "R-plug-0002.json").write_text(json.dumps(second), encoding="utf-8")
    (tmp_path / "R-plug-0003.json").write_text("{not json", encoding="utf-8")
    problems = tc.case_file_problems(tmp_path)
    assert any("also used in R-plug-0001.json" in p for p in problems)
    assert any(p.startswith("R-plug-0003.json") for p in problems)
    with pytest.raises(ValueError):
        tc.load_cases(tmp_path)
    ids = [c["id"] for _, c in tc.load_cases(tmp_path, strict=False)]
    assert ids == ["R-plug-0001", "R-plug-0001-b", "R-plug-0001-b"]
