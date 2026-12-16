"""part.defeature: remove blends, chamfers, holes or bosses and close the gap (section 8.4, beta)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, FaceSel


@op(
    "part.defeature",
    version="1.2.0",
    returns={
        "faces_removed": Metric("count", "faces removed", priority=0),
        "volume_mm3": Metric("mm3", "volume after defeaturing", priority=0),
        "volume_change_mm3": Metric("mm3", "volume after minus volume before"),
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
    stability="beta",
    errors=("E_GEOM_OP_FAILED", "E_PARAM_TYPE", "E_REF_NOT_FOUND", "E_PARAM_CONFLICT"),
    keywords=("simplify", "remove fillets", "remove holes", "suppress features", "fea prep"),
    validated_by=(
        "tests/ops/part/test_defeature.py::test_removing_the_bracket_blends",
        "tests/ops/part/test_defeature.py::test_removing_the_hole_and_names",
        "tests/ops/part/test_defeature.py::test_removing_a_face_that_closes_nothing_fails",
        "tests/ops/part/test_defeature.py::test_blind_hole_requires_explicit_completion",
        "tests/integration/test_imported_features.py::test_imported_hole_is_completed_without_filling_neighbour",
    ),
    examples=[
        Example(
            {"model": "fixture:bracket", "faces": "faces(of=round)"},
            expect={"volume_mm3": (18571.681469, 1e-3)},
        )
    ],
)
def defeature(
    ctx: Ctx, model: BrepIn, faces: FaceSel, hole_policy: Literal["require_all", "complete", "selected"] = "require_all"
) -> Result:
    """Remove feature faces (blends, chamfers, holes, bosses); the neighbours close the gap.

    Args:
        model: the solid.
        faces: the faces to remove: names, a selector such as faces(of=round), or refs from measure.features rows.
        hole_policy: require every related hole face, complete the recognised hole, or edit only selected faces.

    Notes:
        Check removed_refs, inferred_refs and neighbours. Imports require complete circular boundaries
        on one axis. Selecting just a floor with hole_policy=selected may open a through-hole.
    """
    from cad_for_ai.lib.part import features, hole_groups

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
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
