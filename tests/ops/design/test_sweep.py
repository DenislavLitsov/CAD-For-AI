"""Acceptance tests of design.sweep (section 8.15): grid points through the pipeline engine, in parallel."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope, stub_op

_PIPELINE = json.dumps(
    {
        "cadforai": 1,
        "name": "grid",
        "vars": {"a": 0, "b": 0},
        "steps": {"f": {"op": "x.sweeptest.f", "with": {"a": "$vars.a", "b": "$vars.b"}}},
    }
)


def test_3x3_grid_returns_9_rows(ws: Any) -> None:
    """grid a, b in {1, 2, 3}: 9 rows in row-major order (b varies fastest); s_mm = 10 a + b."""
    with stub_op("x.sweeptest.f", fn=lambda **p: {"s_mm": 10.0 * p["a"] + p["b"]}) as calls:
        res = call("design.sweep", pipeline=_PIPELINE, grid={"a": [1, 2, 3], "b": [1, 2, 3]}, metrics=["f.s_mm"])
    rows = res.data["rows"]
    assert rows["cols"] == ["a", "b", "f.s_mm", "verdict"]
    assert [r[:3] for r in rows["rows"]] == [[a, b, pytest.approx(10.0 * a + b)] for a in (1, 2, 3) for b in (1, 2, 3)]
    assert all(r[3] is None for r in rows["rows"])  # the recipe checks nothing
    assert res.data["evaluations"] == 9 and len(calls) == 9


def test_rows_carry_the_verdict_of_what_the_recipe_checks(ws: Any) -> None:
    """With an assertion s_mm <= 25 the points up to 25 pass and the others fail."""
    recipe = json.loads(_PIPELINE)
    recipe["steps"]["f"]["assert"] = ["s_mm <= 25"]
    with stub_op("x.sweeptest.f", fn=lambda **p: {"s_mm": 10.0 * p["a"] + p["b"]}):
        res = call("design.sweep", pipeline=recipe, grid={"a": [1, 2, 3], "b": [1]}, metrics=["f.s_mm"])
    assert [r[-1] for r in res.data["rows"]["rows"]] == ["pass", "pass", "fail"]


def _timed_sweep(monkeypatch: pytest.MonkeyPatch, cap: int) -> float:
    monkeypatch.setenv("CADFORAI_MAX_WORKERS", str(cap))
    monkeypatch.delenv("CADFORAI_WORKERS", raising=False)

    def slow(**p: Any) -> dict[str, Any]:
        time.sleep(0.3)
        return {"s_mm": float(p["a"] + p["b"])}

    with stub_op("x.sweeptest.f", fn=slow):
        t0 = time.perf_counter()
        res = call("design.sweep", pipeline=_PIPELINE, grid={"a": [1, 2, 3], "b": [1, 2, 3]}, metrics=["f.s_mm"])
        elapsed = time.perf_counter() - t0
    assert res.data["evaluations"] == 9
    return elapsed


def test_grid_points_run_in_parallel(monkeypatch: pytest.MonkeyPatch) -> None:
    """Wall time <= serial x (1/w + 0.15) with w = min(3, workers available) = 2 here (CADFORAI_MAX_WORKERS=2):
    9 points of 0.3 s take about 5 x 0.3 s on two workers against 9 x 0.3 s serially (ratio 5/9 = 0.56 <= 0.65)."""
    serial = _timed_sweep(monkeypatch, 1)
    parallel = _timed_sweep(monkeypatch, 2)
    w = 2
    assert parallel <= serial * (1.0 / w + 0.15), (serial, parallel)


def test_metrics_read_step_data(ws: Any) -> None:
    """step.metric, steps.<id>.data.<metric> and a bare metric name read the same value; an unreadable metric is
    null; a bad expression is E_EXPR_INVALID."""
    with stub_op("x.sweeptest.f", fn=lambda **p: {"s_mm": float(p["a"] * p["b"])}):
        res = call(
            "design.sweep",
            pipeline=_PIPELINE,
            grid={"a": [2], "b": [3]},
            metrics=["f.s_mm", "steps.f.data.s_mm", "s_mm", "f.nothing_mm", "vars.a * 10"],
        )
        row = res.data["rows"]["rows"][0]
        assert row[2:7] == [6.0, 6.0, 6.0, None, 20]
        with pytest.raises(CadError) as info:
            call("design.sweep", pipeline=_PIPELINE, grid={"a": [1]}, metrics=["f.s_mm +"])
    assert info.value.code == "E_EXPR_INVALID"


def test_an_assertion_that_cannot_be_judged_is_named(ws: Any) -> None:
    """A fail in the table can be a bad part or a limit that nobody can read: the warning tells which, with the reason."""
    step = {"op": "calc.expr", "with": {"expr": "span_mm / 2", "vars": {"span_mm": "$vars.span_mm"}}}
    pipeline = {"cadforai": 1, "name": "p", "vars": {"span_mm": 105}, "steps": {"b": step}}
    for limit, reason in (
        ("vars.span_mm / 10 >= 1cm", "10 can be a number of pieces"),
        ("vars.span_mm <= 5kg", "a mass in g"),
    ):
        step["assert"] = [limit]
        reply = envelope("design.sweep", pipeline=pipeline, grid={"span_mm": [50, 105]}, metrics=["b.value"])
        assert reply["data"]["rows"]["rows"] == [[50, 25, "fail"], [105, 52.5, "fail"]]
        (warning,) = reply["warn"]
        assert warning["code"] == "W_RUNS_ERRORED" and warning["msg"].startswith(
            "2 of 2 runs have an assertion that cannot"
        )
        assert "span_mm=50" in warning["msg"] and limit in warning["msg"] and reason in warning["msg"]
        assert "2 with an unreadable assertion" in reply["summary"]
    step["assert"] = ["vars.span_mm >= 10cm"]
    assert "warn" not in envelope("design.sweep", pipeline=pipeline, grid={"span_mm": [50, 105]}, metrics=["b.value"])


def test_unknown_names_are_rejected(ws: Any) -> None:
    """A grid key the pipeline neither declares nor reads is E_PARAM_RANGE (a misspelt var would run the defaults
    and read as "no effect"); a metric no step returns is E_EXPR_INVALID before anything runs; a point whose step
    errors leaves its metrics null with W_RUNS_ERRORED naming the point and the step."""
    with stub_op("x.sweeptest.f", returns={"s_mm": 1.0}) as calls:
        with pytest.raises(CadError) as info:
            call("design.sweep", pipeline=_PIPELINE, grid={"aa": [1, 2]}, metrics=["f.s_mm"])
        assert info.value.code == "E_PARAM_RANGE" and info.value.param == "grid" and "a" in info.value.did_you_mean
        with pytest.raises(CadError) as info:
            call("design.sweep", pipeline=_PIPELINE, grid={"a": [1, 2]}, metrics=["f.s_m"])
        assert info.value.code == "E_EXPR_INVALID" and info.value.did_you_mean == ("f.s_mm",)
    assert calls == []

    def f(**p: Any) -> dict[str, float]:
        if p["a"] == 2:
            raise CadError("E_GEOM_OP_FAILED", "the cut failed", "use a smaller cutter")
        return {"s_mm": float(p["a"])}

    with stub_op("x.sweeptest.f", fn=f):
        env = envelope("design.sweep", detail="full", pipeline=_PIPELINE, grid={"a": [1, 2]}, metrics=["f.s_mm"])
    assert env["data"]["rows"]["rows"] == [[1, 1.0, None], [2, None, "fail"]]
    (warn,) = env["warn"]
    assert warn["code"] == "W_RUNS_ERRORED" and "a=2" in warn["msg"] and "E_GEOM_OP_FAILED" in warn["msg"]
