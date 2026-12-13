"""Reserved contracts of the sketch namespace (section 7.4): typed signatures with an analytic acceptance case, for
plugins to implement (`cadforai plugin new x.<you> --implements sketch.spline_fit`)."""

from __future__ import annotations

from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.types import PlaneSpec, Point2, PosLength


@interface(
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
)
def spline_fit(
    points_mm: list[Point2], tol_mm: PosLength = 0.01, closed: bool = False, plane: PlaneSpec = "xy"
) -> None:
    """Fit a smooth spline through measured or digitised points, within a tolerance.

    Args:
        points_mm: the points in order.
        tol_mm: largest allowed deviation of a point from the spline.
        closed: fit a closed (periodic) spline.
        plane: xy, yz, xz, plane:z=5 or <model>::plane(<face>).
    """
