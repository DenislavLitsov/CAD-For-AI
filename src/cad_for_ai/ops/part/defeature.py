"""part.defeature: remove blends, chamfers, holes or bosses and close the gap (section 8.4, beta)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn, FaceSel
from cad_for_ai.lib.part import features


@op(
    "part.defeature",
    version="1.0.0",
    returns={
        "faces_removed": Metric("count", "faces removed", priority=0),
        "volume_mm3": Metric("mm3", "volume after defeaturing", priority=0),
        "volume_change_mm3": Metric("mm3", "volume after minus volume before"),
    },
    produces="brep",
    requires=("brep",),
    cost="slow",
    stability="beta",
    errors=("E_GEOM_OP_FAILED", "E_PARAM_TYPE", "E_REF_NOT_FOUND"),
    keywords=("simplify", "remove fillets", "remove holes", "suppress features", "fea prep"),
    validated_by=(
        "tests/ops/part/test_defeature.py::test_removing_the_bracket_blends",
        "tests/ops/part/test_defeature.py::test_removing_the_hole_and_names",
        "tests/ops/part/test_defeature.py::test_removing_a_face_that_closes_nothing_fails",
    ),
    examples=[
        Example(
            {"model": "fixture:bracket", "faces": "faces(of=round)"},
            expect={"volume_mm3": (18571.681469, 1e-3)},
        )
    ],
)
def defeature(ctx: Ctx, model: BrepIn, faces: FaceSel) -> Result:
    """Remove feature faces (blends, chamfers, holes, bosses); the neighbours close the gap.

    Args:
        model: the solid.
        faces: the faces to remove: names, a selector such as faces(of=round), or refs from measure.features rows.

    Notes:
        BRepAlgoAPI_Defeaturing; neighbouring faces keep their names. Remove whole features: a blend chain or a
        hole wall without the faces it closes against fails (E_GEOM_OP_FAILED). Beta gap: partial features are
        not completed automatically, and measure.features rows are taken by their face refs only.
    """
    base = features.load_brep(ctx, model)
    sel = features.selected(ctx, faces, base, "face", "faces")
    out = features.defeature(base, list(sel.ids), feature=ctx.feature, ctx=ctx)
    before = features.volume_of(base.shape)
    after = features.volume_of(out.shape)
    data = {"faces_removed": len(sel.ids), "volume_mm3": after, "volume_change_mm3": after - before}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
