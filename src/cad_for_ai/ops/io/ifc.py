"""Read placed building elements."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Case, Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import FileIn


@op(
    "io.ifc",
    version="1.0.0",
    produces="asm",
    returns={
        "scale_applied": Metric("factor", "millimetres per file length unit"),
        "ifc_schema": Metric("str", "IFC schema identifier"),
        "parts": Metric("table", "part keys, element IDs, names, storeys, triangles and volumes", shape="table"),
        "skipped": Metric("table", "element keys and reasons for omitting geometry", shape="table"),
        "elements": Metric("count", "building elements read (walls, slabs, columns, ...)", priority=0),
        "storeys": Metric("count", "building storeys"),
        "volume_mm3": Metric("mm3", "summed volume of the elements", priority=0),
    },
    acceptance=[
        Case(
            params={"path": "tests/data/io/ifc_wall.ifc"},
            expect={"elements": (1.0, 0.0), "storeys": (1.0, 0.0), "volume_mm3": (5.0e8, 1e-9)},
            derivation="an IFC4 file with one IfcWall (extruded 1000 x 200 mm rectangle, depth 2500 mm): 1000 x 200 x 2500",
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
        "W_ATTRIBUTES_LOST",
        "W_BODIES_FAULTY",
    ],
    keywords=["IFC file", "building information model", "BIM", "IfcOpenShell", "import architecture", "storeys"],
    validated_by=[
        "tests/ops/io/test_ifc.py::test_import",
        "tests/ops/io/test_ifc.py::test_placement",
        "tests/ops/io/test_ifc.py::test_a_mirrored_leaf_of_a_double_door_counts",
        "tests/ops/io/test_ifc.py::test_overlapping_bodies_of_an_element_count_once",
    ],
    requires=("ifc",),
    cacheable=False,
    mem_mb=2000,
    examples=[
        Example(
            {"path": "ifc_wall.ifc"},
            expect={"elements": (1.0, 0.0), "storeys": (1.0, 0.0), "volume_mm3": (5e8, 0.5)},
            note="The bundled IFC wall is 1000 x 200 x 2500 mm on one storey.",
        )
    ],
)
def ifc(ctx: Ctx, path: FileIn, units: str | None = None) -> Result:
    """Read physical IFC elements into a placed assembly with storey names.

    Args:
        path: the IFC file (IFC2X3 or IFC4, STEP physical file).
        units: override of the file's length unit (mm, cm, m, in, ft); default the IfcUnitAssignment.

    Notes:
        IFC2X3 and IFC4 STEP files. Units default to IfcUnitAssignment. Review skipped elements before use.
        Each element is a valid solid: mirrored copies count like any other, bodies of an element that overlap are united
        and those written inside out are turned round, with a warning. The volumes of the elements are added up. The
        assembly preserves world placement and element identifiers.
    """
    from cad_for_ai.lib.formats.ifc import read_ifc

    assembly = read_ifc(ctx.workspace.file_path(path), ctx=ctx, units=units)
    meta = assembly.meta
    parts = meta["elements"]
    data = {
        "elements": len(parts),
        "storeys": meta["storeys"],
        "volume_mm3": sum(row[-1] for row in parts),
        "parts": {"cols": ["part", "type", "global_id", "name", "storey", "tris", "volume_mm3"], "rows": parts},
        "skipped": {"cols": ["part", "type", "reason"], "rows": meta["skipped"]},
        "ifc_schema": meta["schema"],
        "scale_applied": meta["scale_applied"],
    }
    return Result(
        data=data,
        models={"out": assembly},
        method="tess",
        summary=f"{len(parts)} elements, {meta['storeys']} storeys, {len(meta['skipped'])} skipped",
        verdict="incomplete" if meta["skipped"] else None,
    )
