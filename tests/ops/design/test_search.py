"""Acceptance tests of design.search (section 8.15): bisection to a boundary, golden-section minimum."""

from __future__ import annotations

import json
import math
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope, stub_op

_GAP = json.dumps(
    {
        "cadforai": 1,
        "name": "gap",
        "vars": {"clearance_mm": 0.5},
        "steps": {"fit": {"op": "x.searchtest.gap", "with": {"clearance_mm": "$vars.clearance_mm"}}},
    }
)


def test_smallest_clearance_meeting_min_gap(ws: Any) -> None:
    """A parametric fit whose printed gap is the clearance minus 0.05 mm: min_gap >= 0.35 holds from clearance
    0.40. Bisection over [0.1, 1.0] to tol 0.01: 2 end evaluations + ceil(log2(0.9 / 0.01)) = 7 halvings = 9 <= 12;
    best is the feasible end of the last bracket, in [0.40, 0.41]."""
    with stub_op("x.searchtest.gap", fn=lambda **p: {"min_gap_mm": p["clearance_mm"] - 0.05}) as calls:
        res = call(
            "design.search",
            pipeline=_GAP,
            var="clearance_mm",
            range=(0.1, 1.0),
            constraint="min_gap_mm >= 0.35mm",
            tol=0.01,
        )
    assert 0.40 - 1e-9 <= res.data["best"] <= 0.41
    rows = res.data["evaluations"]["rows"]
    assert len(rows) <= 12 and len(rows) == len(calls) == 9
    assert res.data["converged"] is True
    assert res.data["value"] == pytest.approx(res.data["best"] - 0.05)
    assert res.data["evaluations"]["cols"] == ["clearance_mm", "objective", "constraint_ok"]


def test_golden_section_minimum(ws: Any) -> None:
    """cost = (x - 3)^2 + 1 on [0, 10]: golden-section search finds x = 3 within tol 0.01; the bracket shrinks by
    0.618 per evaluation, so 2 + ceil(ln(0.01/10) / ln(0.618)) = 17 evaluations <= 20."""
    pipe = json.dumps(
        {
            "cadforai": 1,
            "name": "bowl",
            "vars": {"x": 1.0},
            "steps": {"c": {"op": "x.searchtest.bowl", "with": {"x": "$vars.x"}}},
        }
    )
    with stub_op("x.searchtest.bowl", fn=lambda **p: {"cost_mm": (p["x"] - 3.0) ** 2 + 1.0}):
        res = call("design.search", pipeline=pipe, var="x", range=(0.0, 10.0), goal="min", objective="c.cost_mm")
    assert res.data["best"] == pytest.approx(3.0, abs=0.01)
    assert res.data["value"] == pytest.approx(1.0, abs=1e-3)
    assert res.data["converged"] is True
    n = len(res.data["evaluations"]["rows"])
    assert n == 2 + math.ceil(math.log(0.01 / 10.0) / math.log((math.sqrt(5) - 1) / 2))


def test_boundary_without_transition(ws: Any) -> None:
    """When the constraint holds at both ends there is no boundary in the range: best is absent, not converged;
    goal boundary without constraint and an unknown var are errors."""
    with stub_op("x.searchtest.gap", fn=lambda **p: {"min_gap_mm": 1.0}):
        res = call(
            "design.search", pipeline=_GAP, var="clearance_mm", range=(0.1, 1.0), constraint="min_gap_mm >= 0.35"
        )
        assert "best" not in res.data and res.data["converged"] is False
        assert "both ends" in res.summary
        for kwargs, code in (
            ({"var": "clearance_mm", "range": (0.1, 1.0)}, "E_PARAM_MISSING"),
            ({"var": "nope_mm", "range": (0.1, 1.0), "constraint": "min_gap_mm > 0"}, "E_PARAM_RANGE"),
            ({"var": "clearance_mm", "range": (1.0, 0.1), "constraint": "min_gap_mm > 0"}, "E_PARAM_RANGE"),
        ):
            with pytest.raises(CadError) as info:
                call("design.search", pipeline=_GAP, **kwargs)
            assert info.value.code == code


def test_every_evaluation_cached(ws: Any) -> None:
    """No value runs twice (the search memoises evaluations): with tol wider than the range the two ends are the
    only runs; their order in the table is the evaluation order."""
    with stub_op("x.searchtest.gap", fn=lambda **p: {"min_gap_mm": p["clearance_mm"] - 0.05}) as calls:
        res = call(
            "design.search",
            pipeline=_GAP,
            var="clearance_mm",
            range=(0.1, 1.0),
            constraint="min_gap_mm >= 0.35",
            tol=2.0,
        )
    assert [r[0] for r in res.data["evaluations"]["rows"]] == [0.1, 1.0]
    assert len(calls) == 2
    assert res.data["best"] == pytest.approx(1.0)


_RIBS = json.dumps(
    {
        "cadforai": 1,
        "name": "ribs",
        "vars": {"n": 3},
        "steps": {"s": {"op": "x.searchtest.ribs", "with": {"n": "$vars.n"}}},
    }
)


def test_int_var(ws: Any) -> None:
    """An int var stays an int and the bisection ends when the bracket is one step wide (it used to loop forever:
    midpoints snapped onto a bracket end were memo hits). Stiffness 10 n >= 55 holds from n = 5.5, so the smallest
    int is 6; on [1, 10]: ends 1 (10 < 55) and 10, then n = round(5.5) = 6 (holds), round(3.5) = 4, 5 (fail): 5 runs,
    best 6, converged with the bracket [5, 6] one step wide."""
    with stub_op("x.searchtest.ribs", fn=lambda **p: {"stiffness_n_per_mm": 10.0 * p["n"]}) as calls:
        res = call("design.search", pipeline=_RIBS, var="n", range=(1, 10), constraint="stiffness_n_per_mm >= 55")
    assert [c["n"] for c in calls] == [1, 10, 6, 4, 5]
    assert all(isinstance(c["n"], int) for c in calls)
    assert res.data["best"] == 6 and res.data["converged"] is True
    assert res.data["value"] == pytest.approx(60.0)


def test_int_golden(ws: Any) -> None:
    """Golden section over an int var ends too (cost (n - 4)^2 + 1 on [0, 10], tol 0.01 widened to one step):
    the minimum n = 4, no value runs twice."""
    pipe = json.dumps(
        {
            "cadforai": 1,
            "name": "ribs",
            "vars": {"n": 3},
            "steps": {"s": {"op": "x.searchtest.cost", "with": {"n": "$vars.n"}}},
        }
    )
    with stub_op("x.searchtest.cost", fn=lambda **p: {"cost_g": (p["n"] - 4) ** 2 + 1.0}) as calls:
        res = call("design.search", pipeline=pipe, var="n", range=(0, 10), goal="min", objective="s.cost_g")
    assert res.data["best"] == 4 and res.data["value"] == pytest.approx(1.0)
    ns = [c["n"] for c in calls]
    assert len(ns) == len(set(ns)) <= 20


def test_errored_runs(ws: Any) -> None:
    """A run whose step errors is unknown, never "the constraint fails". The printed gap is c - 0.05 (holds from
    c = 0.40) but the op errors for 0.5 <= c < 0.6: the first midpoint 0.55 errors, so the search stops there with
    best 1.0 (the feasible end of the bracket so far), not converged, an error column naming the step and
    W_RUNS_ERRORED. When an end of the range errors there is no bracket at all; when every run errors the step's
    own error is raised."""

    def gap(**p: Any) -> dict[str, float]:
        if 0.5 <= p["clearance_mm"] < 0.6:
            raise CadError("E_GEOM_OP_FAILED", "the fit failed", "move the clearance")
        return {"min_gap_mm": p["clearance_mm"] - 0.05}

    with stub_op("x.searchtest.gap", fn=gap):
        env = envelope(
            "design.search",
            detail="full",
            pipeline=_GAP,
            var="clearance_mm",
            range=(0.1, 1.0),
            constraint="min_gap_mm >= 0.35mm",
        )
    data = env["data"]
    assert data["best"] == pytest.approx(1.0) and data["converged"] is False
    table = data["evaluations"]
    assert table["cols"] == ["clearance_mm", "objective", "constraint_ok", "error"]
    rows = {round(r[0], 6): r for r in table["rows"]}
    assert rows[0.55][2] is None and rows[0.55][3].startswith("fit: E_GEOM_OP_FAILED")
    assert rows[0.1][2] is False and rows[1.0][2] is True and len(rows) == 3
    assert [w["code"] for w in env["warn"]] == ["W_RUNS_ERRORED"] and "errored" in env["summary"]

    def low(**p: Any) -> dict[str, float]:
        if p["clearance_mm"] < 0.5:
            raise CadError("E_GEOM_OP_FAILED", "the fit failed", "move the clearance")
        return {"min_gap_mm": p["clearance_mm"]}

    with stub_op("x.searchtest.gap", fn=low):
        res = call("design.search", pipeline=_GAP, var="clearance_mm", range=(0.1, 1.0), constraint="min_gap_mm >= 0.2")
    assert "best" not in res.data and res.data["converged"] is False and "errored" in res.summary

    def always(**p: Any) -> dict[str, float]:
        raise CadError("E_GEOM_OP_FAILED", "the fit failed", "move the clearance")

    with stub_op("x.searchtest.gap", fn=always), pytest.raises(CadError) as info:
        call("design.search", pipeline=_GAP, var="clearance_mm", range=(0.1, 1.0), constraint="min_gap_mm >= 0.2")
    assert info.value.code == "E_GEOM_OP_FAILED" and "every run" in info.value.msg


def test_unknown_names(ws: Any) -> None:
    """Names no step can produce are E_EXPR_INVALID before anything runs, with did_you_mean from the steps' declared
    returns: vol returns volume_mm3, so vol.volume_mm, a bare volume_mm and steps.vul are rejected; a metric two
    steps return is ambiguous as a bare name."""
    pipe = json.dumps(
        {
            "cadforai": 1,
            "name": "two",
            "vars": {"s": 1.0},
            "steps": {
                "vol": {"op": "x.searchtest.vol", "with": {"s": "$vars.s"}},
                "vol2": {"op": "x.searchtest.vol", "with": {"s": "$vars.s"}},
            },
        }
    )
    with stub_op("x.searchtest.vol", returns={"volume_mm3": 1000.0}) as calls:
        for constraint, close in (
            ("vol.volume_mm >= 7000", "vol.volume_mm3"),
            ("volume_mm >= 7000", "volume_mm3"),
            ("steps.vul.data.volume_mm3 > 0", "vol"),
            ("volume_mm3 >= 7000", "vol.volume_mm3"),
        ):
            with pytest.raises(CadError) as info:
                call("design.search", pipeline=pipe, var="s", range=(1, 2), constraint=constraint)
            assert info.value.code == "E_EXPR_INVALID" and info.value.param == "constraint", constraint
            assert close in info.value.did_you_mean, (constraint, info.value.did_you_mean)
        with pytest.raises(CadError) as info:
            call("design.search", pipeline=pipe, var="s", range=(1, 2), goal="max", objective="vol.mas_g")
        assert info.value.param == "objective"
    assert calls == []


@pytest.mark.parametrize("limit", [0.3, 0.5, 0.6, 0.8])
@pytest.mark.parametrize("name", ["t_mm", "t"])
def test_the_printed_best_meets_its_limit(ws: Any, limit: float, name: str) -> None:
    """A cantilever of 100 x 20 x t mm (E 2000 MPa) sags 5000 / t^3 mm under 50 N. The agent puts the thickness of the
    reply back into the recipe; four digits of it missed the limit in every other case."""

    def recipe(value: float) -> dict[str, Any]:
        beam = {"case": "cantilever_end", "length_mm": 100, "load_n": 50, "e_mpa": 2000}
        beam |= {"i_mm4": f"=20*vars.{name}**3/12", "c_mm": f"=vars.{name}/2"}
        steps = {"b": {"op": "calc.beam", "with": beam, "assert": [f"max_deflection_mm <= {limit}"]}}
        return {"cadforai": 1, "name": "plate", "vars": {name: value}, "steps": steps}

    asked = {"pipeline": recipe(30.0), "objective": f"vars.{name}"}
    limits = [f"b.max_deflection_mm <= {limit}"]
    found = [
        envelope("design.search", pipeline=recipe(30.0), var=name, range=[1, 60], constraint=limits[0])["data"]["best"],
        envelope("design.optimize", **asked, vars={name: [1, 60]}, constraints=limits)["data"]["best"][name],
    ]
    for thickness in found:
        assert thickness == pytest.approx((5000 / limit) ** (1 / 3), abs=0.02)
        assert envelope("design.run", pipeline=recipe(thickness))["verdict"] != "fail"
