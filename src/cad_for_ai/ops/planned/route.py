"""Reserved contract of the route namespace (section 2.1: pipe, hose and cable routing)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Point3, PosLength


@interface(
    "route.pipe",
    version="1.0.0",
    produces="mesh",
    returns={
        "length_mm": Metric("mm", "centre-line length with the bends", priority=0),
        "bends": Metric("count", "number of bends", priority=0),
        "min_bend_ratio": Metric("ratio", "smallest bend radius over the outer diameter"),
    },
    acceptance=[
        Case(
            params={"points_mm": [[0, 0, 0], [100, 0, 0], [100, 100, 0]], "od_mm": 10, "bend_r_mm": 20},
            expect={"length_mm": (191.41592653589794, 1e-9), "bends": (1, 0.0), "min_bend_ratio": (2.0, 1e-9)},
            derivation="an L route 100 + 100 with one 90 deg bend of r20: 200 - 2 x 20 + pi x 20 / 2",
        )
    ],
)
def pipe(ctx: Ctx, points_mm: list[Point3], od_mm: PosLength, bend_r_mm: PosLength) -> Result:
    """A pipe along a polyline with circular bends at the corners.

    Args:
        points_mm: corner points of the route.
        od_mm: outer diameter of the pipe.
        bend_r_mm: centre-line radius of every bend.

    Notes:
        Produces the pipe solid. Reserved contract.
    """
