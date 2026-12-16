"""sheet.flange: bend a wall off free straight edges of a sheet-metal part (section 8.4)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, BrepIn, EdgeSel, PosLength


@op(
    "sheet.flange",
    version="1.0.0",
    returns={
        "bends": Metric("count", "bends added", priority=0),
        "volume_mm3": Metric("mm3", "metal volume after the flange", priority=0),
    },
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_PARAM_TYPE", "E_PARAM_RANGE", "E_GEOM_OP_FAILED", "E_REF_NOT_FOUND"),
    keywords=("sheet metal", "bend", "wall", "l bracket", "u channel", "edge flange"),
    validated_by=(
        "tests/ops/sheet/test_flange.py::test_l_bracket_outside_legs_and_metal_volume",
        "tests/ops/sheet/test_flange.py::test_flange_names_and_new_free_edges",
        "tests/ops/sheet/test_flange.py::test_positions_shift_the_bend",
        "tests/ops/sheet/test_flange.py::test_plain_solid_and_inner_edge_are_rejected",
        "tests/ops/sheet/test_flange.py::test_too_short_a_flange_gets_a_retry",
    ),
    examples=[
        Example(
            {
                "model": "fixture:part_sheet_l",
                "edge": "fl.edge[tip]",
                "length_mm": 10,
                "angle_deg": 90,
                "position": "material_outside",
            },
            expect={"bends": (1.0, 0.0)},
        )
    ],
)
def flange(
    ctx: Ctx,
    model: BrepIn,
    edge: EdgeSel,
    length_mm: PosLength,
    angle_deg: Angle = 90,
    bend_radius_mm: PosLength | None = None,
    position: Literal["bend_outside", "material_inside", "material_outside", "center"] = "bend_outside",
    relief: Literal["rect", "round", "none"] = "rect",
) -> Result:
    """Bend a wall off free straight edges of a sheet-metal part.

    Args:
        model: a sheet part.
        edge: free straight edges (fl.edge[tip]).
        length_mm: outside length from the outer virtual sharp.
        angle_deg: positive folds toward the face normal.
        bend_radius_mm: inside radius (default: the sheet's).
        position: bend_outside starts at the edge; material_*: that mould line on it.
        relief: where a bend ends inside the sheet.

    Notes:
        Roles bend[<edge>] flange[<edge>]; free edges <feature>.edge[tip|end_a|end_b]. L with outside legs a, b:
        base face a, length_mm b, material_outside.
    """
    from cad_for_ai.lib.part import features
    from cad_for_ai.lib.sheet import ops as sheet_ops

    base = sheet_ops.require_sheet(ctx.load(model, "brep"), model, ctx.op)
    sel = features.selected(ctx, edge, base, "edge", "edge")
    out, bends = sheet_ops.flange(
        base,
        list(sel.ids),
        length=float(length_mm),
        angle_deg=float(angle_deg),
        radius=None if bend_radius_mm is None else float(bend_radius_mm),
        position=position,
        relief=relief,
        feature=ctx.feature,
        ctx=ctx,
    )
    data = {"bends": bends, "volume_mm3": sheet_ops.metal_volume(out)}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
