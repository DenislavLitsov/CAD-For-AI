"""part.primitive: an exact B-rep box, cylinder, sphere, cone or torus with named faces (section 8.4)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import NonNegLength, Point3, PosLength
from cad_for_ai.lib.part import features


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
    errors=("E_PARAM_MISSING", "E_PARAM_RANGE"),
    keywords=("box", "cylinder", "sphere", "cone", "torus", "solid", "b-rep", "cad"),
    validated_by=(
        "tests/ops/part/test_primitive.py::test_box_volume_area_and_roles",
        "tests/ops/part/test_primitive.py::test_round_primitives_match_closed_forms",
        "tests/ops/part/test_primitive.py::test_align_min_puts_the_box_corner_at_the_origin",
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
        shape: box (size_mm), cylinder (r_mm, h_mm), cone (r_mm bottom, r2_mm top, h_mm), sphere (r_mm), torus.
        size_mm: box size [x, y, z].
        r_mm: radius (cylinder, sphere), bottom radius (cone) or major radius (torus).
        h_mm: height along z (cylinder, cone).
        r2_mm: top radius of a cone (0: a pointed cone).
        minor_r_mm: tube radius of a torus (less than r_mm).
        align: center (the bounding box centred at the origin) or min (its minimum corner at the origin).

    Notes:
        Roles: box top bottom side[+x|-x|+y|-y]; cylinder and cone top bottom wall; sphere and torus surface,
        under the op's feature id (primitive1.top, or the pipeline step id).
    """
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
