"""Spatial pipe routes with tangent bends."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Point3, PosLength


@op(
    "route.pipe",
    version="1.0.0",
    produces="mesh",
    returns={
        "straight_mm": Metric("mm", "total remaining straight spans"),
        "arcs": Metric("table", "corner, angle, setback, bend length and arc centre", shape="table"),
        "volume_mm3": Metric("mm3", "tessellated part volume"),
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
    keywords=["pipe run", "hose routing", "bend radius", "route a tube", "cable path"],
    validated_by=["tests/ops/route/test_pipe.py::test_pipe", "tests/ops/route/test_pipe.py::test_invalid"],
)
def pipe(
    ctx: Ctx,
    points_mm: list[Point3],
    od_mm: PosLength,
    bend_r_mm: PosLength,
    wall_mm: PosLength | None = None,
    tol_mm: PosLength = 0.03,
) -> Result:
    """A pipe along a polyline with circular bends at the corners.

    Args:
        points_mm: corner points of the route.
        od_mm: outer diameter of the pipe.
        bend_r_mm: centre-line radius of every bend.
        wall_mm: wall thickness for a hollow route.
        tol_mm: chord tolerance for the pipe surface.

    Notes:
        The default solid represents the outside envelope. Provide wall_mm for a pipe with a through bore.
        Corner setbacks are R tan(turn / 2). The reported centre length is analytic. The output mesh is checked for crossings.
    """
    from cad_for_ai.lib.route.pipe import pipe as build

    return build(ctx, points_mm, od_mm, bend_r_mm, wall_mm, tol_mm)
