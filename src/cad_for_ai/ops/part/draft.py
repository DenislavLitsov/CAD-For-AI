"""part.draft: tilt faces of a B-rep by a draft angle for moulding or casting (section 8.4)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, BrepIn, Dir3, FaceSel, PlaneSpec


@op(
    "part.draft",
    version="1.0.0",
    returns={"volume_mm3": Metric("mm3", "volume after drafting", priority=0)},
    produces="brep",
    requires=("brep",),
    cost="fast",
    stability="stable",
    errors=("E_GEOM_OP_FAILED", "E_PARAM_TYPE", "E_PARAM_RANGE"),
    keywords=("taper", "mould", "mold", "casting", "release angle"),
    validated_by=(
        "tests/ops/part/test_draft.py::test_one_degree_on_the_sides_of_a_cube_is_a_frustum",
        "tests/ops/part/test_draft.py::test_drafted_faces_keep_names_and_tilt_toward_pull",
        "tests/ops/part/test_draft.py::test_neutral_plane_at_the_top_grows_the_base",
        "tests/ops/part/test_draft.py::test_a_face_along_pull_cannot_be_drafted_by_90",
    ),
    examples=[
        Example(
            {"model": "fixture:cube:kernel=brep", "faces": "faces(parallel=z)", "angle_deg": 1},
            expect={"volume_mm3": (965.4961, 1e-3)},
        )
    ],
)
def draft(
    ctx: Ctx,
    model: BrepIn,
    faces: FaceSel,
    angle_deg: Angle,
    pull: Dir3 = "+z",  # type: ignore[assignment]
    neutral: PlaneSpec | None = None,
) -> Result:
    """Tilt faces by a draft angle about a neutral plane so the part releases along pull.

    Args:
        model: the solid.
        faces: planar, cylindrical or conical faces to draft (usually the walls along pull).
        angle_deg: draft angle; positive opens the faces toward pull (the part narrows along pull).
        pull: the mould's pull direction.
        neutral: the plane whose section is kept (default: normal to pull through the lowest point along pull).

    Notes:
        Drafted faces keep their names. measure.draft on the result reads angle_deg on the drafted faces.
    """
    from cad_for_ai.lib.part import features

    base = features.load_brep(ctx, model)
    sel = features.selected(ctx, faces, base, "face", "faces")
    plane = features.plane_of(ctx, neutral, base, "neutral") if neutral is not None else None
    out = features.draft(base, list(sel.ids), float(angle_deg), pull=pull, neutral=plane, feature=ctx.feature, ctx=ctx)
    data = {"volume_mm3": features.volume_of(out.shape)}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
