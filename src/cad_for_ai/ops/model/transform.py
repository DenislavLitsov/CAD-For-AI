"""model.transform: move, rotate, scale or mirror a model of any kind (section 8.5)."""

from __future__ import annotations

import math
from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, Angles3, Dir3, ModelRef, Point3


def _note(before: Any, after: Any, scale: float, mirrored: bool, turned: bool) -> str | None:
    """What else is different about the moved model and does not show in its box."""
    if before.kind == "toolpath" and before.process == "cnc" and mirrored:
        c = before.cols
        beside = (c["x0_mm"] != c["x1_mm"]) | (c["y0_mm"] != c["y1_mm"]) | (c["arc"] != 0 if "arc" in c else False)
        if ((c["kind"] == 1) & beside).any():  # drilling has no direction
            return "mirrored: climb milling is conventional milling now, and the other way round"
    if before.kind == "flat":
        parts, drawn = [], {e.get("type") for layer in before.layers.values() for e in layer}
        if scale != 1.0 and after.meta.get("thickness_mm") is not None:
            parts.append(f"the sheet is {after.meta['thickness_mm']:.6g} mm thick now")
        if scale != 1.0 and {"dim", "text"} & drawn:
            parts.append("dimensions state new lengths, texts keep their words")
        elif (turned or mirrored) and "text" in drawn:
            parts.append("texts stay upright and keep their words")
        return "; ".join(parts) or None
    return _changed_names(before, after, scale) if before.kind == "sketch" else None


def _changed_names(before: Any, after: Any, scale: float) -> str | None:
    """The named dimensions of a sketch that somebody who knows the old ones would take for something else: those that
    got an entry of their own, angles with another sign, and names that nothing uses, which may well be lengths."""
    lengths, angles, used = {}, {}, set()
    for old, new in zip(before.constraints, after.constraints):
        for key in ("value_mm", "value_deg", "value"):
            name, now = old.get(key), new.get(key)
            if name not in before.dims:
                continue
            used.add(name)
            if old.get("type") != "angle" and now != name:
                lengths[name] = now
            elif old.get("type") == "angle" and after.dims[now] != before.dims[name]:
                angles[name] = f"{name} is {now} now" if now != name else name
    parts = []
    if lengths:
        parts.append(f"lengths use {', '.join(lengths.values())} now, angles keep {', '.join(lengths)}")
    if angles:
        parts.append(f"angles to +x changed sign: {', '.join(angles.values())}")
    kept = [name for name in before.dims if name not in used and not name.endswith("_mm")]
    if kept and scale != 1.0:
        parts.append(f"not scaled: {', '.join(kept)}")
    return "; ".join(parts) or None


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
        "tests/ops/model/test_transform.py::test_a_part_from_a_moved_fitted_outline_is_the_moved_part",
        "tests/ops/model/test_transform_constraints.py::test_the_constraints_fit_the_moved_drawing",
        "tests/ops/cam/test_nc.py::test_the_posted_file_of_a_moved_path_is_the_moved_file",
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
        Tags and intents stay on their faces; their directions and points move too. Pieces of a face (top~1) keep
        their numbers. Assemblies move rigidly; drawings and toolpaths stay in xy.
        cam.post refuses shifted paths: set the origin on the machine.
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
        note=_note(m, out, scale, mirror is not None, any(rotate_deg) or angle_deg != 0),
    )
