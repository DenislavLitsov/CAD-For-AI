"""part.sweep: sweep a sketch profile along a path of sketch entities or model edges (section 8.4)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, EntitySel, SketchIn
from cad_for_ai.lib.part import features


@op(
    "part.sweep",
    version="1.0.0",
    returns={"volume_mm3": Metric("mm3", "volume of the resulting solid", priority=0)},
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=("E_GEOM_EMPTY", "E_GEOM_OP_FAILED", "E_PARAM_MISSING", "E_PARAM_TYPE", "E_REF_NOT_FOUND"),
    keywords=("pipe", "tube", "rail", "path", "spring", "handle"),
    validated_by=(
        "tests/ops/part/test_sweep.py::test_straight_sweep_is_a_prism",
        "tests/ops/part/test_sweep.py::test_quarter_bend_is_pappus",
        "tests/ops/part/test_sweep.py::test_sweep_along_model_edges",
        "tests/ops/part/test_sweep.py::test_open_path_gap_fails",
    ),
    examples=[
        Example(
            {
                "profile": "fixture:part_circle:r_mm=1,cx_mm=-5,cy_mm=-10",
                "path": "fixture:box:kernel=brep::box.side[-x]^box.side[-y]",
            },
            expect={"volume_mm3": (94.247780, 1e-3)},
        )
    ],
)
def sweep(
    ctx: Ctx,
    profile: SketchIn,
    path: EntitySel,
    frenet: bool = False,
    model: BrepIn | None = None,
    op: Literal["new", "union", "cut"] = "new",
) -> Result:
    """Sweep the closed profiles of a sketch along a path into an exact solid.

    Args:
        profile: sketch (or flat) placed where the path starts; its loops are swept, holes stay holes.
        path: sketch entities ("rail::e0+e1", "rail::all") or edges of a B-rep ("bracket::edges(...)"), joined.
        frenet: keep the Frenet frame (helices); false uses the corrected Frenet frame (less twist).
        model: the body to add to (op=union) or cut from (op=cut); a bare path selector selects its edges.
        op: new (just the sweep), union or cut with model.

    Notes:
        Roles start, end and side[<sketch edge id>]. The profile is swept as placed; draw it at the path's start,
        across the path.
    """
    feature = ctx.feature
    sketch = features.as_sketch(ctx.load(profile))
    base = features.load_brep(ctx, model) if model is not None else None
    sel = ctx.entities(path, base)
    spine = features.path_wire(sel)
    body = features.sweep(sketch, spine, frenet=frenet, feature=feature)
    out = features.combine(base, body, op, feature=feature, ctx=ctx)
    data = {"volume_mm3": features.volume_of(out.shape)}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
