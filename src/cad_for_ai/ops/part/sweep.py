"""part.sweep: sweep a sketch profile along a path of sketch entities or model edges (section 8.4)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, EntitySel, SketchIn
from cad_for_ai.lib.part import failures

for _code in ("W_PART_NO_EFFECT", "W_PART_PROFILE_OFF_PATH"):
    register_error(_code, **failures.WARNINGS[_code])


@op(
    "part.sweep",
    version="1.0.0",
    returns={"volume_mm3": Metric("mm3", "volume of the resulting solid", priority=0)},
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=(
        "E_GEOM_EMPTY",
        "E_GEOM_OP_FAILED",
        "E_PARAM_MISSING",
        "E_PARAM_TYPE",
        "E_REF_NOT_FOUND",
        "W_PART_NO_EFFECT",
        "W_PART_PROFILE_OFF_PATH",
    ),
    keywords=("pipe", "tube", "rail", "path", "spring", "handle"),
    validated_by=(
        "tests/ops/part/test_sweep.py::test_straight_sweep_is_a_prism",
        "tests/ops/part/test_sweep.py::test_quarter_bend_is_pappus",
        "tests/ops/part/test_sweep.py::test_sweep_along_model_edges",
        "tests/ops/part/test_sweep.py::test_open_path_gap_fails",
        "tests/ops/part/test_sweep.py::test_holed_profile_keeps_start_and_end",
        "tests/ops/part/test_sweep.py::test_profile_far_from_the_path_warns",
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
        profile: sketch (or flat) at the path's start, across the path.
        path: sketch entities ("rail::e0+e1", "rail::all") or B-rep edges, joined.
        frenet: Frenet frame (helices); false: corrected Frenet.
        model: the body for union or cut.
        op: new, union or cut with model.

    Notes:
        Roles start, end, side[<sketch edge key>]. The profile is swept as placed: one far from the path's start
        warns W_PART_PROFILE_OFF_PATH.
    """
    from cad_for_ai.lib.part import features

    feature = ctx.feature
    sketch = features.as_sketch(ctx.load(profile))
    base = features.load_brep(ctx, model) if model is not None else None
    sel = ctx.entities(path, base, foreign=True)  # the rail is a sketch, or edges of any solid
    spine = features.path_wire(sel)
    gap, start, size = features.path_gap(features.profile_faces(sketch), spine)
    if gap > max(size, 1e-6):
        where = ", ".join(f"{v + 0.0:.4g}" for v in start)
        ctx.warn(
            "W_PART_PROFILE_OFF_PATH",
            f"the profile lies {gap:.4g} mm from the path's start ({where}), more than its own size: it is swept as"
            " placed, away from the path",
            gap_mm=gap,
        )
    body = features.sweep(sketch, spine, frenet=frenet, feature=feature)
    out = features.combine(base, body, op, feature=feature, ctx=ctx)
    data = {"volume_mm3": features.volume_of(out.shape)}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
