"""model.transform: move, rotate, scale or mirror a model of any kind (section 8.5)."""

from __future__ import annotations

import math
from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, Angles3, Dir3, ModelRef, Point3


@op(
    "model.transform",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "surface", "pointcloud", "brep", "sketch", "flat", "asm", "toolpath"),
    returns={
        "bbox_min_mm": Metric("mm", "min corner of the moved model", shape="vec3", priority=0),
        "bbox_max_mm": Metric("mm", "max corner of the moved model", shape="vec3", priority=0),
    },
    cost="fast",
    stability="stable",
    keywords=("move", "translate", "rotate", "scale", "mirror", "place", "position", "flip"),
    validated_by=(
        "tests/ops/model/test_transform.py::test_translate_rotate_scale_mirror_mesh",
        "tests/ops/model/test_transform.py::test_rotation_order_and_axis_angle",
        "tests/ops/model/test_transform.py::test_every_kind",
        "tests/ops/model/test_transform.py::test_brep_keeps_names",
    ),
    examples=[
        Example(
            {"model": "fixture:cube", "translate_mm": [5, 0, 0], "rotate_deg": [0, 0, 90]},
            expect={"bbox_min_mm[0]": (0.0, 1e-9), "bbox_max_mm[0]": (10.0, 1e-9)},
        )
    ],
)
def transform(
    ctx: Ctx,
    model: ModelRef,
    translate_mm: Point3 = (0, 0, 0),
    rotate_deg: Angles3 = (0, 0, 0),
    axis: Dir3 | None = None,
    angle_deg: Angle = 0,
    about_mm: Point3 = (0, 0, 0),
    scale: float = 1.0,
    mirror: Literal["x", "y", "z"] | None = None,
) -> Result:
    """Move, rotate, scale or mirror a model of any kind; names, tags and intents are kept.

    Args:
        model: any model.
        translate_mm: move (last).
        rotate_deg: extrinsic x, y, z turns.
        axis: extra turn axis (after rotate_deg).
        angle_deg: turn about axis.
        about_mm: centre of turns, scale, mirror.
        scale: uniform factor.
        mirror: negate x, y or z (first).

    Notes:
        Tags and intents stay on their faces, also those set by a direction or a point, and directions in intents
        turn with the part. Numbered pieces of a face (top~1) keep their numbers.
        Assemblies move rigidly; flat drawings and toolpaths stay in xy.
    """
    from cad_for_ai.lib.meshops import pattern as tf

    m = ctx.load(model)
    m4 = tf.matrix(translate_mm, rotate_deg, axis, angle_deg, about_mm, scale, mirror)
    out = tf.apply(m, m4, feature=ctx.feature, ctx=ctx)
    data = {}
    size = 1.0
    try:
        lo, hi = out.bbox()
        data = {"bbox_min_mm": list(lo), "bbox_max_mm": list(hi)}
        size = max(1.0, math.dist(lo, hi))
    except (CadError, NotImplementedError):  # an assembly whose parts are not loadable has no box
        pass
    return Result(
        data=data,
        models={"out": out},
        method="exact_mesh" if m.kind == "mesh" else "analytic",
        accuracy={"abs_mm": 1e-9 * size, "rel": 1e-9},
    )
