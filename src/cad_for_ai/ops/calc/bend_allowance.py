"""Bend allowance for one straight cylindrical fold with a known K-factor."""

from __future__ import annotations

import math
from typing import Annotated

from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, PosLength, Range
from cad_for_ai.lib.calc.common import require


@op(
    "calc.bend_allowance",
    version="1.0.0",
    cost="instant",
    stability="stable",
    returns={
        "allowance_mm": Metric("mm", "neutral-axis arc length", priority=0),
        "deduction_mm": Metric("mm", "subtract from sum of outside leg lengths", priority=0),
        "outside_setback_mm": Metric("mm", "outside tangent setback on each leg"),
    },
    keywords=("sheet metal", "bend deduction", "flat pattern", "unfold", "K-factor", "neutral axis"),
    errors=("E_PARAM_RANGE",),
    validated_by=("tests/ops/calc/test_formulas.py::test_bend",),
    examples=[
        Example(
            {"thickness_mm": 1, "radius_mm": 1, "k_factor": 0.33, "angle_deg": 90},
            expect={"allowance_mm": (2.0892, 0.0001), "outside_setback_mm": (2, 1e-8)},
        )
    ],
)
def bend_allowance(
    thickness_mm: PosLength, radius_mm: PosLength, angle_deg: Angle, k_factor: Annotated[float, Range(ge=0, le=1)]
) -> Result:
    """Calculate bend allowance and outside deduction for one sheet-metal bend.

    Args:
        thickness_mm: sheet thickness.
        radius_mm: inside bend radius.
        angle_deg: rotation from flat, magnitude below 180.
        k_factor: neutral-axis depth from inside divided by thickness.
    """
    require(abs(angle_deg) < 180, "angle_deg", "between -180 and 180 degrees (exclusive)")
    angle = math.radians(abs(angle_deg))
    allowance = angle * (radius_mm + k_factor * thickness_mm)
    setback = (radius_mm + thickness_mm) * math.tan(angle / 2)
    return Result(
        data={"allowance_mm": allowance, "deduction_mm": 2 * setback - allowance, "outside_setback_mm": setback},
        method="analytic",
        accuracy={"rel": 1e-10},
    )
