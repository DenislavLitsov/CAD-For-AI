"""mesh.hollow: shell a closed mesh to a wall thickness, optionally opening faces (section 8.5)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FaceSel, MeshIn, PosLength


@op(
    "mesh.hollow",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "volume_mm3": Metric("mm3", "volume of the hollowed solid", priority=0),
        "cavity_mm3": Metric("mm3", "volume removed (model minus result)", priority=0),
        "voxel_mm": Metric("mm", "voxel size used"),
    },
    cost="slow",
    stability="stable",
    errors=("E_TOO_LARGE", "E_GEOM_EMPTY"),
    keywords=("shell", "hollow out", "save material", "resin drain", "wall thickness", "cup"),
    validated_by=(
        "tests/ops/mesh/test_hollow.py::test_sphere_cavity",
        "tests/ops/mesh/test_hollow.py::test_open_top_box",
    ),
    examples=[
        Example(
            {"model": "fixture:sphere", "wall_mm": 2, "voxel_mm": 0.5},
            expect={"cavity_mm3": (2144.66, 65), "volume_mm3": (2044.13, 65), "voxel_mm": (0.5, 1e-8)},
            note="Compare with spheres of radii 10 and 8 mm. Allow 65 mm3 for mesh and voxel approximation.",
        )
    ],
)
def hollow(
    ctx: Ctx,
    model: MeshIn,
    wall_mm: PosLength,
    voxel_mm: PosLength | None = None,
    open_faces: FaceSel | None = None,
) -> Result:
    """Hollow a closed mesh to a uniform wall; the outside stays exact, open faces open up.

    Args:
        model: a closed mesh (B-reps are tessellated).
        wall_mm: wall thickness, measured from the faces that stay closed.
        voxel_mm: grid size of the cavity; default about 2 million voxels over the bounding box.
        open_faces: faces to remove (the cavity runs through them), e.g. "box.top".

    Notes:
        The cavity is the set of points at least wall_mm from the kept faces, meshed by marching cubes (within
        voxel/2) and cut from the model with an exact boolean, so the outer faces keep their names and the cavity
        faces are <feature>.inner. An enclosed cavity needs a drain hole for resin or powder processes.
    """
    from cad_for_ai.lib.meshops import offset as off
    from cad_for_ai.lib.meshops.labels import selected_faces

    mesh = ctx.load(model, "mesh")
    lo, hi = mesh.bbox()
    v = float(voxel_mm) if voxel_mm is not None else off.auto_voxel(lo, hi)
    open_labels = selected_faces(ctx, open_faces, mesh, "open_faces") if open_faces is not None else ()  # type: ignore[arg-type]
    ctx.progress(0.1, "distance field")
    out, _ = off.hollow(mesh, float(wall_mm), v, feature=ctx.feature, open_labels=open_labels, ctx=ctx)  # type: ignore[arg-type]
    before = mesh.volume_mm3()  # type: ignore[attr-defined]
    return Result(
        data={"volume_mm3": out.volume_mm3(), "cavity_mm3": before - out.volume_mm3(), "voxel_mm": v},
        models={"out": out},
        method="voxel",
        accuracy={"abs_mm": v / 2.0, "voxel_mm": v},
    )
