"""Reserved contract of the ecad namespace (section 2.1: electronics enclosures, KiCad and IDF boards)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FileIn


@interface(
    "ecad.board_outline",
    version="1.0.0",
    produces="sketch",
    returns={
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
)
def board_outline(ctx: Ctx, path: FileIn) -> Result:
    """Board outline and holes of a KiCad or IDF board file as a sketch.

    Args:
        path: the board file (.kicad_pcb, .emn).

    Notes:
        Produces a sketch of the outline and the holes. Reserved contract.
    """
