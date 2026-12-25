"""Rectangular cantilever snap under a prescribed tip displacement."""

from __future__ import annotations

import math

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import Angle, Force, Length, Percent, PosLength, Ratio, Stress
from cad_for_ai.lib.calc.common import check_finite, numeric_range, positive, require, shown


def _ramp_force(load: float, angle: float, friction: float) -> float | None:
    """Axial force along a sliding ramp. A nonpositive denominator means self-locking."""
    a = math.radians(angle)
    denom = math.cos(a) - friction * math.sin(a)
    if angle == 90 or denom <= 1e-12:
        return None
    return load * (math.sin(a) + friction * math.cos(a)) / denom


@op(
    "calc.snap_fit",
    version="1.3.0",
    cost="instant",
    stability="stable",
    returns={
        "allowed_deflection_mm": Metric("mm", "tip travel at strain limit", priority=0),
        "strain_pct": Metric("pct", "root strain at deflection_mm", priority=0),
        "deflection_force_n": Metric("n", "tip load at deflection_mm"),
        "mating_force_n": Metric("n", "insertion force, null if locked"),
        "separation_force_n": Metric("n", "release force, null if locked"),
        "deflection_mm": Metric("mm", "tip travel evaluated, the allowed one when none was given"),
        "remaining_deflection_mm": Metric("mm", "allowed travel less the travel given, null when none was given"),
        "entry_locked": Metric("bool", "entry ramp self-locks under the supplied friction"),
        "release_locked": Metric("bool", "release ramp self-locks under the supplied friction"),
        "locking_angle_deg": Metric("deg", "self-locking threshold in the assumed sliding model"),
        "entry_margin_deg": Metric("deg", "locking angle minus entry angle"),
        "release_margin_deg": Metric("deg", "locking angle minus release angle"),
        "mating_force_range_n": Metric("n", "insertion force bounds, null if any entry locks", "vec2"),
        "separation_force_range_n": Metric("n", "release force bounds, null if any exit locks", "vec2"),
        "entry_lock_possible": Metric("bool", "entry locks at the highest supplied friction"),
        "release_lock_possible": Metric("bool", "release locks at the highest supplied friction"),
        "mating_margin_n": Metric("n", "entry force budget minus maximum sliding force, null if locked"),
    },
    keywords=("snap joint", "plastic latch", "cantilever hook", "insertion force", "retaining clip"),
    errors=("E_PARAM_RANGE",),
    validated_by=(
        "tests/ops/calc/test_mechanical.py::test_snap_fit",
        "tests/ops/calc/test_reference_models.py::test_snap_ramp_against_force_balance",
        "tests/ops/calc/test_mechanical_envelopes.py::test_removable_and_permanent_snap_share_the_same_geometry",
        "tests/ops/calc/test_design_limits.py::test_snap_force_range_and_lock_transition",
    ),
    examples=[
        Example(
            {
                "length_mm": 10,
                "thickness_mm": 1,
                "width_mm": 5,
                "strain_limit_pct": 2,
                "e_mpa": 2000,
                "deflection_mm": 1,
            },
            expect={
                "allowed_deflection_mm": (1.34, 0.0001),
                "strain_pct": (1.4925, 0.0001),
                "mating_force_n": (2.6397, 0.0001),
            },
            note="A 1 mm catch needs 1 mm of travel. Without deflection_mm the reply gives the allowed 1.34 mm and "
            "the verdict incomplete, because the strain was not judged.",
        ),
        Example(
            {
                "length_mm": 10,
                "thickness_mm": 1,
                "width_mm": 5,
                "strain_limit_pct": 2,
                "e_mpa": 2000,
                "deflection_mm": 1,
                "return_angle_deg": 45,
                "require_release": True,
                "friction_ratio": 1,
            },
            expect={"locking_angle_deg": (45, 1e-8), "release_margin_deg": (0, 1e-8)},
            note="At the locking angle a removable clip fails the release check.",
        ),
        Example(
            {
                "length_mm": 10,
                "thickness_mm": 1,
                "width_mm": 5,
                "strain_limit_pct": 2,
                "e_mpa": 2000,
                "deflection_mm": 1.34,
                "angle_deg": 0,
                "return_angle_deg": 45,
                "friction_range": [0.15, 0.6],
                "max_mating_force_n": 1.8,
            },
            expect={
                "mating_force_range_n[0]": (0.5, 1e-8),
                "mating_margin_n": (-0.2, 1e-8),
                "separation_force_range_n[1]": (40 / 3, 1e-8),
            },
            note="At high friction, the predicted insertion force exceeds the budget.",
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
    friction_range: tuple[float, float] | None = None,
    max_mating_force_n: Force | None = None,
) -> Result:
    """Estimate snap-fit travel and sliding forces for a constant rectangular arm.

    Args:
        length_mm: flexible arm length.
        thickness_mm: bending thickness.
        width_mm: arm width.
        strain_limit_pct: allowable strain in percent.
        e_mpa: secant modulus.
        deflection_mm: travel the catch needs. Without it the strain is not judged.
        angle_deg: entry ramp.
        friction_ratio: sliding friction coefficient.
        return_angle_deg: release ramp.
        require_release: fail a locked return ramp when the clip must be removable.
        friction_range: optional low and high sliding coefficients enclosing friction_ratio.
        max_mating_force_n: optional upper limit on the entry force at the worst friction.

    Notes:
        Pass deflection_mm to judge a design. Without it the forces are those at the allowed travel and the verdict
        is incomplete.
        Slender, constant rectangular arm, one stroke. A locked exit is permitted unless require_release is set.
        A force range is null if the high end locks. Nominal forces still use friction_ratio.
        Supply measured friction bounds and an appropriate strain limit for the intended conditions.
    """
    require(0 < strain_limit_pct <= 100, "strain_limit_pct", "> 0 and <= 100")
    require(friction_ratio >= 0, "friction_ratio", ">= 0")
    if friction_range is not None:
        require(
            0 <= friction_range[0] <= friction_ratio <= friction_range[1],
            "friction_range",
            "0 <= minimum <= friction_ratio <= maximum",
        )
    if max_mating_force_n is not None:
        require(max_mating_force_n >= 0, "max_mating_force_n", ">= 0")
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
        entry_max, exit_max = mating, separation
        bounds = {}
        if friction_range is not None:
            low, high = friction_range
            # Below self-lock, the derivative of ramp force with respect
            # to friction is load / (cos(a) - mu*sin(a))**2, nonnegative.
            entry_min, entry_max = (_ramp_force(force, angle_deg, mu) for mu in (low, high))
            exit_min, exit_max = (_ramp_force(force, return_angle_deg, mu) for mu in (low, high))
            check_finite(entry_min, entry_max, exit_min, exit_max)
            bounds = {
                "mating_force_range_n": [entry_min, entry_max] if entry_max is not None else None,
                "separation_force_range_n": [exit_min, exit_max] if exit_max is not None else None,
                "entry_lock_possible": entry_max is None,
                "release_lock_possible": exit_max is None,
            }
    lock = math.degrees(math.atan2(1.0, friction_ratio))
    outside = thickness_mm >= length_mm or y >= length_mm
    if outside:
        ctx.warn("W_ESTIMATE", "Arm thickness or tip travel reaches the arm length. Verify with a nonlinear model.")
    checks = [
        Check(
            "calc.mating_possible",
            entry_max is not None,
            True,
            "==",
            why="Self-locking entry ramp" if entry_max is None else None,
        ),
    ]
    summary = None
    if deflection_mm is not None:
        checks.insert(0, Check("calc.strain_pct", strain, strain_limit_pct, unit="pct"))
    else:
        # The strain at the allowed travel is the limit itself: comparing the two would pass every arm.
        allowed = shown("allowed_deflection_mm", limit)
        ctx.warn(
            "W_ESTIMATE",
            f"No deflection_mm, so the strain is not judged. The forces are those at the allowed travel of {allowed} mm.",
        )
        if entry_max is not None and (exit_max is not None or not require_release):
            summary = f"INCOMPLETE strain not judged without deflection_mm, allowed travel {allowed} mm"
    if max_mating_force_n is not None:
        bounds["mating_margin_n"] = None if entry_max is None else max_mating_force_n - entry_max
        # The force grows with the travel. A budget that covers the allowed travel covers every smaller one, and
        # a budget below it says nothing about the travel the catch needs.
        if entry_max is not None and (deflection_mm is not None or bounds["mating_margin_n"] >= 0):
            checks.append(Check("calc.mating_margin_n", bounds["mating_margin_n"], 0, ">=", "n"))
    if require_release:
        checks.append(
            Check(
                "calc.release_possible",
                exit_max is not None,
                True,
                "==",
                why="Self-locking release ramp" if exit_max is None else None,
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
            "remaining_deflection_mm": None if deflection_mm is None else limit - y,
            "entry_locked": mating is None,
            "release_locked": separation is None,
            "locking_angle_deg": lock,
            "entry_margin_deg": lock - angle_deg,
            "release_margin_deg": lock - return_angle_deg,
            **bounds,
        },
        method="estimate",
        verdict="incomplete" if outside or deflection_mm is None else None,
        checks=checks,
        summary=summary,
    )
