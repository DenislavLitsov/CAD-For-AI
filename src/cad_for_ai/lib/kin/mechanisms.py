"""Compound joint creation, instantaneous twists and radial cam contact geometry."""

from __future__ import annotations

import math
import re
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.asm import Joint
from cad_for_ai.lib.kin.tree import free_joints

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.asm import AsmModel
    from cad_for_ai.kernel.mesh import MeshModel


def attach(
    model: AsmModel,
    name: str,
    kind: Literal["ball", "planar", "cylindrical"],
    parent: str,
    child: str,
    origin: Any,
    axis: Any,
) -> tuple[AsmModel, dict[str, Any]]:
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", name) or any(j.name == name for j in model.joints):
        raise CadError(
            "E_PARAM_RANGE", "invalid or duplicate joint name", "use a unique lowercase identifier", param="name"
        )
    for field, item in (("parent", parent), ("child", child)):
        if item not in model.parts:
            raise CadError(
                "E_REF_NOT_FOUND",
                f"unknown part {item!r}",
                "choose an assembly part",
                param=field,
                allowed=sorted(model.parts),
            )
    if any(link.child == child for link in model.joints):
        raise CadError(
            "E_PARAM_CONFLICT", f"{child} already has a parent", "choose a child with no incoming joint", param="child"
        )
    if parent == child:
        raise CadError(
            "E_PARAM_CONFLICT", "a joint cannot connect a part to itself", "use different part names", param="child"
        )
    joint = Joint(name, kind, parent, child, tuple(origin), tuple(axis))
    out = model.evolve(joints=(*model.joints, joint), provenance=None)
    rows = [[link.name, link.unit, list(link.axis)] for link in joint.coordinates()]
    return out, {"dof": len(rows), "coordinates": {"cols": ["key", "unit", "axis"], "rows": rows}}


def velocity(ctx: Ctx, model: AsmModel, driver: str, rate: str, part: str, point: Any) -> dict[str, Any]:
    """Sum the twists of every upstream joint, including linearly driven axes."""
    if part not in model.parts:
        raise CadError(
            "E_REF_NOT_FOUND",
            f"unknown part {part}",
            "choose an assembly part",
            param="part",
            allowed=sorted(model.parts),
        )
    free = free_joints(model)
    if driver not in free:
        raise CadError(
            "E_PARAM_RANGE",
            f"{driver} is not independent",
            "choose a free coordinate",
            param="joint",
            allowed=sorted(free),
        )
    if not re.search("[a-zA-Z°]", rate) or re.fullmatch(r"[+-]?[.\d]+[eE][+-]?\d+", rate.strip()):
        raise CadError("E_PARAM_TYPE", "joint rate needs units", "use 60 deg/s, 1 rpm or 10 mm/s", param="rate")
    units = "deg_s" if free[driver].unit == "deg" else "mm_s"
    rates = {driver: ctx.convert(rate, units, "rate")}
    coupled = {c.driven: c for c in model.couplings}

    def speed(name: str) -> float:
        if name not in rates:
            c = coupled.get(name)
            rates[name] = 0.0 if c is None else c.ratio * speed(c.driver)
        return rates[name]

    values = model.joint_values()
    home = model.pose({})
    incoming = {j.child: j for j in model.joints}
    v = np.zeros(3)
    while part in incoming:
        link = incoming[part]
        frame = home[link.parent] @ np.linalg.inv(model.placements[link.parent])
        for axis in link.coordinates():
            direction = frame[:3, :3] @ axis.axis
            qdot = speed(axis.name)
            if axis.kind == "revolute":
                origin = frame[:3, :3] @ axis.origin_mm + frame[:3, 3]
                v += math.radians(qdot) * np.cross(direction, np.asarray(point) - origin)
            elif axis.kind == "prismatic":
                v += qdot * direction
            if link.homes:
                frame = frame @ axis.motion(values[axis.name])
        part = link.parent
    if not np.isfinite(v).all():
        raise CadError("E_PARAM_RANGE", "non-finite velocity", "check coupling ratios and drive rate", param="rate")
    return {"speed_mm_s": float(np.linalg.norm(v)), "velocity_mm_s": v.tolist()}


def _contact(pts: np.ndarray, next_pts: np.ndarray, radius: float) -> tuple[float, float]:
    """Rightmost horizontal contact with an edge capsule, or the bare segment at zero radius.

    At tangency, the edge direction is perpendicular to the normal from
    the contact point to the roller centre. Clamp the contact to the segment
    to include vertex contacts, then keep the outermost available position.
    """
    x, y = pts.T
    x1, y1 = next_pts.T
    dx, dy = x1 - x, y1 - y
    length = np.hypot(dx, dy)
    valid = (np.minimum(y, y1) <= radius + 1e-10) & (np.maximum(y, y1) >= -radius - 1e-10) & (length > 1e-12)
    if not valid.any():
        raise CadError(
            "E_GEOM_EMPTY", "follower loses contact with the cam", "centre the cam on the rotation axis", param="cam"
        )
    horizontal = np.abs(dy) <= 1e-12
    height = radius * dx * np.sign(dy) / np.maximum(length, 1e-15)
    fraction = np.where(
        horizontal, (dx > 0).astype(float), np.clip((height - y) / np.where(horizontal, 1.0, dy), 0.0, 1.0)
    )
    lateral = y + fraction * dy
    reach = x + fraction * dx + np.sqrt(np.maximum(0, (radius - lateral) * (radius + lateral)))
    end = float(reach[valid].max())
    close = valid & (reach >= end - 1e-9)
    if radius > 0:
        sin_angle = np.abs(lateral[close]) / radius
    else:
        sin_angle = np.abs(dx[close]) / length[close]
    return end, math.degrees(math.asin(min(1.0, float(sin_angle.min()))))


def _regular_rim(loop: np.ndarray) -> tuple[np.ndarray, float] | None:
    """Recognise a complete, regularly tessellated circular outline, never an arbitrary arc."""
    if len(loop) < 32:
        return None
    center = loop.mean(axis=0)
    radii = np.linalg.norm(loop - center, axis=1)
    r = float(radii.mean())
    chord = 2 * r * math.sin(math.pi / len(loop))
    edges = np.linalg.norm(np.roll(loop, -1, axis=0) - loop, axis=1)
    tol = max(2e-8, r * 1e-8)
    if r <= tol or np.max(np.abs(radii - r)) > tol or np.max(np.abs(edges - chord)) > tol:
        return None
    return center, r


def cam_profile(
    ctx: Ctx, model: MeshModel, follower: str, axis: Any, steps: int, radius: float | None, fit_circle: bool
) -> dict[str, Any]:
    if not 4 <= steps <= 36_000:
        raise CadError("E_PARAM_RANGE", "invalid angular resolution", "use 4 to 36000 samples", param="steps")
    if radius is not None and follower != "roller":
        raise CadError(
            "E_PARAM_CONFLICT",
            "only rollers have roller_r_mm",
            "omit it for flat and knife followers",
            param="roller_r_mm",
        )
    r = 1.0 if radius is None and follower == "roller" else float(radius or 0)
    z = np.asarray(axis, dtype=float)
    z = z / np.linalg.norm(z)
    seed = np.array([1.0, 0.0, 0.0]) if abs(z[0]) < 0.99 else np.array([0.0, 1.0, 0.0])
    x = seed - z * (seed @ z)
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    projected = model.manifold.transform(np.column_stack([np.stack([x, y, z]), np.zeros(3)])).project()
    loops = [np.asarray(p) for p in projected.to_polygons() if len(p) >= 3]
    if not loops:
        raise CadError("E_GEOM_EMPTY", "cam projection is empty", "provide a solid cam")
    points = np.vstack(loops)
    rim = _regular_rim(loops[0]) if fit_circle and len(loops) == 1 else None
    if len(points) * steps > 50_000_000:
        raise CadError(
            "E_TOO_LARGE", "too many cam edge samples", "use fewer steps or a simpler profile", param="steps"
        )
    following = np.vstack([np.roll(p, -1, axis=0) for p in loops])
    rows = []
    for i in range(steps):
        if i % 64 == 0:
            ctx.check_cancel()
        theta = i * math.tau / steps
        c, s = math.cos(theta), math.sin(theta)
        if rim is not None:
            centre, cam_r = rim
            px = centre[0] * c - centre[1] * s
            py = centre[0] * s + centre[1] * c
            reach = cam_r + r
            lateral = 0.0 if follower == "flat" else abs(float(py))
            if lateral > reach:
                raise CadError(
                    "E_GEOM_EMPTY",
                    "follower loses contact with the rim",
                    "centre the cam on its rotation axis",
                    param="cam",
                )
            position = float(px) + math.sqrt((reach - lateral) * (reach + lateral))
            pressure = math.degrees(math.asin(lateral / reach))
        elif follower == "flat":
            position = float(np.max(points[:, 0] * c - points[:, 1] * s))
            pressure = 0.0
        else:
            rot = np.array([[c, s], [-s, c]])
            position, pressure = _contact(points @ rot, following @ rot, r)
        if position <= 0:
            raise CadError(
                "E_GEOM_EMPTY", "the radial follower loses positive contact", "move the cam over the axis", param="cam"
            )
        rows.append([i * 360.0 / steps, position, pressure])
    lowest = min(row[1] for row in rows)
    for row in rows:
        row[1] -= lowest
    return {
        "lift_max_mm": max(row[1] for row in rows),
        "lift": {"cols": ["angle_deg", "lift_mm", "pressure_angle_deg"], "rows": rows},
        "max_pressure_angle_deg": max(row[2] for row in rows),
        "roller_r_mm": r,
        "step_deg": 360.0 / steps,
        "profile_method": "regular_circle" if rim is not None else "projected_edges",
    }
