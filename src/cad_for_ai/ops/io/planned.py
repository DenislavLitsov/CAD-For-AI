"""Reserved contracts of the io namespace (section 7.4): typed signatures with an analytic acceptance case, for
plugins to implement (cadforai plugin new x.<you> --implements io.ifc). Calling them gives E_NOT_IMPLEMENTED.

The acceptance inputs are small hand-written files under tests/data/io/ (see its README.md)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Metric, interface
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FileIn


@interface(
    "io.ifc",
    version="1.0.0",
    produces="asm",
    returns={
        "elements": Metric("count", "building elements read (walls, slabs, columns, ...)", priority=0),
        "storeys": Metric("count", "building storeys"),
        "volume_mm3": Metric("mm3", "summed volume of the element bodies", priority=0),
    },
    acceptance=[
        Case(
            params={"path": "tests/data/io/ifc_wall.ifc"},
            expect={"elements": (1.0, 0.0), "storeys": (1.0, 0.0), "volume_mm3": (5.0e8, 1e-9)},
            derivation="an IFC4 file with one IfcWall (extruded 1000 x 200 mm rectangle, depth 2500 mm): 1000 x 200 x 2500",
        )
    ],
)
def ifc(ctx: Ctx, path: FileIn, units: str | None = None) -> Result:
    """Read an IFC building model: one assembly part per element, placed per storey.

    Args:
        path: the IFC file (IFC2X3 or IFC4, STEP physical file).
        units: override of the file's length unit (mm, cm, m, in, ft); default the IfcUnitAssignment.
    """
    raise NotImplementedError("io.ifc is a reserved contract; calls give E_NOT_IMPLEMENTED")


@interface(
    "io.usd",
    version="1.0.0",
    produces="surface",
    returns={
        "prims": Metric("count", "geometry prims read (meshes and primitive shapes)", priority=0),
        "tris": Metric("count", "triangles after tessellating primitive shapes"),
        "volume_mm3": Metric("mm3", "enclosed volume of the closed prims", priority=0),
    },
    acceptance=[
        Case(
            params={"path": "tests/data/io/usd_cube.usda"},
            expect={"prims": (1.0, 0.0), "volume_mm3": (1000.0, 1e-9)},
            derivation="a USD Cube of size 1 with metersPerUnit 0.01: 1 unit = 10 mm, V = 10^3",
        )
    ],
)
def usd(ctx: Ctx, path: FileIn, units: str | None = None) -> Result:
    """Read a USD stage (usda, usdc, usdz): a surface, or an assembly of its prims.

    Args:
        path: the USD file.
        units: override of the stage's metersPerUnit (mm, cm, m, in, ft).
    """
    raise NotImplementedError("io.usd is a reserved contract; calls give E_NOT_IMPLEMENTED")
