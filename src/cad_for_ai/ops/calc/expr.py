"""Expose the bounded expression evaluator used by pipeline assertions."""

from __future__ import annotations

import math

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.expr import compile_expr, evaluate_with_unit
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result


@op(
    "calc.expr",
    version="1.0.0",
    cost="instant",
    stability="stable",
    returns={
        "value": Metric("factor", "the value, with 12 digits", priority=0, exact=True),
        "unit": Metric("str", "unit of value (mm, mpa, nmm, h), absent when the formula leaves it open", priority=0),
    },
    keywords=("unit conversion", "arithmetic", "formula", "expression", "calculator", "assertion"),
    errors=("E_EXPR_INVALID",),
    validated_by=(
        "tests/ops/calc/test_formulas.py::test_expr",
        "tests/ops/calc/test_formulas.py::test_invalid_expression",
        "tests/ops/calc/test_formulas.py::test_expr_reply",
    ),
    examples=[Example({"expr": "1in + vars.gap", "vars": {"gap": 0.6}}, expect={"value": (26, 1e-8)})],
)
def expr(expr: str, vars: dict | None = None) -> Result:
    """Evaluate a bounded formula with unit literals, names and math functions.

    Args:
        expr: e.g. pi * (d/2)**2, 1in + 3mm, l10_h >= 2000h or within(x, 2, 0.1).
        vars: JSON values addressed by name or vars.name; l10_h and gap_mm have the unit they end in, box_h has none.

    Notes:
        A literal converts into the unit of the name it meets. Different kinds (mm and g) are refused. A number
        without a unit counts in the unit beside it, next to a literal in mm, g, s, N, MPa, deg. 5mm**2 is 25 mm2,
        5mm2 is 5 mm2, N*mm a torque. sin, cos and tan take 30deg or radians.
    """
    bindings = vars or {}
    try:
        value, unit = evaluate_with_unit(compile_expr(expr), {**bindings, "vars": bindings})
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
    if not unit:
        return Result(data={"value": value}, method="analytic")
    summary = f"value {value:.12g} {unit}" if isinstance(value, (int, float)) else None
    return Result(data={"value": value, "unit": unit}, method="analytic", summary=summary)
