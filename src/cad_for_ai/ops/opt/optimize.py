"""Parameter fitting and minimum-compliance material distribution."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength, ProfileRef, Ratio, SolidIn


@op(
    "opt.topology",
    version="1.0.0",
    produces="mesh",
    derives="model",
    returns={
        "initial_compliance_j": Metric("j", "compliance of the unsimplified solid"),
        "voxel_mm": Metric("mm", "cell size"),
        "kept_cells": Metric("count", "retained cells"),
        "cells": Metric("count", "design space cells"),
        "preserved_cells": Metric("count", "frozen load and fixture cells"),
        "selected_iteration": Metric("count", "density update with the stiffest verified projection"),
        "iterations": Metric("count", "density iterations run"),
        "history": Metric("table", "iteration, relaxed compliance, volume share and largest update", shape="table"),
        "target_ratio": Metric("ratio", "requested material fraction"),
        "converged": Metric("bool", "whether the density change reached tolerance"),
        "volume_ratio": Metric("ratio", "volume of the result over the design space", priority=0),
        "compliance_j": Metric("j", "compliance (work of the loads) of the result"),
    },
    acceptance=[
        Case(
            params={
                "model": "fixture:box:x_mm=100,y_mm=20,z_mm=10",
                "fixtures": ["faces(min=x)"],
                "loads": [{"faces": "faces(max=x)", "force_n": [0, 0, -100]}],
                "volume_ratio": 0.4,
                "material": "material:steel_generic",
            },
            expect={"volume_ratio": (0.4, 0.01)},
            derivation="a cantilever block optimised at volume ratio 0.4 meets the volume constraint: 0.4 +- 1 %",
        )
    ],
    stability="stable",
    cost="heavy",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PARAM_MISSING",
        "E_PROFILE_INVALID",
        "E_TOO_LARGE",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_MODEL_INVALID",
        "W_ESTIMATE",
    ],
    keywords=[
        "topology optimization",
        "lightweight",
        "lighter",
        "stiff",
        "material removal",
        "minimum compliance",
        "SIMP",
        "load path",
    ],
    validated_by=[
        "tests/ops/opt/test_topology.py::test_volume_budget",
        "tests/ops/opt/test_topology.py::test_topology_inputs",
    ],
    accepts=("mesh", "brep"),
    mem_mb=2400,
)
def topology(
    ctx: Ctx,
    model: SolidIn,
    fixtures: list[str],
    loads: list[dict],
    volume_ratio: Ratio,
    material: ProfileRef,
    voxel_mm: PosLength | None = None,
    iterations: int = 70,
) -> Result:
    """Topology optimisation of a design space under loads at a target volume ratio.

    Args:
        model: the design space.
        fixtures: faces held fixed (selectors).
        loads: loads as {"faces": selector, "force_n": [x, y, z]}.
        volume_ratio: target volume over the design space volume.
        material: material profile (e_mpa, poisson_ratio).
        voxel_mm: edge of the design cells. Default uses the part size.
        iterations: maximum density updates.

    Notes:
        A filtered density solve proposes a connected voxel design with retained fixture and load cells.
        Compliance is re-solved after conversion to solid cells. Recheck the exported shape on a finer grid.
    """
    from cad_for_ai.lib.fe.topology import topology as reduce_volume

    return reduce_volume(ctx, model, fixtures, loads, volume_ratio, material, voxel_mm, iterations)


@op(
    "opt.parameters",
    version="1.0.0",
    examples=[
        Example(
            {
                "pipeline": '{"cadforai":1,"name":"bowl","vars":{"x":0},"steps":{"f":{"op":"calc.expr","with":{"expr":"(x-3)**2","vars":{"x":"=vars.x"}}}}}',
                "vars": {"x": [0, 10]},
                "objective": "steps.f.data.value",
                "method": "nelder_mead",
            },
            expect={"best.x": (3, 0.01), "value": (0, 0.001)},
            note="Integer x from 0 to 10. The minimum of (x - 3)^2 is zero at 3.",
        ),
    ],
    returns={
        "converged": Metric("bool", "whether the search completed its stopping rule with a known feasible result"),
        "feasible_count": Metric("count", "number of feasible designs evaluated"),
        "unknown_count": Metric("count", "runs with missing or errored evidence"),
        "search_method": Metric("str", "search method actually used"),
        "best": Metric("factor", "best value of each variable", shape="map", priority=0, exact=True),
        "value": Metric("factor", "objective at the best point", priority=0),
        "evaluations": Metric("count", "pipeline runs"),
    },
    acceptance=[
        Case(
            params={
                "pipeline": "opt_quadratic.cadforai.json",
                "vars": {"x": [0, 10]},
                "objective": "steps.f.data.value",
                "method": "nelder_mead",
            },
            expect={"best.x": (3.0, 0.01 / 3)},  # |x - 3| <= 0.01
            derivation="minimise (x - 3)^2 over [0, 10]: the analytic minimum is x = 3 (+- 0.01)",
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
    keywords=["parameter tuning", "search variables", "Nelder Mead", "COBYLA", "minimize objective"],
    validated_by=[
        "tests/ops/design/test_optimization.py::test_parameter_methods",
        "tests/ops/design/test_optimization.py::test_original_file_case",
    ],
    runs_in="main",
    cacheable=False,
    deterministic=False,
)
def parameters(
    ctx: Ctx,
    pipeline: str | dict,
    vars: dict,
    objective: str,
    method: Literal["nelder_mead", "cobyla"] = "nelder_mead",
    max_evals: int = 80,
    integer_vars: list[str] | None = None,
) -> Result:
    """Minimise an objective of a pipeline over its variables.

    Args:
        pipeline: workspace pipeline file, object or JSON text.
        vars: variable -> [low, high] bounds.
        objective: expression over the run (steps.<id>.data.<metric>, vars.<x>) to minimise.
        method: nelder_mead or cobyla.
        max_evals: maximum number of distinct runs.
        integer_vars: variables restricted to integers. Defaults to integer pipeline values, [] forces continuous search.

    Notes:
        Accepts a workspace pipeline or inline JSON. The compact result links to files.history for all trials.
        Use design.optimize for additional constraints. A local search may miss better regions.
    """
    from cad_for_ai.pipeline.optimize import optimize

    return optimize(ctx, pipeline, vars, objective, [], max_evals, method, integer_vars, compact=True)
