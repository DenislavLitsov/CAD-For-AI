"""Reserved contracts of the view namespace (section 2.1): view.heatmap.

A provider registers as x.<plugin>.heatmap with implements="view.heatmap" (section 7.3); calling the interface before
then gives E_NOT_IMPLEMENTED with the scaffold command. Its acceptance case runs as written (the contract kit passes
case params unchanged): `metric` is either a stored result or a step {"op", "with"} that the provider runs on `model`.
"""

from __future__ import annotations

from typing import Annotated

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Range, ResultRef, SolidIn


@interface(
    "view.heatmap",
    version="0.1.0",
    returns={
        "text": Metric("str", "the picture: one shade per value band, labelled rows, the value scale", priority=0),
        "value_min": Metric("factor", "smallest value shown (the metric's own unit)"),
        "value_max": Metric("factor", "largest value shown (the metric's own unit)"),
    },
    acceptance=[
        Case(
            params={
                "model": "fixture:tube:kernel=brep",
                "metric": {"op": "measure.thickness", "with": {"method": "sphere"}},
                "view": "top",
                "width": 48,
            },
            expect={"value_min": (2.0, 0.05), "value_max": (2.0, 0.05)},
            derivation="measure.thickness method=sphere (largest inscribed sphere through each point) of the tube od "
            "20, id 16, h 20: every point lies in a wall (20 - 16) / 2 = 2 mm thick, so the map is uniform 2 mm; "
            "tolerance 0.1 mm = the voxel EDT's accuracy (default voxel 0.2 mm / 2)",
        )
    ],
    accepts=("brep", "mesh"),
)
def heatmap(
    ctx: Ctx,
    model: SolidIn,
    metric: ResultRef | dict,
    view: str = "top",
    width: Annotated[int, Range(ge=8, le=56)] = 48,
) -> Result:
    """Picture per-point values over a model as text shades (thickness, deviation).

    Args:
        model: the solid the values belong to.
        metric: r:ID with per-point values, or a step {"op": "measure.thickness", "with": {...}} run on model.
        view: top, bottom, front, back, left or right.
        width: columns at most.
    """
    raise NotImplementedError("view.heatmap is a reserved contract")
