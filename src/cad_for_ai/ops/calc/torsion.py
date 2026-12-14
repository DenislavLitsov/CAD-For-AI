"""Uniform torsion of prismatic round and rectangular bars."""

from __future__ import annotations

from math import degrees
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength, Stress, Torque
from cad_for_ai.lib.calc.common import positive
from cad_for_ai.lib.calc.sections import dimensions, properties, rectangle_torsion


@op(
    "calc.torsion",
    version="1.0.0",
    cost="instant",
    stability="stable",
    returns={
        "max_shear_mpa": Metric("mpa", "peak shear stress", priority=0),
        "twist_deg": Metric("deg", "signed twist over the length", priority=0),
        "j_mm4": Metric("mm4", "Saint-Venant torsion constant"),
    },
    keywords=("shaft", "torsional rigidity", "torque", "angle of twist", "shear stress"),
    errors=("E_PARAM_RANGE", "E_PARAM_CONFLICT", "E_PARAM_MISSING", "E_PARAM_UNKNOWN"),
    validated_by=("tests/ops/calc/test_sections.py::test_torsion",),
    examples=[
        Example(
            {"shape": "circle", "dims": {"d_mm": 10}, "torque_nmm": 10000, "g_mpa": 79300, "length_mm": 100},
            expect={"max_shear_mpa": (50.93, 0.01), "twist_deg": (0.736, 0.001)},
        )
    ],
)
def torsion(
    ctx: Ctx,
    shape: Literal["circle", "tube", "rect"],
    dims: dict,
    torque_nmm: Torque,
    g_mpa: Stress,
    length_mm: PosLength,
) -> Result:
    """Calculate torsional stress and twist for a uniform bar with free warping.

    Args:
        shape: solid round, hollow round or solid rectangle.
        dims: d_mm, od_mm and id_mm, or b_mm and h_mm respectively.
        torque_nmm: applied twisting moment.
        g_mpa: shear modulus.
        length_mm: loaded length.
    """
    positive("g_mpa", g_mpa)
    sizes = dimensions(ctx, shape, dims)
    if shape == "rect":
        j, mod = rectangle_torsion(sizes["b"], sizes["h"])
    else:
        j = properties(shape, sizes)["j_mm4"]
        mod = 2 * j / sizes["d" if shape == "circle" else "od"]
    return Result(
        data={
            "max_shear_mpa": abs(torque_nmm) / mod,
            "twist_deg": degrees(torque_nmm * length_mm / (g_mpa * j)),
            "j_mm4": j,
        },
        method="analytic",
        accuracy={"rel": 1e-9},
    )
