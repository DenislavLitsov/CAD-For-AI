"""Bending estimates for uniformly loaded plates."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import PosLength, Ratio, Stress
from cad_for_ai.lib.calc.common import check_finite, numeric_range, positive, require
from cad_for_ai.lib.calc.plates import circle_coefficients, rectangle_coefficients, supported_rectangle


@op(
    "calc.plate",
    version="1.3.0",
    cost="instant",
    stability="stable",
    returns={
        "max_deflection_mm": Metric("mm", "center deflection magnitude", priority=0),
        "max_stress_mpa": Metric("mpa", "peak surface bending stress magnitude", priority=0),
        "solution": Metric("enum", "levy series, roark table interpolation or kirchhoff circular solution"),
        "deflection_ratio": Metric("ratio", "centre displacement / thickness"),
        "thickness_ratio": Metric("ratio", "thickness / shorter span or full diameter"),
        "large_deflection": Metric("bool", "displacement exceeds half the plate thickness"),
        "thick_plate": Metric("bool", "thickness exceeds a tenth of the reference span"),
        "pressure_limit_mpa": Metric("mpa", "smallest pressure magnitude at a supplied or model limit", priority=0),
        "governing_limit": Metric("enum", "stress, deflection or small_deflection at the pressure limit"),
        "pressure_margin_mpa": Metric("mpa", "limiting pressure magnitude less applied magnitude"),
    },
    keywords=("uniform pressure", "plate bending", "Roark", "clamped plate", "simply supported plate"),
    errors=("E_PARAM_RANGE", "E_PARAM_CONFLICT", "E_PARAM_MISSING"),
    validated_by=(
        "tests/ops/calc/test_sections.py::test_plate",
        "tests/ops/calc/test_reference_models.py::test_supported_rectangle_against_navier",
        "tests/ops/calc/test_reference_models.py::test_circular_stress_from_edge_conditions",
        "tests/ops/calc/test_mechanical_envelopes.py::test_thin_plate_assumptions_follow_the_short_span_or_diameter",
        "tests/ops/calc/test_design_limits.py::test_pressure_limits_from_linearity",
    ),
    examples=[
        Example(
            {"case": "ss_rect_uniform", "a_mm": 100, "b_mm": 100, "t_mm": 2, "pressure_mpa": 0.01, "e_mpa": 70000},
            expect={"max_deflection_mm": (0.07921588, 1e-7), "max_stress_mpa": (7.182957, 1e-6)},
        ),
        Example(
            {"case": "ss_rect_uniform", "a_mm": 100, "b_mm": 240, "t_mm": 2, "pressure_mpa": 0.01, "e_mpa": 70000},
            expect={"max_deflection_mm": (0.22004303, 1e-7), "max_stress_mpa": (16.682922, 1e-6)},
            note="a 2.4 to 1 rectangle evaluated without table interpolation",
        ),
        Example(
            {
                "case": "fixed_circ_uniform",
                "a_mm": 50,
                "t_mm": 2,
                "pressure_mpa": 0.02,
                "e_mpa": 70000,
                "stress_limit_mpa": 7.5,
                "deflection_limit_mm": 0.1,
            },
            expect={
                "pressure_limit_mpa": (0.016, 1e-10),
                "governing_limit": ("stress", 0),
                "pressure_margin_mpa": (-0.004, 1e-10),
            },
            note="At 0.02 MPa this clamped disk exceeds the supplied bending limit.",
        ),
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
    solver: Literal["auto", "table", "levy"] = "auto",
    stress_limit_mpa: Stress | None = None,
    deflection_limit_mm: PosLength | None = None,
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
        solver: auto uses Levy for supported rectangles. Table reproduces prior rectangular estimates.
        stress_limit_mpa: optional positive limit on the estimated bending stress magnitude.
        deflection_limit_mm: optional positive limit on centre displacement magnitude.

    Notes:
        Uniform pressure on thin plates. Fixed rectangles use interpolated Roark coefficients.
        Deflection above half the thickness or thickness above a tenth of span gives incomplete.
        Given limits, invert the linear formulas up to the small-deflection boundary. No limiting
        pressure is inferred for a thick plate or for an auxetic simply supported rectangle.
    """
    require(-1 < poisson_ratio < 0.5, "poisson_ratio", "between -1 and 0.5 (exclusive)")
    positive("e_mpa", e_mpa)
    if stress_limit_mpa is not None:
        positive("stress_limit_mpa", stress_limit_mpa)
    simple = case.startswith("ss")
    rect = "_rect_" in case
    if solver != "auto" and (not rect or (solver == "levy" and not simple)):
        raise CadError("E_PARAM_CONFLICT", f"{solver} is unavailable for {case}", "use solver=auto", param="solver")
    if rect:
        span, long = sorted((a_mm, positive("b_mm", b_mm)))
        if simple and solver != "table":
            solution = "levy"
            alpha, beta = supported_rectangle(long / span, poisson_ratio)
        else:
            solution = "roark"
            alpha, beta = rectangle_coefficients(long / span, simple, poisson_ratio)
        if simple and poisson_ratio < 0:
            ctx.warn("W_ESTIMATE", "Negative Poisson ratio. Check stresses away from the centre separately.")
    else:
        if b_mm is not None:
            raise CadError(
                "E_PARAM_CONFLICT",
                "b_mm applies only to rectangles",
                "pass the radius as a_mm and omit b_mm",
                param="b_mm",
            )
        span = a_mm
        solution = "kirchhoff"
        alpha, beta = circle_coefficients(simple, poisson_ratio)
    with numeric_range():
        stress_scale = abs(pressure_mpa) * (span / t_mm) ** 2
        displacement = alpha * stress_scale * span**2 / (e_mpa * t_mm)
        deflection_ratio = displacement / t_mm
        thickness_ratio = t_mm / span if rect else (t_mm / span) / 2
        check_finite(displacement, beta * stress_scale, e_mpa * t_mm, deflection_ratio, thickness_ratio)
    large, thick = deflection_ratio > 0.5, thickness_ratio > 0.1
    if large or thick:
        ctx.warn("W_ESTIMATE", "Large displacement or thick plate. Verify thin-plate assumptions before use.")
    checks = []
    limits = {}
    if stress_limit_mpa is not None:
        checks.append(Check("calc.max_stress_mpa", beta * stress_scale, stress_limit_mpa, unit="mpa"))
    if deflection_limit_mm is not None:
        checks.append(Check("calc.max_deflection_mm", displacement, deflection_limit_mm, unit="mm"))
    uncertain = simple and rect and poisson_ratio < 0
    if checks and not thick and not uncertain:
        # Use the response per unit pressure. This also handles a zero-load design query.
        with numeric_range():
            per_pressure = (span / t_mm) ** 2
            compliance = alpha * per_pressure * span**2 / (e_mpa * t_mm)
            check_finite(compliance, beta * per_pressure)
            candidates = {"small_deflection": 0.5 * t_mm / compliance}
            if deflection_limit_mm is not None:
                candidates["deflection"] = deflection_limit_mm / compliance
            if stress_limit_mpa is not None:
                candidates["stress"] = stress_limit_mpa / (beta * per_pressure)
            governing, limit = min(candidates.items(), key=lambda item: item[1])
            check_finite(limit)
            limits = {
                "pressure_limit_mpa": limit,
                "governing_limit": governing,
                "pressure_margin_mpa": limit - abs(pressure_mpa),
            }
    return Result(
        data={
            "max_deflection_mm": displacement,
            "max_stress_mpa": beta * stress_scale,
            "solution": solution,
            "deflection_ratio": deflection_ratio,
            "thickness_ratio": thickness_ratio,
            "large_deflection": large,
            "thick_plate": thick,
            **limits,
        },
        checks=checks,
        verdict="incomplete" if large or thick or (checks and uncertain) else None,
        method="estimate" if rect else "analytic",
        accuracy={} if rect else {"rel": 1e-10},
    )
