"""report.regress: turn a stored result and assertions into a permanent regression case (checks.cadforai.json)."""

from __future__ import annotations

from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FileOut, ResultRef
from cad_for_ai.pipeline import schema as _schema  # noqa: F401 - registers regression-1


@op(
    "report.regress",
    version="1.0.0",
    returns={
        "id": Metric("str", "the new case id", priority=0),
        "file": Metric("path", "the regression file", priority=0),
        "cases": Metric("count", "cases in the file now"),
        "holds": Metric("bool", "the assertions hold on the source result now", priority=0),
    },
    cost="fast",
    cacheable=False,
    stability="stable",
    errors=("E_REF_NOT_FOUND", "E_EXPR_INVALID", "E_SCHEMA_INVALID", "E_PARAM_RANGE"),
    keywords=("regression", "review finding", "permanent check", "lock in", "ci", "test case"),
    validated_by=(
        "tests/ops/report/test_regress.py::test_writes_a_case_that_check_regress_reruns",
        "tests/ops/report/test_regress.py::test_ids_append_and_near_policy_default",
        "tests/ops/report/test_regress.py::test_errors",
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
) -> Result:
    """Turn a stored result and assertions into a regression case in a checks file.

    Args:
        from_result: the result to re-run (r:<id>).
        asserts: e.g. "min_gap_mm >= 0.35mm".
        title: what the case guards.
        file: the regression file (created when missing).
        source: where the case comes from.
        near_policy: inside the accuracy band: fail or warn.

    Notes:
        check.regress (cadforai verify) re-runs the file; holds: the assertions hold on the source result.
    """
    from cad_for_ai.core.expr import compile_expr
    from cad_for_ai.lib.intent.compile import assess, result_env
    from cad_for_ai.pipeline.regress import next_case_id, read_cases, write_cases

    if not asserts:
        raise CadError("E_PARAM_RANGE", "asserts is empty", "pass at least one assertion", param="asserts")
    for src in asserts:
        compile_expr(src)  # E_EXPR_INVALID with the column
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
    params: dict[str, Any] = dict(full.get("params") or {})
    path = ws.path_in(file)
    doc: dict[str, Any] = read_cases(path, ws.rel(path)) if path.is_file() else {"cadforai": 1, "cases": []}
    cases = list(doc.get("cases") or [])
    case_id = next_case_id(cases)
    case: dict[str, Any] = {
        "id": case_id,
        "title": " ".join(title.split()),
        "op": op_name,
        "with": params,
        "assert": list(asserts),
        "near_policy": near_policy,
    }
    if source:
        case["source"] = " ".join(source.split())
    cases.append(case)
    doc["cases"] = cases
    write_cases(path, doc)
    env = result_env(full)
    outcomes = [
        assess(src, env, accuracy=full.get("accuracy") or {}, near_policy=near_policy, sev="fail") for src in asserts
    ]
    holds = all(o.status in ("pass", "near") for o in outcomes)
    rel = ws.rel(path)
    unreadable = next((o.error for o in outcomes if o.error), None)
    note = "holds now" if holds else unreadable or "does not hold on the source result yet"
    return Result(
        data={"id": case_id, "file": rel, "cases": len(cases), "holds": holds},
        files={"checks": rel},
        summary=f"case {case_id} ({op_name}) added to {rel}; {note}",
        method="analytic",
    )
