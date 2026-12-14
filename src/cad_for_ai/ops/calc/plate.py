"""Bending estimates for uniformly loaded plates."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength, Ratio, Stress
from cad_for_ai.lib.calc.common import positive, require
from cad_for_ai.lib.calc.plates import circle_coefficients, rectangle_coefficients


@op(
    "calc.plate",
    version="1.0.0",
    cost="instant",
    stability="beta",
    returns={
        "max_deflection_mm": Metric("mm", "center deflection magnitude", priority=0),
        "max_stress_mpa": Metric("mpa", "peak surface bending stress magnitude", priority=0),
    },
    keywords=("uniform pressure", "plate bending", "Roark", "clamped plate", "simply supported plate"),
    errors=("E_PARAM_RANGE", "E_PARAM_CONFLICT", "E_PARAM_MISSING"),
    validated_by=("tests/ops/calc/test_sections.py::test_plate",),
    examples=[
        Example(
            {"case": "ss_rect_uniform", "a_mm": 100, "b_mm": 100, "t_mm": 2, "pressure_mpa": 0.01, "e_mpa": 70000},
            expect={"max_deflection_mm": (0.0793, 0.0001), "max_stress_mpa": (7.185, 0.001)},
        )
    ],
)
def plate(
    ctx: Ctx,
    case: Literal["ss_rect_uniform", "fixed_rect_uniform", "ss_circ_uniform", "fixed_circ_uniform"],
    a_mm: PosLength,
    t_mm: PosLength,
    pressure_mpa: Stress,
    e_mpa: Stress,
    b_mm: PosLength | None = None,
    poisson_ratio: Ratio = 0.3,
) -> Result:
    """Estimate small deflections and bending stress under uniform plate pressure.

    Args:
        case: ss for simply supported, fixed for clamped edges.
        a_mm: side length or circular radius.
        t_mm: plate thickness.
        pressure_mpa: uniform pressure.
        e_mpa: Young's modulus.
        b_mm: second side of a rectangle.
        poisson_ratio: isotropic Poisson ratio.

    Notes:
        Thin plates. Rectangles use interpolated Roark coefficients.
    """
    require(-1 < poisson_ratio < 0.5, "poisson_ratio", "between -1 and 0.5 (exclusive)")
    positive("e_mpa", e_mpa)
    simple = case.startswith("ss")
    rect = "_rect_" in case
    if rect:
        span, long = sorted((a_mm, positive("b_mm", b_mm)))
        alpha, beta = rectangle_coefficients(long / span, simple, poisson_ratio)
    else:
        if b_mm is not None:
            raise CadError(
                "E_PARAM_CONFLICT",
                "b_mm applies only to rectangles",
                "pass the radius as a_mm and omit b_mm",
                param="b_mm",
            )
        span = a_mm
        alpha, beta = circle_coefficients(simple, poisson_ratio)
    stress_scale = abs(pressure_mpa) * (span / t_mm) ** 2
    displacement = alpha * stress_scale * span**2 / (e_mpa * t_mm)
    if displacement > t_mm / 2 or t_mm > (span if rect else 2 * span) / 10:
        ctx.warn("W_ESTIMATE", "Large displacement or thick plate. Verify thin-plate assumptions before use.")
    return Result(
        data={"max_deflection_mm": displacement, "max_stress_mpa": beta * stress_scale},
        method="estimate" if rect else "analytic",
        accuracy={} if rect else {"rel": 1e-10},
    )
