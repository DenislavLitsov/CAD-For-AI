"""part.revolve: revolve a sketch profile about an axis into an exact solid (section 8.4)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, BrepIn, SketchIn
from cad_for_ai.lib.part import failures

register_error("W_PART_NO_EFFECT", **failures.WARNINGS["W_PART_NO_EFFECT"])


@op(
    "part.revolve",
    version="1.0.0",
    returns={
        "volume_mm3": Metric("mm3", "volume of the resulting solid", priority=0),
        "faces": Metric("count", "B-rep faces of the result"),
    },
    produces="brep",
    requires=("brep",),
    cost="fast",
    stability="stable",
    errors=("E_GEOM_EMPTY", "E_GEOM_OP_FAILED", "E_PARAM_MISSING", "E_PARAM_RANGE", "W_PART_NO_EFFECT"),
    keywords=("lathe", "turn", "revolution", "ring", "axisymmetric"),
    validated_by=(
        "tests/ops/part/test_revolve.py::test_full_revolution_is_pappus",
        "tests/ops/part/test_revolve.py::test_partial_revolution_has_start_and_end",
        "tests/ops/part/test_revolve.py::test_axis_from_a_sketch_line",
        "tests/ops/part/test_revolve.py::test_profile_crossing_the_axis_fails",
        "tests/ops/part/test_revolve.py::test_axis_across_the_sketch_plane_is_rejected",
    ),
    examples=[
        Example(
            {"profile": "fixture:part_ring_section", "axis": "z", "angle_deg": 360},
            expect={"volume_mm3": (4712.388980, 1e-4)},
        )
    ],
)
def revolve(
    ctx: Ctx,
    profile: SketchIn,
    axis: str = "z",
    angle_deg: Angle = 360,
    model: BrepIn | None = None,
    op: Literal["new", "union", "cut"] = "new",
) -> Result:
    """Revolve the closed profiles of a sketch about an axis into an exact solid.

    Args:
        profile: sketch (or flat); its loops must not cross the axis.
        axis: x, y or z (+x ... -z, through the origin) or a sketch line; it must lie in the sketch plane.
        angle_deg: revolution angle, (0, 360]; 360 is a full turn.
        model: the body for union or cut.
        op: new, union or cut with model.

    Notes:
        Roles face[<sketch edge key>] for the faces each profile edge sweeps, start and end for partial turns. An
        axis across the sketch plane (an XY sketch about z) is E_PARAM_RANGE: sketch on xz or yz.
    """
    from cad_for_ai.lib.part import features

    feature = ctx.feature
    sketch = features.as_sketch(ctx.load(profile))
    base = features.load_brep(ctx, model) if model is not None else None
    body = features.revolve(sketch, axis, float(angle_deg), feature=feature)
    out = features.combine(base, body, op, feature=feature, ctx=ctx)
    data = {"volume_mm3": features.volume_of(out.shape), "faces": len(out.faces())}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
