"""part.boolean: union, cut or intersection of exact B-rep solids (section 8.4)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import BrepIn
from cad_for_ai.lib.part import failures

register_error("W_PART_NO_EFFECT", **failures.WARNINGS["W_PART_NO_EFFECT"])


@op(
    "part.boolean",
    version="1.0.0",
    returns={
        "volume_mm3": Metric("mm3", "volume of the result", priority=0),
        "bodies": Metric("count", "solids in the result", priority=0),
    },
    produces="brep",
    edits="a",
    derives_when=("op", "intersect"),  # often made for the volume alone: a must not be the overlap afterwards
    requires=("brep",),
    cost="fast",
    stability="stable",
    errors=("E_GEOM_EMPTY", "E_GEOM_OP_FAILED", "E_KERNEL_MISMATCH", "W_PART_NO_EFFECT"),
    keywords=("union", "difference", "subtract", "intersect", "combine", "fuse", "csg"),
    validated_by=(
        "tests/ops/part/test_boolean.py::test_cut_union_intersect_volumes",
        "tests/ops/part/test_boolean.py::test_names_of_both_operands_survive",
        "tests/ops/part/test_boolean.py::test_list_of_tools_and_split_bodies",
        "tests/ops/part/test_boolean.py::test_disjoint_intersection_and_mesh_input_fail",
        "tests/ops/part/test_boolean.py::test_a_cut_that_misses_warns",
    ),
    examples=[
        Example(
            {"a": "fixture:box:kernel=brep", "b": "fixture:cylinder:kernel=brep,r_mm=2,h_mm=40", "op": "cut"},
            expect={"volume_mm3": (5623.008881, 1e-3)},
        )
    ],
)
def boolean(ctx: Ctx, a: BrepIn, b: BrepIn | list[BrepIn], op: Literal["union", "cut", "intersect"]) -> Result:
    """Union, cut or intersection of exact solids; every operand's face names carry over.

    Args:
        a: the first solid (cut: the one material is removed from).
        b: the second solid, or a list of solids (cut and union use them all at once, intersect one by one).
        op: union, cut or intersect.

    Notes:
        Faces keep the names they had in a or b. Several faces of one name are numbered ~1, ~2 (centroid x, y, z),
        and a tag stays on the face it was put on. A cut that splits a into pieces warns W_BODIES_CHANGED; one that
        changes no volume warns W_PART_NO_EFFECT.
    """
    from cad_for_ai.lib.part import features

    first = features.load_brep(ctx, a, param="a")
    refs = b if isinstance(b, list) else [b]
    tools = [features.load_brep(ctx, r, param="b") for r in refs]
    out = features.boolean(first, tools, op, feature=ctx.feature, ctx=ctx, warn_no_effect=True)
    bodies = features.solid_count(out)
    before = features.solid_count(first)
    if op == "cut" and bodies != before:
        ctx.warn("W_BODIES_CHANGED", f"the cut left {bodies} bodies (a had {before})", bodies=bodies)
    data = {"volume_mm3": features.volume_of(out.shape), "bodies": bodies}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))
