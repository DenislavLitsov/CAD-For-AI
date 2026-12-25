"""Known constrained optima, explicit budget limits, failed steps and pipeline files."""

import json
import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import acceptance
from cad_for_ai.ops.opt import optimize as _opt  # noqa:F401
from cad_for_ai.plugins import contract
from cad_for_ai.testing import call, stub_op


def _bowl():
    return {
        "cadforai": 1,
        "name": "objective",
        "vars": {"x": 1.0, "y": 1.0},
        "steps": {
            "cost": {
                "op": "calc.expr",
                "with": {"expr": "(x-3)**2+2*(y+1)**2", "vars": {"x": "$vars.x", "y": "$vars.y"}},
            }
        },
    }


def test_constrained():
    result = call(
        "design.optimize",
        pipeline=_bowl(),
        vars={"x": [-4, 5], "y": [-4, 5]},
        objective="cost.value",
        constraints=["vars.x+vars.y >= 5"],
        max_evals=120,
    )
    # Minimum where (x-3)^2 + 2(y+1)^2 touches x+y=5, so x-3=2(y+1).
    assert result.data["best"] == pytest.approx({"x": 5, "y": 0}, abs=0.005)
    assert result.data["value"] == pytest.approx(6, abs=0.01)
    rows = result.data["evaluations"]["rows"]
    assert len({tuple(row[:2]) for row in rows}) == len(rows) <= 120
    assert all(-4 <= r[0] <= 5 and -4 <= r[1] <= 5 for r in rows)
    assert result.data["value"] == min(row[2] for row in rows if row[3])
    assert result.data["feasible_count"] == sum(bool(row[3]) for row in rows)
    assert result.data["converged"] and result.verdict == "pass"
    assert [(c.id, c.value, c.limit) for c in result.checks] == [("design.checks_passed", 1, 1)]


def test_a_search_without_any_limit_has_no_verdict():
    """The search found the lowest point, but nothing says that this design is good enough. An assertion of the
    recipe counts like a constraint."""
    pipe = _bowl()
    search = {"vars": {"x": [0, 10], "y": [-4, 4]}, "objective": "cost.value", "max_evals": 140}
    free = call("design.optimize", pipeline=pipe, **search)
    assert free.data["converged"] and free.data["best"]["x"] == pytest.approx(3, abs=0.01)
    assert free.data["unknown_count"] == 0 and free.verdict is None and free.checks == []
    pipe["steps"]["cost"]["assert"] = ["value <= 100"]
    judged = call("design.optimize", pipeline=pipe, **search)
    assert judged.verdict == "pass" and [(c.value, c.limit) for c in judged.checks] == [(1, 1)]


@pytest.mark.parametrize("method", ["nelder_mead", "cobyla"])
def test_parameter_methods(method, ws):
    r = call(
        "opt.parameters",
        pipeline=_bowl(),
        vars={"x": [0, 10], "y": [-4, 4]},
        objective="steps.cost.data.value",
        method=method,
        max_evals=140,
    )
    assert r.data["best"] == pytest.approx({"x": 3, "y": -1}, abs=0.002)
    assert abs(r.data["value"]) < 1e-5 and r.data["search_method"] == method
    history = json.loads((ws.root / r.files["history"]).read_text())
    assert len(history["rows"]) == r.data["evaluations"] <= 140


def test_original_file_case(ws):
    (case,) = acceptance("opt.parameters")
    filename = case.params["pipeline"]
    src = contract.case_files_dir() / filename
    (ws.root / filename).write_bytes(src.read_bytes())
    r = call("opt.parameters", **case.params)
    assert r.data["best"] == {"x": 3}
    assert r.data["value"] == 0 and r.data["evaluations"] == 11
    assert r.data["search_method"] == "enumeration"
    assert (ws.root / filename).read_bytes() == src.read_bytes()


def test_errors_and_budget():
    pipe = {
        "cadforai": 1,
        "name": "evaluation",
        "vars": {"x": 0},
        "steps": {"test": {"op": "x.evaluation.value", "with": {"x": "$vars.x"}}},
    }

    def score(x):
        if x == 3:
            raise CadError("E_GEOM_EMPTY", "empty cut", "check the input radius")
        return {"value": (x - 3) ** 2}

    with stub_op("x.evaluation.value", fn=score) as calls:
        answer = call("design.optimize", pipeline=pipe, vars={"x": [1, 5]}, objective="test.value")
    assert len(calls) == len(answer.data["evaluations"]["rows"]) == 5
    assert answer.data["unknown_count"] == 1 and answer.data["value"] == 1
    assert answer.data["best"]["x"] in (2, 4)
    assert answer.data["evaluations"]["rows"][2][1:3] == [None, None]
    assert not answer.data["converged"] and answer.verdict == "warn"
    limited = call(
        "design.optimize", pipeline=_bowl(), vars={"x": [0, 10], "y": [-4, 4]}, objective="cost.value", max_evals=3
    )
    assert len(limited.data["evaluations"]["rows"]) <= 3 and not limited.data["converged"]
    unavailable = call(
        "design.optimize",
        pipeline=_bowl(),
        vars={"x": [0, 10]},
        objective="cost.value",
        constraints=["vars.x > 20"],
        max_evals=8,
    )
    assert unavailable.data["best"] is None and unavailable.data["value"] is None
    assert unavailable.verdict == "incomplete"


def test_integer_bounds_and_explicit_continuous():
    params = {
        "pipeline": {**_bowl(), "vars": {"x": 1, "y": 1.0}},
        "vars": {"x": [1.25, 4.75]},
        "objective": "(vars.x-3.25)**2",
    }
    exact = call("design.optimize", **params)
    assert exact.data["best"] == {"x": 3} and len(exact.data["evaluations"]["rows"]) == 3
    continuous = call("design.optimize", **params, integer_vars=[])
    assert continuous.data["best"]["x"] == pytest.approx(3.25, abs=0.0001)
    assert math.isfinite(continuous.data["value"])


@pytest.mark.parametrize(
    "bad",
    [
        {"vars": {"missing": [0, 1]}},
        {"vars": {"x": [4, 0]}},
        {"vars": {"x": [0, True]}},
        {"objective": "missing.width_mm"},
        {"constraints": ["unknown > 0"]},
        {"max_evals": 1},
    ],
)
def test_preflight(bad):
    params = {"pipeline": _bowl(), "vars": {"x": [0, 10]}, "objective": "cost.value"}
    with pytest.raises(CadError) as err:
        call("design.optimize", **{**params, **bad})
    assert err.value.code in {"E_PARAM_RANGE", "E_EXPR_INVALID", "E_PIPELINE_INVALID"}
