"""Measure interference and clearances between assembly parts."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import AsmIn, Pose, PosLength


@op(
    "asm.interference",
    version="1.0.1",
    accepts=("asm",),
    returns={
        "min_gap_mm": Metric("mm", "least separation, zero at contact or overlap", priority=0),
        "max_overlap_mm3": Metric("mm3", "largest shared volume of two parts", priority=0),
        "pairs": Metric("table", "a, b, min_gap_mm, overlap_mm3", "table"),
    },
    cost="fast",
    stability="stable",
    errors=("E_PARAM_RANGE", "E_MODEL_INVALID", "E_PARAM_CONFLICT", "E_UNIT_DIMENSION"),
    keywords=("check interference between parts", "collision", "clearance", "clash", "overlap"),
    validated_by=(
        "tests/ops/asm/test_interference.py::test_pair_volume_and_distance",
        "tests/ops/asm/test_interference.py::test_containment_and_touch",
        "tests/ops/asm/test_interference.py::test_contact_roundoff_preserves_resolvable_clearances",
    ),
    examples=[Example({"asm": "fixture:asm_hinge"}, expect={"min_gap_mm": (0, 1e-8), "max_overlap_mm3": (0, 1e-8)})],
)
def interference(
    ctx: Ctx,
    asm: AsmIn,
    pose: Pose = {},  # noqa: B006
    pairs: Literal["all"] | list[list[str]] = "all",
    search_mm: PosLength = 2.0,
) -> Result:
    """Check interference between assembly parts at a pose.

    Args:
        asm: assembly of solid parts.
        pose: free joint values, with omitted joints at home.
        pairs: all pairs or a list of part name pairs.
        search_mm: initial gap search radius, extended automatically for more distant parts.

    Notes:
        B-rep parts are tessellated. Touching parts have zero gap and zero overlap.
    """
    from cad_for_ai.lib.kin.sweep import Scene, select_pairs

    model = ctx.load(asm, "asm")
    scene = Scene(ctx, model, select_pairs(model, pairs), search_mm)
    values = scene.measure(pose)
    gap = min(v.gap for v in values)
    overlap = max(v.overlap for v in values)
    rows = [[*v.pair, v.gap, v.overlap] for v in values]
    return Result(
        data={
            "min_gap_mm": gap,
            "max_overlap_mm3": overlap,
            "pairs": {"cols": ["a", "b", "min_gap_mm", "overlap_mm3"], "rows": rows},
        },
        method="tess" if scene.tol else "exact_mesh",
        accuracy={"abs_mm": max(1e-6, 2 * scene.tol)},
        summary=f"{len(rows)} pairs, min gap {gap:.6g} mm, max overlap {overlap:.6g} mm3",
    )
