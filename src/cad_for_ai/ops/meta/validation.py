"""meta.validation: what validates an op: its stability, its tests, and its examples re-run against their
expectations."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, exit_for
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result

_PATH_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)|\[(\d+)\]")
_MISSING_EXITS = (4, 5)  # a missing dependency, tool or plugin, or a failed external tool: the row is skipped


@op(
    "meta.validation",
    version="1.0.0",
    returns={
        "stability": Metric("str", "planned, experimental, beta, stable or deprecated", priority=0),
        "validated_by": Metric("str", "the acceptance tests (pytest node ids)", shape="list"),
        "rows": Metric("table", "test, expected, actual, tol (absolute), status of each expectation", shape="table"),
        "failed": Metric("count", "rows whose actual value misses the expectation or errors", priority=0),
    },
    cost="slow",
    cacheable=False,
    stability="stable",
    errors=("E_OP_UNKNOWN",),
    keywords=("validation", "tests", "trust", "verify", "accuracy", "expected", "actual", "examples"),
    validated_by=(
        "tests/ops/meta/test_validation.py::test_examples_rerun_against_expectations",
        "tests/ops/meta/test_validation.py::test_wrong_expectation_fails_and_repaired_passes",
        "tests/ops/meta/test_validation.py::test_planned_op_lists_its_cases",
    ),
    examples=[
        Example(
            {"op": "meta.units"},
            expect={"failed": (0.0, 0.0)},
            note="meta.units: 0.25 in = 6.35 mm, re-run within tolerance",
        )
    ],
)
def validation(ctx: Ctx, op: str) -> Result:
    """Show how an op is validated: stability, tests, examples re-run against expectations.

    Args:
        op: the op name, e.g. measure.mass.

    Notes:
        Example rows re-run the op (cached runs are reused); a row whose op needs a missing tool is "skipped".
        Paths index lists and tables by row (seams[0].count); expected text and lists compare equal.
        The verdict judges re-run rows only: none (no expectation, all skipped) gives no verdict. Planned ops
        list their acceptance cases with status "planned".
    """
    from cad_for_ai.core.op import acceptance
    from cad_for_ai.core.registry import active

    spec = active().get(op)
    rows: list[list[Any]] = []
    if spec.stability == "planned":
        for i, case in enumerate(acceptance(spec.name)):
            for path, (value, rel) in case.expect.items():
                rows.append([f"case[{i}] {path}", value, None, _case_tol(value, rel), "planned"])
    else:
        examples = [ex for ex in spec.examples if ex.expect]
        for i, ex in enumerate(examples):
            ctx.progress(i / max(1, len(examples)), f"{i}/{len(examples)} example")
            rows += _example_rows(ctx, spec.name, i, ex)
    failed = sum(1 for r in rows if r[4] in ("fail", "error"))
    ran = sum(1 for r in rows if r[4] in ("pass", "fail", "error"))
    skipped = sum(1 for r in rows if r[4] == "skipped")
    # a check only when an expectation was re-run: nothing re-run must not read as "validated"
    checks = [Check("validation.failed", failed, 0, "<=", unit="count")] if ran else []
    data = {
        "stability": spec.stability,
        "validated_by": list(spec.validated_by),
        "rows": {"cols": ["test", "expected", "actual", "tol", "status"], "rows": rows},
        "failed": failed,
    }
    passed = sum(1 for r in rows if r[4] == "pass")
    head = f"{spec.name} {spec.stability}: {len(spec.validated_by)} tests; "
    if spec.stability == "planned":
        summary = f"{spec.name} planned: {len(rows)} acceptance expectations to implement"
    elif not rows:
        summary = head + "no example carries expectations, nothing re-run"
    else:
        summary = head + f"examples {passed}/{ran} pass" + (f", {skipped} skipped (missing tool)" if skipped else "")
    return Result(data=data, checks=checks, summary=summary[:160], method="examples")


def _example_rows(ctx: Ctx, name: str, index: int, ex: Example) -> list[list[Any]]:
    try:
        if ex.setup:
            from cad_for_ai.core.examples import prepared_workspace
            from cad_for_ai.core.execute import CallOptions, execute

            with prepared_workspace(ex.setup, ex.params, ex.result_from) as (root, params):
                ctx.check_cancel()
                opts = CallOptions(workspace=root, cache=False, restricted=True)
                result = execute(name, params, opts).unwrap()
        else:
            result = ctx.call(name, **dict(ex.params))
    except CadError as err:
        status = "skipped" if exit_for(err.code) in _MISSING_EXITS else "error"
        return [[f"example[{index}] {path}", value, err.code, tol, status] for path, (value, tol) in ex.expect.items()]
    rows = []
    for path, (value, tol) in ex.expect.items():
        actual = _at(result.data, path)
        rows.append([f"example[{index}] {path}", value, actual, tol, "pass" if _close(actual, value, tol) else "fail"])
    return rows


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _close(actual: Any, value: Any, tol: Any) -> bool:
    """An example's expectation (value, absolute tol) as the contract kit judges it: a number within tol (a boolean
    result reads as 0 or 1); any other expected value (text, a list) compares equal."""
    if not _is_number(value):
        return actual == _plain(value)
    if not isinstance(actual, (int, float)) or not math.isfinite(float(actual)):
        return False
    return abs(float(actual) - float(value)) <= float(tol) + 1e-12 * max(1.0, abs(float(value)))


def _case_tol(value: Any, rel: Any) -> float | None:
    """The absolute band of an acceptance case's (value, relative tol) as the contract kit compares cases: rel x
    |value|, rel itself for an expected 0; None for a value that is not a number (compared equal)."""
    if not _is_number(value):
        return None
    return float(rel) if value == 0 else abs(float(rel) * float(value))


def _plain(value: Any) -> Any:
    """A result value as its envelope carries it: numpy scalars and arrays as Python numbers and lists, tuples as
    lists."""
    if hasattr(value, "tolist") and not isinstance(value, (str, bytes)):
        return _plain(value.tolist())
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    return value


def _at(data: Mapping[str, Any], path: str) -> Any:
    """The value at an expectation path: "mass_g", "data.mass_g", "freqs_hz[0]", "a.b[1]" or "seams[0].count";
    tables ({"cols", "rows"}) are indexed by row and read as records, as the contract kit reads them. None when
    absent."""
    text = path.removeprefix("data.")
    node: Any = data
    for name, index in _PATH_RE.findall(text):
        try:
            if name:
                node = node[name]
            elif isinstance(node, Mapping) and set(node) == {"cols", "rows"}:
                node = dict(zip(node["cols"], node["rows"][int(index)]))
            else:
                node = node[int(index)]
        except (KeyError, IndexError, TypeError):
            return None
    return _plain(node)
