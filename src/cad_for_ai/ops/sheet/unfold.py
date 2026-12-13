"""sheet.unfold: the flat pattern (blank) of a sheet-metal part with its bend table (section 8.4)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn
from cad_for_ai.lib.part import features
from cad_for_ai.lib.sheet import flatten
from cad_for_ai.lib.sheet import ops as sheet_ops


@op(
    "sheet.unfold",
    version="1.0.0",
    returns={
        "flat_size_mm": Metric("mm", "blank size [x, y] as laid out", shape="vec2", priority=0),
        "area_mm2": Metric("mm2", "blank area", priority=0),
        "bends": Metric("table", "ref angle_deg radius_mm allowance_mm deduction_mm up", shape="table"),
    },
    produces="flat",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_GEOM_OP_FAILED"),
    keywords=("flat pattern", "blank", "develop", "bend allowance", "bend deduction", "dxf for laser"),
    validated_by=(
        "tests/ops/sheet/test_unfold.py::test_l_bracket_t2_r2_k05_20_30",
        "tests/ops/sheet/test_unfold.py::test_l_bracket_t1_r1_k044_20_20",
        "tests/ops/sheet/test_unfold.py::test_flat_layers_and_bend_table",
        "tests/ops/sheet/test_unfold.py::test_plain_solid_needs_from_solid",
    ),
    examples=[Example({"model": "fixture:part_sheet_l"}, expect={"area_mm2": (467.123890, 1e-3)})],
)
def unfold(ctx: Ctx, model: BrepIn) -> Result:
    """Develop a sheet part into its flat blank: CUT outline, bend lines and the bend table.

    Args:
        model: a sheet-metal part (a plain solid: run sheet.from_solid first).

    Notes:
        models.out is a flat (CUT: the outline; BEND_UP / BEND_DOWN: bend centre lines, as the blank lies with
        its lower-left corner at the origin). Bends are developed at the neutral radius r + K t: allowance
        BA = angle x (r + K t), deduction BD = 2 (r + t) tan(angle / 2) - BA.
    """
    base = sheet_ops.require_sheet(ctx.load(model, "brep"), model, ctx.op)
    flat, data = flatten.unfold(base)
    return Result(data=data, models={"out": flat}, method="exact_brep", accuracy={**features.ACCURACY, "abs_mm": 1e-6})
