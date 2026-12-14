"""Area, second moments and elastic section moduli for ideal sections."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.lib.calc.sections import dimensions, properties


@op(
    "calc.section",
    version="1.0.0",
    cost="instant",
    stability="stable",
    returns={
        "area_mm2": Metric("mm2", "cross-sectional area", priority=0),
        "ixx_mm4": Metric("mm4", "centroidal second moment about x", priority=0),
        "iyy_mm4": Metric("mm4", "centroidal second moment about y"),
        "j_mm4": Metric("mm4", "polar area moment, Ixx + Iyy"),
        "zx_mm3": Metric("mm3", "elastic modulus about x, farthest fiber"),
        "zy_mm3": Metric("mm3", "elastic modulus about y, farthest fiber"),
        "centroid_mm": Metric("mm", "x,y from lower left of bounding box", shape="vec2"),
    },
    errors=("E_PARAM_MISSING", "E_PARAM_RANGE", "E_PARAM_CONFLICT", "E_PARAM_UNKNOWN"),
    keywords=("second moment of area", "section modulus", "beam cross section", "area moment of inertia"),
    validated_by=("tests/ops/calc/test_sections.py::test_rectangle", "tests/ops/calc/test_sections.py::test_profiles"),
    examples=[
        Example(
            {"shape": "rect", "dims": {"b_mm": 20, "h_mm": 10}},
            expect={"area_mm2": (200, 1e-8), "ixx_mm4": (1666.666667, 1e-5)},
        )
    ],
)
def section(
    ctx: Ctx, shape: Literal["rect", "circle", "tube", "rect_tube", "i", "channel", "angle"], dims: dict
) -> Result:
    """Get centroid, area and bending properties of a sharp-cornered section.

    Args:
        shape: channel opens right, angle legs extend right and up.
        dims: b_mm,h_mm or d_mm. Tube od_mm,id_mm. Walls t_mm or web/flange tw_mm,tf_mm.

    Notes:
        Axes pass through the centroid. x is horizontal. For torsion use calc.torsion.
    """
    return Result(data=properties(shape, dimensions(ctx, shape, dims)), method="analytic", accuracy={"rel": 1e-10})
