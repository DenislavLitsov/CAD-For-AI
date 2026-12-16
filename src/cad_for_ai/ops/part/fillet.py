"""part.fillet: round edges of a B-rep with a constant radius (section 8.4)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, EdgeSel, PosLength
from cad_for_ai.lib.part import failures

register_error("W_PART_EDGES_SKIPPED", **failures.WARNINGS["W_PART_EDGES_SKIPPED"])


@op(
    "part.fillet",
    version="1.0.0",
    returns={
        "volume_mm3": Metric("mm3", "volume after rounding", priority=0),
        "edges_filleted": Metric("count", "edges rounded (seams and free edges are skipped)"),
        "max_radius_mm": Metric("mm", "largest radius that works on these edges (within 0.01 mm)"),
    },
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=("E_GEOM_OP_FAILED", "E_PARAM_TYPE", "E_REF_NOT_FOUND", "E_KERNEL_MISMATCH", "W_PART_EDGES_SKIPPED"),
    keywords=("round", "blend", "radius", "edge break"),
    validated_by=(
        "tests/ops/part/test_fillet.py::test_r1_on_all_edges_of_a_box",
        "tests/ops/part/test_fillet.py::test_r2_on_one_straight_edge_removes_the_closed_form",
        "tests/ops/part/test_fillet.py::test_blend_names_follow_the_edge_names",
        "tests/ops/part/test_fillet.py::test_too_large_radius_gives_a_retry_below_the_max",
        "tests/ops/part/test_fillet.py::test_names_survive_a_parameter_change",
        "tests/ops/part/test_fillet.py::test_seam_edges_are_skipped_or_rejected",
    ),
    examples=[
        Example(
            {"model": "fixture:box:kernel=brep", "edges": "all", "radius_mm": 1},
            expect={"volume_mm3": (5949.834793, 1e-3)},
        )
    ],
)
def fillet(ctx: Ctx, model: BrepIn, edges: EdgeSel, radius_mm: PosLength) -> Result:
    """Round edges of a B-rep with a constant radius.

    Args:
        model: the solid.
        edges: the edges: names ("plate.side[e]^plate.side[n]"), edges(...) filters, or all.
        radius_mm: blend radius.

    Notes:
        Roles blend[<edge name>] (corner patches where three edges meet: blend[<vertex name>]); other faces keep
        their names. A radius that fails raises E_GEOM_OP_FAILED naming the edge, with retry.radius_mm = 0.95 x
        the largest radius that works; max_radius_mm reports that limit on success.
    """
    from cad_for_ai.lib.part import features

    base = features.load_brep(ctx, model)
    sel = features.selected(ctx, edges if edges != "all" else "edges(all)", base, "edge", "edges")
    ids, skipped = features.blend_edges(base, list(sel.ids))
    if skipped:
        more = f" (+{len(skipped) - 1} more)" if len(skipped) > 1 else ""
        ctx.warn("W_PART_EDGES_SKIPPED", f"skipped {skipped[0]}{more}: it joins no two faces", edges=skipped[:10])
    out, best = features.fillet(base, ids, float(radius_mm), feature=ctx.feature, ctx=ctx)
    data = {
        "volume_mm3": features.volume_of(out.shape),
        "edges_filleted": len(ids),
        "max_radius_mm": best,
    }
    accuracy = {**features.ACCURACY, "abs_mm": 0.01}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=accuracy)
