"""measure.clearance: the smallest gap and the interference volume between two entities, parts or models."""

from __future__ import annotations

from typing import Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import EntitySel, Pose, PosLength

_TESTS = "tests/ops/measure/test_clearance.py::"


@op(
    "measure.clearance",
    version="1.0.0",
    returns={
        "min_gap_mm": Metric(
            "mm", "smallest distance (0 when they overlap; farther: search_mm, an estimate)", priority=0
        ),
        "interference_mm3": Metric("mm3", "volume shared by the two solids", priority=0),
        "point_a_mm": Metric("mm", "closest point on a (inside the overlap when they interfere)", "vec3"),
        "point_b_mm": Metric("mm", "closest point on b", "vec3"),
        "ref_a": Metric("ref", "entity of a at point_a_mm"),
        "ref_b": Metric("ref", "entity of b at point_b_mm"),
    },
    accepts=("mesh", "brep", "asm"),
    cost="fast",
    stability="stable",
    errors=("E_REF_NOT_FOUND", "E_PARAM_TYPE", "E_KERNEL_MISMATCH", "E_GEOM_OP_FAILED"),
    keywords=("gap", "interference", "collision", "overlap", "distance", "fit", "contact", "assembly"),
    validated_by=(
        _TESTS + "test_one_mm_overlap_is_100_mm3",
        _TESTS + "test_cubes_half_a_mm_apart",
        _TESTS + "test_brep_exact_gap_and_names",
        _TESTS + "test_bodies_of_one_model",
        _TESTS + "test_assembly_parts_at_two_poses",
        _TESTS + "test_faces_and_points",
        _TESTS + "test_search_limit",
        _TESTS + "test_part_inside_another_brep",
        _TESTS + "test_crossing_faces_and_edges_mesh",
        _TESTS + "test_bodies_sharing_labels",
    ),
    examples=[
        Example(
            {"a": "fixture:two_boxes::body(min=x)", "b": "fixture:two_boxes::body(max=x)"},
            expect={"min_gap_mm": (0.5, 1e-6), "interference_mm3": (0.0, 1e-6)},
            note="the two 10 mm cubes of the fixture stand 0.5 mm apart",
        )
    ],
)
def clearance(ctx: Ctx, a: EntitySel, b: EntitySel, search_mm: PosLength = 5.0, pose: Pose = {}) -> Result:  # noqa: B006
    """Smallest gap and interference volume between two entities, parts or models.

    Args:
        a: a model, "model::selector" (faces, edges, bodies, points) or "asm::part/all".
        b: the other target, same forms.
        search_mm: larger gaps read search_mm, a lower bound (no points, W_ESTIMATE).
        pose: joint values for assembly targets, e.g. {"hinge": "90deg"}.

    Notes:
        Two B-reps exact (BRepExtrema, common volume); else meshes (min_gap, closest pairs, crossings,
        intersection). Solids are volumes: 0 when they touch, cross or one lies inside the other.
    """
    from cad_for_ai.lib.measure.deviation import clearance as clearance_of
    from cad_for_ai.lib.measure.deviation import clearance_operand, is_brep_selection

    sel_a = ctx.entities(a, pose=pose or None)
    sel_b = ctx.entities(b, pose=pose or None)
    exact = is_brep_selection(sel_a) and is_brep_selection(sel_b)

    def tessellate(model: Any) -> tuple[Any, float]:
        return _mesh_of(ctx, model)

    op_a = clearance_operand(sel_a, pose, exact, "a", tessellate)
    op_b = clearance_operand(sel_b, pose, exact, "b", tessellate)
    search = float(search_mm)
    got = clearance_of(op_a, op_b, search)
    data: dict[str, Any] = {
        "min_gap_mm": got.min_gap_mm,
        "interference_mm3": got.interference_mm3,
        "point_a_mm": None if got.point_a is None else [float(x) for x in got.point_a],
        "point_b_mm": None if got.point_b is None else [float(x) for x in got.point_b],
        "ref_a": got.ref_a,
        "ref_b": got.ref_b,
    }
    if got.point_a is None:
        # a lower bound, not a measurement (as measure.distance): no accuracy band applies to it
        ctx.warn(
            "W_ESTIMATE",
            f"a and b are farther apart than search_mm={search:g}; min_gap_mm is that lower bound",
            search_mm=search,
        )
        return Result(data=data, summary=f"min gap > {search:g} mm (beyond search_mm)", method="estimate", accuracy={})
    tess = max(op_a.tess_tol_mm, op_b.tess_tol_mm)
    if got.interference_mm3 > 0:
        summary = f"interference {got.interference_mm3:.3f} mm3 between {got.ref_a or 'a'} and {got.ref_b or 'b'}"
    else:
        summary = f"min gap {got.min_gap_mm:.3f} mm between {got.ref_a or 'a'} and {got.ref_b or 'b'}"
    method = "exact_brep" if got.exact else ("tess" if tess > 0 else "exact_mesh")
    accuracy = {"abs_mm": float(f"{max(tess, 1e-6):.2g}")}
    return Result(data=data, summary=summary[:160], method=method, accuracy=accuracy)


def _mesh_of(ctx: Ctx, model: Any) -> tuple[Any, float]:
    """(mesh, chord tolerance): meshes as they are, B-reps tessellated at the settings' tolerance (2.4)."""
    if model.kind == "mesh":
        return model, 0.0
    from cad_for_ai.kernel import convert

    mesh = convert.to_mesh(
        model,
        tol_mm=float(ctx.settings.tess_tol_mm),
        angle_deg=float(ctx.settings.tess_angle_deg),
        max_tris=int(ctx.settings.max_tris),
        ctx=ctx,
    )
    tess = mesh.provenance.tess if mesh.provenance is not None else None
    return mesh, float(tess["tol_mm"]) if tess and "tol_mm" in tess else float(ctx.settings.tess_tol_mm)
