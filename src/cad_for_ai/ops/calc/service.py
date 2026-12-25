"""Bearing life, fatigue margins and direct shear in pins and welds."""

from __future__ import annotations

import math
from typing import Annotated, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import Force, PosLength, ProfileRef, Rpm, Stress, Unit
from cad_for_ai.lib.calc.common import check_finite, material_value, numeric_range, positive, require, shown


@op(
    "calc.weld",
    version="1.0.0",
    returns={
        "throat_area_mm2": Metric("mm2", "effective throat area"),
        "utilisation_ratio": Metric("ratio", "mean shear relative to the specified allowable, otherwise null"),
        "throat_mm": Metric("mm", "effective throat of the weld", priority=0),
        "shear_stress_mpa": Metric("mpa", "average shear stress on the throat area", priority=0),
    },
    acceptance=[
        Case(
            {"kind": "fillet", "leg_mm": 5, "length_mm": 100, "load_n": 10000},
            {"throat_mm": (3.53553390593, 1e-4), "shear_stress_mpa": (28.2842712475, 1e-4)},
            "equal legs give throat a = 5 / sqrt(2) mm and shear stress 10000 / (100 a) MPa",
        )
    ],
    stability="stable",
    cost="instant",
    errors=["E_PARAM_RANGE", "E_PARAM_MISSING"],
    keywords=["weld throat", "fillet weld", "butt weld", "shear on weld", "welded joint"],
    validated_by=["tests/ops/calc/test_service.py::test_weld", "tests/ops/calc/test_service.py::test_invalid"],
)
def weld(
    ctx: Ctx,
    kind: Literal["fillet", "butt"],
    leg_mm: PosLength,
    length_mm: PosLength,
    load_n: Force,
    allowable_mpa: Stress | None = None,
) -> Result:
    """Calculate the throat and mean shear stress of a straight weld.

    Args:
        kind: equal-leg fillet or full-penetration butt weld.
        leg_mm: fillet leg or joined thickness for a butt weld.
        length_mm: effective loaded length.
        load_n: total shear force.
        allowable_mpa: optional effective allowable shear stress.

    Notes:
        One straight weld subject to direct shear. Use the effective loaded length only.
        Excludes eccentricity, fatigue, weld defects and code-specific reductions.
    """
    with numeric_range():
        throat = leg_mm / math.sqrt(2) if kind == "fillet" else leg_mm
        area = throat * length_mm
        stress = abs(load_n) / area
        usage = stress / positive("allowable_mpa", allowable_mpa) if allowable_mpa is not None else None
        check_finite(area, stress, usage)
    checks = [] if usage is None else [Check("calc.weld_stress_mpa", stress, allowable_mpa, "<=", "mpa", tol=0)]
    return Result(
        data={"throat_mm": throat, "throat_area_mm2": area, "shear_stress_mpa": stress, "utilisation_ratio": usage},
        checks=checks,
        method="analytic",
        accuracy={"rel": 1e-10},
    )


@op(
    "calc.fatigue",
    version="1.0.0",
    returns={
        "peak_stress_mpa": Metric("mpa", "largest absolute stress over the cycle"),
        "yield_factor": Metric("factor", "peak yield margin if yield strength is supplied"),
        "mean_used_mpa": Metric("mpa", "tensile part of mean stress used for fatigue"),
        "criterion": Metric("enum", "mean stress correction applied"),
        "safety_factor": Metric("factor", "fatigue safety factor under proportional loading", priority=0),
    },
    acceptance=[
        Case(
            {"sigma_a_mpa": 100, "sigma_m_mpa": 100, "se_mpa": 200, "uts_mpa": 400},
            {"safety_factor": (4 / 3, 1e-6)},
            "Goodman with proportional loading gives 1/n = 100/200 + 100/400 = 3/4",
        )
    ],
    stability="stable",
    cost="instant",
    errors=["E_PARAM_RANGE", "E_PARAM_MISSING"],
    keywords=["Goodman", "Soderberg", "Gerber", "fatigue limit", "alternating stress", "mean stress", "cyclic load"],
    validated_by=["tests/ops/calc/test_service.py::test_fatigue", "tests/ops/calc/test_service.py::test_invalid"],
)
def fatigue(
    ctx: Ctx,
    sigma_a_mpa: Stress,
    sigma_m_mpa: Stress,
    se_mpa: Stress,
    uts_mpa: Stress,
    yield_mpa: Stress | None = None,
    criterion: Literal["goodman", "gerber", "soderberg"] = "goodman",
    required_factor: float = 1.0,
) -> Result:
    """Estimate a fatigue safety factor from alternating and mean stresses.

    Args:
        sigma_a_mpa: alternating stress amplitude.
        sigma_m_mpa: mean stress.
        se_mpa: endurance limit.
        uts_mpa: ultimate tensile strength.
        yield_mpa: yield strength, required for Soderberg.
        criterion: mean-stress correction.
        required_factor: minimum acceptable fatigue and peak yield factors.

    Notes:
        Proportional loading with no fatigue credit for compression. Supply an adjusted endurance limit.
        The static peak check runs separately if yield strength is supplied. No life in cycles is inferred.
    """
    require(sigma_a_mpa >= 0, "sigma_a_mpa", "nonnegative")
    positive("se_mpa", se_mpa)
    positive("uts_mpa", uts_mpa)
    if criterion == "soderberg" or yield_mpa is not None:
        positive("yield_mpa", yield_mpa)
    positive("required_factor", required_factor)
    # Give no credit for compressive mean stress. The whole load cycle is
    # scaled by n, including the mean term under the Gerber square.
    mean = max(0.0, sigma_m_mpa)
    with numeric_range():
        a = sigma_a_mpa / se_mpa
        b = mean / (yield_mpa if criterion == "soderberg" else uts_mpa)
        usage = 0.5 * (a + math.hypot(a, 2 * b)) if criterion == "gerber" else a + b
        peak = abs(sigma_m_mpa) + sigma_a_mpa
        check_finite(usage, peak)
        if usage <= 0:
            raise CadError(
                "E_PARAM_RANGE",
                "no alternating or tensile stress to scale",
                "supply a stress cycle or check static yielding",
                param="sigma_a_mpa",
            )
        factor = 1 / usage
        static = yield_mpa / peak if yield_mpa is not None and peak else None
        check_finite(factor, static)
    checks = [Check("calc.fatigue_factor", factor, required_factor, ">=", "factor", tol=0)]
    if static is not None:
        checks.append(Check("calc.peak_yield_factor", static, required_factor, ">=", "factor", tol=0))
    return Result(
        data={
            "safety_factor": factor,
            "peak_stress_mpa": peak,
            "yield_factor": static,
            "criterion": criterion,
            "mean_used_mpa": mean,
        },
        checks=checks,
        method="analytic",
        accuracy={"rel": 1e-10},
    )


@op(
    "calc.bearing_life",
    version="1.0.0",
    returns={
        "exponent": Metric("factor", "power on the load ratio"),
        "reliability_pct": Metric("pct", "reliability basis for L10"),
        "l10_rev": Metric("count", "basic rating life in revolutions", priority=0),
        "l10_h": Metric("h", "basic rating life at the given constant speed", priority=0),
    },
    acceptance=[
        Case(
            {"c_n": 10000, "p_n": 2000, "speed_rpm": 1000},
            {"l10_rev": (125000000, 1e-6), "l10_h": (2083.333333333, 1e-5)},
            "ball bearing life = (10000/2000)^3 million revolutions, divided by 60 x 1000 rev/h",
        )
    ],
    stability="stable",
    cost="instant",
    errors=["E_PARAM_RANGE", "E_PARAM_MISSING", "W_ESTIMATE"],
    keywords=["L10 rating life", "ball bearing life", "roller bearing fatigue", "service hours", "dynamic load"],
    validated_by=[
        "tests/ops/calc/test_service.py::test_bearing",
        "tests/ops/calc/test_service.py::test_the_life_formula_ends_at_half_of_the_dynamic_rating",
        "tests/ops/calc/test_service.py::test_a_load_above_the_static_rating_is_no_pass",
        "tests/ops/calc/test_service.py::test_invalid",
    ],
)
def bearing_life(
    ctx: Ctx,
    c_n: Force,
    p_n: Force,
    speed_rpm: Rpm,
    kind: Literal["ball", "roller"] = "ball",
    required_life_h: Annotated[float, Unit("h")] | None = None,
    c0_n: Force | None = None,
) -> Result:
    """Estimate the basic L10 rating life of a rolling bearing.

    Args:
        c_n: basic dynamic load rating (cr_n of std.bearing).
        p_n: equivalent dynamic bearing load.
        speed_rpm: constant rotational speed.
        kind: ball or roller bearing, determining the life exponent.
        required_life_h: optional minimum basic rating life.
        c0_n: basic static load rating (c0r_n of std.bearing). A load above it dents the raceway for good.

    Notes:
        Constant equivalent load and speed. Basic rating life at 90 percent reliability.
        The formula holds up to half of c_n and up to c0_n. Above that the verdict is incomplete.
        Lubrication, contamination, preload and installation are outside this calculation.
    """
    positive("c_n", c_n)
    positive("p_n", p_n)
    positive("speed_rpm", speed_rpm)
    exponent = 3.0 if kind == "ball" else 10 / 3
    with numeric_range():
        revolutions = 1e6 * (c_n / p_n) ** exponent
        hours = revolutions / (60 * speed_rpm)
        check_finite(revolutions, hours)
        positive("l10_h", hours)
    checks = []
    if required_life_h is not None:
        checks.append(Check("calc.l10_h", hours, positive("required_life_h", required_life_h), ">=", "h", tol=0))
    limit, reason = c_n / 2, "half of the dynamic rating"
    if c0_n is not None and positive("c0_n", c0_n) < limit:
        limit, reason = c0_n, "the static rating, so it dents the raceway"
    outside = p_n > limit
    summary = None
    if outside:
        ctx.warn(
            "W_ESTIMATE",
            f"The load of {shown('p_n', p_n)} N is above {shown('p_n', limit)} N, {reason}. "
            "The life formula does not hold there, and the real life can be much shorter.",
        )
        # A life too short by the formula is too short in reality. A sufficient one proves nothing here.
        checks = [c for c in checks if c.value < c.limit]
        if not checks:
            summary = f"INCOMPLETE load above {shown('p_n', limit)} N, where the life formula ends"
    return Result(
        data={"l10_rev": revolutions, "l10_h": hours, "exponent": exponent, "reliability_pct": 90.0},
        checks=checks,
        method="analytic",
        accuracy={"rel": 1e-10},
        verdict="incomplete" if outside else None,
        summary=summary,
    )


@op(
    "calc.pin",
    version="1.0.0",
    returns={
        "shear_area_mm2": Metric("mm2", "total resisting cross section"),
        "shear_equivalent_mpa": Metric("mpa", "pure shear von Mises stress"),
        "yield_mpa": Metric("mpa", "yield strength used or null"),
        "material_profile": Metric("ref", "effective material selection"),
        "shear_stress_mpa": Metric("mpa", "mean shear stress across the pin sections", priority=0),
        "bearing_stress_mpa": Metric(
            "mpa", "mean bearing stress on the projected contact area when thickness is known"
        ),
        "utilisation_ratio": Metric("ratio", "stress relative to the material limit when material is given"),
    },
    acceptance=[
        Case(
            {"d_mm": 5, "load_n": 100},
            {"shear_stress_mpa": (5.09295817894, 1e-6)},
            "single shear, 4 F / (pi d^2) = 400 / (25 pi) MPa",
        )
    ],
    stability="stable",
    cost="instant",
    errors=["E_PARAM_RANGE", "E_PARAM_MISSING", "E_PROFILE_INVALID", "E_PROFILE_NOT_FOUND"],
    keywords=["pin shear", "dowel load", "double shear", "clevis bearing stress", "projected contact area"],
    validated_by=["tests/ops/calc/test_service.py::test_pin", "tests/ops/calc/test_service.py::test_invalid"],
)
def pin(
    ctx: Ctx,
    d_mm: PosLength,
    load_n: Force,
    shear_planes: int = 1,
    thickness_mm: PosLength | None = None,
    material: ProfileRef | None = None,
) -> Result:
    """Estimate shear and bearing stress on a loaded pin.

    Args:
        d_mm: pin diameter.
        load_n: total transverse load.
        shear_planes: number of equally loaded shear sections.
        thickness_mm: effective contact thickness for the bearing stress.
        material: material profile for the utilisation check.

    Notes:
        Uses the larger of von Mises shear equivalent and mean bearing stress versus the selected yield.
        The two stresses are separate screens. Check bending and the mating member independently.
    """
    require(shear_planes >= 1, "shear_planes", "a positive integer")
    strength = material_value(ctx, material, "yield_mpa") if material else None
    with numeric_range():
        shear_area = math.pi * (d_mm / 2) ** 2 * shear_planes
        shear = abs(load_n) / shear_area
        bearing = abs(load_n) / (d_mm * thickness_mm) if thickness_mm is not None else None
        equivalent = math.sqrt(3) * shear
        utilisation = max(equivalent, bearing or 0.0) / strength if strength else None
        check_finite(shear_area, shear, bearing, equivalent, utilisation)
    checks = [] if utilisation is None else [Check("calc.pin_utilisation", utilisation, 1.0, "<=", "ratio", tol=0)]
    return Result(
        data={
            "shear_stress_mpa": shear,
            "bearing_stress_mpa": bearing,
            "utilisation_ratio": utilisation,
            "shear_area_mm2": shear_area,
            "shear_equivalent_mpa": equivalent,
            "yield_mpa": strength,
            "material_profile": material,
        },
        checks=checks,
        method="analytic",
        accuracy={"rel": 1e-10},
    )
