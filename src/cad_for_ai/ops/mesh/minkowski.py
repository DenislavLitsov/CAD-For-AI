"""mesh.minkowski: the Minkowski sum of two meshes (section 8.5)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn


@op(
    "mesh.minkowski",
    version="1.1.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "volume_mm3": Metric("mm3", "volume of the Minkowski sum", priority=0),
        "area_mm2": Metric("mm2", "surface area of the result"),
        "size_mm": Metric("mm", "bounding box extents of the result", "vec3"),
        "bodies": Metric("count", "connected bodies after overlaps are united"),
        "tris": Metric("count", "output triangles"),
    },
    errors=("E_TOO_LARGE", "E_GEOM_OP_FAILED", "W_NAMES_RESET"),
    cost="heavy",
    stability="beta",
    keywords=("minkowski sum", "dilate by a shape", "sweep a shape", "configuration space"),
    validated_by=(
        "tests/ops/mesh/test_minkowski.py::test_box_plus_box_is_a_box",
        "tests/ops/mesh/test_minkowski.py::test_cube_plus_sphere_is_the_rounded_cube",
        "tests/ops/mesh/test_minkowski.py::test_concave_sum_preserves_the_missing_corner",
        "tests/ops/mesh/test_minkowski.py::test_distributed_sum_unites_overlap",
    ),
    examples=[
        Example({"a": "fixture:cube", "b": "fixture:cube:size_mm=2"}, expect={"volume_mm3": (1728.0, 1e-6)}),
        Example(
            {"a": "fixture:two_boxes:gap_mm=3", "b": "fixture:cube:size_mm=1"},
            expect={"bodies": (2, 0), "volume_mm3": (2662.0, 1e-6)},
            note="two separated 11 mm cubes",
        ),
    ],
)
def minkowski(ctx: Ctx, a: MeshIn, b: MeshIn) -> Result:
    """The Minkowski sum of two meshes (every point of a plus every point of b).

    Args:
        a: the first mesh (B-reps are tessellated).
        b: the second mesh; its origin is the reference point (centre a sphere on the origin to round a).

    Notes:
        Works on the supplied tessellations. Labels reset to <feature>.surface with W_NAMES_RESET.
        Disconnected solids are combined in pairs before union. Concave inputs can be slow. For a ball,
        mesh.offset is often faster.
    """
    first = ctx.load(a, "mesh")
    second = ctx.load(b, "mesh")
    out = first.minkowski(second, feature=ctx.feature, ctx=ctx)  # type: ignore[attr-defined]
    if out.tris() > ctx.settings.max_tris:
        raise CadError(
            "E_TOO_LARGE",
            f"sum has {out.tris()} triangles, exceeding settings.max_tris",
            "simplify the input meshes first",
        )
    lo, hi = out.bbox()
    return Result(
        data={
            "volume_mm3": out.volume_mm3(),
            "area_mm2": out.area_mm2(),
            "size_mm": [b - a for a, b in zip(lo, hi)],
            "bodies": out.bodies(),
            "tris": out.tris(),
        },
        models={"out": out},
        method="exact_mesh",
        accuracy={"rel": 1e-9},
    )
