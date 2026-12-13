"""mesh.remesh: split a mesh's edges until none is longer than a length (section 8.5; beta)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, PosLength
from cad_for_ai.lib.meshops import smooth as sm


@op(
    "mesh.remesh",
    version="0.9.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "tris": Metric("count", "triangles of the result", priority=0),
        "max_edge_mm": Metric("mm", "longest edge of the result", priority=0),
    },
    cost="fast",
    stability="beta",
    errors=("E_GEOM_OP_FAILED", "E_TOO_LARGE"),
    keywords=("refine", "subdivide", "densify", "uniform triangles", "fe mesh", "edge length"),
    validated_by=("tests/ops/mesh/test_remesh.py::test_edges_within_length_and_shape_kept",),
    examples=[Example({"model": "fixture:cube", "edge_mm": 2})],
)
def remesh(ctx: Ctx, model: MeshIn, edge_mm: PosLength) -> Result:
    """Split a mesh's edges until none is longer than edge_mm (shape, labels and channels kept).

    Args:
        model: the mesh (B-reps are tessellated).
        edge_mm: longest edge allowed.

    Notes:
        Beta: edges are only split (Manifold.refine_to_length, repeated at a shrinking length until triangle
        diagonals fit too); short edges are not merged and triangle shapes are not equalised (no edge flips or
        relaxation), so this is a refinement, not an isotropic remesh. The geometry does not move. More than
        settings.max_tris triangles (estimated first) is E_TOO_LARGE with the smallest edge_mm that fits.
    """
    mesh = ctx.load(model, "mesh")
    limit = int(ctx.settings.max_tris)
    estimate = sm.refine_estimate(mesh, float(edge_mm))
    if estimate > limit:
        smallest = sm.smallest_edge(mesh, limit)
        raise CadError(
            "E_TOO_LARGE",
            f"edge_mm {edge_mm:g} would make about {estimate} triangles, more than settings.max_tris {limit}",
            f"use edge_mm >= {smallest:g}",
            param="edge_mm",
            retry={"edge_mm": smallest},
        )
    out, longest = sm.refine_to_edge(mesh, float(edge_mm))
    return Result(
        data={"tris": out.tris(), "max_edge_mm": longest},
        models={"out": out},
        method="exact_mesh",
        accuracy={"rel": 1e-9},
    )
