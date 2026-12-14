"""Johnson and Euler tangent curves for ideal compression members."""

from __future__ import annotations

import math

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Area, PosLength, ProfileRef, SecondMoment, Stress
from cad_for_ai.lib.calc.common import material_value, positive


@op(
    "calc.column",
    version="1.0.0",
    cost="instant",
    stability="stable",
    returns={
        "euler_load_n": Metric("n", "elastic buckling load"),
        "johnson_load_n": Metric("n", "inelastic estimate below transition, else null"),
        "critical_load_n": Metric("n", "governing compression load", priority=0),
        "slenderness": Metric("factor", "effective length / radius of gyration"),
    },
    keywords=("column buckling", "Euler load", "Johnson parabola", "strut", "compression"),
    errors=("E_PARAM_RANGE", "E_PROFILE_INVALID"),
    exclusive=[("e_mpa", "material")],
    validated_by=("tests/ops/calc/test_sections.py::test_column",),
    examples=[
        Example(
            {"length_mm": 1000, "area_mm2": 314.159265, "i_mm4": 7853.981634, "material": "material:steel_generic"},
            expect={"euler_load_n": (16278.3, 1)},
        )
    ],
)
def column(
    ctx: Ctx,
    length_mm: PosLength,
    i_mm4: SecondMoment,
    area_mm2: Area,
    k_factor: float = 1,
    e_mpa: Stress | None = None,
    material: ProfileRef | None = None,
    yield_mpa: Stress | None = None,
) -> Result:
    """Estimate ideal concentric buckling load with the Johnson-Euler transition.

    Args:
        length_mm: unbraced length.
        i_mm4: least second moment.
        area_mm2: section area.
        k_factor: effective length multiplier, 1 for pinned ends.
        e_mpa: Young's modulus.
        material: profile instead of e_mpa.
        yield_mpa: compressive yield stress, defaults to profile if available.
    """
    positive("area_mm2", area_mm2)
    positive("k_factor", k_factor)
    positive("i_mm4", i_mm4)
    e = positive("e_mpa", material_value(ctx, material, "e_mpa", e_mpa))
    if yield_mpa is None and material and ctx.profile(material).get("yield_mpa") is not None:
        yield_mpa = material_value(ctx, material, "yield_mpa")
    slenderness = k_factor * length_mm * math.sqrt(area_mm2 / i_mm4)
    euler = math.pi**2 * e * area_mm2 / slenderness**2
    johnson = None
    if yield_mpa is None:
        ctx.warn("W_ESTIMATE", "Euler only. Supply yield_mpa to check short columns.")
    elif slenderness < math.pi * math.sqrt(2 * e / positive("yield_mpa", yield_mpa)):
        johnson = yield_mpa * area_mm2 * (1 - yield_mpa * slenderness**2 / (4 * math.pi**2 * e))
    return Result(
        data={
            "slenderness": slenderness,
            "euler_load_n": euler,
            "johnson_load_n": johnson,
            "critical_load_n": johnson if johnson is not None else euler,
        },
        method="analytic",
        accuracy={"rel": 1e-10},
    )
