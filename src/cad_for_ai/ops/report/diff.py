"""report.diff: what changed between two stored results (metrics, verdict and check statuses)."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ResultRef

_SHOWN = 20


def _load(ctx: Ctx, ref: str, param: str) -> dict[str, Any]:
    rid, _, path = ref.partition(".")
    try:
        full = dict(ctx.workspace.result(rid))
    except CadError as err:
        raise CadError(
            "E_REF_NOT_FOUND",
            f"no stored result {rid} in this workspace",
            "pass the id of an earlier result (r:<id> from an envelope)",
            param=param,
        ) from err
    if path:
        from cad_for_ai.pipeline.refs import get_path

        parts: list[str | int] = [p for p in path.split(".") if p]
        value = get_path(full, tuple(parts), ref)
        if path.startswith("data") and isinstance(value, dict):
            return {"data": value, "ok": True}
        return {"data": {parts[-1]: value} if parts else value, "ok": True}
    return full


@op(
    "report.diff",
    version="1.0.0",
    returns={
        "changed": Metric(
            "table", "changed leaves: path a b delta delta_pct (largest change first)", shape="table", priority=0
        ),
        "unchanged": Metric("count", "leaves that are equal", priority=0),
        "n_changed": Metric("count", "changed leaves", priority=0),
    },
    cost="fast",
    stability="stable",
    errors=("E_REF_NOT_FOUND",),
    keywords=("compare", "difference", "delta", "changes", "before after", "results"),
    validated_by=(
        "tests/ops/report/test_diff.py::test_numeric_and_status_changes",
        "tests/ops/report/test_diff.py::test_identical_results",
        "tests/ops/report/test_diff.py::test_subpath_and_errors",
        "tests/ops/report/test_diff.py::test_table_rows_with_repeated_first_cells",
    ),
    examples=[
        Example(
            {"a": "r:1a2b3c4d", "b": "r:5e6f7a8b"},
            expect={"n_changed": (7, 0)},
            note="Use the two setup result IDs. Volume changes from 1,000 to 6,000 mm3.",
            setup=(
                {"op": "measure.summary", "params": {"model": "fixture:cube"}},
                {"op": "measure.summary", "params": {"model": "fixture:box"}},
            ),
            result_from={"a": 1, "b": 2},
        )
    ],
)
def diff(ctx: Ctx, a: ResultRef, b: ResultRef) -> Result:
    """Compare two stored results: changed metrics with deltas, verdict and check statuses.

    Args:
        a: the earlier result (r:<id>, or r:<id>.data.<key> for a part of it).
        b: the later result.

    Notes:
        Every leaf of data (nested keys, list items, table rows by their first cell, <cell>[k] for the k-th row
        of a repeated first cell), the verdict and each check's status and value are compared; delta_pct =
        (b - a) / |a| x 100. The 20 largest changes are listed; all of them are in files.changes.
    """
    from cad_for_ai.pipeline.diffs import diff as diff_results

    fa, fb = _load(ctx, a, "a"), _load(ctx, b, "b")
    rows, unchanged = diff_results(fa, fb)
    files: dict[str, str] = {}
    if len(rows) > _SHOWN:
        files["changes"] = ctx.artifact("changes", {"cols": ["path", "a", "b", "delta", "delta_pct"], "rows": rows})
    shown = rows[:_SHOWN]
    if rows:
        top = rows[0]
        detail = f"{top[0]} {top[1]} -> {top[2]}"
        summary = f"{len(rows)} changed, {unchanged} unchanged; largest {detail}"
    else:
        summary = f"unchanged ({unchanged} leaves equal)"
    return Result(
        data={
            "changed": {"cols": ["path", "a", "b", "delta", "delta_pct"], "rows": shown},
            "unchanged": unchanged,
            "n_changed": len(rows),
        },
        files=files,
        summary=summary[:160],
        method="analytic",
    )
