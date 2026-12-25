"""part.split: split a B-rep by a plane into the parts above and below it (section 8.4)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, PlaneSpec
from cad_for_ai.core.units import format_number


@op(
    "part.split",
    version="1.0.0",
    returns={"volumes_mm3": Metric("mm3", "volume of each kept side: above, below", shape="map", priority=0)},
    produces="brep",
    requires=("brep",),
    cost="fast",
    stability="stable",
    errors=("E_GEOM_EMPTY", "E_PARAM_TYPE"),
    keywords=("cut in two", "bisect", "section solid", "halve"),
    validated_by=(
        "tests/ops/part/test_split.py::test_split_a_box_at_mid_height",
        "tests/ops/part/test_split.py::test_keep_one_side_and_tilted_plane",
        "tests/ops/part/test_split.py::test_plane_missing_the_model_fails",
        "tests/ops/part/test_split.py::test_a_model_far_from_the_origin_is_split_where_it_lies",
    ),
    examples=[
        Example(
            {"model": "fixture:box:kernel=brep", "plane": "plane:z=10"},
            expect={"volumes_mm3.above": (4000.0, 1e-3), "volumes_mm3.below": (2000.0, 1e-3)},
        )
    ],
)
def split(ctx: Ctx, model: BrepIn, plane: PlaneSpec, keep: Literal["both", "above", "below"] = "both") -> Result:
    """Split a solid by a plane; above is the side the plane's normal points to.

    Args:
        model: the solid.
        plane: the cutting plane: xy, yz, xz, plane:z=5, or plane(<planar face>).
        keep: both (models above and below), above or below (model out).

    Notes:
        The new faces are <feature>.cut; other faces keep their names on both sides. A tag whose faces are on one
        side only stays there.
    """
    from cad_for_ai.lib.part import features

    base = features.load_brep(ctx, model)
    origin, normal = features.plane_of(ctx, plane, base, "plane")
    parts = features.split(base, origin, normal, keep=keep, feature=ctx.feature, ctx=ctx)
    data = {"volumes_mm3": {side: features.volume_of(m.shape) for side, m in parts.items()}}
    models = dict(parts) if keep == "both" else {"out": parts[keep]}
    summary = ", ".join(f"{side} {format_number(v)} mm3" for side, v in data["volumes_mm3"].items())
    return Result(data=data, models=models, method="exact_brep", accuracy=dict(features.ACCURACY), summary=summary)
