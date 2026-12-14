"""Geometry and static Lewis stress of an ideal spur pair."""

from __future__ import annotations

import math

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, PosLength, Torque
from cad_for_ai.lib.calc.common import require
from cad_for_ai.lib.calc.gears import contact_ratio, lewis_factor


@op(
    "calc.gear_pair",
    version="1.0.0",
    cost="instant",
    stability="beta",
    returns={
        "center_distance_mm": Metric("mm", "shaft spacing", priority=0),
        "ratio": Metric("factor", "teeth_2 / teeth_1"),
        "contact_ratio": Metric("ratio", "transverse contact ratio", priority=0),
        "pitch_d1_mm": Metric("mm", "gear one pitch diameter"),
        "pitch_d2_mm": Metric("mm", "gear two pitch diameter"),
        "lewis_stress_mpa": Metric("mpa", "larger tooth bending stress, null without torque"),
    },
    keywords=("involute", "spur gears", "pinion", "speed ratio", "Lewis form factor", "base pitch"),
    errors=("E_PARAM_RANGE", "E_PARAM_CONFLICT"),
    validated_by=("tests/ops/calc/test_mechanical.py::test_spur_pair",),
    examples=[
        Example(
            {"module_mm": 2, "teeth_1": 20, "teeth_2": 40, "width_mm": 10, "torque_nmm": 1000},
            expect={"center_distance_mm": (60, 1e-8), "contact_ratio": (1.6352, 0.0001)},
        )
    ],
)
def gear_pair(
    ctx: Ctx,
    module_mm: PosLength,
    teeth_1: int,
    teeth_2: int,
    width_mm: PosLength,
    pressure_deg: Angle = 20,
    torque_nmm: Torque | None = None,
) -> Result:
    """Estimate unshifted full-depth spur gear geometry and optional tooth stress.

    Args:
        module_mm: transverse module.
        teeth_1: driving gear teeth.
        teeth_2: driven gear teeth.
        width_mm: effective face width.
        pressure_deg: pressure angle.
        torque_nmm: gear one torque, requires 20 degrees and 12+ teeth.
    """
    require(teeth_1 >= 3, "teeth_1", ">= 3")
    require(teeth_2 >= 3, "teeth_2", ">= 3")
    require(0 < pressure_deg < 90, "pressure_deg", "between 0 and 90 degrees (exclusive)")
    angle = math.radians(pressure_deg)
    d1, d2 = module_mm * teeth_1, module_mm * teeth_2
    small = min(teeth_1, teeth_2)
    stress = None
    if torque_nmm is not None:
        if not math.isclose(pressure_deg, 20, rel_tol=1e-10) or small < 12:
            raise CadError(
                "E_PARAM_CONFLICT",
                "Lewis stress needs 20 degree teeth with at least 12 per gear",
                "omit torque_nmm for geometry only",
                param="torque_nmm",
            )
        tangential = 2 * abs(torque_nmm) / d1
        stress = tangential / (width_mm * module_mm * lewis_factor(small))
    if small * math.sin(angle) ** 2 < 2:
        ctx.warn("W_ESTIMATE", "Undercutting is possible. Ideal contact and Lewis stress ignore the cut root.")
    return Result(
        data={
            "center_distance_mm": (d1 + d2) / 2,
            "ratio": teeth_2 / teeth_1,
            "contact_ratio": contact_ratio(teeth_1, teeth_2, angle),
            "pitch_d1_mm": d1,
            "pitch_d2_mm": d2,
            "lewis_stress_mpa": stress,
        },
        method="estimate" if stress is not None else "analytic",
    )
