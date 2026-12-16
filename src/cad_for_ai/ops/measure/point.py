"""measure.point: is a point inside a solid, and how far is it from the surface (section 8.9)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Point3, SolidIn


@op(
    "measure.point",
    version="1.0.0",
    returns={
        "inside": Metric("bool", "the point lies inside the solid (or on its surface)", priority=0),
        "distance_mm": Metric("mm", "distance from the point to the surface", priority=0),
        "nearest_mm": Metric("mm", "nearest point of the surface", shape="vec3"),
        "ref": Metric("ref", "the face the nearest point lies on"),
    },
    accepts=("brep", "mesh"),
    cost="fast",
    stability="stable",
    keywords=("inside", "contains", "point in solid", "closest point", "nearest point", "signed distance"),
    validated_by=(
        "tests/ops/measure/test_point.py::test_cube_inside_and_outside",
        "tests/ops/measure/test_point.py::test_sphere_both_kernels",
        "tests/ops/measure/test_point.py::test_open_and_inside_out_breps_have_no_inside",
        "tests/ops/measure/test_point.py::test_kind_specific_fix",
    ),
    examples=[
        Example({"model": "fixture:cube", "at_mm": [0, 0, 20]}, expect={"distance_mm": (10.0, 1e-9)}),
        Example({"model": "fixture:cube", "at_mm": [1, 2, 3]}, expect={"distance_mm": (3.0, 1e-9)}),
    ],
)
def point(ctx: Ctx, model: SolidIn, at_mm: Point3) -> Result:
    """Whether a point is inside a solid, its distance to the surface and the nearest point.

    Args:
        model: a B-rep or a mesh.
        at_mm: the point [x, y, z].

    Notes:
        B-reps: BRepClass3d and BRepExtrema on the exact faces; meshes: winding number and exact point-triangle
        distances. A point on the surface (within 1e-9 x the model size) counts as inside.
    """
    from cad_for_ai.lib.measure import distance, massprops, topology

    m = ctx.load(model)
    topology.warn_units(ctx, m)
    inside, dist, nearest, ref = distance.point_query(m, at_mm)
    method, accuracy = massprops.accuracy_of(m)
    accuracy = {**accuracy, "abs_mm": max(float(accuracy.get("abs_mm", 0.0)), 1e-7 if m.kind == "brep" else 1e-9)}
    data = {"inside": bool(inside), "distance_mm": dist, "nearest_mm": nearest.tolist(), "ref": ref}
    where = "inside" if inside else "outside"
    text = f"{where}, {topology.fmt('distance_mm', dist, accuracy)} mm from {ref or 'the surface'}"
    return Result(data=data, method=method, accuracy=accuracy, summary=text)
