"""part.heal: sew loose faces into a solid and fix B-rep defects within a tolerance (section 8.4)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Check, Result
from cad_for_ai.core.types import BrepIn, PosLength


@op(
    "part.heal",
    version="1.0.0",
    returns={
        "fixed_faces": Metric("count", "faces ShapeFix rebuilt or removed", priority=0),
        "fixed_edges": Metric("count", "edges ShapeFix rebuilt or removed"),
        "sewn": Metric("count", "free edges closed by sewing", priority=0),
        "valid": Metric("bool", "the result is a valid closed solid", priority=0),
    },
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=("E_GEOM_OP_FAILED",),
    keywords=("repair", "fix", "sew", "stitch", "import cleanup", "invalid step"),
    validated_by=(
        "tests/ops/part/test_heal.py::test_loose_box_faces_are_sewn_into_a_valid_solid",
        "tests/ops/part/test_heal.py::test_an_open_face_stays_invalid",
        "tests/ops/part/test_heal.py::test_a_valid_solid_is_left_alone",
        "tests/ops/part/test_heal.py::test_self_intersecting_solids_are_not_valid",
        "tests/ops/part/test_heal.py::test_a_closed_shell_becomes_a_solid",
    ),
    examples=[Example({"model": "fixture:box:kernel=brep"}, expect={"sewn": (0.0, 0.0)})],
)
def heal(ctx: Ctx, model: BrepIn, tol_mm: PosLength = 0.001) -> Result:
    """Sew loose faces into closed solids and fix B-rep defects (ShapeFix) within a tolerance.

    Args:
        model: the B-rep (solids, shells or loose faces, as imported).
        tol_mm: sewing and fixing tolerance: gaps up to this are closed.

    Notes:
        Closed shells become solids. valid: BrepModel.check() finds no failure (BRepCheck_Analyzer and
        self-intersections), with a solid, no free edges and a positive volume; else the check solid.valid fails.
        Faces keep their names (after sewing: by fingerprint).
    """
    from cad_for_ai.lib.part import features

    base = features.load_brep(ctx, model)
    out, stats = features.heal(base, float(tol_mm), feature=ctx.feature, ctx=ctx)
    check = Check("solid.valid", bool(stats["valid"]), True, "==", why="a valid closed solid after healing")
    return Result(
        data=stats, checks=[check], models={"out": out}, method="exact_brep", accuracy={"abs_mm": float(tol_mm)}
    )
