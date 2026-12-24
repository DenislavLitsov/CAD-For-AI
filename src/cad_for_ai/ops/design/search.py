"""design.search: find the boundary value of one var that meets a constraint, or the var that minimises or
maximises an objective (bisection and golden-section search over pipeline runs)."""

from __future__ import annotations

import json
import math
from typing import Any, Literal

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


@op(
    "design.search",
    version="1.0.0",
    returns={
        "best": Metric("factor", "the var value found (in the var's own unit)", priority=0, exact=True),
        "value": Metric("factor", "objective at best (boundary: the constraint's left side)", priority=0),
        "evaluations": Metric("table", "every run: <var> objective constraint_ok (null: errored) [error]", "table"),
        "converged": Metric("bool", "the bracket is narrower than tol"),
    },
    cost="heavy",
    runs_in="main",
    cacheable=False,
    deterministic=False,
    stability="stable",
    errors=("E_PIPELINE_INVALID", "E_EXPR_INVALID", "W_RUNS_ERRORED"),
    keywords=("optimize", "bisection", "golden section", "minimum", "maximum", "threshold", "boundary", "search"),
    validated_by=(
        "tests/ops/design/test_search.py::test_int_var",
        "tests/ops/design/test_search.py::test_errored_runs",
        "tests/ops/design/test_search.py::test_unknown_names",
        "tests/ops/design/test_search.py::test_int_golden",
        "tests/ops/design/test_search.py::test_smallest_clearance_meeting_min_gap",
        "tests/ops/design/test_search.py::test_golden_section_minimum",
        "tests/ops/design/test_search.py::test_boundary_without_transition",
        "tests/ops/design/test_search.py::test_every_evaluation_cached",
    ),
    examples=[
        Example(
            {"pipeline": _CUBE, "var": "s", "range": (10.0, 30.0), "constraint": "c.volume_mm3 >= 8000"},
            expect={"best": (20.0, 0.01)},
            note="the smallest edge s of a box with V = s^3 >= 8000 mm3: s = 20.00",
        )
    ],
)
def search(
    ctx: Ctx,
    pipeline: str | dict,
    var: str,
    range: tuple[float, float],
    goal: Literal["min", "max", "boundary"] = "boundary",
    constraint: str | None = None,
    objective: str | None = None,
    tol: float = 0.01,
    max_evals: int = 20,
) -> Result:
    """Search a pipeline var: constraint boundary, minimum or maximum.

    Args:
        pipeline: a workspace file, or the pipeline.
        var: a var of the pipeline.
        range: [low, high].
        goal: bisection, or golden section.
        constraint: e.g. "c.volume_mm3 >= 8000".
        objective: to minimise / maximise.
        tol: stop width.
        max_evals: most runs.

    Notes:
        A run that errors is unknown, never infeasible.
    """
    from cad_for_ai.core.expr import compile_expr, evaluate
    from cad_for_ai.lib.intent.compile import assess, least_exact
    from cad_for_ai.pipeline.execute import critical_warnings, run_pipeline
    from cad_for_ai.pipeline.explore import Evaluation, Memo, boundary, golden, metric_env, reject_unknown_names
    from cad_for_ai.pipeline.load import load_pipeline, load_plugins_of

    lo, hi = float(range[0]), float(range[1])
    if not (math.isfinite(lo) and math.isfinite(hi)) or hi <= lo:
        raise CadError(
            "E_PARAM_RANGE",
            f"range must be [low, high] with low < high, got {list(range)}",
            "swap them",
            param="range",
            retry={"range": [min(lo, hi), max(lo, hi)]} if lo != hi else None,
        )
    if not (tol > 0):
        raise CadError("E_PARAM_RANGE", "tol must be > 0", "pass tol > 0", param="tol")
    if max_evals < 3:
        raise CadError("E_PARAM_RANGE", "max_evals must be >= 3", "pass max_evals >= 3", param="max_evals")
    if goal == "boundary" and not constraint:
        raise CadError(
            "E_PARAM_MISSING", "goal boundary needs a constraint", "pass constraint='...'", param="constraint"
        )
    if goal in ("min", "max") and not objective:
        raise CadError("E_PARAM_MISSING", f"goal {goal} needs an objective", "pass objective='...'", param="objective")
    c_expr = compile_expr(constraint) if constraint else None
    o_expr = compile_expr(objective) if objective else None
    spec = load_pipeline(ctx, pipeline, None, extra_vars=(var,))
    if var not in spec.vars:
        raise CadError(
            "E_PARAM_RANGE",
            f"pipeline {spec.name} has no var {var!r}",
            "pass a key of the pipeline's vars",
            param="var",
            allowed=sorted(spec.vars),
            did_you_mean=_close(var, sorted(spec.vars)),
        )
    for name, src in (("constraint", constraint), ("objective", objective)):
        if src:
            reject_unknown_names(spec, src, name)  # E_EXPR_INVALID before anything runs
    load_plugins_of(ctx, spec)
    integer = isinstance(spec.vars[var], int) and not isinstance(spec.vars[var], bool)
    width = max(tol, 1.0) if integer else tol  # an int var cannot be split finer than 1
    states: list[Any] = []

    def run_at(x: float) -> Evaluation:
        value: Any = int(x) if integer else x
        outcome = run_pipeline(ctx, spec, vars_override={var: value}, baseline="none", record=False)
        states.extend(outcome.states)
        steps: dict[str, Any] = {}
        for st in outcome.states:
            if st.env is None:
                continue
            if st.node.index is not None:
                steps.setdefault(st.node.base, []).append(st.env)
            else:
                steps[st.node.base] = st.env
        env = metric_env(steps, {**spec.vars, var: value})
        errors = [f for f in outcome.failed if "error" in f]
        ctx.progress(min(0.99, memo.count / max(1, max_evals)), f"{memo.count}/{max_evals} {var}={value}")
        if errors:
            first = errors[0]
            text = f"{first['step']}: {first['error']} {first.get('msg', '')}".strip()
            return Evaluation(float(value), None, None, outcome.verdict, text[:120], str(first["error"]))
        obj: float | None = None
        if o_expr is not None:
            try:
                raw = evaluate(o_expr, env)
            except CadError as err:
                return Evaluation(float(value), None, None, outcome.verdict, f"objective: {err.msg}", err.code)
            obj = float(raw) if isinstance(raw, (int, float)) and not isinstance(raw, bool) else None
        ok: bool | None = True
        if c_expr is not None:
            out = assess(c_expr, env, near_policy="warn")
            if out.error:
                return Evaluation(
                    float(value), obj, None, outcome.verdict, f"constraint: {out.error}", "E_EXPR_INVALID"
                )
            ok = bool(out.result)
            if o_expr is None and isinstance(out.value, (int, float)) and not isinstance(out.value, bool):
                obj = float(out.value)
        return Evaluation(float(value), obj, ok, outcome.verdict, None)

    memo = Memo(run_at, snap=(lambda x: float(round(x))) if integer else float, check=ctx.check_cancel)
    if goal == "boundary":
        best, converged, note = boundary(memo, lo, hi, width, max_evals)
    else:
        best, converged, note = golden(memo, lo, hi, width, max_evals, maximize=goal == "max")
    errored = memo.errored
    if errored and len(errored) == memo.count:  # nothing was learnt: the first run's own error
        first = errored[0]
        expr_side = str(first.error).split(":", 1)[0]
        raise CadError(
            first.code or "E_INTERNAL",
            f"every run of the search errored; at {var}={first.x:g}: {first.error}",
            "run the pipeline once with design.run at a value of the range and fix the step or expression named",
            param=expr_side if expr_side in ("constraint", "objective") else "pipeline",
        )
    for w in critical_warnings(states, runs=memo.count):
        ctx.warn(str(w["code"]), str(w["msg"]))
    cols = [var, "objective", "constraint_ok"]
    rows = [[ev.x, ev.objective, ev.ok] for ev in memo.rows]
    if errored:
        cols.append("error")
        rows = [[*row, ev.error] for row, ev in zip(rows, memo.rows)]
        listed = ", ".join(f"{var}={ev.x:g} ({ev.error})" for ev in errored[:3])
        ctx.warn("W_RUNS_ERRORED", f"{len(errored)} of {memo.count} runs errored, so unknown: {listed}"[:300])
    data: dict[str, Any] = {"evaluations": {"cols": cols, "rows": rows}, "converged": bool(converged)}
    if best is not None:
        data["best"] = best.x
        if best.objective is not None:
            data["value"] = best.objective
        summary = f"{var} = {best.x:.6g} ({note}); {memo.count} runs{'' if converged else ', not converged'}"
    else:
        summary = f"no {var} found in [{lo:g}, {hi:g}]: {note}; {memo.count} runs"
    return Result(
        data=data, summary=summary[:160], method=least_exact([s.method for s in states]), accuracy={"best": width}
    )


def _close(name: str, known: list[str]) -> list[str]:
    import difflib

    return difflib.get_close_matches(name, known, n=3, cutoff=0.6)
