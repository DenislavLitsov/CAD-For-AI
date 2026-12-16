"""sdf.lattice: a TPMS lattice (gyroid, Schwarz P, diamond) inside a closed mesh with a skin (section 8.5)."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import MeshIn, NonNegLength, PosLength


@op(
    "sdf.lattice",
    version="1.0.0",
    produces="mesh",
    accepts=("mesh", "brep"),
    returns={
        "volume_mm3": Metric("mm3", "volume of the latticed part", priority=0),
        "solid_ratio": Metric("ratio", "lattice volume fraction inside the skin", priority=0),
        "voxel_mm": Metric("mm", "voxel size used"),
    },
    cost="heavy",
    mem_mb=3000,
    stability="stable",
    errors=("E_TOO_LARGE", "E_GEOM_EMPTY"),
    keywords=("infill", "gyroid", "tpms", "lightweight", "porous", "schwarz", "diamond lattice", "cellular"),
    validated_by=(
        "tests/ops/sdf/test_lattice.py::test_gyroid_solid_ratio",
        "tests/ops/sdf/test_lattice.py::test_skin_and_names",
    ),
    examples=[
        Example(
            {"model": "fixture:cube:size_mm=20", "cell_mm": 10, "wall_mm": 1, "voxel_mm": 0.5},
            expect={"solid_ratio": (0.31, 0.01), "volume_mm3": (3981, 40), "voxel_mm": (0.5, 1e-8)},
            note="Regression values for this lattice, skin and sampling grid. Different pitches change the result.",
        )
    ],
)
def lattice(
    ctx: Ctx,
    model: MeshIn,
    kind: Literal["gyroid", "schwarz_p", "diamond"] = "gyroid",
    cell_mm: PosLength = 10,
    wall_mm: PosLength = 1.0,
    skin_mm: NonNegLength = 1.0,
    voxel_mm: PosLength | None = None,
) -> Result:
    """Fill a closed mesh with a TPMS lattice (gyroid, Schwarz P, diamond) inside a solid skin.

    Args:
        model: a closed mesh (B-reps are tessellated).
        kind: gyroid, schwarz_p or diamond.
        cell_mm: lattice period.
        wall_mm: lattice wall thickness.
        skin_mm: solid skin kept under the surface (0 = the lattice opens at the surface).
        voxel_mm: grid size; default wall_mm / 4 (at least 1e-3 of the diagonal).

    Notes:
        The voids are meshed by marching cubes (within voxel/2) and cut from the model with an exact boolean, so
        the outside keeps its names; void surfaces are <feature>.lattice. solid_ratio approaches the thin-wall
        estimate A t / a (A = 3.09 gyroid, 2.35 Schwarz P, 3.84 diamond).
    """
    from cad_for_ai.lib.meshops.offset import auto_voxel
    from cad_for_ai.lib.sdf import lattice as lt

    if wall_mm >= cell_mm / 2:
        raise CadError(
            "E_PARAM_RANGE",
            f"wall_mm {wall_mm:g} must be below half of cell_mm {cell_mm:g}",
            "use a thinner wall or a larger cell",
            param="wall_mm",
        )
    mesh = ctx.load(model, "mesh")
    lo, hi = mesh.bbox()
    v = float(voxel_mm) if voxel_mm is not None else max(float(wall_mm) / 4.0, auto_voxel(lo, hi, cells=6.0e7))
    ctx.progress(0.05, "fields")
    out, ratio, _ = lt.lattice(
        mesh, kind, float(cell_mm), float(wall_mm), float(skin_mm), v, feature=ctx.feature, ctx=ctx
    )
    return Result(
        data={"volume_mm3": out.volume_mm3(), "solid_ratio": ratio, "voxel_mm": v},
        models={"out": out},
        method="voxel",
        accuracy={"abs_mm": v / 2.0, "voxel_mm": v},
    )
