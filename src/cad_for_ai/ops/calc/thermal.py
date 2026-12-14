"""Unrestrained linear thermal expansion under a uniform temperature change."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Expansion, PosLength, ProfileRef, TempDelta
from cad_for_ai.lib.calc.common import material_value


@op(
    "calc.thermal_expansion",
    version="1.0.0",
    cost="instant",
    stability="stable",
    returns={
        "delta_mm": Metric("mm", "signed change of length", priority=0),
        "strain_ratio": Metric("ratio", "free thermal strain"),
    },
    keywords=("thermal elongation", "linear expansion coefficient", "CTE", "temperature change", "contraction"),
    errors=("E_PROFILE_INVALID", "E_PARAM_MISSING"),
    exclusive=[("alpha_per_c", "material")],
    validated_by=("tests/ops/calc/test_formulas.py::test_thermal",),
    examples=[
        Example(
            {"length_mm": 100, "delta_c": 50, "alpha_per_c": 23.1e-6},
            expect={"delta_mm": (0.1155, 1e-8), "strain_ratio": (0.001155, 1e-8)},
        )
    ],
)
def thermal_expansion(
    ctx: Ctx,
    length_mm: PosLength,
    delta_c: TempDelta,
    alpha_per_c: Expansion | None = None,
    material: ProfileRef | None = None,
) -> Result:
    """Compute free linear expansion or contraction using a constant coefficient.

    Args:
        length_mm: reference length.
        delta_c: final minus initial temperature.
        alpha_per_c: linear expansion coefficient per degree Celsius.
        material: profile instead of alpha_per_c.
    """
    strain = material_value(ctx, material, "alpha_per_c", alpha_per_c) * delta_c
    return Result(
        data={"delta_mm": strain * length_mm, "strain_ratio": strain}, method="analytic", accuracy={"rel": 1e-10}
    )
