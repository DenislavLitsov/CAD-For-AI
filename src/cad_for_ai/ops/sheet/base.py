"""sheet.base: a flat sheet-metal part from a sketch profile (section 8.4)."""

from __future__ import annotations

from typing import Annotated, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength, ProfileRef, Range, SketchIn
from cad_for_ai.lib.part import features
from cad_for_ai.lib.sheet import ops as sheet_ops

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
    errors=("E_PARAM_MISSING", "E_PARAM_RANGE", "E_GEOM_EMPTY", "E_PROFILE_NOT_FOUND"),
    keywords=("sheet metal", "blank", "plate", "base flange", "tab"),
    validated_by=(
        "tests/ops/sheet/test_base.py::test_t2_on_a_40_by_20_face",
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
        profile: sketch (or flat) whose closed loops are the blank; holes stay holes.
        thickness_mm: sheet thickness (default: from sheet).
        sheet: a sheet profile (sheet:steel_1mm ...) giving thickness, bend radius and K-factor.
        bend_radius_mm: default inside bend radius of later flanges (default: the profile's, else the thickness).
        k_factor: neutral-fibre position from the inside, 0..1 (default: the profile's, else 0.5).
        surface: which metal surface the sketch is: inside, outside or mid.

    Notes:
        Explicit values override the sheet profile. Roles face; free edges <feature>.edge[<sketch edge id>]
        (named entities give their name: a rectangle named s e n w gives base.edge[e]). The model's metal solid
        (what measure and check ops see) is the face thickened by thickness_mm.
    """
    sketch = features.as_sketch(ctx.load(profile))
    prof = ctx.profile(sheet) if sheet is not None else None
    params = sheet_ops.sheet_params(
        prof, thickness=thickness_mm, bend_radius=bend_radius_mm, k_factor=k_factor, surface=surface
    )
    out = sheet_ops.base(sketch, params, feature=ctx.feature)
    area = features.area_of(out.shape)
    data = {"area_mm2": area, "volume_mm3": sheet_ops.metal_volume(out), "thickness_mm": params.thickness_mm}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
