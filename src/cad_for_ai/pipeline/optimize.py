"""Bounded multi-variable search over the ordinary validated design pipeline.

Only distinct, in-bounds pipeline runs consume the user's evaluation budget.
Both optimizers return an actually evaluated feasible point. A failed operation
is an unknown evaluation and cannot win, even if an earlier step has a value.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.expr import compile_expr, evaluate
from cad_for_ai.core.result import Result
from cad_for_ai.lib.intent.compile import assess, least_exact
from cad_for_ai.pipeline.execute import checks_passed, critical_warnings, run_pipeline
from cad_for_ai.pipeline.explore import metric_env, reject_unknown_names
from cad_for_ai.pipeline.load import load_pipeline, load_plugins_of

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx


@dataclass(frozen=True)
class Trial:
    values: tuple[float, ...]
    objective: float | None
    feasible: bool | None
    margins: tuple[float, ...]
    verdict: str | None
    error: str | None = None
    code: str | None = None
    judged: int = 0  # constraints, assertions and step verdicts evaluated
    held: int = 0  # those that pass


class _Budget(Exception):
    """The last permitted trial is already in the memo."""


def _bounds(
    spec: Any, limits: dict, integer_vars: list[str] | None
) -> tuple[list[str], list[tuple[float, float]], set[str]]:
    if not 1 <= len(limits) <= 32:
        raise CadError(
            "E_PARAM_RANGE",
            "need from 1 to 32 design variables",
            "pass vars with finite [low, high] pairs",
            param="vars",
        )
    names = sorted(limits)
    discrete = {key for key in names if type(spec.vars.get(key)) is int} if integer_vars is None else set(integer_vars)
    if not discrete <= set(names):
        raise CadError(
            "E_PARAM_RANGE",
            "unbounded integer variable",
            "give bounds for every integer variable",
            param="integer_vars",
        )
    bounds = []
    for name in names:
        if name not in spec.vars or type(spec.vars[name]) not in (int, float):
            raise CadError(
                "E_PARAM_RANGE",
                f"{name!r} is not a numeric pipeline variable",
                "choose a numeric variable",
                param="vars",
                allowed=sorted(spec.vars),
            )
        span = limits[name]
        if (
            not isinstance(span, (list, tuple))
            or len(span) != 2
            or not all(type(x) in (float, int) and math.isfinite(x) for x in span)
            or span[1] <= span[0]
            or not math.isfinite(span[1] - span[0])
        ):
            raise CadError(
                "E_PARAM_RANGE",
                f"invalid bounds on {name!r}",
                "give finite increasing [low, high] numbers",
                param="vars",
            )
        lo, hi = span
        if name in discrete:
            lo, hi = math.ceil(lo), math.floor(hi)
            if hi < lo:
                raise CadError(
                    "E_PARAM_RANGE",
                    f"no integer in the bounds of {name!r}",
                    "include an integer or set integer_vars=[]",
                    param="vars",
                )
        bounds.append((lo, hi))
    return names, bounds, discrete


def optimize(
    ctx: Ctx,
    pipeline: str | dict,
    limits: dict,
    objective: str,
    constraints: list[str],
    max_evals: int,
    method: str,
    integer_vars: list[str] | None,
    *,
    compact: bool = False,
) -> Result:
    import numpy as np
    from scipy.optimize import minimize

    if not 3 <= max_evals <= 1000:
        raise CadError("E_PARAM_RANGE", "invalid evaluation budget", "use 3 to 1000 distinct runs", param="max_evals")
    if len(constraints) > 64:
        raise CadError("E_TOO_LARGE", "too many constraints", "use at most 64 expressions")
    objective_expr = compile_expr(objective)
    constraint_exprs = [compile_expr(s) for s in constraints]
    spec = load_pipeline(ctx, pipeline, None, extra_vars=tuple(limits))
    names, bounds, integers = _bounds(spec, limits, integer_vars)
    if spec.matrix:
        raise CadError(
            "E_PARAM_CONFLICT",
            "the pipeline already contains a matrix",
            "optimise a single run without a matrix",
            param="pipeline",
        )
    if any(step.op in ("design.optimize", "opt.parameters") for step in spec.steps.values()):
        raise CadError(
            "E_PARAM_CONFLICT", "an optimizer cannot run itself", "use the underlying design steps", param="pipeline"
        )
    for field, expression in [("objective", objective), *(("constraints", s) for s in constraints)]:
        reject_unknown_names(spec, expression, field)
    load_plugins_of(ctx, spec)
    memo: dict[tuple[float, ...], Trial] = {}
    warnings = {}
    methods = set()

    def run(values: tuple[float, ...]) -> Trial:
        if values in memo:
            return memo[values]
        if len(memo) >= max_evals:
            raise _Budget
        ctx.check_cancel()
        ctx.progress(len(memo) / max_evals, f"evaluating design {len(memo) + 1}/{max_evals}")
        point = dict(zip(names, values))
        outcome = run_pipeline(ctx, spec, vars_override=point, baseline="none", record=False)
        for warning in critical_warnings(outcome.states):
            warnings.setdefault(warning["code"], warning["msg"])
        steps: dict[str, Any] = {}
        for state in outcome.states:
            methods.add(state.method)
            if state.env is None:
                continue
            if state.node.index is not None:
                steps.setdefault(state.node.base, []).append(state.env)
            else:
                steps[state.node.base] = state.env
        failed = next((failure for failure in outcome.failed if "error" in failure), None)
        if failed:
            message = f"{failed['step']}: {failed['error']} {failed.get('msg', '')}"
            trial = Trial(values, None, None, (), outcome.verdict, message[:180], failed["error"])
        elif outcome.verdict == "incomplete" or not outcome.ran:
            trial = Trial(values, None, None, (), outcome.verdict, "no complete pipeline result", "E_PIPELINE_INVALID")
        else:
            env = metric_env(steps, {**spec.vars, **point})
            try:
                raw = evaluate(objective_expr, env)
                if type(raw) not in (int, float) or not math.isfinite(raw):
                    raise CadError(
                        "E_EXPR_INVALID", "objective must produce a finite scalar", "choose a numeric step result"
                    )
                margins = []
                valid = outcome.verdict != "fail"
                held = outcome.held
                for expr in constraint_exprs:
                    check = assess(expr, env)
                    if check.error:
                        raise CadError("E_EXPR_INVALID", check.error, "check the constraint expression")
                    valid &= check.result
                    held += check.result
                    if check.margin is not None and type(check.limit) in (int, float):
                        margins.append(float(check.margin) / max(1.0, abs(check.limit)))
                    else:
                        margins.append(1.0 if check.result else -1.0)
                trial = Trial(
                    values,
                    float(raw),
                    valid,
                    tuple(margins),
                    outcome.verdict,
                    judged=outcome.judged + len(constraint_exprs),
                    held=held,
                )
            except CadError as err:
                trial = Trial(values, None, None, (), outcome.verdict, err.msg[:180], err.code)
        memo[values] = trial
        return trial

    low, high = np.asarray(bounds, dtype=float).T
    span = high - low
    initial = np.asarray([spec.vars[key] for key in names], dtype=float)
    start = np.clip((initial - low) / np.where(span > 0, span, 1), 0, 1)

    def decode(x: Any) -> tuple[float, ...]:
        values = np.clip(low + np.clip(x, 0, 1) * span, low, high)
        return tuple(round(float(val)) if k in integers else float(val) for k, val in zip(names, values))

    def cost(x: Any) -> float:
        item = run(decode(x))
        if item.objective is None or item.verdict == "fail":
            return 1e100
        return item.objective

    def residuals(x: Any) -> np.ndarray:
        item = run(decode(x))
        if item.feasible is None or item.verdict == "fail":
            return np.full(len(constraints), -1.0)
        return np.asarray(item.margins)

    converged = False
    algorithm = method
    try:
        # A small finite domain admits an exact answer and a complete audit trail.
        if len(integers) == len(names) and math.prod(b - a + 1 for a, b in bounds) <= max_evals:
            algorithm = "enumeration"
            for point in itertools.product(*(range(int(a), int(b) + 1) for a, b in bounds)):
                run(point)
            converged = True
        else:
            run(decode(start))
            domain = [(0.0, 1.0)] * len(names)
            if method == "nelder_mead":
                simplex = np.tile(start, (len(names) + 1, 1))
                for i, x in enumerate(start):
                    simplex[i + 1, i] += 0.15 if x <= 0.5 else -0.15
                answer = minimize(
                    cost,
                    start,
                    method="Nelder-Mead",
                    bounds=domain,
                    options={"initial_simplex": simplex, "xatol": 1e-6, "fatol": 1e-10, "maxfev": max_evals * 3},
                )
            else:
                checks = [{"type": "ineq", "fun": residuals}] if constraints else []
                answer = minimize(
                    cost,
                    start,
                    method="COBYLA",
                    bounds=domain,
                    constraints=checks,
                    options={"maxiter": max(max_evals * 2, len(names) + 2), "rhobeg": 0.25, "tol": 1e-6, "catol": 1e-9},
                )
            converged = bool(answer.success) and not integers
            # Probe both limits in one dimension so that a monotone design
            # has an evaluated endpoint even if the simplex became degenerate.
            if len(names) == 1 and len(memo) + 2 <= max_evals:
                run(decode([0.0]))
                run(decode([1.0]))
            if integers:
                # Quantization creates plateaus. Polish one integer step
                # at a time without claiming convergence on unexplored cells.
                for _ in range(max_evals):
                    candidates = [item for item in memo.values() if item.feasible]
                    if not candidates:
                        break
                    winner = min(candidates, key=lambda it: float(it.objective))
                    count = len(memo)
                    for i, key in enumerate(names):
                        if key in integers:
                            for sign in (-1, 1):
                                neighbor = list(winner.values)
                                neighbor[i] += sign
                                if low[i] <= neighbor[i] <= high[i]:
                                    run(tuple(neighbor))
                    if len(memo) == count:
                        break
    except _Budget:
        converged = False

    trials = list(memo.values())
    errors = [trial for trial in trials if trial.error]
    if len(errors) == len(trials):
        first = errors[0]
        raise CadError(
            first.code or "E_PIPELINE_INVALID",
            f"all design evaluations failed: {first.error}",
            "run design.run with one point and check the objective and constraints",
            param="pipeline",
        )
    if errors:
        ctx.warn("W_RUNS_ERRORED", f"{len(errors)} evaluations were unknown. First: {errors[0].error}")
    for code, message in warnings.items():
        ctx.warn(code, message)
    feasible = [trial for trial in trials if trial.feasible]
    best = min(feasible, key=lambda item: float(item.objective), default=None)
    table = {
        "cols": [*names, "objective", "feasible", "verdict", "error"],
        "rows": [[*item.values, item.objective, item.feasible, item.verdict, item.error] for item in trials],
    }
    data = {
        "best": dict(zip(names, best.values)) if best else None,
        "value": best.objective if best else None,
        "evaluations": len(trials) if compact else table,
        "converged": bool(best and converged and not errors),
        "feasible_count": len(feasible),
        "unknown_count": len(errors),
        "search_method": algorithm,
    }
    summary = f"{len(trials)} evaluations, {len(feasible)} feasible, {len(errors)} unknown"
    if best:
        summary += f", best objective {best.objective:.7g}"
    else:
        summary += ", no feasible point found"
    files = {"history": ctx.artifact("evaluations", table)} if compact else {}
    return Result(
        data=data,
        files=files,
        summary=summary,
        method=least_exact(list(methods)),
        checks=checks_passed(best.held, best.judged) if best else [],
        verdict="incomplete" if not best else "warn" if not data["converged"] else None,
    )
