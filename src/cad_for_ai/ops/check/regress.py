"""check.regress: re-run the permanent regression cases of a workspace (checks.cadforai.json; cadforai verify)."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import FileIn
from cad_for_ai.pipeline import schema as _schema  # noqa: F401 - registers regression-1


@op(
    "check.regress",
    version="1.1.0",
    returns={
        "cases": Metric(
            "table",
            "per case, worst first: id status value limit (its worst assertion); why, if the values do not tell",
            shape="table",
            priority=0,
        ),
        "failed": Metric("count", "cases that fail or could not be judged (error)", priority=0),
    },
    cost="slow",
    cacheable=False,  # its cases read models and files the key cannot see (4.12); each case's call stays cached
    stability="stable",
    errors=("E_REF_NOT_FOUND", "E_SCHEMA_INVALID", "E_PARAM_RANGE", "W_CASE_PINNED"),
    keywords=("regression", "verify", "ci", "permanent checks", "review finding", "cadforai verify"),
    validated_by=(
        "tests/ops/check/test_regress.py::test_cases_pass_and_fail",
        "tests/ops/check/test_regress.py::test_near_policy_defaults_to_fail",
        "tests/ops/check/test_regress.py::test_error_envelope_cases_and_ids",
        "tests/ops/check/test_regress.py::test_missing_default_file_is_empty",
        "tests/ops/check/test_regress.py::test_reverify_after_the_model_changed",
        "tests/ops/check/test_regress.py::test_a_case_that_cannot_be_judged_tells_why",
        "tests/ops/check/test_regress.py::test_a_case_that_did_not_run_does_not_pass",
        "tests/ops/check/test_checks_change_nothing.py::test_a_checked_requirement_leaves_the_names_alone",
        "tests/ops/check/test_checks_change_nothing.py::test_a_case_leaves_the_file_that_it_writes_alone",
    ),
    examples=[
        Example(
            {},
            setup=(
                {
                    "op": "design.run",
                    "params": {
                        "workers": 1,
                        "pipeline": {
                            "cadforai": 1,
                            "name": "volume_check",
                            "steps": {
                                "partsize": {"op": "measure.summary", "with": {"model": "fixture:cube"}},
                                "recordcheck": {
                                    "op": "report.regress",
                                    "with": {
                                        "from_result": "$partsize.id",
                                        "asserts": ["volume_mm3 >= 900"],
                                        "title": "volume lower bound",
                                    },
                                },
                            },
                        },
                    },
                },
            ),
            expect={
                "cases[0].value": (1000, 1e-6),
                "cases[0].limit": (900, 0),
                "cases[0].status": ("pass", 0),
                "failed": (0, 0),
            },
            note="In a new temporary project, record a volume threshold and verify it against the same cube.",
        ),
        Example(
            {},
            expect={"failed": (0, 0)},
            note="An empty project without a regression file reports zero failures and no cases.",
        ),
    ],
)
def regress(ctx: Ctx, file: FileIn = "checks.cadforai.json", ids: list[str] | None = None) -> Result:
    """Re-run the regression cases of checks.cadforai.json; near the limit fails by default.

    Args:
        file: the regression file of the workspace ({"cadforai": 1, "cases": [...]}, JSON or YAML).
        ids: only these case ids.

    Notes:
        A case is {id, title, op, with, assert: [expr], near_policy, source, pinned}; assertions read its envelope
        (data, checks, verdict, ok, error, warn; bare names: data). near_policy defaults to fail: a value inside the
        accuracy band on the failing side fails. Status error: not judged, see why. Models and files stay.
    """
    from cad_for_ai.lib.intent.compile import STATUS_ORDER
    from cad_for_ai.pipeline.regress import DEFAULT_FILE, call_case, default_files, past_versions, read_cases, run_case

    if ctx.repeated:  # a case that runs these cases
        from cad_for_ai.core.execute import cycle_error

        raise cycle_error(ctx.op)
    ws = ctx.workspace
    paths = [ws.path_in(file)] if file != DEFAULT_FILE else default_files(ws)
    if not paths:
        return Result(
            data={"cases": {"cols": ["id", "status", "value", "limit"], "rows": []}, "failed": 0},
            summary="no checks.cadforai.json: nothing to verify (report.regress writes cases)",
            method="analytic",
        )
    if not paths[0].is_file():
        raise CadError("E_REF_NOT_FOUND", f"no regression file {file}", "pass a file of the workspace", param="file")
    cases: list[dict[str, Any]] = []
    for path in paths:
        taken = {case["id"] for case in cases}
        for case in read_cases(path, ws.rel(path))["cases"]:  # earlier versions numbered each file from R-0001
            cases.append({**case, "id": f"{path.suffix[1:]}:{case['id']}"} if case["id"] in taken else case)
    if len(paths) > 1:
        names = " and ".join(ws.rel(path) for path in paths)
        ctx.warn("W_CASE_FILES", f"the cases of {names} were run; report.regress adds to {ws.rel(paths[0])}")
    if ids:
        known = [str(c.get("id")) for c in cases]
        missing = [i for i in ids if i not in known]
        if missing:
            import difflib

            raise CadError(
                "E_PARAM_RANGE",
                f"no case {missing[0]!r} in {' or '.join(ws.rel(path) for path in paths)}",
                "pass case ids of the file",
                param="ids",
                allowed=known[:30],
                did_you_mean=difflib.get_close_matches(missing[0], known, n=3, cutoff=0.6),
            )
        cases = [c for c in cases if str(c.get("id")) in ids]
    judged: list[tuple[list[Any], list[Check]]] = []  # the row and the checks of each case
    for i, case in enumerate(cases):
        ctx.progress(i / max(1, len(cases)), f"{i}/{len(cases)} {case.get('id')}")
        outcome = run_case(case, lambda op_name, params: call_case(ctx, op_name, params))
        for ref, now in past_versions(ws, case, outcome.read):
            ctx.warn("W_CASE_PINNED", f"{outcome.id} checks {ref}, {now}")
        checks: list[Check] = []
        for k, out in enumerate(outcome.outcomes):
            cid = f"regress.{outcome.id}" + (f"[{k}]" if len(outcome.outcomes) > 1 else "")
            numeric = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (out.value, out.limit))
            if out.cmp is not None and numeric:
                check = Check(cid, value=out.value, limit=out.limit, cmp=out.cmp, unit=out.unit)  # type: ignore[arg-type]
                check.near_policy = str(case.get("near_policy") or "fail")  # type: ignore[assignment]
                if out.unit:
                    from cad_for_ai.core.result import check_tol

                    check.tol = check_tol(check, outcome.accuracy)
            elif out.error:  # nothing was judged: the reason stands where the value would
                code = outcome.code or out.code or "E_EXPR_INVALID"
                check = Check(cid, value=code, limit="ok", cmp="==", why=outcome.error or out.error)
            else:
                check = Check(cid, value=bool(out.result), limit=True, cmp="==", why=outcome.why)
            check.status, check.margin = out.status, out.margin  # type: ignore[assignment]
            checks.append(check)
        worst = outcome.worst()
        value = worst.value if worst is not None else None
        limit = worst.limit if worst is not None else None
        row = [outcome.id, outcome.status, _cell(value), _cell(limit), outcome.why and outcome.why[:200]]
        judged.append((row, checks))
    judged.sort(key=lambda case: STATUS_ORDER.get(case[0][1], 99))  # worst first: a cut table keeps them
    rows = [row for row, _ in judged]
    failed = sum(1 for r in rows if r[1] in ("fail", "error"))
    counts = [(k, sum(1 for r in rows if r[1] == k)) for k in ("pass", "near", "warn", "fail", "error")]
    summary = f"{len(rows)} cases: " + ", ".join(f"{n} {k}" for k, n in counts if n or k == "pass")
    if failed:
        summary = f"FAIL {summary} ({rows[0][0]}" + (f": {rows[0][4]})" if rows[0][4] else ")")
    cols = ["id", "status", "value", "limit", "why"]
    if not any(row[4] for row in rows):
        cols, rows = cols[:4], [row[:4] for row in rows]
    return Result(
        data={"cases": {"cols": cols, "rows": rows}, "failed": failed},
        checks=[check for _, checks in judged for check in checks],
        summary=summary,
        method="analytic",
    )


def _cell(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    import json

    return json.dumps(value, default=str)[:60]
