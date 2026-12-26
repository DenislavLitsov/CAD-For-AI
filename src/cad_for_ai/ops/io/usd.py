"""OpenUSD scene import with world transforms and unit conversion."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FileIn


@op(
    "io.usd",
    version="1.0.0",
    produces="surface",
    returns={
        "closed": Metric("count", "number of closed oriented prims"),
        "scale_applied": Metric("factor", "millimetres per file unit"),
        "up_axis": Metric("str", "source up axis"),
        "time_code": Metric("factor", "dimensionless sample coordinate on the USD stage timeline"),
        "nodes": Metric("table", "prim paths and triangle counts, closed status and volume", shape="table"),
        "prims": Metric("count", "geometry prims read (meshes and primitive shapes)", priority=0),
        "tris": Metric("count", "triangles after tessellating primitive shapes"),
        "volume_mm3": Metric("mm3", "volume of the material in the closed prims, overlaps once", priority=0),
    },
    acceptance=[
        Case(
            params={"path": "tests/data/io/usd_cube.usda"},
            expect={"prims": (1.0, 0.0), "volume_mm3": (1000.0, 1e-9)},
            derivation="a USD Cube of size 1 with metersPerUnit 0.01: 1 unit = 10 mm, V = 10^3",
        )
    ],
    stability="stable",
    cost="slow",
    errors=[
        "E_DEP_MISSING",
        "E_MODEL_LOAD",
        "E_REF_NOT_FOUND",
        "E_PATH_OUTSIDE",
        "E_GEOM_EMPTY",
        "E_TOO_LARGE",
        "E_PARAM_RANGE",
        "W_UNITS_ASSUMED",
        "W_ESTIMATE",
        "W_ATTRIBUTES_LOST",
        "W_BODIES_FAULTY",
    ],
    keywords=["USD stage", "OpenUSD", "USDA", "USDC", "USDZ", "import 3D scene", "Pixar USD"],
    validated_by=[
        "tests/ops/io/test_usd.py::test_formats",
        "tests/ops/io/test_usd.py::test_mesh",
        "tests/ops/io/test_usd.py::test_local_layers",
        "tests/ops/io/test_usd.py::test_a_body_that_is_inside_out_is_turned_round",
    ],
    requires=("usd",),
    cacheable=False,
    mem_mb=1800,
    examples=[
        Example(
            {"path": "usd_cube.usda"},
            expect={"prims": (1, 0), "volume_mm3": (1000.0, 1e-6)},
            note="The bundled USD Cube with size 1 at 0.01 metres per unit has a 10 mm side.",
        )
    ],
)
def usd(
    ctx: Ctx,
    path: FileIn,
    units: str | None = None,
    frame: float | None = None,
) -> Result:
    """Read a USD scene as a labelled millimetre surface.

    Args:
        path: the USD file.
        units: override of the stage's metersPerUnit (mm, cm, m, in, ft).
        frame: USD stage time code to sample. Defaults to the start code.

    Notes:
        Applies world transforms and converts Y-up stages to Z-up. Select a time code for animated scenes.
        The volume is that of the material in all closed prims: what overlaps or is there twice counts once, and a body
        that is inside out is turned round, with a warning. The table gives each prim by itself. Open surfaces have none.
        Use local layers in the input folder or a self-contained package. Polygon cages are used for subdivision meshes.
    """
    from cad_for_ai.lib.formats.usd import read_usd

    out = read_usd(ctx.workspace.file_path(path), units=units, ctx=ctx, feature=ctx.feature, time_code=frame)
    rows = out.meta["prims"]
    closed = [row for row in rows if row[4]]
    data = {
        "prims": len(rows),
        "tris": len(out.tris),
        "volume_mm3": out.meta["volume_mm3"],
        "closed": len(closed),
        "scale_applied": out.meta["scale_applied"],
        "up_axis": out.meta["up_axis"],
        "time_code": out.meta["time_code"],
        "nodes": {"cols": ["path", "type", "ref", "tris", "closed", "volume_mm3"], "rows": rows},
    }
    return Result(
        models={"out": out},
        data=data,
        method="tess",
        summary=f"{len(rows)} prims, {len(closed)} closed, {len(out.tris)} triangles",
    )
