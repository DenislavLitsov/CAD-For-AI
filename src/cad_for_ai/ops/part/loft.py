"""part.loft: a solid through two or more sketch profiles (section 8.4)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, SketchIn
from cad_for_ai.lib.part import failures

register_error("W_PART_NO_EFFECT", **failures.WARNINGS["W_PART_NO_EFFECT"])


@op(
    "part.loft",
    version="1.0.0",
    returns={"volume_mm3": Metric("mm3", "volume of the resulting solid", priority=0)},
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=("E_GEOM_EMPTY", "E_GEOM_OP_FAILED", "E_PARAM_RANGE", "W_PART_NO_EFFECT"),
    keywords=("blend sections", "transition", "skin", "frustum"),
    validated_by=(
        "tests/ops/part/test_loft.py::test_ruled_square_frustum",
        "tests/ops/part/test_loft.py::test_equal_sections_give_a_prism",
        "tests/ops/part/test_loft.py::test_one_profile_is_rejected",
        "tests/ops/part/test_loft.py::test_sections_in_one_plane_have_no_volume",
        "tests/ops/part/test_loft.py::test_holed_sections_keep_start_end_and_bore_names",
    ),
    examples=[
        Example(
            {
                "profiles": ["fixture:part_rect:w_mm=20,h_mm=20", "fixture:part_rect:w_mm=10,h_mm=10,z_mm=10"],
                "ruled": True,
            },
            expect={"volume_mm3": (2333.333333, 1e-3)},
        )
    ],
)
def loft(
    ctx: Ctx,
    profiles: list[SketchIn],
    ruled: bool = False,
    model: BrepIn | None = None,
    op: Literal["new", "union", "cut"] = "new",
) -> Result:
    """Loft a solid through one closed profile per sketch, in the order given.

    Args:
        profiles: two or more sketches, one closed outline each (equal hole counts loft their holes too).
        ruled: straight (ruled) faces between neighbouring sections instead of smooth ones.
        model: the body to add to (op=union) or cut from (op=cut).
        op: new (just the loft), union or cut with model.

    Notes:
        Roles start (first section), end (last section) and side[k], k = the edge index in the first profile.
    """
    from cad_for_ai.lib.part import features

    feature = ctx.feature
    sketches = [features.as_sketch(ctx.load(p)) for p in profiles]
    base = features.load_brep(ctx, model) if model is not None else None
    body = features.loft(sketches, ruled=ruled, feature=feature)
    out = features.combine(base, body, op, feature=feature, ctx=ctx)
    data = {"volume_mm3": features.volume_of(out.shape)}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
