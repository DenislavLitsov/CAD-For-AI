"""Verified cutting outlines for rectangular and true-shape packing."""

from __future__ import annotations

import math

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.extensions import fixture
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef, NonNegLength, Point2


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
    "placements": Metric(
        "table", "zero-based part index, one-based sheet, rotation then translation and net area", shape="table"
    ),
    "min_gap_mm": Metric("mm", "minimum pair distance on a shared sheet, null without pairs"),
    "min_edge_mm": Metric("mm", "minimum gap to a sheet boundary"),
    "placed": Metric("count", "parts placed", priority=0),
    "sheets": Metric("count", "sheets used", priority=0),
    "utilisation_ratio": Metric("ratio", "part area over the area of the sheets used"),
}


@op(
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
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_PARAM_TYPE", "E_GEOM_EMPTY", "E_TOO_LARGE", "E_KERNEL_MISMATCH", "E_GEOM_OP_FAILED"],
    keywords=["nest rectangular blanks", "cut list", "sheet packing", "shelf layout"],
    validated_by=["tests/ops/nest/test_pack.py::test_rect", "tests/ops/nest/test_pack.py::test_bad_stock"],
    accepts=("mesh", "brep", "flat", "sketch"),
)
def rect(ctx: Ctx, parts: list[ModelRef], sheet_mm: Point2, gap_mm: NonNegLength = 0) -> Result:
    """Pack part footprints by bounding rectangles on rectangular stock.

    Args:
        parts: the parts (flat outlines, or solids by their footprint); repeat a ref for several copies.
        sheet_mm: sheet size (x, y).
        gap_mm: clearance between parts and to the sheet edge.

    Notes:
        Uses a deterministic bottom-left heuristic. The result has one SHEET_n layer per sheet.
        Inputs are sketches, CUT or OUTLINE drawings, unfolded sheet metal or XY projections of solids.
        Check placements, min_gap_mm and min_edge_mm before tool compensation. Optimality is not guaranteed.
    """
    from cad_for_ai.lib.nest.packing import pack

    return pack(ctx, parts, sheet_mm, gap_mm, rect=True, rotations=2)


@op(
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
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_PARAM_TYPE", "E_GEOM_EMPTY", "E_TOO_LARGE", "E_KERNEL_MISMATCH", "E_GEOM_OP_FAILED"],
    keywords=["true shape nesting", "laser cutter layout", "pack outlines", "material utilisation"],
    validated_by=["tests/ops/nest/test_pack.py::test_true_shape", "tests/ops/nest/test_pack.py::test_bad_stock"],
    accepts=("mesh", "brep", "flat", "sketch"),
)
def true_shape(
    ctx: Ctx, parts: list[ModelRef], sheet_mm: Point2, gap_mm: NonNegLength = 0, rotations: int = 4
) -> Result:
    """Pack actual outlines onto sheets with rotation and clearance checks.

    Args:
        parts: the parts (flat outlines, or solids by their footprint); repeat a ref for several copies.
        sheet_mm: sheet size (x, y).
        gap_mm: clearance between parts and to the sheet edge.
        rotations: number of equally spaced rotations tried per part (4: 0, 90, 180, 270 deg).

    Notes:
        Uses a deterministic bottom-left heuristic. The result has one SHEET_n layer per sheet.
        Inputs are sketches, CUT or OUTLINE drawings, unfolded sheet metal or XY projections of solids.
        Check placements, min_gap_mm and min_edge_mm before tool compensation. Optimality is not guaranteed.
    """
    from cad_for_ai.lib.nest.packing import pack

    return pack(ctx, parts, sheet_mm, gap_mm, rect=False, rotations=rotations)
