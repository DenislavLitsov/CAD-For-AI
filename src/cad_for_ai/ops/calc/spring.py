"""Close-coiled compression spring of circular wire."""

from __future__ import annotations

from math import pi
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength, ProfileRef, Stress
from cad_for_ai.lib.calc.common import material_value, positive, require


@op(
    "calc.spring",
    version="1.0.0",
    cost="instant",
    stability="stable",
    returns={
        "rate_n_per_mm": Metric("n_per_mm", "linear spring rate", priority=0),
        "solid_length_mm": Metric("mm", "height at coil bind"),
        "index_ratio": Metric("ratio", "mean coil diameter / wire diameter"),
        "wahl_ratio": Metric("ratio", "Wahl stress factor"),
        "stress_at_solid_mpa": Metric("mpa", "corrected shear at coil bind", priority=0),
    },
    keywords=("compression spring", "stiffness", "spring constant", "coil bind", "Wahl factor"),
    errors=("E_PARAM_RANGE", "E_PROFILE_INVALID"),
    exclusive=[("g_mpa", "material")],
    validated_by=("tests/ops/calc/test_mechanical.py::test_spring",),
    examples=[
        Example(
            {"wire_d_mm": 1, "mean_d_mm": 10, "active_coils": 10, "free_length_mm": 20, "g_mpa": 79300},
            expect={"rate_n_per_mm": (0.99125, 1e-8), "stress_at_solid_mpa": (231.183, 0.001)},
        )
    ],
)
def spring(
    ctx: Ctx,
    wire_d_mm: PosLength,
    mean_d_mm: PosLength,
    active_coils: float,
    free_length_mm: PosLength,
    g_mpa: Stress | None = None,
    material: ProfileRef | None = None,
    ends: Literal["closed_ground", "closed", "open"] = "closed_ground",
) -> Result:
    """Estimate linear rate and Wahl-corrected shear for a compression spring.

    Args:
        wire_d_mm: round wire diameter.
        mean_d_mm: coil centerline diameter.
        active_coils: turns that deflect.
        free_length_mm: unloaded length.
        g_mpa: shear modulus.
        material: profile instead of g_mpa.
        ends: end treatment at both ends.
    """
    positive("active_coils", active_coils)
    require(mean_d_mm > wire_d_mm, "mean_d_mm", "> wire_d_mm")
    g = positive("g_mpa", material_value(ctx, material, "g_mpa", g_mpa))
    solid = (active_coils + {"closed_ground": 2, "closed": 3, "open": 1}[ends]) * wire_d_mm
    require(free_length_mm >= solid, "free_length_mm", f">= the solid length ({solid:g} mm)")
    c = mean_d_mm / wire_d_mm
    rate = g * wire_d_mm**4 / (8 * mean_d_mm**3 * active_coils)
    wahl = (4 * c - 1) / (4 * c - 4) + 0.615 / c
    stress = wahl * 8 * mean_d_mm * rate * (free_length_mm - solid) / (pi * wire_d_mm**3)
    return Result(
        data={
            "rate_n_per_mm": rate,
            "solid_length_mm": solid,
            "index_ratio": c,
            "wahl_ratio": wahl,
            "stress_at_solid_mpa": stress,
        },
        method="analytic",
        accuracy={"rel": 1e-10},
    )
