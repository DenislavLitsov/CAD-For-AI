"""part.extrude: extrude a sketch profile into an exact solid, new or into a model (section 8.4)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, BrepIn, Length, OneFace, SketchIn
from cad_for_ai.lib.part import features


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
    errors=("E_GEOM_EMPTY", "E_GEOM_OP_FAILED", "E_PARAM_MISSING", "E_PARAM_CONFLICT", "E_NOT_IMPLEMENTED"),
    keywords=("pad", "prism", "boss", "pocket", "taper", "sketch to solid"),
    validated_by=(
        "tests/ops/part/test_extrude.py::test_plate_volume_area_and_names",
        "tests/ops/part/test_extrude.py::test_bracket_recipe_volume_counts_and_names",
        "tests/ops/part/test_extrude.py::test_both_and_negative_distance",
        "tests/ops/part/test_extrude.py::test_taper_volume_is_a_frustum",
        "tests/ops/part/test_extrude.py::test_union_and_cut_into_a_model",
        "tests/ops/part/test_extrude.py::test_until_a_planar_face",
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
    """Extrude the closed profiles of a sketch along its normal into an exact solid.

    Args:
        profile: sketch (or flat: its CUT layer) whose closed loops are extruded; holes stay holes.
        distance_mm: length along the sketch normal (negative: the other way).
        both: extrude distance_mm to each side of the sketch plane (total 2 x distance_mm).
        taper_deg: draft of the sides; a positive angle narrows the solid away from the profile.
        until: a planar face of `model` to extrude up to (distance_mm then gives only the direction).
        model: the body to add to (op=union) or cut from (op=cut); needed for until.
        op: new (just the extrusion), union or cut with model.

    Notes:
        Roles start (on the sketch plane), end and side[<sketch edge id>] (an entity's "name" replaces its id
        when it has one: a rectangle named n e s w gives side[n] ... side[w]). With op union or cut the faces of
        model keep their names and the extrusion's faces keep theirs where they remain.
    """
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
