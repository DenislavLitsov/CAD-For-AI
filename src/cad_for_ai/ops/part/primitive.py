"""part.primitive: an exact B-rep box, cylinder, sphere, cone or torus with named faces (section 8.4)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import NonNegLength, Point3, PosLength

SHAPE_PARAMS = {  # the size parameters each shape uses
    "box": ("size_mm",),
    "cylinder": ("r_mm", "h_mm"),
    "cone": ("r_mm", "r2_mm", "h_mm"),
    "sphere": ("r_mm",),
    "torus": ("r_mm", "minor_r_mm"),
}


@op(
    "part.primitive",
    version="1.0.0",
    returns={
        "volume_mm3": Metric("mm3", "solid volume", priority=0),
        "area_mm2": Metric("mm2", "surface area", priority=0),
        "faces": Metric("count", "B-rep faces"),
    },
    produces="brep",
    requires=("brep",),
    cost="fast",
    stability="stable",
    errors=("E_PARAM_MISSING", "E_PARAM_RANGE", "E_PARAM_CONFLICT"),
    keywords=("box", "cylinder", "sphere", "cone", "torus", "solid", "b-rep", "cad"),
    validated_by=(
        "tests/ops/part/test_primitive.py::test_box_volume_area_and_roles",
        "tests/ops/part/test_primitive.py::test_round_primitives_match_closed_forms",
        "tests/ops/part/test_primitive.py::test_align_min_puts_the_box_corner_at_the_origin",
        "tests/ops/part/test_primitive.py::test_sizes_the_shape_does_not_use_conflict",
    ),
    examples=[
        Example({"shape": "box", "size_mm": [10, 20, 30]}, expect={"volume_mm3": (6000.0, 1e-6)}),
        Example({"shape": "cylinder", "r_mm": 5, "h_mm": 20}, expect={"volume_mm3": (1570.796327, 1e-5)}),
    ],
)
def primitive(
    ctx: Ctx,
    shape: Literal["box", "cylinder", "sphere", "cone", "torus"],
    size_mm: Point3 | None = None,
    r_mm: PosLength | None = None,
    h_mm: PosLength | None = None,
    r2_mm: NonNegLength | None = None,
    minor_r_mm: PosLength | None = None,
    align: Literal["center", "min"] = "center",
) -> Result:
    """An exact box, cylinder, sphere, cone or torus with named faces.

    Args:
        shape: picks the size parameters below.
        size_mm: box [x, y, z].
        r_mm: radius (cone: bottom; torus: major).
        h_mm: height along z.
        r2_mm: cone top radius (0: pointed).
        minor_r_mm: torus tube radius.
        align: center, or min (bounding-box corner at the origin).

    Notes:
        Roles: box top bottom side[+x|-x|+y|-y]; cylinder, cone top bottom wall; sphere, torus surface. Sizes the
        shape does not use: E_PARAM_CONFLICT.
    """
    from cad_for_ai.lib.part import features

    given = {"size_mm": size_mm, "r_mm": r_mm, "h_mm": h_mm, "r2_mm": r2_mm, "minor_r_mm": minor_r_mm}
    uses = SHAPE_PARAMS[shape]
    for name, value in given.items():
        if value is not None and name not in uses:
            raise CadError(
                "E_PARAM_CONFLICT",
                f"shape={shape} does not use {name}",
                f"drop {name}; a {shape} takes {', '.join(uses)}",
                param=name,
                allowed=list(uses),
            )
    model = features.primitive(
        shape,
        size=size_mm,
        r=r_mm,
        h=h_mm,
        r2=r2_mm,
        minor_r=minor_r_mm,
        align=align,
        feature=ctx.feature,
    )
    data = {
        "volume_mm3": features.volume_of(model.shape),
        "area_mm2": features.area_of(model.shape),
        "faces": len(model.faces()),
    }
    return Result(data=data, models={"out": model}, method="exact_brep", accuracy=dict(features.ACCURACY))
