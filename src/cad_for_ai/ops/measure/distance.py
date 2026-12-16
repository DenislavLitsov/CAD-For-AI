"""measure.distance: minimum or maximum distance between entities, models, assembly parts or sketch entities."""

from __future__ import annotations

from typing import Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import EntitySel, Pose, PosLength


@op(
    "measure.distance",
    version="1.0.0",
    returns={
        "distance_mm": Metric("mm", "minimum (or maximum) distance", priority=0),
        "point_a_mm": Metric("mm", "the closest (farthest) point on a", shape="vec3"),
        "point_b_mm": Metric("mm", "the closest (farthest) point on b", shape="vec3"),
        "ref_a": Metric("ref", "the face, edge, vertex or entity of a the point lies on"),
        "ref_b": Metric("ref", "the face, edge, vertex or entity of b the point lies on"),
    },
    cost="fast",
    stability="stable",
    keywords=("gap", "clearance", "spacing", "how far", "closest points", "offset", "separation"),
    validated_by=(
        "tests/ops/measure/test_distance.py::test_cubes_half_mm_apart",
        "tests/ops/measure/test_distance.py::test_point_to_sphere",
        "tests/ops/measure/test_distance.py::test_two_spheres",
        "tests/ops/measure/test_distance.py::test_skew_segments_closed_form",
        "tests/ops/measure/test_distance.py::test_assembly_arm_two_poses",
        "tests/ops/measure/test_distance.py::test_sketch_circles",
        "tests/ops/measure/test_distance.py::test_max_mode",
        "tests/ops/measure/test_distance.py::test_far_constructs_nested_solids_and_search",
        "tests/ops/measure/test_distance.py::test_tessellated_mesh_is_tess",
    ),
    examples=[
        Example(
            {"a": "fixture:two_boxes::box_a.side[+x]", "b": "fixture:two_boxes::box_b.side[-x]"},
            expect={"distance_mm": (0.5, 1e-9)},
        ),
        Example({"a": "point(0,0,30)", "b": "fixture:cube"}, expect={"distance_mm": (20.0, 1e-9)}),
        Example({"a": "fixture:cube", "b": "point(0,0,30)", "mode": "max"}, expect={"distance_mm": (30.822070, 1e-6)}),
    ],
)
def distance(
    ctx: Ctx,
    a: EntitySel,
    b: EntitySel,
    mode: Literal["min", "max"] = "min",
    search_mm: PosLength | None = None,
    pose: Pose = {},  # noqa: B006 - the design signature; never mutated
) -> Result:
    """Minimum or maximum distance between entities, models, assembly parts or sketch entities.

    Args:
        a: a model, `<model>::<selector>`, `asm::part/<selector>`, `sk::e3` or point(x,y,z).
        b: second side, as a.
        mode: min: closest points (0 when solids overlap or nest); max: farthest points.
        search_mm: search limit: a larger gap returns search_mm (a lower bound) with W_ESTIMATE.
        pose: assembly joint values; home pose when empty.

    Notes:
        Models and parts are solids (no ref for one containing the other side), faces and edges surfaces. Exact on
        B-reps, sketches and constructs, polygon-exact on meshes, tess on tessellations.
    """
    from cad_for_ai.lib.measure import distance as dist
    from cad_for_ai.lib.measure import topology

    with dist.param_errors("a"):
        sa = dist.items_of(ctx.entities(a, pose=pose), pose)
    with dist.param_errors("b"):
        sb = dist.items_of(ctx.entities(b, pose=pose), pose)
    topology.warn_units(ctx, *{id(it.model): it.model for it in (*sa, *sb)}.values())
    tess = dist.Tess(
        tol_mm=float(getattr(ctx.settings, "tess_tol_mm", 0.01)),
        angle_deg=float(getattr(ctx.settings, "tess_angle_deg", 2.0)),
    )
    if mode == "min":
        res = dist.min_distance(sa, sb, tess, upper=None if search_mm is None else float(search_mm))
    else:
        res = dist.max_distance(sa, sb, tess)
    accuracy = {"abs_mm": res.abs_mm}
    if mode == "min" and search_mm is not None and res.distance_mm > float(search_mm):
        ctx.warn(
            "W_ESTIMATE",
            f"a and b are farther apart than search_mm={float(search_mm):g}; distance_mm is that lower bound",
            search_mm=float(search_mm),
        )
        # a lower bound, not a measurement: no accuracy band applies to it
        return Result(
            data={"distance_mm": float(search_mm)},
            method="estimate",
            accuracy={},
            summary=f"distance > {topology.fmt('distance_mm', float(search_mm))} mm (beyond search_mm)",
        )
    data: dict[str, object] = {
        "distance_mm": res.distance_mm,
        "point_a_mm": res.point_a.tolist(),
        "point_b_mm": res.point_b.tolist(),
    }
    if res.ref_a:
        data["ref_a"] = res.ref_a
    if res.ref_b:
        data["ref_b"] = res.ref_b
    word = "distance" if mode == "min" else "max distance"
    text = f"{word} {topology.fmt('distance_mm', res.distance_mm, accuracy)} mm"
    if res.ref_a and res.ref_b:
        text += f" ({res.ref_a} to {res.ref_b})"
    return Result(data=data, method=res.method, accuracy=accuracy, summary=text)
