"""Acceptance tests of meta.validation (section 8.16): an op's examples re-run against their expectations, the
negative control of the validation.failed check (a wrong expectation fails, the repaired one passes), planned ops
listing their acceptance cases, and skipped rows for missing tools.

Expected values: the test ops return 6.0 = 2 x 3 (a closed form); meta.units returns 0.25 x 25.4 = 6.35.
"""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.types import Length
from cad_for_ai.testing import call, envelope


@op(
    "x.valtest.bad",
    version="0.1.0",
    returns={"area_mm2": Metric("mm2", "a x b")},
    examples=[Example({"a_mm": 2.0, "b_mm": 3.0}, expect={"area_mm2": (7.0, 1e-6)})],
)
def bad(a_mm: Length, b_mm: Length) -> dict:
    """A rectangle's area whose example expects the wrong value (test op).

    Args:
        a_mm: one side.
        b_mm: the other side.
    """
    return {"area_mm2": a_mm * b_mm}


@op(
    "x.valtest.good",
    version="0.1.0",
    returns={"area_mm2": Metric("mm2", "a x b")},
    examples=[Example({"a_mm": 2.0, "b_mm": 3.0}, expect={"area_mm2": (6.0, 1e-6)})],
)
def good(a_mm: Length, b_mm: Length) -> dict:
    """A rectangle's area whose example expects 2 x 3 = 6 (test op).

    Args:
        a_mm: one side.
        b_mm: the other side.
    """
    return {"area_mm2": a_mm * b_mm}


@op(
    "x.valtest.tooled",
    version="0.1.0",
    returns={"area_mm2": Metric("mm2", "a x b")},
    requires=("tool:valtest_absent_program",),
    examples=[Example({"a_mm": 2.0}, expect={"area_mm2": (4.0, 1e-6)})],
)
def tooled(a_mm: Length) -> dict:
    """A square's area that needs an external program nobody has (test op).

    Args:
        a_mm: the side.
    """
    return {"area_mm2": a_mm * a_mm}


def test_examples_rerun_against_expectations() -> None:
    """meta.units' example (0.25 in -> 6.35 mm) is re-run: one row, actual 6.35, pass; verdict pass."""
    env = envelope("meta.validation", op="meta.units")
    assert env["verdict"] == "pass"
    data = call("meta.validation", op="meta.units").data
    assert data["stability"] == "stable"
    assert "tests/ops/meta/test_units.py::test_inch_to_mm" in data["validated_by"]
    rows = data["rows"]["rows"]
    assert len(rows) == 1 and rows[0][0] == "example[0] canonical_value"
    assert rows[0][2] == pytest.approx(6.35) and rows[0][4] == "pass"
    assert data["failed"] == 0


def test_wrong_expectation_fails_and_repaired_passes() -> None:
    """Negative control of validation.failed: the bad op's example expects 7 but 2 x 3 = 6 -> fail, failed 1; the
    repaired op expects 6 -> pass, failed 0."""
    bad_env = envelope("meta.validation", op="x.valtest.bad")
    assert bad_env["verdict"] == "fail"
    assert bad_env["data"]["failed"] == 1
    assert bad_env["data"]["rows"]["rows"][0][2:] == [6, 1e-6, "fail"]
    good_env = envelope("meta.validation", op="x.valtest.good")
    assert good_env["verdict"] == "pass" and good_env["data"]["failed"] == 0


def test_planned_op_lists_its_cases() -> None:
    """view.heatmap is a reserved contract: its case's two expectations (value_min = value_max = 2 mm, relative
    tolerance 0.05 -> 0.1 absolute) are listed as planned; no check, no verdict."""
    env = envelope("meta.validation", op="view.heatmap")
    data = env["data"]
    assert data["stability"] == "planned"
    assert [r[0] for r in data["rows"]["rows"]] == ["case[0] value_min", "case[0] value_max"]
    assert all(r[1] == 2 and r[2] is None and r[3] == pytest.approx(0.1) for r in data["rows"]["rows"])
    assert all(r[4] == "planned" for r in data["rows"]["rows"])
    assert "verdict" not in env


def test_missing_tool_rows_are_skipped() -> None:
    """An example whose op needs a missing program cannot run here: its row is skipped (E_TOOL_MISSING), not
    failed; with nothing re-run there is no check and no verdict, and the summary counts the skipped row."""
    env = envelope("meta.validation", op="x.valtest.tooled")
    row = env["data"]["rows"]["rows"][0]
    assert row[2] == "E_TOOL_MISSING" and row[4] == "skipped"
    assert env["data"]["failed"] == 0
    assert "verdict" not in env and "checks" not in env
    assert env["summary"].endswith("examples 0/0 pass, 1 skipped (missing tool)")


def test_nothing_to_rerun_gives_no_verdict() -> None:
    """ws.info's example carries no expectation: no row is re-run, so meta.validation gives no check and no verdict
    (never "pass") and says so."""
    env = envelope("meta.validation", op="ws.info")
    assert env["data"]["rows"]["rows"] == []
    assert "verdict" not in env and "checks" not in env
    assert "no example carries expectations" in env["summary"]


def test_unknown_op() -> None:
    """An unknown op name is E_OP_UNKNOWN with did_you_mean."""
    with pytest.raises(CadError) as info:
        call("meta.validation", op="meta.unit")
    assert info.value.code == "E_OP_UNKNOWN"
    assert "meta.units" in info.value.did_you_mean
