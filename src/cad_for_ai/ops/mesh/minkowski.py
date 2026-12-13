"""mesh.minkowski: the Minkowski sum of two meshes (section 8.5)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn


@op(
    "mesh.minkowski",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={"volume_mm3": Metric("mm3", "volume of the Minkowski sum", priority=0)},
    cost="heavy",
    stability="beta",
    keywords=("minkowski sum", "dilate by a shape", "sweep a shape", "configuration space"),
    validated_by=(
        "tests/ops/mesh/test_minkowski.py::test_box_plus_box_is_a_box",
        "tests/ops/mesh/test_minkowski.py::test_cube_plus_sphere_is_the_rounded_cube",
    ),
    examples=[
        Example({"a": "fixture:cube", "b": "fixture:cube:size_mm=2"}, expect={"volume_mm3": (1728.0, 1e-6)}),
    ],
)
def minkowski(ctx: Ctx, a: MeshIn, b: MeshIn) -> Result:
    """The Minkowski sum of two meshes (every point of a plus every point of b).

    Args:
        a: the first mesh (B-reps are tessellated).
        b: the second mesh; its origin is the reference point (centre a sphere on the origin to round a).

    Notes:
        Exact for the tessellations given; labels are dropped (<feature>.surface, W_NAMES_RESET). Non-convex input
        is summed piece by piece (a hull per triangle, then a union): a minute or more for a few hundred triangles,
        so the op runs as a heavy job; to grow or round by a ball, mesh.offset is far faster.
    """
    first = ctx.load(a, "mesh")
    second = ctx.load(b, "mesh")
    out = first.minkowski(second, feature=ctx.feature, ctx=ctx)  # type: ignore[attr-defined]
    return Result(
        data={"volume_mm3": out.volume_mm3()}, models={"out": out}, method="exact_mesh", accuracy={"rel": 1e-9}
    )
