"""measure.radius: radius, centre and axis of a round face, circular edge or sketch arc (section 8.9)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import EntitySel


@op(
    "measure.radius",
    version="1.0.0",
    returns={
        "radius_mm": Metric("mm", "radius (cones: at the centroid's height; tori: the tube radius)", priority=0),
        "diameter_mm": Metric("mm", "2 x radius", priority=0),
        "center_mm": Metric("mm", "centre: on the axis at the centroid's height (spheres: the centre)", "vec3"),
        "axis": Metric("factor", "axis direction, largest component positive (none for spheres)", shape="vec3"),
        "kind": Metric("enum", "cyl, cone, sphere, torus, circle or arc"),
        "fit_rms_mm": Metric("mm", "meshes: rms of the primitive fit"),
    },
    cost="fast",
    stability="stable",
    keywords=("diameter", "hole size", "bore", "fillet radius", "circle", "arc", "centre", "center", "axis"),
    validated_by=(
        "tests/ops/measure/test_radius.py::test_bracket_hole",
        "tests/ops/measure/test_radius.py::test_mesh_fits_polygon_exact",
        "tests/ops/measure/test_radius.py::test_edges_spheres_and_sketch",
        "tests/ops/measure/test_radius.py::test_no_radius_is_an_error",
        "tests/ops/measure/test_radius.py::test_ambiguous_selection_lists_candidates",
    ),
    examples=[
        Example({"entity": "fixture:cylinder::cylinder.wall"}, expect={"radius_mm": (5.0, 1e-9)}),
        Example({"entity": "fixture:plate_holes::hole.wall[1]"}, expect={"diameter_mm": (5.0, 1e-9)}),
    ],
)
def radius(ctx: Ctx, entity: EntitySel) -> Result:
    """Radius, diameter, centre and axis of a round face, circular edge or sketch arc.

    Args:
        entity: one cylinder, cone, sphere or torus face, circular edge, or sketch arc or circle
            (`<model>::<selector>`, e.g. bracket::hole.wall[0]).

    Notes:
        Exact on B-reps (BRepAdaptor) and sketches; meshes fit a cylinder, cone, sphere or circle through the
        vertices (fit_rms_mm), which lie on the true surface, so a tessellated hole gives its radius.
    """
    from cad_for_ai.lib.measure import distance as dist
    from cad_for_ai.lib.measure import topology

    with dist.param_errors("entity"):
        items = dist.items_of(ctx.entities(entity))
    if len(items) != 1:
        from cad_for_ai.core.errors import CadError

        raise CadError(
            "E_REF_AMBIGUOUS",
            f"{entity!r} selects {len(items)} parts",
            "select one round entity of one part (<asm>::<part>/<selector>)",
            param="entity",
        )
    topology.warn_units(ctx, items[0].model)
    c = dist.radius_of(items[0], "entity")
    data = {
        "radius_mm": c.radius_mm,
        "diameter_mm": 2.0 * c.radius_mm,
        "center_mm": c.center_mm.tolist(),
        "kind": c.kind,
    }
    if c.axis is not None:
        data["axis"] = c.axis.tolist()
    if c.rms_mm is not None:
        data["fit_rms_mm"] = c.rms_mm
        # the fitted vertices lie on the polyhedron (on the true surface for a tessellated B-rep: method tess)
        method = dist._mesh_method(items[0].model)
        accuracy = {"abs_mm": max(1e-9, float(c.rms_mm))}
    else:
        kind = getattr(items[0].model, "kind", "")
        method = "exact_brep" if kind == "brep" else "analytic"
        accuracy = {"abs_mm": 1e-9}
    text = f"{c.kind} r {topology.fmt('radius_mm', c.radius_mm, accuracy)} mm"
    text += f" (d {topology.fmt('diameter_mm', 2 * c.radius_mm, accuracy)} mm) {c.ref}"
    return Result(data=data, method=method, accuracy=accuracy, summary=text)
