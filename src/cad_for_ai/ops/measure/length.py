"""measure.length: length of edges and curves, perimeter of faces and closed profiles (section 8.9)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import EntitySel


@op(
    "measure.length",
    version="1.0.0",
    returns={
        "length_mm": Metric("mm", "total length of the selected edges and curves (faces: perimeter)", priority=0),
        "perimeter_mm": Metric("mm", "faces and closed profiles: their whole boundary (seams left out)"),
        "outer_mm": Metric("mm", "faces and closed profiles: the outer boundary"),
        "inner_mm": Metric("mm", "faces and closed profiles: the boundaries of their holes"),
    },
    cost="fast",
    stability="stable",
    keywords=("edge length", "perimeter", "circumference", "arc length", "curve length", "cut length"),
    validated_by=(
        "tests/ops/measure/test_length.py::test_circle_entity_and_edge",
        "tests/ops/measure/test_length.py::test_helix_brep",
        "tests/ops/measure/test_length.py::test_face_perimeters",
        "tests/ops/measure/test_length.py::test_sketch_profile_with_hole",
        "tests/ops/measure/test_length.py::test_tessellated_perimeter_band",
    ),
    examples=[
        Example({"entity": "fixture:cube::cube.top"}, expect={"length_mm": (40.0, 1e-6), "perimeter_mm": (40.0, 1e-6)}),
        Example({"entity": "fixture:cube::edges(all)"}, expect={"length_mm": (120.0, 1e-6)}),
    ],
)
def length(ctx: Ctx, entity: EntitySel) -> Result:
    """Length of edges and curves; perimeter, outer and hole boundaries of faces and profiles.

    Args:
        entity: edges or faces (`<model>::<selector>`) or sketch and flat entities (a whole sketch: all of them).

    Notes:
        B-rep edges are exact (BRepGProp), mesh edges polygon-exact, sketch lines, arcs and circles exact. On faces
        the boundary is geometric: the seam of a periodic face does not count (a cylinder wall is its two rims);
        on mesh faces holes are told apart from the outer boundary on planar faces only.
    """
    from cad_for_ai.lib.measure import distance, massprops, topology

    with distance.param_errors("entity"):
        items = distance.items_of(ctx.entities(entity))
        res = massprops.lengths(items)
    topology.warn_units(ctx, *{id(it.model): it.model for it in items}.values())
    v = res.values
    text = f"length {topology.fmt('length_mm', v['length_mm'], res.accuracy)} mm"
    if "perimeter_mm" in v and v.get("inner_mm"):
        text += (
            f" (outer {topology.fmt('outer_mm', v['outer_mm'], res.accuracy)} mm, "
            f"holes {topology.fmt('inner_mm', v['inner_mm'], res.accuracy)} mm)"
        )
    return Result(data=dict(v), method=res.method, accuracy=res.accuracy, summary=text)
