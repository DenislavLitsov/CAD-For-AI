"""part.extrude: extrude a sketch profile into an exact solid, new or into a model (section 8.4)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, BrepIn, Length, OneFace, SketchIn
from cad_for_ai.lib.part import failures

register_error("W_PART_NO_EFFECT", **failures.WARNINGS["W_PART_NO_EFFECT"])


@op(
    "part.extrude",
    version="1.0.0",
    returns={
        "volume_mm3": Metric("mm3", "volume of the resulting solid", priority=0),
        "faces": Metric("count", "B-rep faces of the result"),
    },
    produces="brep",
    requires=("brep",),
    cost="fast",
    stability="stable",
    errors=(
        "E_GEOM_EMPTY",
        "E_GEOM_OP_FAILED",
        "E_PARAM_MISSING",
        "E_PARAM_CONFLICT",
        "E_NOT_IMPLEMENTED",
        "W_PART_NO_EFFECT",
    ),
    keywords=("pad", "prism", "boss", "pocket", "taper", "sketch to solid"),
    validated_by=(
        "tests/ops/part/test_extrude.py::test_plate_volume_area_and_names",
        "tests/ops/part/test_extrude.py::test_bracket_recipe_volume_counts_and_names",
        "tests/ops/part/test_extrude.py::test_both_and_negative_distance",
        "tests/ops/part/test_extrude.py::test_taper_volume_is_a_frustum",
        "tests/ops/part/test_extrude.py::test_union_and_cut_into_a_model",
        "tests/ops/part/test_extrude.py::test_until_a_planar_face",
        "tests/ops/part/test_extrude.py::test_a_pocket_splitting_the_end_face_numbers_its_pieces",
        "tests/ops/part/test_extrude.py::test_until_on_a_model_far_from_the_origin",
        "tests/ops/part/test_extrude.py::test_until_a_tilted_face_with_a_circle",
        "tests/ops/part/test_extrude.py::test_crossing_loops_fill_even_odd",
        "tests/ops/part/test_extrude.py::test_a_cut_that_misses_warns",
    ),
    examples=[
        Example(
            {"profile": "fixture:part_rect:w_mm=60,h_mm=40", "distance_mm": 8},
            expect={"volume_mm3": (19200.0, 1e-4)},
        )
    ],
)
def extrude(
    ctx: Ctx,
    profile: SketchIn,
    distance_mm: Length,
    both: bool = False,
    taper_deg: Angle = 0,
    until: OneFace | None = None,
    model: BrepIn | None = None,
    op: Literal["new", "union", "cut"] = "new",
) -> Result:
    """Extrude a sketch's closed profiles along its normal into an exact solid.

    Args:
        profile: sketch (or flat: its CUT layer); crossing loops fill even-odd.
        distance_mm: along the sketch normal (negative: the other way).
        both: distance_mm to each side.
        taper_deg: positive narrows away from the profile.
        until: a planar face of model to run up to.
        model: the body for union, cut or until.
        op: new, union or cut with model.

    Notes:
        Roles start, end, side[<sketch edge key>] (sketch.rect: side[n|e|s|w]); model faces keep their names.
    """
    from cad_for_ai.lib.part import features

    feature = ctx.feature
    sketch = features.as_sketch(ctx.load(profile))
    base = features.load_brep(ctx, model) if model is not None else None
    stop = None
    if until is not None:
        if base is None:
            raise CadError("E_PARAM_MISSING", "until needs model (the face belongs to it)", "pass model", param="model")
        sel = features.selected(ctx, until, base, "face", "until", one=True)
        fid = sel.ids[0]
        props = base.face_props(fid)
        if props.type != "plane":
            raise CadError(
                "E_NOT_IMPLEMENTED",
                f"until on a {props.type} face is not implemented (planar faces only)",
                "extrude by distance_mm and trim with part.boolean or part.split",
                param="until",
            )
        stop = (base.faces()[fid], features.face_frame_of(props.centroid_mm, props.normal))
    body = features.extrude(
        sketch, float(distance_mm), both=both, taper_deg=float(taper_deg), feature=feature, until=stop
    )
    out = features.combine(base, body, op, feature=feature, ctx=ctx)
    data = {"volume_mm3": features.volume_of(out.shape), "faces": len(out.faces())}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
