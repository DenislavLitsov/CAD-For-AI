"""mesh.boolean: union, cut or intersect labelled meshes with the kernel guards (section 8.5)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn


@op(
    "mesh.boolean",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "volume_mm3": Metric("mm3", "volume of the result", priority=0),
        "bodies": Metric("count", "disconnected bodies of the result", priority=0),
        "slivers_removed": Metric("count", "bodies below 0.001 mm3 dropped by the guards (W_SLIVERS_REMOVED)"),
    },
    cost="fast",
    stability="stable",
    errors=("E_GEOM_BODIES", "E_GEOM_EMPTY"),
    keywords=("union", "difference", "subtract", "intersection", "csg", "merge", "combine"),
    validated_by=(
        "tests/ops/mesh/test_boolean.py::test_cube_minus_labelled_sphere_matches_independent_volume",
        "tests/ops/mesh/test_boolean.py::test_union_and_intersect_of_boxes",
        "tests/ops/mesh/test_boolean.py::test_sliver_removed_and_counted",
        "tests/ops/mesh/test_boolean.py::test_expect_bodies_guard",
    ),
    examples=[
        Example(
            {"a": "fixture:cube", "b": "fixture:cylinder:r_mm=3,h_mm=20,segments=64", "op": "cut"},
            expect={"volume_mm3": (1000.0 - 32 * 9 * 0.0980171403295606 * 10, 1e-6)},
        )
    ],
)
def boolean(
    ctx: Ctx,
    a: MeshIn,
    b: MeshIn | list[MeshIn],
    op: Literal["union", "cut", "intersect"],
    expect_bodies: int | None = None,
) -> Result:
    """Union, cut or intersect meshes; the labels and names of every operand survive.

    Args:
        a: the first operand (B-reps are tessellated).
        b: the second operand, or a list (cut subtracts them all).
        op: union, cut (a minus b) or intersect.
        expect_bodies: the body count required (else E_GEOM_BODIES).

    Notes:
        Bodies below 0.001 mm3 are removed (W_SLIVERS_REMOVED). A name held by several operands becomes pieces
        <name>~1, ~2 (centroid x, y, z); pass feature= per operand to keep names apart.
    """
    from cad_for_ai.lib.meshops import labels as lab

    first = ctx.load(a, "mesh")
    others = [ctx.load(x, "mesh") for x in (b if isinstance(b, list) else [b])]
    start = len(ctx.warnings)
    operands, temps = lab.separate_names([first, *others])  # type: ignore[list-item]
    out = operands[0].boolean(operands[1:], op, feature=ctx.feature, expect_bodies=expect_bodies, ctx=ctx)
    out = lab.number_pieces(out, temps)
    return Result(
        data={
            "volume_mm3": out.volume_mm3(),
            "bodies": out.bodies(),
            "slivers_removed": lab.slivers_removed(ctx, start),
        },
        models={"out": out},
        method="exact_mesh",
        accuracy={"rel": 1e-9},
    )
