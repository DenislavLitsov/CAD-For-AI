"""Acceptance tests of report.diff (section 8.15): leaf differences of two stored results."""

from __future__ import annotations

from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope, stub_op


def _result(data: dict[str, Any]) -> str:
    with stub_op("x.difftest.m", returns=data):
        env = envelope("x.difftest.m")
    assert env["ok"]
    return str(env["id"])


def test_numeric_and_status_changes(ws: Any) -> None:
    """a_mm 10 -> 12: delta 2, delta_pct 2 / 10 x 100 = 20; label x -> y has no delta; b_mm 5 = 5 is unchanged; the
    largest relative change comes first after the non-numeric ones."""
    a = _result({"a_mm": 10.0, "b_mm": 5.0, "c_mm": 100.0, "label": "x"})
    b = _result({"a_mm": 12.0, "b_mm": 5.0, "c_mm": 101.0, "label": "y"})
    res = call("report.diff", a=a, b=b)
    rows = {r[0]: r for r in res.data["changed"]["rows"]}
    assert rows["data.a_mm"][1:] == [10.0, 12.0, pytest.approx(2.0), pytest.approx(20.0)]
    assert rows["data.c_mm"][4] == pytest.approx(1.0)
    assert rows["data.label"][1:] == ["x", "y", None, None]
    order = [r[0] for r in res.data["changed"]["rows"]]
    assert order.index("data.a_mm") < order.index("data.c_mm")
    assert res.data["n_changed"] == 3 and res.data["unchanged"] >= 1


def test_identical_results(ws: Any) -> None:
    """Two results with the same data: nothing changed."""
    a = _result({"a_mm": 1.0, "label": "x"})
    b = _result({"a_mm": 1.0, "label": "x"})
    res = call("report.diff", a=a, b=b)
    assert res.data["changed"]["rows"] == [] and res.data["n_changed"] == 0 and res.data["unchanged"] >= 2
    assert res.summary.startswith("unchanged")


def test_subpath_and_errors(ws: Any) -> None:
    """r:<id>.data.<key> compares one part; an unknown result is E_REF_NOT_FOUND."""
    a = _result({"a_mm": 10.0, "b_mm": 5.0})
    b = _result({"a_mm": 12.0, "b_mm": 6.0})
    res = call("report.diff", a=f"{a}.data.a_mm", b=f"{b}.data.a_mm")
    assert [r[0] for r in res.data["changed"]["rows"]] == ["data.a_mm"]
    with pytest.raises(CadError) as info:
        call("report.diff", a="r:00000000", b=b)
    assert info.value.code == "E_REF_NOT_FOUND"


def test_table_rows_with_repeated_first_cells(ws: Any) -> None:
    """Sweep rows repeat their first cell (grid a, b in {1, 2}: s_mm = 10 a + b): each row of a repeated first cell
    is its own leaf, <cell>[k], so a change in row (1, 1) (11 -> 111, delta 100, delta_pct 100 / 11 x 100 = 909.09)
    is found instead of being hidden by row (1, 2), which shares its first cell."""
    cols = ["a", "b", "s_mm", "verdict"]
    rows = [[1, 1, 11.0, "pass"], [1, 2, 12.0, "pass"], [2, 1, 21.0, "pass"], [2, 2, 22.0, "pass"]]
    a = _result({"rows": {"cols": cols, "rows": rows}})
    b = _result({"rows": {"cols": cols, "rows": [[1, 1, 111.0, "pass"], *rows[1:]]}})
    res = call("report.diff", a=a, b=b)
    assert res.data["changed"]["rows"] == [
        ["data.rows.1[0].s_mm", 11.0, 111.0, pytest.approx(100.0), pytest.approx(100.0 / 11.0 * 100.0)]
    ]
    assert res.data["n_changed"] == 1 and res.data["unchanged"] == 12
