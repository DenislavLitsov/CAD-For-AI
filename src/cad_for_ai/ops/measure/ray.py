"""measure.ray: every surface a ray crosses, with distances, points, faces and normals (section 8.9)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Dir3, Point3, PosLength, SolidIn


@op(
    "measure.ray",
    version="1.0.0",
    returns={
        "hits": Metric("table", "per hit, nearest first: distance_mm, at_mm, ref (face), normal (outward)", "table"),
    },
    accepts=("brep", "mesh"),
    cost="fast",
    stability="stable",
    keywords=("ray cast", "line of sight", "intersection", "probe", "wall crossing", "pierce"),
    validated_by=(
        "tests/ops/measure/test_ray.py::test_cube_through",
        "tests/ops/measure/test_ray.py::test_sphere_and_hole_both_kernels",
    ),
    examples=[
        Example(
            {"model": "fixture:cube", "origin_mm": [0, 0, 20], "dir": [0, 0, -1]},
            expect={"hits[0].distance_mm": (10.0, 1e-9), "hits[1].distance_mm": (20.0, 1e-9)},
        ),
        Example(
            {"model": "fixture:tube", "origin_mm": [-20, 0, 10], "dir": [1, 0, 0], "max_mm": 50},
            expect={"hits[0].distance_mm": (10.0, 1e-9), "hits[3].distance_mm": (30.0, 1e-9)},
        ),
    ],
)
def ray(ctx: Ctx, model: SolidIn, origin_mm: Point3, dir: Dir3, max_mm: PosLength = 1000) -> Result:
    """Every surface a ray crosses within max_mm: distance, point, face and normal per hit.

    Args:
        model: a B-rep or a mesh.
        origin_mm: start of the ray [x, y, z].
        dir: direction (+x -x +y -y +z -z or [x,y,z]).
        max_mm: length of the ray.

    Notes:
        B-reps: IntCurvesFace_ShapeIntersector (exact); meshes: Manifold.ray_cast. A ray through an edge reports
        one hit. Hits alternate entering (normal against the ray) and leaving the material.
    """
    from cad_for_ai.lib.measure import distance, massprops, topology

    m = ctx.load(model)
    topology.warn_units(ctx, m)
    d = distance.as_direction(dir, "dir")
    hits = distance.ray_cast(m, origin_mm, d, float(max_mm))
    method, accuracy = massprops.accuracy_of(m)
    accuracy = {**accuracy, "abs_mm": max(float(accuracy.get("abs_mm", 0.0)), 1e-7 if m.kind == "brep" else 1e-9)}
    rows = [[h["distance_mm"], h["at_mm"].tolist(), h["ref"], h["normal"].tolist()] for h in hits]
    data = {"hits": {"cols": ["distance_mm", "at_mm", "ref", "normal"], "rows": rows}}
    if hits:
        first = hits[0]
        text = f"{len(hits)} hit{'s' if len(hits) != 1 else ''}, first at "
        text += f"{topology.fmt('distance_mm', first['distance_mm'], accuracy)} mm on {first['ref']}"
    else:
        text = f"no hit within {topology.fmt('max_mm', float(max_mm))} mm"
    return Result(data=data, method=method, accuracy=accuracy, summary=text)
