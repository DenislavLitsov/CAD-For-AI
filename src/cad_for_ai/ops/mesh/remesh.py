"""mesh.remesh: split a mesh's edges until none is longer than a length (section 8.5; beta)."""

from __future__ import annotations

from typing import Annotated

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, PosLength, Range


@op(
    "mesh.remesh",
    version="0.11.0",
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
    },
    cost="fast",
    stability="beta",
    errors=("E_GEOM_OP_FAILED", "E_TOO_LARGE", "E_PARAM_RANGE"),
    keywords=("refine", "subdivide", "densify", "uniform triangles", "fe mesh", "edge length"),
    validated_by=(
        "tests/ops/mesh/test_remesh.py::test_edges_within_length_and_shape_kept",
        "tests/ops/mesh/test_remesh.py::test_budget_is_checked_before_each_split",
        "tests/ops/mesh/test_remesh.py::test_adaptive_channel_seams",
        "tests/integration/test_imported_mesh_limits.py::test_remesh_reopened_thin_walls_and_separate_bodies",
    ),
    examples=[
        Example(
            {"model": "fixture:cube", "edge_mm": 2},
            expect={"tris": (768, 0), "max_edge_mm": (1.767766953, 1e-8), "volume_delta_mm3": (0, 1e-8)},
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
    """
    from cad_for_ai.lib.meshops import smooth as sm

    mesh = ctx.load(model, "mesh")
    limit = int(ctx.settings.max_tris)
    if triangle_limit is not None:
        limit = min(limit, triangle_limit)
    out, longest = sm.refine_to_edge(mesh, float(edge_mm), limit=limit, check_cancel=ctx.check_cancel)
    return Result(
        data={
            "tris": out.tris(),
            "max_edge_mm": longest,
            "tris_before": mesh.tris(),
            "triangle_limit": limit,
            "growth_ratio": out.tris() / mesh.tris() if mesh.tris() else None,
            "volume_delta_mm3": out.volume_mm3() - mesh.volume_mm3(),
            "area_delta_mm2": out.area_mm2() - mesh.area_mm2(),
        },
        models={"out": out},
        method="exact_mesh",
        accuracy={"rel": 1e-9},
    )
