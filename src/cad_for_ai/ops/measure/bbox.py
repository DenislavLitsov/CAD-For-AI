"""measure.bbox: axis-aligned and oriented bounding boxes of any model (section 8.9)."""

from __future__ import annotations

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import ModelRef, Pose


@op(
    "measure.bbox",
    version="1.0.0",
    returns={
        "min_mm": Metric("mm", "axis-aligned box, min corner", shape="vec3"),
        "max_mm": Metric("mm", "axis-aligned box, max corner", shape="vec3"),
        "size_mm": Metric("mm", "axis-aligned box size along x, y, z", shape="vec3", priority=0),
        "obb_center_mm": Metric("mm", "oriented box centre", shape="vec3"),
        "obb_axes": Metric("factor", "oriented box axes as rows, matched to x, y, z", shape="mat3"),
        "obb_size_mm": Metric("mm", "oriented box size along its axes", shape="vec3", priority=0),
    },
    accepts=("mesh", "surface", "pointcloud", "brep", "sketch", "flat", "asm", "toolpath"),
    cost="fast",
    stability="stable",
    keywords=("bounding box", "dimensions", "extent", "envelope", "fits in", "oriented box", "obb", "aabb"),
    validated_by=(
        "tests/ops/measure/test_bbox.py::test_box_aabb",
        "tests/ops/measure/test_bbox.py::test_rotated_box_obb_both_kernels",
        "tests/ops/measure/test_bbox.py::test_exact_curved_boxes",
        "tests/ops/measure/test_bbox.py::test_assembly_at_pose",
        "tests/ops/measure/test_bbox.py::test_brep_obb_invariant_under_rigid_motion",
    ),
    examples=[
        Example({"model": "fixture:box"}, expect={"size_mm[2]": (30.0, 1e-9), "max_mm[2]": (30.0, 1e-9)}),
        Example(
            {"model": "fixture:box:x_mm=20,y_mm=10,z_mm=5", "oriented": True},
            expect={"obb_size_mm[0]": (20.0, 1e-6), "obb_size_mm[2]": (5.0, 1e-6)},
        ),
    ],
)
def bbox(ctx: Ctx, model: ModelRef, oriented: bool = False, pose: Pose = {}) -> Result:  # noqa: B006 - read only
    """Axis-aligned bounding box of any model, and an oriented box (best over hull directions).

    Args:
        model: any geometric model (assemblies at the pose, sketches and flats in model space).
        oriented: also compute the oriented box (obb_*).
        pose: assembly joint values; home pose when empty.

    Notes:
        Axis-aligned boxes are exact (B-rep optimal boxes, mesh vertices, sketch arcs at their extremes). Oriented:
        the smallest box over the convex hull's face directions and principal axes (a rotated box gives its own
        sizes; not always the minimum-volume box); B-reps pick the axes on their tessellation, extents exact.
        Axes match x, y, z: an axis-aligned part gets the identity and obb_size_mm = size_mm.
    """
    import numpy as np

    from cad_for_ai.lib.measure import massprops, obb, topology

    m = ctx.load(model)
    topology.warn_units(ctx, m)
    tol = float(getattr(ctx.settings, "tess_tol_mm", 0.01))
    angle = float(getattr(ctx.settings, "tess_angle_deg", 2.0))
    method, accuracy = "exact_mesh", {"rel": 1e-9}
    if m.kind == "asm":
        placed = m.pose(dict(pose))
        boxes = [obb.model_aabb(m.part_model(n), placed[n]) for n in sorted(m.parts)]
        lo = np.min([b[0] for b in boxes], axis=0)
        hi = np.max([b[1] for b in boxes], axis=0)
        if any(m.part_model(n).kind == "brep" for n in sorted(m.parts)):
            method = "exact_brep"
    else:
        lo, hi, _exact = obb.model_aabb(m)
        if m.kind in ("brep", "mesh"):
            method, accuracy = massprops.accuracy_of(m)
        else:
            method = {"sketch": "analytic", "flat": "analytic", "toolpath": "toolpath"}.get(m.kind, "exact_mesh")
    data = {"min_mm": lo.tolist(), "max_mm": hi.tolist(), "size_mm": (hi - lo).tolist()}
    if oriented:
        if m.kind == "brep":
            c, axes, sizes, chord = obb.brep_obb(m, tol_mm=tol, angle_deg=angle)
            # the extents are exact along the axes, which are chosen on the tessellation (within its chord)
            accuracy = {**accuracy, "obb_size_mm": float(chord), "obb_center_mm": float(chord)}
        else:
            if m.kind == "asm":
                placed = m.pose(dict(pose))
                pts = np.vstack(
                    [obb.model_points(m.part_model(n), placed[n], tol_mm=tol, angle_deg=angle) for n in sorted(m.parts)]
                )
                if method == "exact_brep":
                    method, accuracy = "tess", {"rel": 1e-9, "obb_size_mm": tol, "obb_center_mm": tol}
            else:
                pts = obb.model_points(m, tol_mm=tol, angle_deg=angle)
                if m.kind in ("sketch", "flat"):
                    accuracy = {"rel": 1e-9, "obb_size_mm": 1e-4, "obb_center_mm": 1e-4}
            c, axes, sizes = obb.obb_points(pts)
        data.update(obb_center_mm=np.asarray(c).tolist(), obb_axes=np.asarray(axes).tolist())
        data["obb_size_mm"] = np.asarray(sizes).tolist()
    size = " x ".join(topology.fmt("size_mm", v) for v in data["size_mm"])
    text = f"box {size} mm"
    if oriented:
        text += ", oriented " + " x ".join(topology.fmt("obb_size_mm", v) for v in data["obb_size_mm"]) + " mm"
    return Result(data=data, method=method, accuracy=accuracy, summary=text)
