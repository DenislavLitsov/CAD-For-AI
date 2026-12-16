"""part.hole: drill simple, counterbored, countersunk or tapped holes into a planar face (section 8.4)."""

from __future__ import annotations

import math
from typing import Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, BrepIn, OneFace, Point2, Point3, PosLength
from cad_for_ai.lib.part import failures

for _code in ("W_PART_HOLE_BREAKOUT", "W_PART_COINCIDENT"):
    register_error(_code, **failures.WARNINGS[_code])

_SPEC_KIND = {"simple": "clearance", "cbore": "cbore", "csk": "csk", "tapped": "tap"}


@op(
    "part.hole",
    version="1.0.0",
    returns={
        "holes": Metric("count", "holes drilled", priority=0),
        "diameter_mm": Metric("mm", "drill diameter (tap drill for tapped holes)", priority=0),
        "volume_removed_mm3": Metric("mm3", "material removed"),
    },
    produces="brep",
    requires=("brep",),
    cost="fast",
    stability="stable",
    errors=(
        "E_PARAM_TYPE",
        "E_PARAM_RANGE",
        "E_PARAM_MISSING",
        "E_PARAM_CONFLICT",
        "E_GEOM_OP_FAILED",
        "E_GEOM_EMPTY",
        "W_PART_HOLE_BREAKOUT",
        "W_PART_COINCIDENT",
    ),
    exclusive=[("diameter_mm", "spec")],
    keywords=(
        "drill",
        "bore",
        "through hole",
        "spacer bore",
        "counterbore",
        "countersink",
        "tapped",
        "clearance hole",
        "screw hole",
    ),
    validated_by=(
        "tests/ops/part/test_hole.py::test_blind_flat_hole_removes_the_cylinder",
        "tests/ops/part/test_hole.py::test_face_frame_on_a_side_face",
        "tests/ops/part/test_hole.py::test_through_hole_names_and_a_second_hole",
        "tests/ops/part/test_hole.py::test_spec_takes_the_diameter_from_std_hole_spec",
        "tests/ops/part/test_hole.py::test_counterbore_countersink_and_tapped_volumes",
        "tests/ops/part/test_hole.py::test_curved_face_and_outside_position_are_rejected",
        "tests/ops/part/test_hole.py::test_unused_sizes_breakouts_and_repeats",
    ),
    examples=[
        Example(
            {
                "model": "fixture:box:kernel=brep",
                "face": "box.side[+x]",
                "at_mm": [[0, 0]],
                "diameter_mm": 5,
                "depth_mm": 10,
            },
            expect={"volume_removed_mm3": (196.349541, 1e-3)},
        )
    ],
)
def hole(
    ctx: Ctx,
    model: BrepIn,
    face: OneFace,
    at_mm: list[Point2 | Point3],
    diameter_mm: PosLength | None = None,
    spec: str | None = None,
    kind: Literal["simple", "cbore", "csk", "tapped"] = "simple",
    fit: Literal["fine", "medium", "coarse"] = "medium",
    depth_mm: PosLength | None = None,
    cbore_d_mm: PosLength | None = None,
    cbore_depth_mm: PosLength | None = None,
    csk_d_mm: PosLength | None = None,
    csk_angle_deg: Angle = 90,
) -> Result:
    """Drill holes into a planar face at face-frame positions, by diameter or by screw size.

    Args:
        model: the solid.
        face: a planar face.
        at_mm: [x, y] in the face frame, or [x, y, z].
        diameter_mm: drill diameter.
        spec: screw size (M6): std.hole_spec.
        kind: tapped drills the tap drill.
        fit: spec clearance (ISO 273).
        depth_mm: none: through.
        cbore_d_mm: kind=cbore.
        cbore_depth_mm: kind=cbore.
        csk_d_mm: kind=csk.
        csk_angle_deg: included angle.

    Notes:
        Frame: global X, Y on faces parallel to XY, else y up the slope. Roles wall[i] floor[i] tip[i]
        cbore_wall[i] cbore_floor[i] csk[i]. Warns when a hole breaks out of the face.
    """
    from cad_for_ai.kernel.drill import TIP_ANGLE_DEG
    from cad_for_ai.lib.part import features
    from cad_for_ai.lib.part.frame import place_points

    base = features.load_brep(ctx, model)
    sel = features.selected(ctx, face, base, "face", "face", one=True)
    fid = sel.ids[0]
    frame = features.hole_frame(base, fid)
    if not at_mm:
        raise CadError("E_PARAM_MISSING", "at_mm lists no position", "pass at least one [x, y]", param="at_mm")
    points = place_points(frame, at_mm)
    for name, value, kinds in (
        ("cbore_d_mm", cbore_d_mm, ("cbore",)),
        ("cbore_depth_mm", cbore_depth_mm, ("cbore",)),
        ("csk_d_mm", csk_d_mm, ("csk",)),
        ("csk_angle_deg", None if float(csk_angle_deg) == 90.0 else csk_angle_deg, ("csk",)),
    ):
        if value is not None and kind not in kinds:
            raise CadError(
                "E_PARAM_CONFLICT",
                f"kind={kind} does not use {name}",
                f"drop {name}, or pass kind={kinds[0]}",
                param=name,
                retry={"kind": kinds[0]},
            )
    sizes = _sizes(ctx, spec, kind, fit, diameter_mm, cbore_d_mm, cbore_depth_mm, csk_d_mm, float(csk_angle_deg))
    _warn_positions(ctx, base, fid, points, sizes, kind)
    tools = features.hole_tools(
        base,
        fid,
        points,
        frame,
        diameter=sizes["diameter"],
        depth=None if depth_mm is None else float(depth_mm),
        kind=kind,
        cbore_d=sizes["cbore_d"],
        cbore_depth=sizes["cbore_depth"],
        csk_d=sizes["csk_d"],
        csk_angle_deg=sizes["csk_angle"],
        tip_angle_deg=TIP_ANGLE_DEG,
        feature=ctx.feature,
    )
    out = features.boolean(base, tools, "cut", feature=ctx.feature, ctx=ctx)
    removed = features.volume_of(base.shape) - features.volume_of(out.shape)
    data = {"holes": len(points), "diameter_mm": sizes["diameter"], "volume_removed_mm3": removed}
    return Result(data=data, models={"out": out}, method="exact_brep", accuracy=dict(features.ACCURACY))


def _sizes(
    ctx: Ctx,
    spec: str | None,
    kind: str,
    fit: str,
    diameter: float | None,
    cbore_d: float | None,
    cbore_depth: float | None,
    csk_d: float | None,
    csk_angle: float,
) -> dict[str, Any]:
    """Hole diameters: explicit values, else std.hole_spec(size=spec, kind=clearance|cbore|csk|tap, fit)."""
    got: dict[str, Any] = {}
    if spec is not None:
        res = ctx.call("std.hole_spec", size=spec, kind=_SPEC_KIND[kind], fit=fit)
        got = dict(res.data)
        key = "tap_drill_mm" if kind == "tapped" else "diameter_mm"
        diameter = got.get(key, got.get("diameter_mm"))
        if diameter is None:
            raise CadError(
                "E_PARAM_RANGE",
                f"std.hole_spec gives no {key} for {spec} ({kind})",
                "pass diameter_mm instead of spec",
                param="spec",
            )
    if diameter is None:
        raise CadError(
            "E_PARAM_MISSING",
            "a hole needs diameter_mm or spec",
            "pass diameter_mm (or spec, e.g. M6)",
            param="diameter_mm",
        )
    spec_angle = got.get("csk_angle_deg")
    return {
        "diameter": float(diameter),
        "cbore_d": cbore_d if cbore_d is not None else _num(got.get("cbore_d_mm")),
        "cbore_depth": cbore_depth if cbore_depth is not None else _num(got.get("cbore_depth_mm")),
        "csk_d": csk_d if csk_d is not None else _num(got.get("csk_d_mm")),
        "csk_angle": float(spec_angle) if spec_angle is not None and csk_angle == 90.0 else csk_angle,
    }


def _num(value: Any) -> float | None:
    return None if value is None else float(value)


def _warn_positions(ctx: Ctx, model: Any, face_id: int, points: Any, sizes: dict[str, Any], kind: str) -> None:
    """W_PART_HOLE_BREAKOUT for holes (with their counterbore or countersink) wider than twice their centre's
    distance to the face boundary; W_PART_COINCIDENT for repeated positions."""
    from cad_for_ai.lib.part import features

    radius = 0.5 * float(sizes["diameter"])
    if kind == "cbore" and sizes["cbore_d"] is not None:
        radius = max(radius, 0.5 * float(sizes["cbore_d"]))
    if kind == "csk" and sizes["csk_d"] is not None:
        radius = max(radius, 0.5 * float(sizes["csk_d"]))
    tol = 1e-6 * max(1.0, float(model.size_mm()))
    clear = features.hole_clearances(model, face_id, points)
    out = [i for i, c in enumerate(clear) if c < radius - tol]
    if out:
        i = out[0]
        ctx.warn(
            "W_PART_HOLE_BREAKOUT",
            f"hole at_mm[{i}] (radius {radius:g}) is {clear[i]:.4g} mm from the face boundary: it breaks out"
            + (f" (+{len(out) - 1} more)" if len(out) > 1 else ""),
            holes=out,
        )
    same = [(i, j) for i in range(len(points)) for j in range(i + 1, len(points)) if _dist(points[i], points[j]) <= tol]
    if same:
        i, j = same[0]
        ctx.warn("W_PART_COINCIDENT", f"at_mm[{i}] and at_mm[{j}] are the same position: one hole", pairs=same[:5])


def _dist(a: Any, b: Any) -> float:
    return math.dist([float(v) for v in a], [float(v) for v in b])
