"""Unit tests of exploration (pipeline/explore), baseline comparison (pipeline/baseline), result differences
(pipeline/diffs) and regression files (pipeline/regress)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.pipeline.baseline import compare, numeric_leaves
from cad_for_ai.pipeline.diffs import diff, flatten
from cad_for_ai.pipeline.explore import Evaluation, Memo, boundary, golden, grid_points, metric_env
from cad_for_ai.pipeline.regress import next_case_id, read_cases, run_case, write_cases


def test_grid_points_row_major() -> None:
    """Every combination, the last key varying fastest."""
    assert grid_points({"a": [1, 2], "b": ["x", "y", "z"]}) == [
        {"a": a, "b": b} for a in (1, 2) for b in ("x", "y", "z")
    ]
    assert grid_points({}) == [{}]


def test_boundary_bisection_count_and_side() -> None:
    """Feasible from x >= 0.4 on [0.1, 1.0], tol 0.01: 2 + ceil(log2(0.9 / 0.01)) = 9 evaluations, best in
    [0.40, 0.41]; a constraint that holds below a threshold gives the largest feasible value."""
    memo = Memo(lambda x: Evaluation(x, None, x >= 0.4))
    best, converged, note = boundary(memo, 0.1, 1.0, 0.01, 20)
    assert best is not None and 0.4 <= best.x <= 0.41 and converged and note.startswith("smallest")
    assert memo.count == 2 + math.ceil(math.log2(0.9 / 0.01))
    memo = Memo(lambda x: Evaluation(x, None, x <= 0.7))
    best, converged, note = boundary(memo, 0.0, 1.0, 0.01, 20)
    assert best is not None and 0.69 <= best.x <= 0.7 and note.startswith("largest")
    memo = Memo(lambda x: Evaluation(x, None, True))
    assert boundary(memo, 0.0, 1.0, 0.01, 20)[0] is None


def test_golden_section() -> None:
    """(x - 3)^2 on [0, 10]: the minimum 3 within tol 0.01; maximising -(x - 7)^2 finds 7; infeasible points count
    as the worst (the feasible part x >= 5 of (x - 3)^2 gives 5)."""
    memo = Memo(lambda x: Evaluation(x, (x - 3.0) ** 2, True))
    best, converged, _ = golden(memo, 0.0, 10.0, 0.01, 40)
    assert best is not None and best.x == pytest.approx(3.0, abs=0.01) and converged
    memo = Memo(lambda x: Evaluation(x, -((x - 7.0) ** 2), True))
    best, _, _ = golden(memo, 0.0, 10.0, 0.01, 40, maximize=True)
    assert best is not None and best.x == pytest.approx(7.0, abs=0.01)
    memo = Memo(lambda x: Evaluation(x, (x - 3.0) ** 2, x >= 5.0))
    best, _, _ = golden(memo, 0.0, 10.0, 0.001, 60)
    assert best is not None and best.x == pytest.approx(5.0, abs=0.01)


def test_metric_env() -> None:
    """steps.<id>, <id>.<metric> and unique bare metric names read a run's data; vars are kept."""
    env = metric_env({"beam": {"data": {"max_mm": 2.0}}, "mass": {"data": {"mass_g": 5.0, "max_mm": 1.0}}}, {"h": 3})
    assert env["beam"]["max_mm"] == 2.0 and env["steps"]["mass"]["data"]["mass_g"] == 5.0
    assert env["mass_g"] == 5.0 and "max_mm" not in env["data"] and env["vars"] == {"h": 3}


def test_baseline_compare() -> None:
    """The 10 largest relative changes: v 10 -> 20 (+100 %) before w 100 -> 101 (+1 %); a change from 0 ranks
    first (delta_pct None); unchanged and non-numeric metrics are not listed."""
    old = {"steps": {"a": {"data": {"v": 10.0, "w": 100.0, "z": 0.0, "s": "x", "same": 1}}}}
    new = {"a": {"data": {"v": 20.0, "w": 101.0, "z": 1.0, "s": "y", "same": 1}}}
    rows = compare(old, new)
    assert rows == [
        ["a.data.z", 0.0, 1.0, None],
        ["a.data.v", 10.0, 20.0, pytest.approx(100.0)],
        ["a.data.w", 100.0, 101.0, pytest.approx(1.0)],
    ]
    assert numeric_leaves({"c": [1, 2, 3], "flag": True, "big": [1] * 5}) == {"c[0]": 1.0, "c[1]": 2.0, "c[2]": 3.0}


def test_result_diff() -> None:
    """Leaves of data (tables by their first column), the verdict and check statuses are compared."""
    a = {"data": {"x_mm": 10.0, "t": {"cols": ["id", "v"], "rows": [["p", 1], ["q", 2]]}}, "verdict": "pass"}
    b = {"data": {"x_mm": 12.0, "t": {"cols": ["id", "v"], "rows": [["p", 1], ["q", 3]]}}, "verdict": "fail"}
    assert flatten(a)["data.t.q.v"] == 2
    rows, unchanged = diff(a, b)
    by_path = {r[0]: r for r in rows}
    assert by_path["data.x_mm"][3:] == [pytest.approx(2.0), pytest.approx(20.0)]
    assert by_path["data.t.q.v"][4] == pytest.approx(50.0)
    assert by_path["verdict"][1:3] == ["pass", "fail"]
    assert unchanged == 1


def test_regression_files(tmp_path: Path) -> None:
    """Cases round-trip through write_cases / read_cases; ids continue from the largest R-<n>; a duplicate id or a
    schema problem is E_SCHEMA_INVALID; run_case judges assertions with near_policy fail by default."""
    path = tmp_path / "checks.cadforai.json"
    doc = {"cadforai": 1, "cases": [{"id": "R-0007", "op": "x.y", "assert": ["ok"]}]}
    write_cases(path, doc)
    assert read_cases(path) == doc
    assert next_case_id(doc["cases"]) == "R-0008" and next_case_id([]) == "R-0001"
    path.write_text(json.dumps({"cadforai": 1, "cases": [doc["cases"][0], doc["cases"][0]]}), encoding="utf-8")
    with pytest.raises(CadError) as info:
        read_cases(path)
    assert info.value.code == "E_SCHEMA_INVALID"
    case = {"id": "c", "op": "x.y", "with": {}, "assert": ["min_gap_mm >= 0.35"]}
    full = {"ok": True, "data": {"min_gap_mm": 0.344}, "accuracy": {"abs_mm": 0.01}}
    assert run_case(case, lambda op, p: full).status == "fail"
    assert run_case(dict(case, near_policy="warn"), lambda op, p: full).status == "near"


def test_memo_snaps_checks_and_unknown_points() -> None:
    """Memo keys the value actually run (snap): 5.5 and 6.4 both run 6 once; every request is a cancellation point,
    memo hits included, so a loop of hits still stops (the call's timeout used to be unable to end one).
    boundary over an int var ends when the snapped midpoint is a bracket end; an unknown (errored) midpoint stops
    the bisection, not converged; an unknown end gives no bracket."""
    runs: list[float] = []
    memo = Memo(lambda x: runs.append(x) or Evaluation(x, None, x >= 6), snap=lambda x: float(round(x)))
    assert memo(5.5).x == 6.0 and memo(6.4).x == 6.0 and runs == [6.0]
    asked = [0]

    def check() -> None:
        asked[0] += 1
        if asked[0] > 3:
            raise CadError("E_TIMEOUT", "timed out", "raise timeout_s")

    hits = Memo(lambda x: Evaluation(x, None, True), check=check)
    with pytest.raises(CadError):
        for _ in range(10):
            hits(1.0)
    assert hits.count == 1
    memo = Memo(lambda x: Evaluation(x, None, x >= 5.5), snap=lambda x: float(round(x)))
    best, converged, _ = boundary(memo, 1.0, 10.0, 0.01, 50)
    assert best is not None and best.x == 6.0 and converged and memo.count <= 6
    memo = Memo(lambda x: Evaluation(x, None, None if 0.5 <= x < 0.6 else x >= 0.4, error=None))
    best, converged, note = boundary(memo, 0.1, 1.0, 0.01, 20)
    assert best is not None and best.x == 1.0 and not converged and "errored" in note
    memo = Memo(lambda x: Evaluation(x, None, None if x < 0.2 else True))
    assert boundary(memo, 0.1, 1.0, 0.01, 20)[0] is None


def test_expr_problems() -> None:
    """Static names of sweep and search expressions against the steps' declared returns: a misspelt metric of a
    step, a bare metric no step returns, an unknown step or var, and a bare metric two steps return are problems with
    did_you_mean; a step whose returns are unknown (None) accepts any metric."""
    from cad_for_ai.pipeline.explore import expr_problems

    returns = {"vol": frozenset({"volume_mm3"}), "mass": frozenset({"mass_g", "volume_mm3"}), "x": None}
    assert expr_problems("vol.volume_mm3 >= 1", returns, ["s"]) == []
    assert expr_problems("x.anything > 0 and vars.s > 1", returns, ["s"]) == []
    (p,) = expr_problems("vol.volume_mm >= 1", returns, ["s"])
    assert "returns no 'volume_mm'" in p[0] and p[1] == ["vol.volume_mm3"]
    (p,) = expr_problems("volume_mm3 >= 1", returns, ["s"])
    assert "vol, mass" in p[0] and sorted(p[1]) == ["mass.volume_mm3", "vol.volume_mm3"]
    (p,) = expr_problems("steps.vul.data.mass_g > 0", returns, ["s"])
    assert p[1] == ["vol"]
    (p,) = expr_problems("vars.t > 0", returns, ["s"])
    assert "no var 't'" in p[0]
    known = {"vol": frozenset({"volume_mm3"})}
    (p,) = expr_problems("mass_g > 0", known, ["s"])
    assert "no step returns it" in p[0]
    assert expr_problems("abs(vol.volume_mm3 - 8 * pi) < 1", known, []) == []
