"""measure.area: area of faces, bodies or closed sketch profiles, and their projected (shadow) area (section 8.9)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Dir3, EntitySel


@op(
    "measure.area",
    version="1.0.0",
    returns={
        "area_mm2": Metric("mm2", "total area of the selected faces, bodies or closed profiles", priority=0),
        "projected_area_mm2": Metric("mm2", "area of their shadow on the plane normal to `projected`", priority=0),
    },
    cost="fast",
    stability="stable",
    keywords=("surface area", "footprint", "shadow", "projected area", "frontal area", "face area"),
    validated_by=(
        "tests/ops/measure/test_area.py::test_sphere_brep_area",
        "tests/ops/measure/test_area.py::test_cube_faces_and_projection",
        "tests/ops/measure/test_area.py::test_sketch_profile_exact",
        "tests/ops/measure/test_area.py::test_mesh_sphere_polygon_exact",
    ),
    examples=[
        Example({"target": "fixture:cube"}, expect={"area_mm2": (600.0, 1e-6)}),
        Example(
            {"target": "fixture:box", "projected": [0, 0, 1]},
            expect={"area_mm2": (2200.0, 1e-6), "projected_area_mm2": (200.0, 1e-6)},
        ),
    ],
)
def area(ctx: Ctx, target: EntitySel, projected: Dir3 | None = None) -> Result:
    """Area of faces, bodies or closed sketch profiles, and of their shadow along a direction.

    Args:
        target: faces (`<model>::<selector>`), a whole model or part (its surface), or sketch and flat entities
            (the closed profiles they form; a whole sketch is all of its profiles).
        projected: direction to project along: projected_area_mm2 is the area of the shadow (overlaps once).

    Notes:
        B-rep areas are exact (BRepGProp), mesh areas polygon-exact, sketch profiles exact (arcs included).
        Shadows of meshes are exact unions of the projected triangles; B-rep shadows are taken from the
        tessellation (accuracy key projected_area_mm2) unless a single planar face is measured.
    """
    from cad_for_ai.lib.measure import distance, massprops, topology

    with distance.param_errors("target"):
        items = distance.items_of(ctx.entities(target))
    topology.warn_units(ctx, *{id(it.model): it.model for it in items}.values())
    d = None if projected is None else distance.as_direction(projected, "projected")
    with distance.param_errors("target"):
        res = massprops.areas(
            items,
            d,
            tol_mm=float(getattr(ctx.settings, "tess_tol_mm", 0.01)),
            angle_deg=float(getattr(ctx.settings, "tess_angle_deg", 2.0)),
        )
    text = f"area {topology.fmt('area_mm2', res.values['area_mm2'], res.accuracy)} mm2"
    if d is not None:
        shadow = topology.fmt("projected_area_mm2", res.values["projected_area_mm2"], res.accuracy)
        text += f", projected along {distance.direction_text(d)} {shadow} mm2"
    return Result(data=dict(res.values), method=res.method, accuracy=res.accuracy, summary=text)
