"""Bound edge lengths by subdivision and check that the surface was preserved."""

from __future__ import annotations

import math
from typing import Annotated

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, PosLength, Range


@op(
    "mesh.remesh",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "tris": Metric("count", "triangles of the result", priority=0),
        "max_edge_mm": Metric("mm", "longest edge of the result", priority=0),
        "tris_before": Metric("count", "input triangle count"),
        "triangle_limit": Metric("count", "effective cap for input and subdivision passes"),
        "growth_ratio": Metric("ratio", "final triangles divided by the input count"),
        "volume_delta_mm3": Metric("mm3", "signed output minus input volume"),
        "area_delta_mm2": Metric("mm2", "signed output minus input surface area"),
        "bbox_error_mm": Metric("mm", "largest absolute change of a bounding coordinate"),
        "euler_characteristic": Metric("count", "vertices minus edges plus triangles across all shells"),
        "bodies": Metric("count", "connected components retained through subdivision"),
    },
    cost="fast",
    stability="stable",
    errors=("E_GEOM_OP_FAILED", "E_TOO_LARGE", "E_PARAM_RANGE"),
    keywords=("refine", "subdivide", "densify", "uniform triangles", "fe mesh", "edge length"),
    validated_by=(
        "tests/ops/mesh/test_remesh.py::test_edges_within_length_and_shape_kept",
        "tests/ops/mesh/test_remesh.py::test_budget_is_checked_before_each_split",
        "tests/ops/mesh/test_remesh.py::test_adaptive_channel_seams",
        "tests/ops/mesh/test_remesh.py::test_remesh_preserves_through_holes_and_islands",
        "tests/integration/test_imported_mesh_limits.py::test_remesh_reopened_thin_walls_and_separate_bodies",
    ),
    examples=[
        Example(
            {"model": "fixture:cube", "edge_mm": 2},
            expect={
                "tris": (768, 0),
                "max_edge_mm": (1.767766953, 1e-8),
                "volume_delta_mm3": (0, 1e-8),
                "euler_characteristic": (2, 0),
                "bbox_error_mm": (0, 1e-8),
            },
        ),
        Example(
            {"model": "fixture:cube", "edge_mm": 4, "triangle_limit": 200},
            expect={"tris": (192, 0), "growth_ratio": (16, 0), "triangle_limit": (200, 0)},
            note="Bound the mesh size for this call without changing project settings.",
        ),
    ],
)
def remesh(
    ctx: Ctx, model: MeshIn, edge_mm: PosLength, triangle_limit: Annotated[int, Range(ge=1)] | None = None
) -> Result:
    """Split a mesh's edges until none is longer than edge_mm (shape, labels and channels kept).

    Args:
        model: the mesh (B-reps are tessellated).
        edge_mm: longest edge allowed.
        triangle_limit: optional per-call maximum count. Cannot raise settings.max_tris.

    Notes:
        Planar subdivision preserves the input shape. Regular faces use equal divisions. Mixed scales use
        edge bisection. Short edges stay in place without relaxation. The triangle limit is checked before
        each pass. E_TOO_LARGE suggests a conservative edge_mm when uniform subdivision can fit.
        Body count, Euler characteristic, bounds, area and volume are checked on the input tessellation.
        This does not restore curvature lost in the original mesh.
    """
    from cad_for_ai.lib.meshops import smooth as sm

    mesh = ctx.load(model, "mesh")
    limit = int(ctx.settings.max_tris)
    if triangle_limit is not None:
        limit = min(limit, triangle_limit)
    out, longest = sm.refine_to_edge(mesh, float(edge_mm), limit=limit, check_cancel=ctx.check_cancel)
    ctx.check_cancel()
    before, after = mesh.manifold, out.manifold
    euler = after.num_vert() - after.num_edge() + after.num_tri()
    bodies = out.bodies()
    area, volume = mesh.area_mm2(), mesh.volume_mm3()
    da, dv = out.area_mm2() - area, out.volume_mm3() - volume
    box = before.bounding_box()
    error = max(abs(a - b) for a, b in zip(box, after.bounding_box()))
    # Linear subdivision is exact in real arithmetic. Include roundoff at
    # the model's actual location for thin meshes far from the origin.
    eps = 64 * math.ulp(max(map(abs, box)))
    if (
        euler != before.num_vert() - before.num_edge() + before.num_tri()
        or bodies != mesh.bodies()
        or not error <= eps
        or not abs(da) <= 1e-8 * area + eps * math.sqrt(area)
        or not abs(dv) <= 1e-8 * abs(volume) + eps * area
        or set(out.names.names()) != set(mesh.names.names())
        or out.props != mesh.props
    ):
        raise CadError(
            "E_GEOM_OP_FAILED",
            "Subdivision changed the input surface, topology or labels.",
            "Use a larger edge_mm or move the input nearer the origin.",
            param="edge_mm",
        )
    return Result(
        data={
            "tris": out.tris(),
            "max_edge_mm": longest,
            "tris_before": mesh.tris(),
            "triangle_limit": limit,
            "growth_ratio": out.tris() / mesh.tris() if mesh.tris() else None,
            "volume_delta_mm3": dv,
            "area_delta_mm2": da,
            "bbox_error_mm": error,
            "euler_characteristic": euler,
            "bodies": bodies,
        },
        models={"out": out},
        method="exact_mesh",
        accuracy={"rel": 1e-9},
    )
