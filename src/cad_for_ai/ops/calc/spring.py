"""Close-coiled compression spring of circular wire."""

from __future__ import annotations

from math import pi, ulp
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import NonNegLength, PosLength, ProfileRef, Stress
from cad_for_ai.lib.calc.common import check_finite, material_value, numeric_range, positive, require


@op(
    "calc.spring",
    version="1.1.0",
    cost="instant",
    stability="stable",
    returns={
        "rate_n_per_mm": Metric("n_per_mm", "linear spring rate", priority=0),
        "solid_length_mm": Metric("mm", "height at coil bind"),
        "index_ratio": Metric("ratio", "mean coil diameter / wire diameter"),
        "wahl_ratio": Metric("ratio", "Wahl stress factor"),
        "stress_at_solid_mpa": Metric("mpa", "corrected shear at coil bind", priority=0),
        "working_length_mm": Metric("mm", "spring height at the supplied compression"),
        "remaining_travel_mm": Metric("mm", "distance to coil bind"),
        "working_force_n": Metric("n", "linear spring force at the supplied compression", priority=0),
        "working_stress_mpa": Metric("mpa", "corrected shear at the supplied compression"),
    },
    keywords=("compression spring", "stiffness", "spring constant", "coil bind", "Wahl factor"),
    errors=("E_PARAM_RANGE", "E_PROFILE_INVALID"),
    exclusive=[("g_mpa", "material")],
    validated_by=(
        "tests/ops/calc/test_mechanical.py::test_spring",
        "tests/ops/calc/test_mechanical_envelopes.py::test_installed_spring_height_and_force_against_coil_count",
    ),
    examples=[
        Example(
            {"wire_d_mm": 1, "mean_d_mm": 10, "active_coils": 10, "free_length_mm": 20, "g_mpa": 79300},
            expect={"rate_n_per_mm": (0.99125, 1e-8), "stress_at_solid_mpa": (231.183, 0.001)},
        ),
        Example(
            {
                "wire_d_mm": 1,
                "mean_d_mm": 10,
                "active_coils": 10,
                "free_length_mm": 20,
                "g_mpa": 79300,
                "compression_mm": 3,
            },
            expect={"working_length_mm": (17, 0), "working_force_n": (2.97375, 1e-8), "remaining_travel_mm": (5, 0)},
            note="Use the same geometry and shortening with std.spring to check space in an assembly.",
        ),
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
    compression_mm: NonNegLength = 0,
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
        compression_mm: shortening from free height, up to and including the theoretical bind limit.
    """
    positive("active_coils", active_coils)
    require(mean_d_mm > wire_d_mm, "mean_d_mm", "> wire_d_mm")
    g = positive("g_mpa", material_value(ctx, material, "g_mpa", g_mpa))
    solid = (active_coils + {"closed_ground": 2, "closed": 3, "open": 1}[ends]) * wire_d_mm
    tolerance = 4 * ulp(free_length_mm)
    require(free_length_mm + tolerance >= solid, "free_length_mm", f">= the solid length ({solid:g} mm)")
    travel = max(0.0, free_length_mm - solid)
    # Decimal inputs can place the theoretical bind point just beyond the
    # result of floating point subtraction (for example 1.4 - 12 * 0.1).
    if abs(compression_mm - travel) <= tolerance:
        compression_mm = travel
    require(compression_mm <= travel, "compression_mm", f"<= travel ({travel:g} mm)")
    with numeric_range():
        c = mean_d_mm / wire_d_mm
        rate = g * wire_d_mm / (8 * c**3 * active_coils)
        wahl = (4 * c - 1) / (4 * c - 4) + 0.615 / c
        factor = wahl * 8 * mean_d_mm / (pi * wire_d_mm**3)
        stress = factor * rate * travel
        force = rate * compression_mm
        working = factor * force
        check_finite(c, rate, wahl, stress, force, working)
        if rate == 0:
            raise OverflowError
    return Result(
        data={
            "rate_n_per_mm": rate,
            "solid_length_mm": solid,
            "index_ratio": c,
            "wahl_ratio": wahl,
            "stress_at_solid_mpa": stress,
            "working_length_mm": free_length_mm - compression_mm,
            "remaining_travel_mm": travel - compression_mm,
            "working_force_n": force,
            "working_stress_mpa": working,
        },
        method="analytic",
        accuracy={"rel": 1e-10},
    )
