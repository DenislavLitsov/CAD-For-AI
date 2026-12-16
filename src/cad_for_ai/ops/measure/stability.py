"""measure.stability: does a part or assembly stand on a flat floor, and how far can it tilt (section 8.9)."""

from __future__ import annotations

import math

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import AsmIn, Density, Dir3, Pose, ProfileRef, SolidIn


@op(
    "measure.stability",
    version="1.0.0",
    returns={
        "stable": Metric("bool", "the centre of mass projects strictly inside the support polygon", priority=0),
        "tip_angle_deg": Metric("deg", "smallest tilt that tips it over (negative: already beyond)", priority=0),
        "tip_edge_mm": Metric("mm", "midpoint of the support edge it tips over", shape="vec3"),
        "com_mm": Metric("mm", "centre of mass", shape="vec3"),
        "com_height_mm": Metric("mm", "height of the centre of mass above the floor"),
        "support_area_mm2": Metric("mm2", "area of the support polygon (convex hull of the contact patch)"),
    },
    accepts=("brep", "mesh", "asm"),
    cost="fast",
    stability="stable",
    exclusive=[("material", "density_g_cm3")],
    keywords=("tip over", "topple", "stand", "balance", "centre of gravity", "center of mass", "footprint"),
    validated_by=(
        "tests/ops/measure/test_stability.py::test_box_on_its_base",
        "tests/ops/measure/test_stability.py::test_overhanging_arm_falls",
        "tests/ops/measure/test_stability.py::test_up_direction_and_brep",
        "tests/ops/measure/test_stability.py::test_assembly_materials_shift_the_com",
        "tests/ops/measure/test_stability.py::test_curved_contacts_are_points_and_lines",
        "tests/ops/measure/test_stability.py::test_brep_contacts_are_exact",
    ),
    examples=[
        Example(
            {"model": "fixture:box:x_mm=20,y_mm=20,z_mm=30"},
            expect={"tip_angle_deg": (33.690068, 1e-5), "stable": (True, 0)},
        ),
    ],
)
def stability(
    ctx: Ctx,
    model: SolidIn | AsmIn,
    up: Dir3 = "+z",
    pose: Pose = {},  # noqa: B006 - the design signature; never mutated
    material: ProfileRef | None = None,
    density_g_cm3: Density | None = None,
) -> Result:
    """Whether a part or assembly stands on a flat floor, and the tilt that tips it over.

    Args:
        model: a B-rep, a mesh or an assembly (parts at the pose).
        up: upward normal of the floor.
        pose: assembly joint values; home pose when empty.
        material: material profile (assembly parts without their own).
        density_g_cm3: density instead of a material.

    Notes:
        Support: hull of the contacts within 0.01 mm of the floor (B-reps: flat faces and exact lowest points; a
        sphere is a point: not stable, angle 0). tip_angle_deg = atan(COM to nearest support edge / COM height),
        negative once it tips.
    """
    import numpy as np

    from cad_for_ai.lib.measure import distance, massprops, obb, topology
    from cad_for_ai.lib.measure.stability import CONTACT_TOL_MM
    from cad_for_ai.lib.measure.stability import brep_support as stand_support
    from cad_for_ai.lib.measure.stability import stability as stand

    m = ctx.load(model)
    topology.warn_units(ctx, m)
    up_v = distance.as_direction(up, "up")
    resolve = massprops.density_resolver(ctx, material, density_g_cm3, required=False)
    parts = massprops.parts_of(m, pose, resolve)
    combined = massprops.combine([(p.props, p.density_g_cm3) for p in parts])
    tol = float(getattr(ctx.settings, "tess_tol_mm", 0.01))
    angle = float(getattr(ctx.settings, "tess_angle_deg", 2.0))
    models = [m.part_model(n) for n in sorted(m.parts)] if m.kind == "asm" else [m]
    if m.kind == "asm":
        placed = m.pose(dict(pose))
        frames = [np.asarray(placed[n], dtype=float) for n in sorted(m.parts)]
    else:
        frames = [None]
    chunks, flags = [], []
    chord = 0.0
    for x, f in zip(models, frames):
        if x.kind == "brep":
            rot = np.eye(3) if f is None else f[:3, :3]
            pts_x, strict_x, chord_x = stand_support(x, rot.T @ up_v, tol_mm=tol, angle_deg=angle)
            chord = max(chord, chord_x)
            if f is not None:
                pts_x = pts_x @ f[:3, :3].T + f[:3, 3]
        else:
            pts_x = obb.model_points(x, f, tol_mm=tol, angle_deg=angle)
            strict_x = np.zeros(len(pts_x), dtype=bool)
        chunks.append(pts_x)
        flags.append(strict_x)
    pts = np.vstack(chunks)
    method, accuracy = massprops._merge_methods([massprops.accuracy_of(x) for x in models])
    s = stand(combined.com_mm, pts, up_v, CONTACT_TOL_MM, np.concatenate(flags))
    if chord > 0:  # flat-face outlines are inscribed polygons at the chord tolerance (curved minima are exact)
        tilt = math.degrees(math.atan2(chord, max(s.com_height_mm, chord)))
        accuracy = {
            **accuracy,
            "abs_mm": max(float(accuracy.get("abs_mm", 0.0)), chord),
            "abs_deg": max(float(accuracy.get("abs_deg", 0.0)), tilt),
            "abs_mm2": max(float(accuracy.get("abs_mm2", 0.0)), chord * s.support_perimeter_mm),
        }
    data = {
        "stable": s.stable,
        "tip_angle_deg": s.tip_angle_deg,
        "tip_edge_mm": s.tip_edge_mm.tolist(),
        "com_mm": combined.com_mm.tolist(),
        "com_height_mm": s.com_height_mm,
        "support_area_mm2": s.support_area_mm2,
    }
    word = "stable" if s.stable else "NOT stable"
    text = (
        f"{word}: tips at {topology.fmt('tip_angle_deg', s.tip_angle_deg)} deg over "
        f"{topology.fmt('tip_edge_mm', data['tip_edge_mm'])} mm, CoM height "
        f"{topology.fmt('com_height_mm', s.com_height_mm)} mm"
    )
    return Result(data=data, method=method, accuracy=accuracy, summary=text)
