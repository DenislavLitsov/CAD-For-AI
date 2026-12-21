"""sdf.sculpt: organic solids from blended signed-distance parts, meshed and labelled per part (section 8.5)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, Point3, PosLength


@op(
    "sdf.sculpt",
    version="1.0.0",
    produces="mesh",
    returns={
        "volume_mm3": Metric("mm3", "volume of the sculpted solid", priority=0),
        "tris": Metric("count", "triangles"),
        "bodies": Metric("count", "disconnected bodies", priority=0),
    },
    cost="slow",
    mem_mb=2000,
    stability="stable",
    errors=("E_TOO_LARGE", "E_GEOM_EMPTY"),
    keywords=("organic", "implicit", "blend", "figurine", "character", "smooth union", "clay", "metaball"),
    validated_by=(
        "tests/ops/sdf/test_sculpt.py::test_sphere_volume",
        "tests/ops/sdf/test_sculpt.py::test_blend_cut_keep_and_labels",
        "tests/ops/sdf/test_sculpt.py::test_mirror_y_is_symmetric",
        "tests/ops/sdf/test_sculpt.py::test_mirror_y_cut_on_one_side_cuts_both",
        "tests/ops/sdf/test_sculpt.py::test_part_errors",
        "tests/ops/sdf/test_sculpt.py::test_bounds_errors",
        "tests/ops/sdf/test_mesh_blend.py::test_mesh_sculpt_input",
    ),
    examples=[
        Example(
            {"parts": [{"id": "ball", "shape": "sphere", "center_mm": [0, 0, 10], "r_mm": 10}], "voxel_mm": 0.5},
            expect={"bodies": (1, 0)},
        )
    ],
)
def sculpt(
    ctx: Ctx,
    parts: list[dict],
    voxel_mm: PosLength = 0.25,
    mirror_y: bool = False,
    bounds_mm: list[Point3] | None = None,
    meshes: list[MeshIn] | None = None,
) -> Result:
    """Sculpt an organic solid from signed-distance parts blended like clay, named per part.

    Args:
        parts: ordered {"id", "shape", <unit-suffixed keys>, "op": add|cut|keep, "blend_mm"}; shapes and keys in
            docs: meshes-and-sdf.
        voxel_mm: grid size; the surface lies within voxel/2 of the field.
        mirror_y: each part also acts mirrored in y = 0 (bounds_mm too); the field is exactly symmetric.
        bounds_mm: [[xmin, ymin, zmin], [xmax, ymax, zmax]]: clip box (needed to add a halfspace).
        meshes: model references for parts with shape="mesh" and a zero-based index.

    Notes:
        blend_mm: fillet size where a part meets the field so far. Faces <feature>.part[<id>]; meta.sdf_program.
    """
    from cad_for_ai.lib.sdf import sculpt as sc

    ctx.progress(0.05, "field")
    out = sc.sculpt(
        parts, float(voxel_mm), feature=ctx.feature, mirror_y=mirror_y, bounds_mm=bounds_mm, ctx=ctx, meshes=meshes
    )
    return Result(
        data={"volume_mm3": out.volume_mm3(), "tris": out.tris(), "bodies": out.bodies()},
        models={"out": out},
        method="voxel",
        accuracy={"abs_mm": float(voxel_mm) / 2.0, "voxel_mm": float(voxel_mm)},
    )
