"""draw.section: a hatched section drawing of a solid (section 8.3)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PlaneSpec, PosLength, SolidIn


@op(
    "draw.section",
    version="1.0.0",
    produces="flat",
    accepts=("brep", "mesh"),
    returns={
        "area_mm2": Metric("mm2", "section area (exact on B-rep, polygon-exact on meshes)", priority=0),
        "regions": Metric("count", "separate regions of the section", priority=0),
    },
    stability="stable",
    errors=("E_GEOM_EMPTY", "E_KERNEL_MISMATCH"),
    keywords=("section view", "cut view", "hatching", "cross section drawing", "dxf"),
    validated_by=(
        "tests/ops/draw/test_section.py::test_box_section",
        "tests/ops/draw/test_section.py::test_hatch_spacing",
        "tests/ops/draw/test_section.py::test_brep_arcs",
    ),
    examples=[
        Example(
            {"model": "fixture:box", "plane": "xz"},
            expect={"area_mm2": (300.0, 1e-6), "regions": (1, 0)},
            note="the 10 x 30 face of the box through its centre",
        )
    ],
)
def section(ctx: Ctx, model: SolidIn, plane: PlaneSpec, hatch_mm: PosLength = 2.0) -> Result:
    """A section of a solid: the cut outline (layer SECTION) and 45 deg hatching (HATCH).

    Args:
        model: the solid (B-rep: true arcs; mesh: polygons); the drawing is saved as <model>-section.
        plane: xy, yz, xz, plane:z=5 or plane(<planar face>); drawn in the plane's frame.
        hatch_mm: spacing of the hatch lines.
    """
    from cad_for_ai.kernel.flat import FlatModel
    from cad_for_ai.kernel.sections import planar_section
    from cad_for_ai.lib.sketch.entities import save_derived
    from cad_for_ai.lib.sketch.profiles import hatch_segments, section_entities, summarise

    solid = ctx.load(model)
    if solid.kind not in ("brep", "mesh"):
        raise CadError(
            "E_KERNEL_MISMATCH", f"sections need a brep or mesh, not {solid.kind}", "pass a solid", param="model"
        )
    sel = ctx.entities(plane, solid)
    sec = planar_section(solid, sel, ctx=ctx)
    if not sec.loops:
        raise CadError(
            "E_GEOM_EMPTY",
            "the plane does not cut the model",
            "pick a plane through the model (measure.bbox gives its extent)",
            param="plane",
        )
    outline = section_entities(sec.loops, sec.arcs)
    s = summarise(outline)
    hatch = [
        {"id": f"e{k}", "type": "line", "p0": [p[0], p[1]], "p1": [q[0], q[1]]}
        for k, (p, q) in enumerate(hatch_segments(s.regions, hatch_mm, 45.0))
    ]
    flat = FlatModel(
        layers={"SECTION": outline, "HATCH": hatch},
        meta={"plane": [list(v) for v in sec.plane], "section_of": solid.kind},
    )
    exact = solid.kind == "brep"
    return Result(
        data={"area_mm2": sec.area_mm2, "regions": s.profiles},
        models={"out": save_derived(ctx, model, flat, "section")},
        method="exact_brep" if exact else "exact_mesh",
        accuracy={"rel": 1e-9},
    )
