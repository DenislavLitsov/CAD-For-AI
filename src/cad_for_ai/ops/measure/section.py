"""measure.section: planar section of a solid with its area moments, returned as a flat model (section 8.9)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PlaneSpec, SolidIn


@op(
    "measure.section",
    version="1.0.0",
    returns={
        "area_mm2": Metric("mm2", "section area", priority=0),
        "perimeter_mm": Metric("mm", "length of every boundary loop"),
        "regions": Metric("count", "separate pieces (outer loops)", priority=0),
        "holes": Metric("count", "holes (inner loops)"),
        "centroid_mm": Metric("mm", "area centroid, model frame", shape="vec3"),
        "ixx_mm4": Metric("mm4", "second moment about the centroidal axis along the plane's x", priority=0),
        "iyy_mm4": Metric("mm4", "second moment about the centroidal axis along the plane's y", priority=0),
        "ixy_mm4": Metric("mm4", "product of area int x'y' dA about the centroid"),
        "i1_mm4": Metric("mm4", "smaller principal second moment"),
        "i2_mm4": Metric("mm4", "larger principal second moment"),
        "j_mm4": Metric("mm4", "polar moment ixx + iyy"),
        "min_width_mm": Metric("mm", "width: smallest distance between parallel lines enclosing the section"),
    },
    accepts=("brep", "mesh"),
    produces="flat",
    errors=("E_GEOM_EMPTY", "E_GEOM_OP_FAILED", "E_KERNEL_MISMATCH", "E_MODEL_INVALID"),
    cost="fast",
    stability="stable",
    keywords=("cross section", "slice", "second moment of area", "moment of inertia", "beam section", "profile"),
    validated_by=(
        "tests/ops/measure/test_section.py::test_rectangle_moments",
        "tests/ops/measure/test_section.py::test_sphere_section_brep",
        "tests/ops/measure/test_section.py::test_tube_and_bracket_exact",
        "tests/ops/measure/test_section.py::test_mesh_polygon_exact_and_flat",
        "tests/ops/measure/test_section.py::test_tilted_cylinder_ellipse_exact",
        "tests/ops/measure/test_section.py::test_width_band_and_empty_or_open",
        "tests/ops/measure/test_section.py::test_at_an_inner_step",
        "tests/ops/measure/test_section.py::test_two_blocks_in_contact",
    ),
    examples=[
        Example(
            {"model": "fixture:box:x_mm=20,y_mm=10,z_mm=30", "plane": "plane:z=15"},
            expect={"area_mm2": (200.0, 1e-6), "ixx_mm4": (1666.666667, 1e-5), "iyy_mm4": (6666.666667, 1e-5)},
        ),
    ],
)
def section(ctx: Ctx, model: SolidIn, plane: PlaneSpec) -> Result:
    """Planar section of a solid: area, perimeter, centroid, second moments, width, flat model.

    Args:
        model: a B-rep (exact) or a mesh (polygon-exact).
        plane: xy, yz, xz, plane:z=5 or plane(<planar face>). Plane axes x, y: xy and plane:z=c world x, y; yz and
            plane:x=c world y, z; xz and plane:y=c world x, z (normal -y); plane(face) the face frame.

    Notes:
        A face lying in the plane belongs to the section: at a step the outlines of both sides are united (the whole
        plate under a boss), bodies that meet count once. B-rep moments come from the exact section faces (ellipses,
        splines), mesh moments from the polygons; i1 <= i2. A plane missing the solid is E_GEOM_EMPTY. models.section
        is a flat model (layer SECTION, plane coordinates; export with io.write).
    """
    import numpy as np

    from cad_for_ai.kernel.flat import FlatModel
    from cad_for_ai.kernel.sections import planar_section
    from cad_for_ai.lib.measure import distance, massprops, sections, topology

    m = ctx.load(model)
    topology.warn_units(ctx, m)
    distance.require_solid(m, "planar section")
    sel = ctx.entities(plane, m)
    sec = planar_section(m, sel, ctx=ctx)
    o, x_dir, normal = sec.plane
    exact = sections.brep_section_exact(sec) if m.kind == "brep" else None
    if not sec.loops or (m.kind == "brep" and exact is None):
        raise _empty(m, plane, sec.plane)
    props = sections.section_props(sec, exact)
    if props.area_mm2 <= 0:
        raise _empty(m, plane, sec.plane)
    method, accuracy = massprops.accuracy_of(m)
    flat = FlatModel(
        layers={"SECTION": sections.section_entities(sec)},
        meta={"plane": {"origin_mm": list(o), "x_dir": list(x_dir), "normal": list(normal)}},
    )
    data = {
        "area_mm2": props.area_mm2,
        "perimeter_mm": props.perimeter_mm,
        "regions": props.regions,
        "holes": props.holes,
        "centroid_mm": props.centroid_mm.tolist(),
        "ixx_mm4": props.ixx_mm4,
        "iyy_mm4": props.iyy_mm4,
        "ixy_mm4": props.ixy_mm4,
        "i1_mm4": props.i1_mm4,
        "i2_mm4": props.i2_mm4,
        "j_mm4": props.j_mm4,
        "min_width_mm": props.min_width_mm,
    }
    if m.kind == "brep":
        accuracy = {**accuracy, "min_width_mm": sections.WIDTH_ABS_MM}
    elif sec.tol_mm2:  # the rounded corners of a face from a file, set onto the plane
        accuracy = {**accuracy, "abs_mm2": sec.tol_mm2}
    # second moments share one scale: an error relative to ixx + iyy (a small product moment is not more exact)
    rel = float(accuracy.get("rel", 1e-9)) + 2 * float(accuracy.get("abs_mm2", 0.0)) / props.area_mm2
    accuracy = {**accuracy, "abs_mm4": rel * (abs(props.ixx_mm4) + abs(props.iyy_mm4))}
    text = (
        f"section {topology.fmt('area_mm2', props.area_mm2, accuracy)} mm2 in {props.regions} region"
        f"{'' if props.regions == 1 else 's'}"
    )
    if props.holes:
        text += f" with {props.holes} hole{'' if props.holes == 1 else 's'}"
    text += (
        f", ixx {topology.fmt('ixx_mm4', props.ixx_mm4, accuracy)}, iyy "
        f"{topology.fmt('iyy_mm4', props.iyy_mm4, accuracy)} mm4"
    )
    x_text = distance.direction_text(np.asarray(x_dir, dtype=float))
    if not x_text.startswith(("+", "-")):  # a face's frame: say which way the plane's x runs
        text += f", plane x {x_text}"
    return Result(data=data, models={"section": flat}, method=method, accuracy=accuracy, summary=text)


def _empty(m: object, plane: object, frame: tuple) -> CadError:
    """E_GEOM_EMPTY for a plane that misses the solid, naming the model's extent along the plane normal and, for a
    plane normal to a world axis, a retry plane through the middle of it."""
    import numpy as np

    from cad_for_ai.lib.measure import topology

    lo, hi = (np.asarray(v, dtype=float) for v in m.bbox())  # type: ignore[attr-defined]
    corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    o, _x, n = (np.asarray(v, dtype=float) for v in frame)
    along = (corners - o) @ n
    axis = next((k for k in range(3) if abs(abs(float(n[k])) - 1.0) < 1e-12), None)
    retry = None
    if axis is not None:
        name = "xyz"[axis]
        span = f"{name} {topology.fmt('x_mm', float(lo[axis]))}..{topology.fmt('x_mm', float(hi[axis]))} mm"
        mid = 0.5 * (float(lo[axis]) + float(hi[axis]))
        retry = {"plane": f"plane:{name}={topology.fmt('x_mm', mid)}"}
    else:
        span = f"{topology.fmt('x_mm', float(along.min()))}..{topology.fmt('x_mm', float(along.max()))} mm from it"
    return CadError(
        "E_GEOM_EMPTY",
        f"the plane {plane!s} misses the solid (it spans {span} along the plane normal)",
        "pass a plane through the model",
        param="plane",
        retry=retry,
    )
