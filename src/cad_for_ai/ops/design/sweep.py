"""design.sweep: run a pipeline at every point of a grid of vars, in parallel, and tabulate chosen metrics."""

from __future__ import annotations

import json
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.pipeline import composite as _composite  # noqa: F401 - installs the composite-op loader

# The example pipeline: compact JSON text with an "=" expression instead of a "$" reference, so that the describe
# example survives a POSIX shell (no "$" inside its double quotes); a box of edge s has V = s^3.
_CUBE = json.dumps(
    {
        "cadforai": 1,
        "name": "c",
        "vars": {"s": 10.0},
        "steps": {"c": {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": "=[vars.s]*3"}}},
    },
    separators=(",", ":"),
)


def evaluate_metrics(states: Any, vars_: dict[str, Any], metrics: list[str]) -> tuple[list[Any], list[str]]:
    """(value of each metric expression over one run, None when it cannot be read; the read errors)."""
    from cad_for_ai.core.expr import compile_expr, evaluate
    from cad_for_ai.pipeline.explore import metric_env

    steps: dict[str, Any] = {}
    grouped: dict[str, list[Any]] = {}
    for st in states:
        if st.env is None:
            continue
        grouped.setdefault(st.node.base, []).append(st)
    for base, items in grouped.items():
        if items[0].node.index is not None:
            items.sort(key=lambda s: s.node.index or 0)
            steps[base] = [s.env for s in items]
        else:
            steps[base] = items[0].env
    env = metric_env(steps, vars_)
    out: list[Any] = []
    errors: list[str] = []
    for src in metrics:
        try:
            out.append(evaluate(compile_expr(src), env))
        except CadError as err:
            out.append(None)
            errors.append(f"{src}: {err.msg}")
    return out, errors


@op(
    "design.sweep",
    version="1.0.0",
    returns={
        "rows": Metric(
            "table",
            "one row per grid point: <vars> <metrics> verdict (null when the pipeline checks nothing)",
            shape="table",
            priority=0,
        ),
        "evaluations": Metric("count", "pipeline runs", priority=0),
    },
    cost="heavy",
    runs_in="main",
    cacheable=False,
    deterministic=False,
    stability="stable",
    errors=("E_PIPELINE_INVALID", "E_EXPR_INVALID", "E_PARAM_RANGE", "W_RUNS_ERRORED"),
    keywords=("parameter sweep", "grid", "design of experiments", "explore", "table", "variants"),
    validated_by=(
        "tests/ops/design/test_sweep.py::test_3x3_grid_returns_9_rows",
        "tests/ops/design/test_sweep.py::test_grid_points_run_in_parallel",
        "tests/ops/design/test_sweep.py::test_metrics_read_step_data",
        "tests/ops/design/test_sweep.py::test_unknown_names_are_rejected",
    ),
    examples=[
        Example(
            {"pipeline": _CUBE, "grid": {"s": [10, 20]}, "metrics": ["c.volume_mm3"]},
            expect={"evaluations": (2, 0.0)},
            note="a box of edge s: V = s^3 = 1000 and 8000 mm3",
        )
    ],
)
def sweep(ctx: Ctx, pipeline: str | dict, grid: dict[str, list], metrics: list[str]) -> Result:
    """Run a pipeline at every grid point of its vars in parallel and tabulate metrics.

    Args:
        pipeline: a workspace file, or the pipeline (object or JSON text).
        grid: var -> values; every combination runs.
        metrics: expressions per run, e.g. "mass.mass_g".

    Notes:
        Points run in parallel on the pool's workers. Unknown vars or metric names are errors. W_RUNS_ERRORED names
        metrics a run cannot read (null: its step errored) and assertions that cannot be judged (the run fails).
    """
    from cad_for_ai.lib.intent.compile import failed_step, least_exact
    from cad_for_ai.pipeline.calls import available_workers, run_parallel
    from cad_for_ai.pipeline.execute import critical_warnings, run_pipeline
    from cad_for_ai.pipeline.explore import grid_points, reject_unknown_names
    from cad_for_ai.pipeline.load import check_var_names, load_pipeline, load_plugins_of

    if not grid:
        raise CadError("E_PARAM_RANGE", "grid is empty", "pass var -> list of values", param="grid")
    for key, values in grid.items():
        if not isinstance(values, list) or not values:
            raise CadError("E_PARAM_TYPE", f"grid.{key} must be a non-empty list", "pass var -> [values]", param="grid")
    if not metrics:
        raise CadError("E_PARAM_RANGE", "metrics is empty", "name at least one metric", param="metrics")
    from cad_for_ai.core.expr import compile_expr

    for src in metrics:
        compile_expr(src)  # E_EXPR_INVALID with the column
    spec = load_pipeline(ctx, pipeline, None, extra_vars=tuple(grid))
    check_var_names(spec, grid, "grid")
    for src in metrics:
        reject_unknown_names(spec, src, "metrics")
    load_plugins_of(ctx, spec)
    points = grid_points(grid)
    workers = available_workers(ctx)
    states: list[Any] = []
    unread: list[str] = []
    unjudged: list[str] = []
    lost: list[Any] = []  # the step of each run that has no result

    def one(point: dict[str, Any]) -> list[Any]:
        outcome = run_pipeline(ctx, spec, vars_override=point, baseline="none", workers=1, record=False)
        values, errors = evaluate_metrics(outcome.states, {**spec.vars, **point}, list(metrics))
        states.extend(outcome.states)
        failed = [f for f in outcome.failed if "error" in f]
        where = ", ".join(f"{k}={point[k]}" for k in grid)
        lost.extend([step for step in [failed_step({"data": {"failed": outcome.failed}})] if step is not None])
        if errors:
            unread.append(
                f"{where} ({failed[0]['step']}: {failed[0]['error']})" if failed else f"{where} ({errors[0]})"
            )
        elif failed and "assert" in failed[0]:
            unjudged.append(f"{where} ({failed[0]['step']}: {failed[0]['assert']}: {failed[0]['error']})")
        return [*[point[k] for k in grid], *values, outcome.verdict]

    rows = run_parallel(ctx, one, points, workers)
    ctx.progress(1.0, f"{len(points)}/{len(points)} grid points")
    for w in critical_warnings(states, runs=len(points)):
        ctx.warn(str(w["code"]), str(w["msg"]))
    if unread:
        listed = "; ".join(unread[:3])
        ctx.warn("W_RUNS_ERRORED", f"{len(unread)} of {len(points)} runs left metrics null: {listed}"[:300])
    if unjudged:
        text = (
            f"{len(unjudged)} of {len(points)} runs have an assertion that cannot be judged: {min(unjudged, key=len)}"
        )
        ctx.warn("W_RUNS_ERRORED", text[:300])
    verdicts = [r[-1] for r in rows]
    failing = sum(1 for v in verdicts if v == "fail")
    summary = f"{len(rows)} runs of {spec.name}: {len(rows) - failing} without failures, {failing} failing"
    if unread:
        summary += f", {len(unread)} with null metrics"
    if unjudged:
        summary += f", {len(unjudged)} with an unreadable assertion"
    return Result(
        data={"rows": {"cols": [*grid.keys(), *metrics, "verdict"], "rows": rows}, "evaluations": len(rows)},
        summary=summary,
        method=least_exact([s.method for s in states]),
        raw={"failed": lost[:1] if len(lost) == len(points) else []},  # some that fail are what a sweep is for
    )
