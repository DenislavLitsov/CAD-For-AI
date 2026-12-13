"""part.pattern: cut or add copies of a tool body in a linear or polar pattern with one boolean (section 8.4)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn
from cad_for_ai.lib.part import features


@op(
    "part.pattern",
    version="1.0.0",
    returns={
        "copies": Metric("count", "copies of the tool applied", priority=0),
        "volume_mm3": Metric("mm3", "volume of the result", priority=0),
    },
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=("E_PARAM_MISSING", "E_PARAM_CONFLICT", "E_PARAM_UNKNOWN", "E_PARAM_RANGE", "E_GEOM_EMPTY"),
    exclusive=[("linear", "polar")],
    keywords=("array", "repeat", "bolt circle", "rectangular pattern", "circular pattern"),
    validated_by=(
        "tests/ops/part/test_pattern.py::test_linear_cut_of_three_holes",
        "tests/ops/part/test_pattern.py::test_polar_union_and_side_keys",
        "tests/ops/part/test_pattern.py::test_include_original_and_bad_specs",
    ),
    examples=[
        Example(
            {
                "model": "fixture:plate_holes:kernel=brep,n=1,d_mm=2",
                "tool": "fixture:cylinder:kernel=brep,r_mm=2.5,h_mm=5",
                "linear": {"n": 2, "step_mm": 7, "dir": "+y"},
            },
            expect={"copies": (2.0, 0.0)},
        )
    ],
)
def pattern(
    ctx: Ctx,
    model: BrepIn,
    tool: BrepIn,
    op: Literal["cut", "union"] = "cut",
    linear: dict | None = None,
    polar: dict | None = None,
    include_original: bool = True,
) -> Result:
    """Cut (or add) copies of a tool body placed by a linear or polar pattern, in one boolean.

    Args:
        model: the solid patterned.
        tool: the tool body at copy 0 (for example part.primitive cylinder for a row of holes).
        op: cut or union.
        linear: {n, step_mm, dir}: n copies step_mm apart along dir (a token such as +x, or [x, y, z]).
        polar: {n, angle_deg, axis, center_mm}: n copies angle_deg apart (default 360/n) about axis through center_mm.
        include_original: apply copy 0 too (false: copies 1..n-1 only).

    Notes:
        Roles: the tool face's role under the op's feature with the copy index appended to its key: a tool face
        cyl.wall becomes <feature>.wall[2] on copy 2, box.side[+x] becomes <feature>.side[+x,2].
    """
    base = features.load_brep(ctx, model)
    body = features.load_brep(ctx, tool, param="tool")
    copies = features.pattern_copies(
        body, linear=linear, polar=polar, include_original=include_original, feature=ctx.feature
    )
    out = features.boolean(base, copies, op, feature=ctx.feature, ctx=ctx)
    data = {"copies": len(copies), "volume_mm3": features.volume_of(out.shape)}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
