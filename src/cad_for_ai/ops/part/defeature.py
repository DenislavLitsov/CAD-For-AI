"""Remove blends, chamfers, holes or bosses and audit the resulting material change."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, FaceSel, Volume


@op(
    "part.defeature",
    version="1.3.0",
    returns={
        "faces_removed": Metric("count", "faces removed", priority=0),
        "volume_mm3": Metric("mm3", "volume after defeaturing", priority=0),
        "volume_change_mm3": Metric("mm3", "volume after minus volume before"),
        "added_mm3": Metric("mm3", "audited material gained outside the original solid"),
        "removed_mm3": Metric("mm3", "audited material lost from the original solid"),
        "changed_mm3": Metric("mm3", "total added and removed volume without cancellation"),
        "bodies_before": Metric("count", "solid bodies before removal"),
        "bodies_after": Metric("count", "solid bodies after removal"),
        "removed_refs": Metric("ref", "input face references removed", "list"),
        "added_refs": Metric("ref", "extra hole references included by explicit completion", "list"),
        "inferred_refs": Metric("ref", "hole members verified from circular topology on an unnamed import", "list"),
        "neighbours": Metric(
            "table", "original adjacent references and whether the same name is still present", "table"
        ),
    },
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="stable",
    errors=("E_GEOM_OP_FAILED", "E_PARAM_TYPE", "E_REF_NOT_FOUND", "E_PARAM_CONFLICT", "E_PARAM_RANGE"),
    keywords=("simplify", "remove fillets", "remove holes", "suppress features", "fea prep"),
    validated_by=(
        "tests/ops/part/test_defeature.py::test_removing_the_bracket_blends",
        "tests/ops/part/test_defeature.py::test_removing_the_hole_and_names",
        "tests/ops/part/test_defeature.py::test_removing_a_face_that_closes_nothing_fails",
        "tests/ops/part/test_defeature.py::test_blind_hole_requires_explicit_completion",
        "tests/integration/test_imported_features.py::test_imported_hole_is_completed_without_filling_neighbour",
        "tests/ops/part/test_defeature.py::test_change_budget_limits_actual_material",
    ),
    examples=[
        Example(
            {"model": "fixture:bracket", "faces": "faces(of=round)"},
            expect={"volume_mm3": (18571.681469, 1e-3)},
        ),
        Example(
            {"model": "fixture:bracket", "faces": "hole.wall[0]", "max_change_mm3": 630},
            expect={"added_mm3": (628.3185307, 1e-5), "removed_mm3": (0, 1e-5), "bodies_after": (1, 0)},
            note="Fill the 10 mm through bore in an 8 mm plate with a 630 cubic millimetre change budget.",
        ),
    ],
)
def defeature(
    ctx: Ctx,
    model: BrepIn,
    faces: FaceSel,
    hole_policy: Literal["require_all", "complete", "selected"] = "require_all",
    audit_material: bool = False,
    max_change_mm3: Volume | None = None,
) -> Result:
    """Remove feature faces (blends, chamfers, holes, bosses); the neighbours close the gap.

    Args:
        model: the solid.
        faces: the faces to remove: names, a selector such as faces(of=round), or refs from measure.features rows.
        hole_policy: require every related hole face, complete the recognised hole, or edit only selected faces.
        audit_material: intersect the original and edited solids to measure added and removed material separately.
        max_change_mm3: optional nonnegative cap on their sum. Enables the audit and rejects an over-budget edit.

    Notes:
        Check removed_refs, inferred_refs and neighbours. Imports require complete circular boundaries
        on one axis. Selecting just a floor with hole_policy=selected may open a through-hole.
        Audit values use B-rep volume integration. Inspect tiny changes relative to the source volume separately.
    """
    from cad_for_ai.lib.part import features, hole_groups

    if max_change_mm3 is not None and max_change_mm3 < 0:
        raise CadError(
            "E_PARAM_RANGE", "Negative change budget.", "Supply a nonnegative volume.", param="max_change_mm3"
        )
    base = features.load_brep(ctx, model)
    sel = features.selected(ctx, faces, base, "face", "faces")
    ids, near, inferred = hole_groups.removal_group(base, sel.ids, hole_policy)
    out = features.defeature(base, ids, feature=ctx.feature, ctx=ctx)
    before = features.volume_of(base.shape)
    after = features.volume_of(out.shape)
    remaining = set(out.names.names())
    refs = [hole_groups.face_name(base, i) for i in ids]
    original = set(sel.ids)
    data = {
        "bodies_before": len(base.solid_faces()),
        "bodies_after": len(out.solid_faces()),
        "faces_removed": len(ids),
        "volume_mm3": after,
        "volume_change_mm3": after - before,
        "removed_refs": sorted(refs),
        "added_refs": sorted(ref for ref, i in zip(refs, ids) if i not in original),
        "inferred_refs": sorted(hole_groups.face_name(base, i) for i in inferred),
        "neighbours": {
            "cols": ["ref", "name_retained"],
            "rows": sorted([hole_groups.face_name(base, i), base.names.name(i) in remaining] for i in near),
        },
    }
    if audit_material or max_change_mm3 is not None:
        ctx.check_cancel()
        added, removed = features.changed_volumes(base.shape, out.shape, before, after)
        changed = added + removed
        if max_change_mm3 is not None and changed > max_change_mm3:
            raise CadError(
                "E_PARAM_CONFLICT",
                f"Edit adds {added:.9g} and removes {removed:.9g} mm3, above the {max_change_mm3:g} mm3 total limit.",
                "Review the selected faces and audit the material change on a separate revision.",
                param="max_change_mm3",
            )
        data.update(added_mm3=added, removed_mm3=removed, changed_mm3=changed)
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
