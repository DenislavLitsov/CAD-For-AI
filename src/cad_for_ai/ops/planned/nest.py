"""Reserved contracts of the nest namespace (section 2.1: nesting parts on sheets) and the fixture their cases use.

Fixture `right_wedge`: a right-triangle prism (legs a and b in x and y, thickness t), the part of the true-shape case.
"""

from __future__ import annotations

import math

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef, NonNegLength, Point2
from cad_for_ai.kernel.fixtures import fixture


@fixture("right_wedge", kernels=("mesh",))
def _right_wedge(kernel: str, a_mm: float = 50, b_mm: float = 50, t_mm: float = 3) -> tuple[object, dict[str, float]]:
    """A right-triangle prism: legs a (along x) and b (along y) from the origin, extruded t along z (wedge.top,
    wedge.bottom, wedge.side): V = a b t / 2, A = a b + (a + b + sqrt(a^2 + b^2)) t."""
    import manifold3d as m3d

    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.mesh import MeshModel

    a, b, t = float(a_mm), float(b_mm), float(t_mm)
    if min(a, b, t) <= 0:
        raise CadError("E_PARAM_RANGE", "right_wedge needs positive a_mm, b_mm and t_mm", "pass positive sizes")
    section = m3d.CrossSection([[(0.0, 0.0), (a, 0.0), (0.0, b)]])
    model = MeshModel.from_manifold(
        m3d.Manifold.extrude(section, t), feature="wedge", role="side", roles_by_normal=True
    )
    exact = {
        "volume_mm3": a * b * t / 2,
        "area_mm2": a * b + (a + b + math.hypot(a, b)) * t,
        "faces": 3.0,
    }
    return model, exact


_NEST_RETURNS = {
    "placed": Metric("count", "parts placed", priority=0),
    "sheets": Metric("count", "sheets used", priority=0),
    "utilisation_ratio": Metric("ratio", "part area over the area of the sheets used"),
}


@interface(
    "nest.rect",
    version="1.0.0",
    produces="flat",
    returns=dict(_NEST_RETURNS),
    acceptance=[
        Case(
            params={"parts": ["fixture:box:x_mm=50,y_mm=50,z_mm=3"] * 4, "sheet_mm": [100, 100], "gap_mm": 0},
            expect={"placed": (4, 0.0), "sheets": (1, 0.0), "utilisation_ratio": (1.0, 1e-9)},
            derivation="4 squares of 50 x 50 fill a 100 x 100 sheet: 4 x 2500 / 10000 = 1.0",
        )
    ],
)
def rect(ctx: Ctx, parts: list[ModelRef], sheet_mm: Point2, gap_mm: NonNegLength = 0) -> Result:
    """Nest parts by their bounding rectangles on sheets (guillotine or shelf packing).

    Args:
        parts: the parts (flat outlines, or solids by their footprint); repeat a ref for several copies.
        sheet_mm: sheet size (x, y).
        gap_mm: clearance between parts and to the sheet edge.

    Notes:
        Produces a flat model with one layer per sheet. Reserved contract.
    """


@interface(
    "nest.true_shape",
    version="1.0.0",
    produces="flat",
    returns=dict(_NEST_RETURNS),
    acceptance=[
        Case(
            params={"parts": ["fixture:right_wedge:a_mm=50,b_mm=50,t_mm=3"] * 8, "sheet_mm": [100, 100], "gap_mm": 0},
            expect={"placed": (8, 0.0), "sheets": (1, 0.0), "utilisation_ratio": (1.0, 1e-9)},
            derivation="8 right triangles with legs 50 tile a 100 x 100 sheet: 8 x 1250 / 10000 = 1.0",
        )
    ],
)
def true_shape(
    ctx: Ctx, parts: list[ModelRef], sheet_mm: Point2, gap_mm: NonNegLength = 0, rotations: int = 4
) -> Result:
    """Nest parts by their true outlines on sheets, trying several rotations.

    Args:
        parts: the parts (flat outlines, or solids by their footprint); repeat a ref for several copies.
        sheet_mm: sheet size (x, y).
        gap_mm: clearance between parts and to the sheet edge.
        rotations: number of equally spaced rotations tried per part (4: 0, 90, 180, 270 deg).

    Notes:
        Produces a flat model with one layer per sheet. Reserved contract.
    """
