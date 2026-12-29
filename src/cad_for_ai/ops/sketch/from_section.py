"""sketch.from_section: the planar section of a solid as a sketch, with true arcs from B-rep input (section 8.3)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PlaneSpec, SolidIn

_SOLID_FIX = {
    "sketch": "extrude the sketch first (mesh.extrude or part.extrude)",
    "flat": "extrude the drawing's outline first (mesh.extrude or part.extrude)",
    "surface": "close the surface into a solid with mesh.repair",
}


@op(
    "sketch.from_section",
    version="1.0.0",
    produces="sketch",
    accepts=("brep", "mesh"),
    returns={
        "area_mm2": Metric("mm2", "area of the saved outline (true arcs on B-rep, polygons on meshes)", priority=0),
        "regions": Metric("count", "separate regions of the section", priority=0),
        "holes": Metric("count", "holes inside the regions"),
    },
    stability="stable",
    errors=("E_GEOM_EMPTY", "E_GEOM_OP_FAILED", "E_KERNEL_MISMATCH", "E_MODEL_INVALID"),
    keywords=("cross section", "cut", "slice", "outline of a solid", "profile from model"),
    validated_by=(
        "tests/ops/sketch/test_from_section.py::test_box_mesh",
        "tests/ops/sketch/test_from_section.py::test_plate_holes",
        "tests/ops/sketch/test_from_section.py::test_brep_arcs",
        "tests/ops/sketch/test_from_section.py::test_at_a_step_the_saved_outline_is_whole",
        "tests/ops/sketch/test_from_section.py::test_bodies_that_meet_count_once",
    ),
    examples=[
        Example(
            {"model": "fixture:box", "plane": "plane:z=15"},
            expect={"area_mm2": (200.0, 1e-6), "regions": (1, 0)},
            note="the 10 x 20 x 30 box cut half way up",
        )
    ],
)
def from_section(ctx: Ctx, model: SolidIn, plane: PlaneSpec) -> Result:
    """The section of a solid by a plane, as a sketch on that plane (true arcs from B-rep).

    Args:
        model: the solid (B-rep or mesh); the sketch is saved as <model>-sketch.
        plane: xy, yz, xz, plane:z=5 or plane(<planar face>) of the model.

    Notes:
        A face lying in the plane belongs to the section: at a step the outlines of both sides are united (the whole
        plate at its top under a boss, or at the floor of a pocket), bodies that meet count once. Curves other than arcs
        are chords within 0.01 mm; accuracy.abs_mm2 states what they may miss.
    """
    from cad_for_ai.kernel.sections import planar_section
    from cad_for_ai.kernel.sketch import SketchModel
    from cad_for_ai.lib.sketch.entities import FIXED, save_derived
    from cad_for_ai.lib.sketch.profiles import section_outline

    solid = ctx.load(model)
    if solid.kind not in ("brep", "mesh"):
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"sections need a brep or mesh model, not {solid.kind}",
            _SOLID_FIX.get(solid.kind, "pass a B-rep or mesh solid"),
            param="model",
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
    ents, s = section_outline(sec)
    sketch = SketchModel(plane=sec.plane, entities=ents, solve=FIXED, meta={"section_of": solid.kind})
    exact = solid.kind == "brep"
    off = {"abs_mm2": sec.tol_mm2} if sec.tol_mm2 else {}
    return Result(
        data={"area_mm2": s.area_mm2, "regions": s.profiles, "holes": s.holes},
        models={"out": save_derived(ctx, model, sketch, "sketch")},
        method="exact_brep" if exact else "exact_mesh",
        accuracy={"rel": 1e-9, **off},
    )
