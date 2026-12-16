"""Rectangular cantilever snap under a prescribed tip displacement."""

from __future__ import annotations

import math

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import Angle, Length, Percent, PosLength, Ratio, Stress
from cad_for_ai.lib.calc.common import check_finite, numeric_range, positive, require


def _ramp_force(load: float, angle: float, friction: float) -> float | None:
    """Axial force along a sliding ramp. A nonpositive denominator means self-locking."""
    a = math.radians(angle)
    denom = math.cos(a) - friction * math.sin(a)
    if angle == 90 or denom <= 1e-12:
        return None
    return load * (math.sin(a) + friction * math.cos(a)) / denom


@op(
    "calc.snap_fit",
    version="1.2.0",
    cost="instant",
    stability="beta",
    returns={
        "allowed_deflection_mm": Metric("mm", "tip travel at strain limit", priority=0),
        "strain_pct": Metric("pct", "root strain", priority=0),
        "deflection_force_n": Metric("n", "tip load"),
        "mating_force_n": Metric("n", "insertion force, null if locked"),
        "separation_force_n": Metric("n", "release force, null if locked"),
        "deflection_mm": Metric("mm", "tip travel evaluated"),
        "remaining_deflection_mm": Metric("mm", "strain-limited travel less required tip travel"),
        "entry_locked": Metric("bool", "entry ramp self-locks under the supplied friction"),
        "release_locked": Metric("bool", "release ramp self-locks under the supplied friction"),
        "locking_angle_deg": Metric("deg", "self-locking threshold in the assumed sliding model"),
        "entry_margin_deg": Metric("deg", "locking angle minus entry angle"),
        "release_margin_deg": Metric("deg", "locking angle minus release angle"),
    },
    keywords=("snap joint", "plastic latch", "cantilever hook", "insertion force", "retaining clip"),
    errors=("E_PARAM_RANGE",),
    validated_by=(
        "tests/ops/calc/test_mechanical.py::test_snap_fit",
        "tests/ops/calc/test_reference_models.py::test_snap_ramp_against_force_balance",
        "tests/ops/calc/test_mechanical_envelopes.py::test_removable_and_permanent_snap_share_the_same_geometry",
    ),
    examples=[
        Example(
            {"length_mm": 10, "thickness_mm": 1, "width_mm": 5, "strain_limit_pct": 2, "e_mpa": 2000},
            expect={"allowed_deflection_mm": (1.34, 0.0001), "mating_force_n": (3.537, 0.001)},
        ),
        Example(
            {
                "length_mm": 10,
                "thickness_mm": 1,
                "width_mm": 5,
                "strain_limit_pct": 2,
                "e_mpa": 2000,
                "return_angle_deg": 45,
                "require_release": True,
                "friction_ratio": 1,
            },
            expect={"locking_angle_deg": (45, 1e-8), "release_margin_deg": (0, 1e-8)},
            note="At the locking angle a removable clip fails the release check.",
        ),
    ],
)
def snap_fit(
    ctx: Ctx,
    length_mm: PosLength,
    thickness_mm: PosLength,
    width_mm: PosLength,
    strain_limit_pct: Percent,
    e_mpa: Stress,
    deflection_mm: Length | None = None,
    angle_deg: Angle = 30,
    friction_ratio: Ratio = 0.3,
    return_angle_deg: Angle = 90,
    require_release: bool = False,
) -> Result:
    """Estimate snap-fit travel and sliding forces for a constant rectangular arm.

    Args:
        length_mm: flexible arm length.
        thickness_mm: bending thickness.
        width_mm: arm width.
        strain_limit_pct: allowable strain in percent.
        e_mpa: secant modulus.
        deflection_mm: required travel, defaults to limit.
        angle_deg: entry ramp.
        friction_ratio: sliding friction coefficient.
        return_angle_deg: release ramp.
        require_release: fail a locked return ramp when the clip must be removable.

    Notes:
        Slender, constant rectangular arm. A locked exit is permitted unless require_release is set.
    """
    require(0 < strain_limit_pct <= 100, "strain_limit_pct", "> 0 and <= 100")
    require(friction_ratio >= 0, "friction_ratio", ">= 0")
    require(0 <= angle_deg <= 90, "angle_deg", "between 0 and 90 degrees")
    require(0 <= return_angle_deg <= 90, "return_angle_deg", "between 0 and 90 degrees")
    require(deflection_mm is None or deflection_mm >= 0, "deflection_mm", ">= 0")
    positive("e_mpa", e_mpa)
    with numeric_range():
        limit = 0.67 * strain_limit_pct / 100 * length_mm**2 / thickness_mm
        y = limit if deflection_mm is None else deflection_mm
        strain = strain_limit_pct * (y / limit)
        force = width_mm * thickness_mm**2 * e_mpa * strain / (600 * length_mm)
        mating = _ramp_force(force, angle_deg, friction_ratio)
        separation = _ramp_force(force, return_angle_deg, friction_ratio)
        check_finite(limit, strain, force, mating, separation)
    lock = math.degrees(math.atan2(1.0, friction_ratio))
    outside = thickness_mm >= length_mm or y >= length_mm
    if outside:
        ctx.warn("W_ESTIMATE", "Arm thickness or tip travel reaches the arm length. Verify with a nonlinear model.")
    checks = [
        Check("calc.strain_pct", strain, strain_limit_pct, unit="pct"),
        Check(
            "calc.mating_possible",
            mating is not None,
            True,
            "==",
            why="Self-locking entry ramp" if mating is None else None,
        ),
    ]
    if require_release:
        checks.append(
            Check(
                "calc.release_possible",
                separation is not None,
                True,
                "==",
                why="Self-locking release ramp" if separation is None else None,
            )
        )
    return Result(
        data={
            "allowed_deflection_mm": limit,
            "strain_pct": strain,
            "deflection_force_n": force,
            "mating_force_n": mating,
            "separation_force_n": separation,
            "deflection_mm": y,
            "remaining_deflection_mm": limit - y,
            "entry_locked": mating is None,
            "release_locked": separation is None,
            "locking_angle_deg": lock,
            "entry_margin_deg": lock - angle_deg,
            "release_margin_deg": lock - return_angle_deg,
        },
        method="estimate",
        verdict="incomplete" if outside else None,
        checks=checks,
    )
