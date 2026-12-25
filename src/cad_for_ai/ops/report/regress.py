"""report.regress: turn a stored result and assertions into a permanent regression case (checks.cadforai.json)."""

from __future__ import annotations

import contextlib
from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FileOut, ResultRef
from cad_for_ai.pipeline import schema as _schema  # noqa: F401 - registers regression-1


@op(
    "report.regress",
    version="1.1.0",
    returns={
        "id": Metric("str", "the new case id", priority=0),
        "file": Metric("path", "the regression file", priority=0),
        "cases": Metric("count", "cases in the file now"),
        "holds": Metric("bool", "the assertions hold when the case is run, which was done once", priority=0),
        "guards": Metric("ref", "models the case checks: a name is its newest version, name@vN a fixed one", "list", 0),
    },
    cost="slow",
    cacheable=False,
    stability="stable",
    errors=("E_REF_NOT_FOUND", "E_EXPR_INVALID", "E_SCHEMA_INVALID", "E_PARAM_RANGE"),
    keywords=("regression", "review finding", "permanent check", "lock in", "ci", "test case"),
    validated_by=(
        "tests/ops/report/test_regress.py::test_writes_a_case_that_check_regress_reruns",
        "tests/ops/report/test_regress.py::test_ids_append_and_near_policy_default",
        "tests/ops/report/test_regress.py::test_errors",
        "tests/ops/report/test_regress_guards.py::test_the_part_that_was_asked_about_is_guarded",
        "tests/ops/report/test_regress_guards.py::test_a_case_that_holds_passes_at_once",
        "tests/ops/report/test_regress_guards.py::test_a_recipe_that_checks_a_fixed_version_says_so",
    ),
    examples=[
        Example(
            {"from_result": "r:1a2b3c4d", "asserts": ["min_gap_mm >= 0.35mm"], "title": "lid clearance"},
            expect={"cases": (1, 0), "holds": (False, 0)},
            note="Use a fresh project. The closed lid touches the base, so the recorded clearance assertion fails.",
            setup=({"op": "asm.interference", "params": {"asm": "fixture:asm_hinge", "pose": {"hinge": 0}}},),
            result_from={"from_result": 1},
        )
    ],
)
def regress(
    ctx: Ctx,
    from_result: ResultRef,
    asserts: list[str],
    title: str,
    file: FileOut = "checks.cadforai.json",
    source: str = "",
    near_policy: Literal["warn", "fail"] = "fail",
    pinned: bool = False,
) -> Result:
    """Turn a stored result and assertions into a regression case in a checks file.

    Args:
        from_result: the result to re-run (r:<id>).
        asserts: e.g. "min_gap_mm >= 0.35mm".
        title: what the case guards.
        file: the regression file (created when missing).
        source: where the case comes from.
        near_policy: inside the accuracy band: fail or warn.
        pinned: check the measured version, not the newest.

    Notes:
        cadforai verify re-runs the file. holds: the case was run now, once.
    """
    from cad_for_ai.core.execute import JUDGES
    from cad_for_ai.core.registry import active
    from cad_for_ai.lib.intent.compile import NOT_ASKED, check_metrics
    from cad_for_ai.pipeline.regress import RUNS_CASES, add_case, call_case, case_params, models_checked, run_case

    if not asserts:
        raise CadError("E_PARAM_RANGE", "asserts is empty", "pass at least one assertion", param="asserts")
    if not title.strip():
        raise CadError("E_PARAM_RANGE", "title is empty", "say in one line what the case guards", param="title")
    rid = from_result.split(".", 1)[0]
    ws = ctx.workspace
    try:
        full = dict(ws.result(rid))
    except CadError as err:
        raise CadError(
            "E_REF_NOT_FOUND",
            f"no stored result {rid} in this workspace",
            "pass the id of an earlier result (r:<id> from an envelope)",
            param="from_result",
        ) from err
    op_name = str(full.get("op") or "").split("@", 1)[0]
    if not op_name:
        raise CadError("E_REF_NOT_FOUND", f"result {rid} names no op", "pass another result", param="from_result")
    if op_name in RUNS_CASES:
        raise CadError(
            "E_PARAM_RANGE",
            f"{rid} is a result of {op_name}, which works on the regression cases itself and cannot be one of them",
            "pass the result of a single measurement or check, e.g. measure.thickness or check.fdm",
            param="from_result",
        )
    spec = active().get(op_name)
    try:
        check_metrics(op_name, asserts)
    except CadError as err:
        err.param = "asserts"
        raise
    params, models = case_params(spec, full, pinned=pinned)
    case: dict[str, Any] = {
        "title": " ".join(title.split()),
        "op": op_name,
        "with": params,
        "assert": list(asserts),
        "near_policy": near_policy,
    }
    if source:
        case["source"] = " ".join(source.split())
    if pinned:
        case["pinned"] = True
    errors: list[dict[str, Any]] = []

    def call(name: str, asked: dict[str, Any]) -> dict[str, Any]:
        env = call_case(ctx, name, asked)
        errors[:] = [] if env["ok"] else [env["error"]]
        return env

    outcome = run_case(case, call)
    filled = [name for name in full.get("defaulted") or () if name in params]
    if errors and filled:  # an op may pass over a configured default that it refuses as a choice (check.laser)
        case["with"] = {name: value for name, value in params.items() if name not in filled}
        outcome = run_case(case, call)
    moved = _moved(ws, full, models)
    if outcome.status == "error" or (errors and outcome.status == "fail"):
        failed = errors[0] if errors else {}
        msg = f"the case cannot be judged, so it was not added: {failed.get('msg') or outcome.why}"
        fix = str(failed.get("fix") or "assert on metrics that the result has")
        if outcome.code and not failed:
            fix = "repair that step, run the recipe again and pass the new result"
        if failed and moved and failed.get("code") not in NOT_ASKED:  # also when the call replaced the part itself
            old, newest = moved[0]
            msg += f" (that is {newest}; the result is about {old})"
            fix = f"pass a result about the part as it is now, or pinned=true to keep checking {old}"
        raise CadError(
            str(failed.get("code") or outcome.code or "E_EXPR_INVALID"),
            msg,
            fix,
            param="from_result" if failed or outcome.code else "asserts",
            did_you_mean=failed.get("did_you_mean") or (),
        )
    write = not ctx.inside(*JUDGES)
    path, case_id, count = add_case(ws, case, file, write=write)
    rel = ws.rel(path)
    checked, fixed = models_checked(ws, case, outcome.read)
    models = list(dict.fromkeys([*models, *checked]))
    for ref in fixed if not pinned else ():
        name = ref.partition("@")[0]
        why = f"{case_id} goes on checking {ref}, which its {op_name} names: write {name} there to follow the part"
        ctx.warn("W_CASE_PINNED", why)
    holds = outcome.status in ("pass", "near")
    about = f"{op_name} of {', '.join(models[:3])}" if models else op_name
    note = "holds now" if holds else "does not hold now"
    if moved and not holds:
        note += f" on {', '.join(newest for _, newest in moved)}"
    if outcome.why:
        note += f": {outcome.why}"
    return Result(
        data={"id": case_id, "file": rel, "cases": count, "holds": holds, "guards": models},
        files={"checks": rel},
        summary=f"case {case_id} ({about}) {'added to' if write else 'would go into'} {rel}; {note}",
        method="analytic",
    )


def _moved(ws: Any, full: dict[str, Any], models: list[str]) -> list[tuple[str, str]]:
    """(the version that the stored call has read, the newest one) of each model that the case follows and that has
    changed since: the reader must not look for the fault in the old numbers."""
    import json
    import re

    read = json.dumps(full.get("inputs") or {})
    out = []
    for model in models:
        versions = [int(v) for v in re.findall(rf'"{re.escape(model)}@v(\d+)[":]', read)]
        with contextlib.suppress(CadError):  # gone, which the case itself reports
            newest = ws.resolve(model) if versions else None
            old = f"{model}@v{max(versions, default=0)}"
            if newest is not None and str(newest) != old and ws.resolve(old).hash != newest.hash:
                out.append((old, str(newest)))
    return out
