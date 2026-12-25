"""design.run: run a pipeline (section 5.2) with assertions, foreach, matrix and baselines."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.pipeline import composite as _composite  # noqa: F401 - installs the composite-op loader

_EXAMPLE_STEPS = {
    "c": {"op": "mesh.primitive", "with": {"shape": "box", "size_mm": [10, 10, 10]}, "assert": ["volume_mm3 == 1000"]}
}


def _size_example(model: str) -> dict[str, Any]:
    return {
        "cadforai": 1,
        "name": "size_limit",
        "steps": {"size": {"op": "measure.summary", "with": {"model": model}, "assert": ["volume_mm3 <= 1200"]}},
        "outputs": {"volume_mm3": "$size.data.volume_mm3"},
    }


@op(
    "design.run",
    version="1.0.0",
    returns={
        "run": Metric("ref", "run id: .cadforai/runs/<fs id>/run.json", priority=0, volatile=True),
        "steps": Metric("table", "per step: step status summary cached model", shape="table", priority=0),
        "failed": Metric(
            "table",
            "failures: step with assert lhs rhs (lhs_<unit> rhs_<unit> for unit metrics), error msg fix, or verdict "
            "(inner: the failure in a recipe inside)",
            shape="list",
            priority=0,
        ),
        "vs_baseline": Metric(
            "table", "largest changes vs the baseline run: path a b delta_pct", shape="table", priority=0
        ),
        "baseline": Metric("ref", "the baseline run compared with"),
        "outputs": Metric("ref", "the pipeline outputs, references resolved", shape="map"),
    },
    cost="heavy",
    runs_in="main",
    cacheable=False,
    deterministic=False,
    stability="stable",
    exclusive=[("pipeline", "steps")],
    errors=("E_PIPELINE_INVALID", "E_PIPELINE_CYCLE", "E_PARAM_RANGE", "W_OUTPUT_UNRESOLVED", "W_VERSION_RACE"),
    keywords=("pipeline", "batch", "workflow", "dag", "matrix", "foreach", "baseline", "assert", "cadforai run"),
    validated_by=(
        "tests/ops/design/test_run.py::test_var_typo",
        "tests/ops/design/test_run.py::test_step_warnings",
        "tests/ops/design/test_run.py::test_candidates",
        "tests/ops/design/test_run.py::test_outputs_and_null_verdict",
        "tests/ops/design/test_run.py::test_dag_from_refs_needs_and_expression_names",
        "tests/ops/design/test_run.py::test_three_seeded_errors_one_envelope",
        "tests/ops/design/test_run.py::test_failed_step_skips_only_dependents",
        "tests/ops/design/test_run.py::test_foreach_list_in_index_order",
        "tests/ops/design/test_run.py::test_matrix_33_steps_and_saves",
        "tests/ops/design/test_run.py::test_baseline_last_compares_second_with_first",
        "tests/ops/design/test_run.py::test_second_identical_run_all_cache_hits",
        "tests/ops/design/test_run.py::test_unit_literal_assertion_and_dry_run",
    ),
    examples=[
        Example(
            {"steps": _EXAMPLE_STEPS},
            expect={"steps[0].status": ("ok", 0)},
            note="Build a 10 mm cube and check its volume against 1000 mm3 inside the pipeline.",
        ),
        Example(
            {"pipeline": _size_example("fixture:cube:size_mm=12"), "baseline": "nominal", "workers": 1},
            setup=(
                {
                    "op": "design.run",
                    "params": {"pipeline": _size_example("fixture:cube"), "save_baseline": "nominal", "workers": 1},
                },
            ),
            expect={
                "outputs.volume_mm3": (1728.0, 1e-6),
                "failed[0].rhs_mm3": (1200.0, 1e-6),
                "vs_baseline[0].delta_pct": (72.8, 1e-6),
            },
            note="The 12 mm cube exceeds the volume limit. Expect ok=true and verdict=fail. "
            "The 10 mm baseline had a volume of 1000 mm³.",
        ),
    ],
)
def run(
    ctx: Ctx,
    pipeline: str | dict | None = None,
    steps: dict | None = None,
    vars: dict = {},  # noqa: B006 - the documented signature; never mutated
    only: list[str] | None = None,
    from_step: str | None = None,
    baseline: str | None = None,
    dry_run: bool = False,
    workers: int | None = None,
    save_baseline: str | None = None,
) -> Result:
    """Run a pipeline of op steps (assertions, foreach, matrix, baseline).

    Args:
        pipeline: a workspace file, or the pipeline.
        steps: inline steps instead.
        vars: var overrides (--set k=v).
        only: these steps and their inputs.
        from_step: this step and what follows.
        baseline: last, none, a name or r:<id>.
        dry_run: plan only (cache status).
        workers: steps at once.
        save_baseline: store the run as this baseline.

    Notes:
        Failed assertions fail their step; op errors skip the dependents. A limit may have a unit (l10_h >= 2000h).
        Steps that change the same $step make variants of it under one name; W_VERSION_RACE says which one it means.
        The verdict covers assertions and steps with a verdict of their own. A run without either has none.
    """
    from cad_for_ai.core.execute import JUDGES
    from cad_for_ai.lib.intent.compile import least_exact
    from cad_for_ai.pipeline.execute import checks_passed, critical_warnings, run_pipeline
    from cad_for_ai.pipeline.load import check_var_names, load_pipeline, load_plugins_of

    if workers is not None and workers < 1:
        raise CadError(
            "E_PARAM_RANGE", "workers must be >= 1", "pass workers >= 1", param="workers", retry={"workers": 1}
        )
    if save_baseline is not None:
        from cad_for_ai.pipeline.spec import NAME_RE

        if not NAME_RE.match(save_baseline):
            raise CadError(
                "E_PARAM_TYPE",
                f"save_baseline {save_baseline!r} must match [a-z0-9_-]+",
                "use a lowercase baseline name",
                param="save_baseline",
            )
    spec = load_pipeline(ctx, pipeline, steps, extra_vars=tuple(vars))
    check_var_names(spec, vars, "vars")
    load_plugins_of(ctx, spec)
    outcome = run_pipeline(
        ctx,
        spec,
        vars_override=vars,
        only=only,
        from_step=from_step,
        baseline=baseline,
        dry_run=dry_run,
        workers=workers,
        record=not dry_run,
    )
    for w in [*outcome.warnings, *([] if dry_run else critical_warnings(outcome.states, told=outcome.warnings))]:
        ctx.warn(str(w.get("code")), str(w.get("msg")))
    if save_baseline and not dry_run and outcome.rid and not ctx.inside(*JUDGES):  # a check leaves the user's alone
        ctx.workspace.set_baseline(save_baseline, outcome.rid)
    data: dict[str, Any] = {
        "run": outcome.rid if not dry_run else None,
        "steps": {"cols": ["step", "status", "summary", "cached", "model"], "rows": outcome.rows()},
    }
    if outcome.failed:
        data["failed"] = outcome.failed
    if outcome.vs_baseline:
        data["vs_baseline"] = {"cols": ["path", "a", "b", "delta_pct"], "rows": outcome.vs_baseline}
    if outcome.baseline:
        data["baseline"] = outcome.baseline
    if outcome.outputs:
        data["outputs"] = outcome.outputs
    files = {"run": outcome.record_path} if outcome.record_path else {}
    return Result(
        data={k: v for k, v in data.items() if v is not None},
        checks=checks_passed(outcome.held, outcome.judged, "fail" if outcome.verdict == "fail" else "warn"),
        verdict=None if dry_run else outcome.verdict,  # type: ignore[arg-type]
        files=files,
        summary=outcome.summary(),
        method=least_exact([s.method for s in outcome.states]),
        raw={"failed": outcome.hidden},
    )
