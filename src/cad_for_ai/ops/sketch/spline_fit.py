"""Fit a planar path or a periodic profile to ordered 2D observations."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PlaneSpec, Point2, PosLength


@op(
    "sketch.spline_fit",
    version="0.1.0",
    produces="sketch",
    returns={
        "max_dev_mm": Metric("mm", "largest distance from a given point to the fitted spline", priority=0),
        "control_points": Metric("count", "control points of the fitted spline"),
        "length_mm": Metric("mm", "length of the fitted spline", priority=0),
    },
    acceptance=[
        Case(
            params={"points_mm": [[0, 1], [1, 3], [2, 5], [3, 7]]},
            expect={"max_dev_mm": (0.0, 1e-6), "length_mm": (6.708, 1e-3)},
            derivation="4 collinear points: a line fits exactly; length sqrt(3^2 + 6^2) = 6.7082",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_PARAM_RANGE", "E_TOO_LARGE", "E_GEOM_OP_FAILED"],
    keywords=["fit spline", "interpolate", "CAD curve", "trace", "closed loop", "digitized points", "periodic"],
    validated_by=[
        "tests/ops/sketch/test_spline_fit.py::test_line",
        "tests/ops/sketch/test_spline_fit.py::test_closed",
        "tests/ops/sketch/test_spline_fit.py::test_error_bound",
    ],
)
def spline_fit(
    ctx: Ctx, points_mm: list[Point2], tol_mm: PosLength = 0.01, closed: bool = False, plane: PlaneSpec = "xy"
) -> Result:
    """Fit a smooth spline through measured or digitised points, within a tolerance.

    Args:
        points_mm: the points in order.
        tol_mm: largest allowed deviation of a point from the spline.
        closed: fit a closed (periodic) spline.
        plane: xy, yz, xz, plane:z=5 or <model>::plane(<face>).

    Notes:
        Uses ordered chord lengths, a natural cubic for open paths and a periodic cubic for loops.
        max_dev_mm checks the observations. Between them the curve may overshoot.
        Collinear samples become a line. Up to 10000 samples. B-reps use exact cubic spans.
    """
    from cad_for_ai.lib.sketch.fit import fit

    out, data = fit(ctx, points_mm, float(tol_mm), closed, plane)
    return Result(
        data=data,
        models={"out": out},
        method="cubic_fit",
        accuracy={"abs_mm": min(float(tol_mm), float(ctx.settings.tess_tol_mm))},
    )
