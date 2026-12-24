"""Constrained optimization over validated pipeline runs."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result

_CANTILEVER = (
    '{"cadforai": 1, "name": "cantilever", "vars": {"h_mm": 10}, "steps": {"beam": {"op": "calc.beam", "with": '
    '{"case": "cantilever_end", "length_mm": 100, "load_n": 10, "e_mpa": 2000, "i_mm4": "=vars.h_mm ** 4 / 12", '
    '"c_mm": "=vars.h_mm / 2"}}}}'
)


@op(
    "design.optimize",
    version="1.0.0",
    returns={
        "converged": Metric("bool", "whether the search completed its stopping rule with a known feasible result"),
        "feasible_count": Metric("count", "number of feasible designs evaluated"),
        "unknown_count": Metric("count", "runs with missing or errored evidence"),
        "search_method": Metric("str", "search method actually used"),
        "best": Metric("factor", "the vars at the optimum, var -> value", shape="map", exact=True),
        "value": Metric("factor", "the objective at the optimum"),
        "evaluations": Metric("table", "every run: <vars> objective feasible", shape="table"),
    },
    acceptance=[
        Case(
            params={
                "pipeline": _CANTILEVER,
                "vars": {"h_mm": [1.0, 20.0]},
                "objective": "vars.h_mm ** 2",
                "constraints": ["beam.max_deflection_mm <= 2"],
                "max_evals": 50,
            },
            expect={"best.h_mm": (10.0, 1e-3)},
            derivation="square section mass ~ h^2; F L^3 / (3 E h^4/12) = 2 with L100, E2000, F10 -> h^4 = 1e4, h 10",
        )
    ],
    stability="stable",
    cost="heavy",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PIPELINE_INVALID",
        "E_EXPR_INVALID",
        "E_TOO_LARGE",
        "W_RUNS_ERRORED",
    ],
    keywords=["constrained optimization", "minimum mass", "design space", "pipeline variables", "COBYLA"],
    validated_by=[
        "tests/ops/design/test_optimization.py::test_constrained",
        "tests/ops/design/test_optimization.py::test_errors_and_budget",
    ],
    runs_in="main",
    cacheable=False,
    deterministic=False,
)
def optimize(
    ctx: Ctx,
    pipeline: str | dict,
    vars: dict,
    objective: str,
    constraints: list[str] = [],  # noqa: B006 - the documented signature; never mutated
    max_evals: int = 50,
    integer_vars: list[str] | None = None,
) -> Result:
    """Minimise an objective over several pipeline vars subject to constraints.

    Args:
        pipeline: a workspace pipeline file, object or JSON text.
        vars: var -> [low, high] bounds of the design vars.
        objective: an expression over one run to minimise, e.g. "mass.mass_g" or "vars.h_mm ** 2".
        constraints: expressions that must hold, e.g. "beam.max_deflection_mm <= 2".
        max_evals: the most pipeline runs.
        integer_vars: variables restricted to integers. Defaults to integer pipeline values, [] forces continuous search.

    Notes:
        Bounds are inclusive. Uses COBYLA with a memo of actual runs. Small integer grids are enumerated.
        Only feasible evaluated points can win. Check converged and unknown_count. No global optimum is guaranteed.
    """
    from cad_for_ai.pipeline.optimize import optimize as minimize_design

    return minimize_design(ctx, pipeline, vars, objective, constraints, max_evals, "cobyla", integer_vars)
