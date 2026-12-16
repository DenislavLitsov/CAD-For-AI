"""part.offset: grow or shrink a B-rep by a constant distance (section 8.4)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, Length


@op(
    "part.offset",
    version="1.0.0",
    returns={"volume_mm3": Metric("mm3", "volume after the offset", priority=0)},
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=("E_GEOM_OP_FAILED", "E_PARAM_RANGE"),
    keywords=("grow", "shrink", "inflate", "clearance body", "minkowski"),
    validated_by=(
        "tests/ops/part/test_offset.py::test_grow_a_box_follows_steiner",
        "tests/ops/part/test_offset.py::test_shrink_a_box_keeps_sharp_edges",
        "tests/ops/part/test_offset.py::test_offset_names_and_collapse",
    ),
    examples=[
        Example(
            {"model": "fixture:box:kernel=brep", "distance_mm": -1},
            expect={"volume_mm3": (4032.0, 1e-3)},
        )
    ],
)
def offset(ctx: Ctx, model: BrepIn, distance_mm: Length) -> Result:
    """Grow (positive) or shrink (negative) a solid by a constant distance normal to its faces.

    Args:
        model: the solid.
        distance_mm: offset distance; positive grows (edges and corners become round), negative shrinks.

    Notes:
        Faces keep their names; growing adds the round joins blend[<edge name>] and blend[<vertex name>]. A box
        grown by r has V + A r + pi (a + b + c) r^2 + 4/3 pi r^3 (Steiner).
    """
    from cad_for_ai.lib.part import features

    base = features.load_brep(ctx, model)
    out = features.offset(base, float(distance_mm), feature=ctx.feature, ctx=ctx)
    data = {"volume_mm3": features.volume_of(out.shape)}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
