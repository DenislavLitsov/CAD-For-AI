"""Align one pair of entities in the assembly home frame."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.refs import parse_entity_ref, split_model
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import Angle, AsmIn, EntitySel, Length

if TYPE_CHECKING:
    import numpy as np

    from cad_for_ai.kernel.asm import AsmModel


@dataclass(frozen=True)
class _Frame:
    part: str
    kind: str
    at: np.ndarray
    direction: np.ndarray | None = None
    fit: float = 0


def _frame(ctx: Ctx, asm: AsmModel, ref: str, param: str) -> _Frame:
    import numpy as np

    from cad_for_ai.kernel.select import entity_at

    parsed = parse_entity_ref(ref)
    part = parsed.qual
    if not part:
        raise CadError("E_REF_SYNTAX", f"{ref!r} has no part", "use part/face, e.g. lid/lid.bottom", param=param)
    model, path, _ = split_model(ref)
    if model is not None and ctx.load(model, "asm").version_hash() != asm.version_hash():
        raise CadError("E_PARAM_CONFLICT", f"{model} differs from asm", "select both entities on asm", param=param)
    try:
        sel = ctx.entities(path, model=asm, one=True)
        if sel.kind == "plane" and parsed.selector.text.startswith("plane("):
            return _Frame(part, "plane", np.array(sel.geometry["origin_mm"]), np.array(sel.geometry["normal"]))
        if sel.kind == "edge":
            sel = ctx.entities(f"{part}/axis({parsed.selector.text})", model=asm, one=True)
        if sel.kind == "axis":
            return _Frame(part, "axis", np.array(sel.geometry["point_mm"]), np.array(sel.geometry["dir"]))
        if sel.kind in ("face", "vertex"):
            m = sel.frame
            r, t = m[:3, :3], m[:3, 3]
            if sel.kind == "vertex":
                return _Frame(part, "point", r @ entity_at(sel.model, "vertex", sel.ids[0]) + t)
            face = sel.model.face_props(sel.ids[0])
            fit = face.fit_rms_mm or 0
            if face.normal is not None and face.type == "plane":
                return _Frame(part, "plane", r @ face.centroid_mm + t, r @ face.normal, fit)
            if face.axis is not None and face.axis_point_mm is not None:
                return _Frame(part, "axis", r @ face.axis_point_mm + t, r @ face.axis, fit)
    except CadError as err:
        err.param = param
        raise
    raise CadError(
        "E_PARAM_TYPE",
        f"{ref!r} has no mating frame",
        "select a planar face, cylinder, line, circle, axis or vertex",
        param=param,
    )


def _turn(source: np.ndarray, target: np.ndarray, radians: float = 0) -> np.ndarray:
    """Shortest rotation toward target, stopping radians short. A stable perpendicular resolves ties."""
    import numpy as np

    axis = np.cross(source, target)
    sine = float(np.linalg.norm(axis))
    theta = math.atan2(sine, float(source @ target)) - radians
    if sine < 1e-12:
        axis = np.cross(source, np.eye(3)[np.argmin(np.abs(source))])
    x, y, z = axis / np.linalg.norm(axis)
    skew = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + math.sin(theta) * skew + (1 - math.cos(theta)) * (skew @ skew)


def _solve(fixed: _Frame, moving: _Frame, kind: str, gap: float, angle: float) -> tuple[np.ndarray, float, int]:
    import numpy as np

    if fixed.kind != moving.kind or (fixed.kind == "point" and kind != "coincident"):
        raise CadError(
            "E_PARAM_TYPE",
            f"{kind} cannot mate {fixed.kind} to {moving.kind}",
            "use two planes, two axes, or two vertices for coincidence",
            param="b",
        )
    rot = np.eye(3)
    shift = np.zeros(3)
    delta = fixed.at - moving.at
    if fixed.kind == "point":
        shift = delta
        dof = 3
    else:
        n, v = fixed.direction, moving.direction
        if kind == "concentric" and fixed.kind != "axis" or kind == "distance" and fixed.kind != "plane":
            raise CadError(
                "E_PARAM_TYPE",
                f"{kind} does not apply to {fixed.kind}s",
                "use concentric for axes or distance for planes",
                param="kind",
            )
        if kind in ("parallel", "concentric") or (kind == "coincident" and fixed.kind == "axis"):
            rot = _turn(v, n if n @ v >= 0 else -n)
            dof = 4
            if kind != "parallel":
                shift = delta - n * (n @ delta)
                dof = 2
        elif kind == "angle":
            if fixed.kind == "axis" and angle > 90:
                raise CadError("E_PARAM_RANGE", "axis angles are unsigned", "use 0..90 deg", param="value_deg")
            rot = _turn(v, -n if fixed.kind == "axis" and n @ v < 0 else n, math.radians(angle))
            dof = 4 if angle in (0, 180) else 5
        else:
            rot = _turn(v, -n)
            shift = n * (n @ delta + gap)
            dof = 3
    motion = np.eye(4)
    motion[:3, :3] = rot
    motion[:3, 3] = moving.at + shift - rot @ moving.at
    diff = rot @ moving.at + motion[:3, 3] - fixed.at
    if kind in ("parallel", "angle"):
        residual = 0.0
    elif fixed.kind == "point":
        residual = np.linalg.norm(diff)
    elif fixed.kind == "axis":
        residual = np.linalg.norm(np.cross(diff, fixed.direction))
    else:
        residual = abs(diff @ fixed.direction - gap)
    return motion, float(residual), dof


@op(
    "asm.mate",
    version="1.0.0",
    accepts=("asm",),
    produces="asm",
    returns={
        "moved": Metric("str", "repositioned part", priority=0),
        "residual_mm": Metric("mm", "linear mismatch after placement", priority=0),
        "remaining_dof": Metric("count", "degrees of freedom left by this mate alone"),
    },
    stability="stable",
    errors=("E_REF_SYNTAX", "E_PARAM_RANGE", "E_PARAM_MISSING", "E_PARAM_TYPE", "E_PARAM_CONFLICT", "E_REF_NOT_FOUND"),
    keywords=("assembly mate", "align parts", "coincident planes", "concentric shaft", "position faces"),
    validated_by=(
        "tests/ops/asm/test_mate.py::test_distance_and_motion",
        "tests/ops/asm/test_mate.py::test_concentric",
    ),
    examples=[
        Example(
            {
                "asm": "fixture:asm_hinge",
                "a": "base/base.top",
                "b": "lid/lid.bottom",
                "kind": "distance",
                "value_mm": 2,
            },
            expect={"residual_mm": (0, 1e-9), "remaining_dof": (3, 0)},
        )
    ],
)
def mate(
    ctx: Ctx,
    asm: AsmIn,
    a: EntitySel,
    b: EntitySel,
    kind: Literal["coincident", "concentric", "parallel", "distance", "angle"],
    value_mm: Length | None = None,
    value_deg: Angle | None = None,
    move: str | None = None,
) -> Result:
    """Align two part features once at home. Return a new assembly.

    Args:
        asm: assembly of solid parts.
        a: part/face or asm::part/selector.
        b: another part's plane, axis or vertex.
        kind: coincident planes face each other. Concentric axes keep axial position.
        value_mm: distance only, along the fixed face's outward normal.
        value_deg: angle only, between normals (0..180) or axes (0..90).
        move: instance to reposition, default b's part.

    Notes:
        Existing joints stay movable. No persistent constraint is added.
    """
    from cad_for_ai.lib.kin.tree import rebase

    for name, val, required in (("value_mm", value_mm, "distance"), ("value_deg", value_deg, "angle")):
        if val is None and kind == required:
            raise CadError("E_PARAM_MISSING", f"{kind} needs {name}", f"pass {name}", param=name)
        if val is not None and kind != required:
            raise CadError("E_PARAM_CONFLICT", f"{name} only applies to {required}", f"drop {name}", param=name)
    if value_deg is not None and not 0 <= value_deg <= 180:
        raise CadError("E_PARAM_RANGE", "angle outside 0..180 deg", "pass the angle between normals", param="value_deg")
    model = ctx.load(asm, "asm")
    fixed, moving = _frame(ctx, model, a, "a"), _frame(ctx, model, b, "b")
    if fixed.part == moving.part:
        raise CadError("E_PARAM_CONFLICT", "both features belong to one part", "select a second part", param="b")
    if move == fixed.part:
        fixed, moving = moving, fixed
    if move is not None and move != moving.part:
        raise CadError(
            "E_PARAM_RANGE",
            f"cannot move {move!r}",
            "name a selected part",
            param="move",
            allowed=[fixed.part, moving.part],
        )
    motion, residual, dof = _solve(fixed, moving, kind, value_mm or 0, value_deg or 0)
    placed = model.pose({})
    placed[moving.part] = motion @ placed[moving.part]
    out = rebase(model, placed, model.joint_values())
    return Result(
        data={"moved": moving.part, "residual_mm": residual, "remaining_dof": dof},
        models={"out": out},
        summary=f"{moving.part} placed by {kind} mate, {dof} freedoms left",
        method="analytic",
        accuracy={"abs_mm": max(1e-9, fixed.fit, moving.fit), "abs_deg": 1e-9},
    )
