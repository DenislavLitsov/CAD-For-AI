"""model.align: turn a model so that one face lies on the bed or a coordinate plane (section 8.5)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef, OneFace

register_error(
    "W_ALIGN_LIFTED",
    exit=0,
    fix="pick a face on the outside of the part (its convex hull) to rest it on the bed",
    doc="model.align to=bed: part of the model lay below the chosen face, so the model was lifted onto the bed",
    critical=True,
    marker="lifted",
)

_TARGET = {"bed": (2, -1.0), "xy": (2, -1.0), "yz": (0, -1.0), "xz": (1, -1.0)}


@op(
    "model.align",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep", "surface"),
    returns={
        "rotation_deg": Metric("deg", "extrinsic x, y, z rotation applied (model.transform rotate_deg)", shape="vec3"),
        "translation_mm": Metric("mm", "translation applied after the rotation", shape="vec3"),
        "bbox_min_mm": Metric("mm", "min corner of the aligned model", shape="vec3", priority=0),
        "bbox_max_mm": Metric("mm", "max corner of the aligned model", shape="vec3", priority=0),
    },
    cost="fast",
    stability="stable",
    errors=("W_ALIGN_LIFTED",),
    keywords=("lay flat", "place on bed", "orient", "face down", "print orientation", "drop to floor"),
    validated_by=(
        "tests/ops/model/test_align.py::test_side_face_goes_to_the_bed",
        "tests/ops/model/test_align.py::test_coordinate_planes_and_center",
        "tests/ops/model/test_align.py::test_lifted_when_the_face_is_not_lowest",
    ),
    examples=[
        Example(
            {"model": "fixture:box", "face": "box.side[+x]"},
            expect={"rotation_deg[1]": (90.0, 1e-9), "bbox_min_mm[2]": (0.0, 1e-9), "bbox_max_mm[2]": (10.0, 1e-9)},
        )
    ],
)
def align(
    ctx: Ctx,
    model: ModelRef,
    face: OneFace,
    to: Literal["bed", "xy", "yz", "xz"] = "bed",
    center: bool = True,
) -> Result:
    """Turn a model so that one face lies on the bed (or on xy, yz or xz), facing outward.

    Args:
        model: a mesh, brep or surface.
        face: the face to put down (one face; planar, or a nearly flat mesh label).
        to: bed or xy (face on z = 0 facing -z), yz (on x = 0 facing -x) or xz (on y = 0 facing -y).
        center: centre the model's bounding box on 0 along the two other axes.

    Notes:
        The smallest rotation turns the face's outward normal onto the target direction; rotation_deg and
        translation_mm reproduce the move with model.transform (rotate_deg, then translate_mm). to=bed lifts the
        model when part of it would lie below z = 0 (W_ALIGN_LIFTED); to=xy never lifts.
    """
    import numpy as np

    from cad_for_ai.lib.meshops import pattern as tf

    m = ctx.load(model)
    sel = ctx.entities(face, m, one=True)
    if sel.kind != "face" or len(sel.ids) != 1:
        raise CadError("E_PARAM_TYPE", f"{face!r} is not one face", "select one face, e.g. box.side[+x]", param="face")
    fid = int(sel.ids[0])
    name = sel.names[0] if sel.names else face
    normal, centroid = tf.face_frame(m, fid, name)
    axis, sign = _TARGET[to]
    target = np.zeros(3)
    target[axis] = sign
    rot = tf.rotation_between(normal, target)
    r4 = np.eye(4)
    r4[:3, :3] = rot
    turned = tf.apply(m, r4, feature=ctx.feature, ctx=ctx)
    lo, hi = (np.asarray(v, dtype=np.float64) for v in turned.bbox())
    t = np.zeros(3)
    t[axis] = -float((rot @ centroid)[axis])
    if center:
        for k in range(3):
            if k != axis:
                t[k] = -(lo[k] + hi[k]) / 2.0
    size = float(np.linalg.norm(hi - lo)) or 1.0
    if to == "bed" and lo[2] + t[2] < -1e-9 * size:
        lift = -(lo[2] + t[2])
        t[2] += lift
        ctx.warn("W_ALIGN_LIFTED", f"{name} is not the lowest face: the model was lifted {lift:.4g} mm onto the bed")
    out = tf.apply(turned, tf.translation(t), feature=ctx.feature, ctx=ctx) if np.any(t != 0) else turned
    lo2, hi2 = out.bbox()
    return Result(
        data={
            "rotation_deg": list(tf.euler_xyz(rot)),
            "translation_mm": [float(c) + 0.0 for c in t],
            "bbox_min_mm": list(lo2),
            "bbox_max_mm": list(hi2),
        },
        models={"out": out},
        method="exact_mesh" if m.kind == "mesh" else ("exact_brep" if m.kind == "brep" else "analytic"),
        accuracy={"abs_mm": 1e-9 * size, "abs_deg": 1e-9},
    )
