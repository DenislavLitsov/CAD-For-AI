"""Import board edges and mechanical holes."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FileIn


@op(
    "ecad.board_outline",
    version="1.0.0",
    produces="sketch",
    returns={
        "format": Metric("str", "source format"),
        "entities": Metric("count", "number of sketch entities"),
        "thickness_mm": Metric("mm", "board thickness when specified"),
        "area_mm2": Metric("mm2", "board area without the holes", priority=0),
        "holes": Metric("count", "holes and cut-outs inside the outline", priority=0),
        "outline_mm": Metric("mm", "outline points (x, y)", shape="list"),
    },
    acceptance=[
        Case(
            params={"path": "board_100x80.kicad_pcb"},
            expect={"area_mm2": (7967.830091227241, 1e-6), "holes": (4, 0.0)},
            derivation="a 100 x 80 board with 4 M3 holes of d3.2: 8000 - 4 pi 1.6^2",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_GEOM_OP_FAILED",
        "E_REF_NOT_FOUND",
        "E_PATH_OUTSIDE",
        "E_PROFILE_INVALID",
        "E_MODEL_LOAD",
        "W_ESTIMATE",
    ],
    keywords=["KiCad", "PCB", "IDF", "Edge.Cuts", "enclosure outline", "mounting holes"],
    validated_by=[
        "tests/ops/ecad/test_board_outline.py::test_board_outline",
        "tests/ops/ecad/test_board_outline.py::test_invalid",
    ],
)
def board_outline(
    ctx: Ctx,
    path: FileIn,
    include_drills: bool = True,
    include_vias: bool = False,
    flip_y: bool = False,
) -> Result:
    """Board outline and holes of a KiCad or IDF board file as a sketch.

    Args:
        path: the board file (.kicad_pcb, .emn).
        include_drills: include footprint drill holes and slots or IDF drilled holes.
        include_vias: include explicitly sized KiCad via drills.
        flip_y: mirror source Y about the X axis.

    Notes:
        Reads one closed perimeter and internal cutouts. Pad drills are included by default. Vias are optional.
        The output sketch preserves input XY unless flip_y is set. Use thickness_mm when extruding.
    """
    from cad_for_ai.lib.sketch.boards import board as build

    return build(ctx, path, include_drills, include_vias, flip_y)
