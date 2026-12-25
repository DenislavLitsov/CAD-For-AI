"""mesh.minkowski: the Minkowski sum of two meshes (section 8.5)."""

from __future__ import annotations

import math
from typing import Annotated

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, Range


@op(
    "mesh.minkowski",
    version="1.3.0",
    produces="mesh",
    edits="a",
    accepts=("mesh", "brep"),
    returns={
        "volume_mm3": Metric("mm3", "volume of the Minkowski sum", priority=0),
        "area_mm2": Metric("mm2", "surface area of the result"),
        "size_mm": Metric("mm", "bounding box extents of the result", "vec3"),
        "bbox_min_mm": Metric("mm", "minimum corner in model coordinates", "vec3"),
        "bbox_max_mm": Metric("mm", "maximum corner in model coordinates", "vec3"),
        "body_pairs": Metric("count", "number of input body combinations before union"),
        "bodies": Metric("count", "connected bodies after overlaps are united"),
        "tris": Metric("count", "output triangles"),
        "triangle_pairs": Metric("count", "input triangle count product before any kernel simplification"),
        "bbox_error_mm": Metric("mm", "maximum departure from the sum of input bounding coordinates"),
    },
    errors=("E_TOO_LARGE", "E_GEOM_OP_FAILED", "E_PARAM_RANGE", "W_NAMES_RESET"),
    cost="heavy",
    stability="stable",
    keywords=("minkowski sum", "dilate by a shape", "sweep a shape", "configuration space"),
    validated_by=(
        "tests/ops/mesh/test_minkowski.py::test_box_plus_box_is_a_box",
        "tests/ops/mesh/test_minkowski.py::test_cube_plus_sphere_is_the_rounded_cube",
        "tests/ops/mesh/test_minkowski.py::test_concave_sum_preserves_the_missing_corner",
        "tests/ops/mesh/test_minkowski.py::test_distributed_sum_unites_overlap",
        "tests/ops/mesh/test_minkowski.py::test_multiple_cavities_and_islands_at_tool_limits",
        "tests/integration/test_imported_mesh_limits.py::test_minkowski_stl_void_orientation_and_world_offsets",
        "tests/integration/test_imported_mesh_limits.py::test_reject_large_body_product_before_any_native_sum",
    ),
    examples=[
        Example(
            {"a": "fixture:cube", "b": "fixture:cube:size_mm=2"},
            expect={"volume_mm3": (1728.0, 1e-6), "triangle_pairs": (144, 0), "bbox_error_mm": (0, 1e-9)},
        ),
        Example(
            {"a": "fixture:two_boxes:gap_mm=3", "b": "fixture:cube:size_mm=1", "max_body_pairs": 2},
            expect={"bodies": (2, 0), "body_pairs": (2, 0), "volume_mm3": (2662.0, 1e-6)},
            note="two separated 11 mm cubes",
        ),
    ],
)
def minkowski(
    ctx: Ctx,
    a: MeshIn,
    b: MeshIn,
    max_body_pairs: Annotated[int, Range(ge=1)] | None = None,
    max_triangle_pairs: Annotated[int, Range(ge=1)] | None = None,
) -> Result:
    """The Minkowski sum of two meshes (every point of a plus every point of b).

    Args:
        a: the first mesh (B-reps are tessellated).
        b: the second mesh; its origin is the reference point (centre a sphere on the origin to round a).
        max_body_pairs: optional maximum product of the two input body counts, checked before the sum.
        max_triangle_pairs: optional cap on the product of input triangle counts before the kernel runs.

    Notes:
        Works on the supplied tessellations. Labels reset to <feature>.surface with W_NAMES_RESET.
        Disconnected solids are combined in pairs before union. Concave inputs can be slow. For a ball,
        mesh.offset is often faster. The triangle product is a workload proxy, not a byte limit.
        Each minimum and maximum coordinate must agree with the sum of the input bounds.
    """
    first = ctx.load(a, "mesh")
    second = ctx.load(b, "mesh")
    triangle_pairs = first.tris() * second.tris()
    if max_triangle_pairs is not None and triangle_pairs > max_triangle_pairs:
        raise CadError(
            "E_TOO_LARGE",
            f"The input has {triangle_pairs} triangle pairs, above max_triangle_pairs={max_triangle_pairs}.",
            "Reduce the input tessellations or review the triangle pair budget.",
            param="max_triangle_pairs",
        )
    count = first.bodies() * second.bodies()
    ctx.check_cancel()
    if max_body_pairs is not None and count > max_body_pairs:
        raise CadError(
            "E_TOO_LARGE",
            f"The input has {count} body pairs, above max_body_pairs={max_body_pairs}.",
            "Inspect mesh.bodies for both inputs and choose the intended components or review the limit.",
            param="max_body_pairs",
        )
    out = first.minkowski(second, feature=ctx.feature, ctx=ctx)  # type: ignore[attr-defined]
    if out.tris() > ctx.settings.max_tris:
        raise CadError(
            "E_TOO_LARGE",
            f"sum has {out.tris()} triangles, exceeding settings.max_tris",
            "simplify the input meshes first",
        )
    lo, hi = out.bbox()
    # The extrema of a sum in any fixed direction are the sums of the
    # operands' extrema, including for nonconvex and disconnected shapes.
    left = first.manifold.bounding_box()
    right = second.manifold.bounding_box()
    error = max(abs(x + y - z) for x, y, z in zip(left, right, (*lo, *hi)))
    tol = max(1e-9 * math.dist(lo, hi), 64 * math.ulp(max(map(abs, (*left, *right)))))
    if not error <= tol:
        raise CadError(
            "E_GEOM_OP_FAILED",
            "Minkowski sum lost an input extremum.",
            "Check for tiny components and translate large offsets nearer the origin.",
        )
    return Result(
        data={
            "volume_mm3": out.volume_mm3(),
            "area_mm2": out.area_mm2(),
            "size_mm": [b - a for a, b in zip(lo, hi)],
            "bbox_min_mm": list(lo),
            "bbox_max_mm": list(hi),
            "body_pairs": count,
            "triangle_pairs": triangle_pairs,
            "bbox_error_mm": error,
            "bodies": out.bodies(),
            "tris": out.tris(),
        },
        models={"out": out},
        method="exact_mesh",
        accuracy={"rel": 1e-9},
    )
