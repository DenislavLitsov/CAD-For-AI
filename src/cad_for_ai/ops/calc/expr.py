"""Expose the bounded expression evaluator used by pipeline assertions."""

from __future__ import annotations

import math

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.expr import compile_expr, evaluate
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result


@op(
    "calc.expr",
    version="1.0.0",
    cost="instant",
    stability="stable",
    returns={"value": Metric("factor", "evaluated expression in internal units", priority=0)},
    keywords=("unit conversion", "arithmetic", "formula", "expression", "calculator", "assertion"),
    errors=("E_EXPR_INVALID",),
    validated_by=(
        "tests/ops/calc/test_formulas.py::test_expr",
        "tests/ops/calc/test_formulas.py::test_invalid_expression",
    ),
    examples=[Example({"expr": "1in + vars.gap", "vars": {"gap": 0.6}}, expect={"value": (26, 1e-8)})],
)
def expr(expr: str, vars: dict | None = None) -> Result:
    """Evaluate a bounded formula with unit literals, names and math functions.

    Args:
        expr: e.g. pi * (d/2)**2, 1in + 3mm or within(x, 2, 0.1).
        vars: JSON values addressed by name or vars.name.

    Notes:
        Literals convert to internal units. No dimensional analysis. Trig takes radians.
    """
    bindings = vars or {}
    try:
        value = evaluate(compile_expr(expr), {**bindings, "vars": bindings})
    except (RecursionError, OverflowError, ValueError) as err:
        raise CadError(
            "E_EXPR_INVALID", "expression exceeds parser or numeric limits", "simplify the expression", param="expr"
        ) from err
    if isinstance(value, float) and not math.isfinite(value):
        raise CadError(
            "E_EXPR_INVALID",
            "expression did not produce a finite value",
            "reduce the scale of the inputs",
            param="expr",
        )
    return Result(data={"value": value}, method="analytic")
