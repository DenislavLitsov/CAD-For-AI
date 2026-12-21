"""Read and project measured surface fields."""

from __future__ import annotations

from typing import Annotated, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Range, ResultRef, SolidIn


@op(
    "view.heatmap",
    version="0.1.0",
    returns={
        "remeasured": Metric("bool", "original thickness result had no samples and was rerun"),
        "sample_min": Metric("factor", "smallest raw sample"),
        "sample_max": Metric("factor", "largest raw sample"),
        "col_mm": Metric("mm", "horizontal span of a cell"),
        "row_mm": Metric("mm", "vertical span of a cell"),
        "samples": Metric("count", "points in the original metric"),
        "units": Metric("str", "unit for all sample values"),
        "reduction": Metric("str", "applied aggregation"),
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
            derivation="Tube OD 20, ID 16 has a 2 mm wall. Minimum projected thickness over local half-wall "
            "footprints is 2 mm within the reported 0.1 mm sphere sampling accuracy.",
        )
    ],
    accepts=("brep", "mesh"),
    stability="stable",
    cost="slow",
    errors=[
        "E_PARAM_RANGE",
        "E_PARAM_TYPE",
        "E_PARAM_CONFLICT",
        "E_PARAM_MISSING",
        "E_KERNEL_MISMATCH",
        "E_REF_NOT_FOUND",
        "E_MODEL_INVALID",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_PATH_OUTSIDE",
    ],
    keywords=["heatmap", "thickness map", "ASCII picture", "local wall thickness", "deviation map"],
    validated_by=["tests/ops/view/test_heatmap.py::test_replay", "tests/ops/view/test_heatmap.py::test_deviation"],
    cacheable=False,
)
def heatmap(
    ctx: Ctx,
    model: SolidIn,
    metric: ResultRef | dict,
    view: str = "top",
    width: Annotated[int, Range(ge=8, le=56)] = 48,
    reduction: Literal["auto", "min", "max", "max_abs", "local_min"] = "auto",
) -> Result:
    """Picture per-point values over a model as text shades (thickness, deviation).

    Args:
        model: the solid the values belong to.
        metric: r:ID with per-point values, or a step {"op": "measure.thickness", "with": {...}} run on model.
        view: top, bottom, front, back, left or right.
        width: columns at most.
        reduction: aggregation of projected values.

    Notes:
        Thickness uses a local minimum over half-wall footprints. Deviation preserves the largest absolute error per cell.
        Use min or max for direct cell extrema. The grid preserves unrounded displayed values.
    """
    from cad_for_ai.lib.view.heatmap import heatmap as render

    return render(ctx, model, metric, view, width, reduction)
