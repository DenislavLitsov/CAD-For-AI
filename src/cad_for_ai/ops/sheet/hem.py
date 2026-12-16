"""sheet.hem: fold the edge of a sheet-metal part back on itself (section 8.4)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, EdgeSel, NonNegLength, PosLength


@op(
    "sheet.hem",
    version="1.0.0",
    returns={
        "bends": Metric("count", "bends the hem added", priority=0),
        "volume_mm3": Metric("mm3", "metal volume after the hem"),
    },
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=(
        "E_KERNEL_MISMATCH",
        "E_PARAM_TYPE",
        "E_PARAM_MISSING",
        "E_PARAM_RANGE",
        "E_PARAM_CONFLICT",
        "E_GEOM_OP_FAILED",
    ),
    keywords=("sheet metal", "fold back", "safe edge", "teardrop", "rolled edge", "curl"),
    validated_by=(
        "tests/ops/sheet/test_hem.py::test_open_hem_adds_its_leg",
        "tests/ops/sheet/test_hem.py::test_hem_names_and_kinds",
        "tests/ops/sheet/test_hem.py::test_missing_width_and_plain_solid",
        "tests/ops/sheet/test_hem.py::test_unused_parameters_and_narrow_hems",
    ),
    examples=[
        Example(
            {"model": "fixture:part_sheet_l", "edge": "fl.edge[tip]", "kind": "open", "width_mm": 8, "opening_mm": 2},
            expect={"bends": (1.0, 0.0)},
        )
    ],
)
def hem(
    ctx: Ctx,
    model: BrepIn,
    edge: EdgeSel,
    kind: Literal["flat", "open", "teardrop", "rolled"] = "flat",
    width_mm: PosLength | None = None,
    opening_mm: NonNegLength | None = None,
    radius_mm: PosLength | None = None,
) -> Result:
    """Hem free straight edges of a sheet part: flat, open, teardrop or rolled.

    Args:
        model: a sheet part.
        edge: free straight edges.
        kind: flat, open, teardrop or rolled (a curl).
        width_mm: outside width (flat, open, teardrop).
        opening_mm: leg gap (open; teardrop optional).
        radius_mm: curl radius (teardrop, rolled).

    Notes:
        Roles hem[<edge name>]. A flat hem folds about a 0.001 mm radius. A parameter the kind does not use:
        E_PARAM_CONFLICT.
    """
    from cad_for_ai.lib.part import features
    from cad_for_ai.lib.sheet import ops as sheet_ops

    base = sheet_ops.require_sheet(ctx.load(model, "brep"), model, ctx.op)
    sel = features.selected(ctx, edge, base, "edge", "edge")
    out, bends = sheet_ops.hem(
        base,
        list(sel.ids),
        kind=kind,
        width=None if width_mm is None else float(width_mm),
        opening=None if opening_mm is None else float(opening_mm),
        radius=None if radius_mm is None else float(radius_mm),
        feature=ctx.feature,
        ctx=ctx,
    )
    data = {"bends": bends, "volume_mm3": sheet_ops.metal_volume(out)}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
