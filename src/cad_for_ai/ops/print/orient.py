"""print.orient: rank print orientations by support, overhang and islands on exact layer sections (section 8.6)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, ProfileRef

COLS = ["rotation_deg", "overhang_mm2", "support_est_mm3", "height_mm", "bed_contact_mm2", "islands"]


@op(
    "print.orient",
    version="1.0.0",
    accepts=("mesh", "brep"),
    returns={
        "rows": Metric(
            "table",
            "orientations, best first: rotation_deg overhang_mm2 support_est_mm3 height_mm bed_contact_mm2 islands",
            shape="table",
            priority=0,
        ),
    },
    cost="slow",
    stability="stable",
    errors=("E_PARAM_RANGE",),
    keywords=("orientation", "which side down", "rotate for printing", "support", "overhang", "best orientation"),
    validated_by=(
        "tests/ops/print/test_orient.py::test_chamfered_cube_has_no_overhang",
        "tests/ops/print/test_orient.py::test_t_bar_lies_flat",
        "tests/ops/print/test_orient.py::test_support_estimate_of_a_ledge",
        "tests/ops/print/test_orient.py::test_faces_candidates_and_errors",
        "tests/ops/print/test_orient.py::test_face_down_rotation_is_exact",
    ),
    examples=[
        Example(
            {"model": "fixture:chamfer_block:segments=32", "top_k": 2},
            expect={"rows[0].overhang_mm2": (0.0, 1e-6), "rows[0].support_est_mm3": (0.0, 1e-6)},
            note="a round block on a 45 deg chamfer: the chamfer moves exactly one layer height per layer, no overhang",
        )
    ],
)
def orient(
    ctx: Ctx,
    model: MeshIn,
    printer: ProfileRef = "printer:fdm_generic_0.4",
    candidates: Literal["auto", "faces"] = "auto",
    top_k: int = 3,
) -> Result:
    """Rank print orientations: overhang, support volume, height, bed contact and islands.

    Args:
        model: the part (a B-rep is tessellated).
        printer: printer profile (layer heights, overhang_deg).
        candidates: auto = the 6 axis directions down plus the largest planar faces down; faces = planar faces only.
        top_k: rows returned.

    Notes:
        Exact layer sections at the printer's mid-layer heights. overhang_mm2 is the area steeper than overhang_deg
        (a 45 deg chamfer raises nothing); support_est_mm3 sums each steep region's area x its height above the
        material or bed below it. Rank: least support, then overhang, islands, height, largest bed contact.
        rotation_deg is model.transform's rotate_deg; print.place then puts the turned part on the bed.
    """
    from cad_for_ai.kernel.layers import LayerPlan
    from cad_for_ai.lib.prep import orient as lib

    if top_k < 1:
        raise CadError(
            "E_PARAM_RANGE", f"top_k must be >= 1, not {top_k}", "pass top_k=3", param="top_k", retry={"top_k": 3}
        )
    mesh = ctx.load(model, "mesh")
    prof = ctx.profile(printer)
    plan = LayerPlan.from_profile(prof)
    overhang_deg = float(prof.get("overhang_deg") or 45.0)
    verts, tris, _ = mesh.arrays()  # type: ignore[attr-defined]
    cands = lib.candidates(verts, tris, candidates)
    if not cands:
        raise CadError(
            "E_PARAM_RANGE",
            "the model has no planar faces to lay down",
            "use candidates=auto (the six axis directions)",
            param="candidates",
            retry={"candidates": "auto"},
        )
    rows = []
    manifold = mesh.manifold  # type: ignore[attr-defined]
    for i, (down, rot) in enumerate(cands):
        ctx.progress(i / len(cands), f"orientation {i + 1}/{len(cands)}")
        rows.append(lib.score(manifold, rot, plan.tops, overhang_deg, down=down, check=ctx.check_cancel))
    ranked = lib.rank(rows)[: int(top_k)]
    table = [
        [
            list(r.rotation_deg),
            r.overhang_mm2,
            r.support_est_mm3,
            r.height_mm,
            r.bed_contact_mm2,
            r.islands,
        ]
        for r in ranked
    ]
    best = ranked[0]
    rot = ", ".join(f"{v:g}" for v in best.rotation_deg)
    summary = (
        f"best rotate_deg [{rot}]: overhang {best.overhang_mm2:.1f} mm2, support {best.support_est_mm3:.1f} mm3, "
        f"height {best.height_mm:.1f} mm ({len(rows)} orientations)"
    )
    return Result(
        data={"rows": {"cols": list(COLS), "rows": table}},
        summary=summary,
        method="exact_mesh",
        accuracy={"abs_mm": float(plan.height_mm)},
    )
