"""sheet.base: a flat sheet-metal part from a sketch profile (section 8.4)."""

from __future__ import annotations

from typing import Annotated, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength, ProfileRef, Range, SketchIn

KFactor = Annotated[float, Range(ge=0.0, le=1.0)]


@op(
    "sheet.base",
    version="1.0.0",
    returns={
        "area_mm2": Metric("mm2", "area of the reference face", priority=0),
        "volume_mm3": Metric("mm3", "metal volume (area x thickness)", priority=0),
        "thickness_mm": Metric("mm", "sheet thickness"),
    },
    produces="brep",
    requires=("brep",),
    cost="fast",
    stability="stable",
    errors=("E_PARAM_MISSING", "E_PARAM_RANGE", "E_GEOM_EMPTY", "E_PROFILE_NOT_FOUND", "W_ESTIMATE"),
    keywords=("sheet metal", "blank", "plate", "base flange", "tab"),
    validated_by=(
        "tests/ops/sheet/test_base.py::test_t2_on_a_40_by_20_face",
        "tests/ops/sheet/test_base.py::test_holes_stay_holes",
        "tests/ops/sheet/test_base.py::test_profile_defaults_and_explicit_overrides",
        "tests/ops/sheet/test_base.py::test_no_thickness_is_a_missing_param",
    ),
    examples=[
        Example(
            {"profile": "fixture:part_rect:w_mm=40,h_mm=20", "thickness_mm": 2},
            expect={"area_mm2": (800.0, 1e-4), "volume_mm3": (1600.0, 1e-3)},
        )
    ],
)
def base(
    ctx: Ctx,
    profile: SketchIn,
    thickness_mm: PosLength | None = None,
    sheet: ProfileRef | None = None,
    bend_radius_mm: PosLength | None = None,
    k_factor: KFactor | None = None,
    surface: Literal["inside", "outside", "mid"] = "inside",
) -> Result:
    """A flat sheet-metal part: the sketch's closed profiles as the reference face of a sheet.

    Args:
        profile: sketch (or flat); its loops are the blank.
        thickness_mm: default: from sheet.
        sheet: sheet profile: thickness, bend radius, K.
        bend_radius_mm: inside radius of later bends (default: sheet's, else t).
        k_factor: neutral fibre from the inside (default: sheet's, else 0.5).
        surface: the metal surface the sketch is.

    Notes:
        Explicit values override the profile; a defaulted K or radius warns W_ESTIMATE. Roles face; free edges
        <feature>.edge[<sketch edge key>] (sketch.rect: base.edge[e]).
    """
    from cad_for_ai.lib.part import features
    from cad_for_ai.lib.sheet import ops as sheet_ops

    sketch = features.as_sketch(ctx.load(profile))
    prof = ctx.profile(sheet) if sheet is not None else None
    params, assumed = sheet_ops.sheet_params(
        prof, thickness=thickness_mm, bend_radius=bend_radius_mm, k_factor=k_factor, surface=surface
    )
    out = sheet_ops.base(sketch, params, feature=ctx.feature)
    if assumed:
        ctx.warn("W_ESTIMATE", sheet_ops.assumed_note(assumed, params), assumed=assumed)
        out = out.evolve(meta={**out.meta, sheet_ops.ASSUMED_KEY: assumed})
    area = features.area_of(out.shape)
    data = {"area_mm2": area, "volume_mm3": sheet_ops.metal_volume(out), "thickness_mm": params.thickness_mm}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
