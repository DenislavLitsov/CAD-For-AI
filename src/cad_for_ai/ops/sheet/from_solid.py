"""sheet.from_solid: recognise a constant-thickness solid as a sheet-metal part (section 8.4)."""

from __future__ import annotations

from typing import Annotated, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, ProfileRef, Range

KFactor = Annotated[float, Range(ge=0.0, le=1.0)]


@op(
    "sheet.from_solid",
    version="1.0.0",
    returns={
        "thickness_mm": Metric("mm", "sheet thickness", priority=0),
        "bends": Metric("count", "bends (cylindrical faces of the reference surface)", priority=0),
        "area_mm2": Metric("mm2", "area of the reference surface"),
    },
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=("E_GEOM_OP_FAILED", "E_KERNEL_MISMATCH", "W_ESTIMATE"),
    keywords=("sheet metal", "recognize", "convert solid", "step import", "unfoldable"),
    validated_by=(
        "tests/ops/sheet/test_from_solid.py::test_2mm_l_profile_gives_thickness_and_one_bend",
        "tests/ops/sheet/test_from_solid.py::test_varying_thickness_fails",
        "tests/ops/sheet/test_from_solid.py::test_round_trip_unfolds_like_the_sheet",
        "tests/ops/sheet/test_from_solid.py::test_outside_surface_unfolds_like_the_inside",
    ),
    examples=[Example({"model": "fixture:part_solid_l"}, expect={"thickness_mm": (2.0, 1e-6), "bends": (1.0, 0.0)})],
)
def from_solid(
    ctx: Ctx,
    model: BrepIn,
    surface: Literal["inside", "outside"] = "inside",
    k_factor: KFactor | None = None,
    sheet: ProfileRef | None = None,
) -> Result:
    """Recognise a constant-thickness solid as a sheet-metal part (reference shell + thickness).

    Args:
        model: a constant-thickness solid: planar walls, concentric bends.
        surface: reference surface: inside (smaller bend radii) or outside.
        k_factor: neutral fibre for unfolding (default: sheet's, else 0.5 with W_ESTIMATE).
        sheet: a sheet profile giving the K-factor.

    Notes:
        sheet_shells finds the surfaces and thickness; the chosen one must thicken back into the solid, else
        E_GEOM_OP_FAILED (varying thickness). Faces keep their names; the bend radius is the inside one.
    """
    from cad_for_ai.lib.part import features
    from cad_for_ai.lib.sheet import ops as sheet_ops

    solid = features.load_brep(ctx, model)
    prof = ctx.profile(sheet) if sheet is not None else None
    k = k_factor
    if k is None and prof is not None:
        k = prof.data.get("k_factor")
    out, thickness, bends = sheet_ops.from_solid(
        solid, surface=surface, k_factor=0.5 if k is None else float(k), feature=ctx.feature, ctx=ctx
    )
    if k is None:
        ctx.warn("W_ESTIMATE", sheet_ops.assumed_note(["k_factor"], out.sheet), assumed=["k_factor"])
        out = out.evolve(meta={**out.meta, sheet_ops.ASSUMED_KEY: ["k_factor"]})
    data = {"thickness_mm": thickness, "bends": bends, "area_mm2": features.area_of(out.shape)}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
