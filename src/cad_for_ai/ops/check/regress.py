"""check.regress: re-run the permanent regression cases of a workspace (checks.cadforai.json; cadforai verify)."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import FileIn
from cad_for_ai.pipeline import schema as _schema  # noqa: F401 - registers regression-1


def case_envelope(ctx: Ctx, op_name: str, params: dict[str, Any]) -> dict[str, Any]:
    """A case's full envelope through ctx.call (cached, its code digest recorded); an op error becomes an
    ok=false envelope the assertions can read (ok, error.code, error.msg)."""
    import dataclasses

    try:
        result = ctx.call(op_name, **params)
    except CadError as err:
        return {"ok": False, "op": op_name, "error": err.to_dict()}
    models = {k: (v if isinstance(v, str) else f"model:{getattr(v, 'kind', '?')}") for k, v in result.models.items()}
    return {
        "ok": True,
        "op": op_name,
        "summary": result.summary,
        "verdict": result.verdict,
        "data": dict(result.data),
        "checks": [dataclasses.asdict(c) for c in result.checks],
        "findings": [dataclasses.asdict(f) for f in result.findings],
        "models": models,
        "files": dict(result.files),
        "accuracy": dict(result.accuracy),
    }


@op(
    "check.regress",
    version="1.0.0",
    returns={
        "cases": Metric("table", "per case: id status value limit (its worst assertion)", shape="table", priority=0),
        "failed": Metric("count", "cases that fail", priority=0),
    },
    cost="slow",
    cacheable=False,  # its cases read models and files the key cannot see (4.12); each case's call stays cached
    stability="stable",
    errors=("E_REF_NOT_FOUND", "E_SCHEMA_INVALID", "E_PARAM_RANGE"),
    keywords=("regression", "verify", "ci", "permanent checks", "review finding", "cadforai verify"),
    validated_by=(
        "tests/ops/check/test_regress.py::test_cases_pass_and_fail",
        "tests/ops/check/test_regress.py::test_near_policy_defaults_to_fail",
        "tests/ops/check/test_regress.py::test_error_envelope_cases_and_ids",
        "tests/ops/check/test_regress.py::test_missing_default_file_is_empty",
        "tests/ops/check/test_regress.py::test_reverify_after_the_model_changed",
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
        A case is {"id", "title", "op", "with", "assert": [expr], "near_policy", "source"}; its assertions read
        its envelope (data, checks, verdict, ok, error, ...; bare names read data). near_policy defaults to fail,
        so a value inside the accuracy band on the failing side fails. Without the default file: 0 cases.
    """
    from cad_for_ai.pipeline.regress import DEFAULT_FILE, read_cases, run_case

    ws = ctx.workspace
    path = ws.path_in(file)
    if not path.is_file():
        alt = path.with_suffix(".yaml") if file == DEFAULT_FILE else None
        if alt is not None and alt.is_file():
            path = alt
        elif file == DEFAULT_FILE:
            return Result(
                data={"cases": {"cols": ["id", "status", "value", "limit"], "rows": []}, "failed": 0},
                summary="no checks.cadforai.json: nothing to verify (report.regress writes cases)",
                method="analytic",
            )
        else:
            raise CadError(
                "E_REF_NOT_FOUND", f"no regression file {file}", "pass a file of the workspace", param="file"
            )
    doc = read_cases(path, ws.rel(path))
    cases = list(doc.get("cases") or [])
    if ids:
        known = [str(c.get("id")) for c in cases]
        missing = [i for i in ids if i not in known]
        if missing:
            import difflib

            raise CadError(
                "E_PARAM_RANGE",
                f"no case {missing[0]!r} in {ws.rel(path)}",
                "pass case ids of the file",
                param="ids",
                allowed=known[:30],
                did_you_mean=difflib.get_close_matches(missing[0], known, n=3, cutoff=0.6),
            )
        cases = [c for c in cases if str(c.get("id")) in ids]
    checks: list[Check] = []
    rows: list[list[Any]] = []
    reasons: dict[str, str | None] = {}  # why an assertion could not be evaluated
    for i, case in enumerate(cases):
        ctx.progress(i / max(1, len(cases)), f"{i}/{len(cases)} {case.get('id')}")
        outcome = run_case(case, lambda op_name, params: case_envelope(ctx, op_name, params))
        for k, out in enumerate(outcome.outcomes):
            cid = f"regress.{outcome.id}" + (f"[{k}]" if len(outcome.outcomes) > 1 else "")
            numeric = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (out.value, out.limit))
            if out.cmp is not None and numeric:
                check = Check(cid, value=out.value, limit=out.limit, cmp=out.cmp, unit=out.unit)  # type: ignore[arg-type]
                check.near_policy = str(case.get("near_policy") or "fail")  # type: ignore[assignment]
                if out.unit:
                    from cad_for_ai.core.result import check_tol

                    check.tol = check_tol(check, outcome.accuracy)
            else:
                value, limit = out.shown()
                check = Check(cid, value=value, limit=limit, cmp="==", why=out.error)
            check.status, check.margin = out.status, out.margin  # type: ignore[assignment]
            checks.append(check)
        worst = outcome.worst()
        if worst is None:
            value, limit = None, None
        else:
            value, limit = worst.shown() if worst.error else (worst.value, worst.limit)
            reasons[outcome.id] = worst.error
        rows.append([outcome.id, outcome.status, _cell(value), _cell(limit)])
    failed = sum(1 for r in rows if r[1] == "fail")
    counts = [(k, sum(1 for r in rows if r[1] == k)) for k in ("pass", "near", "warn", "fail")]
    summary = f"{len(rows)} cases: " + ", ".join(f"{n} {k}" for k, n in counts if n or k == "pass")
    worst_row = next((r for r in rows if r[1] == "fail"), None)
    if worst_row is not None:
        reason = reasons.get(worst_row[0])
        summary = f"FAIL {summary} ({worst_row[0]}{f': {reason}' if reason else ''})"
    return Result(
        data={"cases": {"cols": ["id", "status", "value", "limit"], "rows": rows}, "failed": failed},
        checks=checks,
        summary=summary,
        method="analytic",
    )


def _cell(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    import json

    return json.dumps(value, default=str)[:60]
