"""Round mesh edges using a signed field with refreshed distance bands."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, NonNegLength, PosLength


@op(
    "sdf.from_mesh_blend",
    version="1.0.0",
    returns={
        "volume_mm3": Metric("mm3", "volume of the blended solid", priority=0),
        "bodies": Metric("count", "disconnected bodies after rounding"),
        "voxel_mm": Metric("mm", "sample spacing used at each stage"),
    },
    produces="mesh",
    acceptance=[
        Case(
            {"model": "fixture:cube", "blend_mm": 0, "voxel_mm": 0.25},
            {"volume_mm3": (1000.0, 0.01)},
            "no blend reproduces the input within the voxel bound: 10^3 = 1000 +- 1 % at voxel 0.25",
        )
    ],
    stability="stable",
    cost="slow",
    errors=["E_TOO_LARGE", "E_GEOM_EMPTY", "E_GEOM_OP_FAILED", "W_BODIES_CHANGED", "W_ATTRIBUTES_LOST"],
    keywords=["round mesh", "implicit", "voxel", "soften edges", "fillet", "concave"],
    validated_by=[
        "tests/ops/sdf/test_mesh_blend.py::test_rounded_box",
        "tests/ops/sdf/test_mesh_blend.py::test_reentrant_corner",
        "tests/ops/sdf/test_mesh_blend.py::test_mesh_sculpt_input",
    ],
    accepts=("mesh", "brep"),
    mem_mb=2000,
)
def from_mesh_blend(ctx: Ctx, model: MeshIn, blend_mm: NonNegLength, voxel_mm: PosLength = 0.25) -> Result:
    """Turn a closed mesh into a signed distance field and round its edges by blend_mm.

    Args:
        model: a closed mesh (B-reps are tessellated).
        blend_mm: radius of the soft blend on convex and concave edges (0 = the input within the voxel bound).
        voxel_mm: grid size of the field; the surface lies within voxel/2 of the blended field's zero level.

    Notes:
        Ball opening and closing can remove walls or bridge gaps below twice the radius.
        Use several voxels per radius and compare resolutions. Save the output and pass it in sdf.sculpt meshes.
    """
    from cad_for_ai.lib.sdf.mesh import round_mesh

    source = ctx.load(model, "mesh")
    voxel = float(voxel_mm)
    out = round_mesh(ctx, source, float(blend_mm), voxel)
    return Result(
        data={"volume_mm3": out.volume_mm3(), "bodies": out.bodies(), "voxel_mm": voxel},
        models={"out": out},
        method="voxel",
        accuracy={"abs_mm": voxel / 2, "voxel_mm": voxel},
    )
