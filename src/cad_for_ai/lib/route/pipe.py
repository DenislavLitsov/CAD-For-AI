"""A three-dimensional circular route with tangent bends and optional bore."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.names import NameTable


def _rotate(v, k, angle):
    return math.cos(angle) * v + math.sin(angle) * np.cross(k, v) + (1 - math.cos(angle)) * np.dot(k, v) * k


def _count(radius, angle, tolerance):
    step = min(math.pi / 12, 2 * math.acos(max(0.0, 1 - tolerance / radius)))
    if step <= 1e-10 or angle > step * 4096:
        raise CadError("E_TOO_LARGE", "curve sampling budget exceeded", "increase tol_mm", param="tol_mm")
    return max(1, math.ceil(angle / step))


def pipe(ctx: Ctx, points: list, od: float, radius: float, wall: float | None, tolerance: float) -> Result:
    if not 2 <= len(points) <= 512:
        raise CadError("E_PARAM_RANGE", "invalid number of waypoints", "give 2 to 512 points", param="points_mm")
    if wall is not None and not 0 < 2 * wall < od:
        raise CadError("E_PARAM_RANGE", "invalid pipe wall", "use wall_mm smaller than half od_mm", param="wall_mm")
    outer = od / 2
    pts = np.asarray(points, float)
    delta = np.diff(pts, axis=0)
    spans = np.linalg.norm(delta, axis=1)
    if min(spans) < 1e-6 or np.max(abs(pts)) > 1.0e9:
        raise CadError("E_PARAM_RANGE", "invalid waypoint span", "remove repeated points and check dimensions")
    directions = delta / spans[:, None]
    angles = np.arccos(np.clip(np.sum(directions[1:] * directions[:-1], axis=1), -1, 1))
    angles[angles < 1e-7] = 0.0
    if np.any(angles > math.pi - 1e-5) or (np.any(angles) and radius <= outer):
        raise CadError(
            "E_PARAM_RANGE", "invalid return bend", "avoid reversals and use bend_r_mm greater than half od_mm"
        )
    trim = np.r_[0.0, radius * np.tan(angles / 2), 0.0]
    runs = spans - trim[1:] - trim[:-1]
    if min(runs) < -1e-7:
        raise CadError(
            "E_PARAM_RANGE",
            f"bend tangencies overlap on segment {int(runs.argmin())}",
            "move the corners farther apart or decrease bend_r_mm",
            param="points_mm",
        )
    segments = 4 * _count(outer, math.pi / 2, tolerance / 2)
    steps = [_count(radius + outer, a, tolerance / 2) if a else 0 for a in angles]
    rows = len(pts) + sum(steps)
    if rows * segments * (4 if wall else 2) > min(ctx.settings.max_tris, 500000):
        raise CadError("E_TOO_LARGE", "too many triangles in this route", "increase tol_mm or split the route")
    samples = []
    first = directions[0]
    radial = np.cross(first, np.eye(3)[np.argmin(abs(first))])
    radial /= np.linalg.norm(radial)
    samples.append((pts[0], first, radial))
    bends = []
    for i, angle in enumerate(angles, 1):
        if not angle:
            continue
        tangent = directions[i - 1]
        axis = np.cross(tangent, directions[i])
        axis /= np.linalg.norm(axis)
        inward = np.cross(axis, tangent)
        start = pts[i] - trim[i] * tangent
        center = start + radius * inward
        if np.linalg.norm(start - samples[-1][0]) > 1e-8:
            samples.append((start, tangent, radial))
        k = steps[i - 1]
        for j in range(1, k + 1):
            turn = angle * j / k
            p = center + radius * (math.sin(turn) * tangent - math.cos(turn) * inward)
            samples.append((p, _rotate(tangent, axis, turn), _rotate(radial, axis, turn)))
        radial = samples[-1][2]
        bends.append([i, math.degrees(angle), float(trim[i]), float(radius * angle), center.tolist()])
    if np.linalg.norm(pts[-1] - samples[-1][0]) > 1e-8:
        samples.append((pts[-1], directions[-1], radial))
    length = float(runs.sum() + radius * angles.sum())
    centers, tangents, x = np.asarray(samples).transpose(1, 0, 2)
    y = np.cross(tangents, x)
    theta = np.arange(segments) * math.tau / segments
    radial = x[:, None, :] * np.cos(theta)[None, :, None] + y[:, None, :] * np.sin(theta)[None, :, None]
    points = (centers[:, None, :] + outer * radial).reshape(-1, 3)
    idx = np.arange(len(points)).reshape(-1, segments)
    other = np.roll(idx, -1, axis=1)
    a = idx[:-1].ravel()
    b = other[:-1].ravel()
    c = other[1:].ravel()
    d = idx[1:].ravel()
    outside = np.vstack((np.column_stack([a, b, c]), np.column_stack([a, c, d])))
    faces = [outside]
    labels = [np.ones(len(outside), int)]
    n = len(points)
    if wall is not None:
        inner = (centers[:, None, :] + (outer - wall) * radial).reshape(-1, 3)
        points = np.vstack([points, inner])
        faces.append(outside[:, ::-1] + n)
        labels.append(np.full(len(outside), 2))
    else:
        points = np.vstack((points, centers[[0, -1]]))
    for j, row in enumerate((0, -1)):
        a, b = idx[row], other[row]
        if wall is None:
            cap = np.column_stack([a, b, np.full(segments, n + j)])
        else:
            cap = np.vstack((np.column_stack([a, b, b + n]), np.column_stack([a, b + n, a + n])))
        faces.append(cap[:, ::-1] if j == 0 else cap)
        labels.append(np.full(len(cap), 3 + j))
    names = NameTable({1: f"{ctx.feature}.outside", 3: f"{ctx.feature}.start", 4: f"{ctx.feature}.end"})
    if wall:
        names.add(f"{ctx.feature}.inside", [2])
    mesh = MeshModel.from_arrays(points, np.vstack(faces), np.concatenate(labels), names, feature=ctx.feature)
    checked = ctx.call("check.solid", model=mesh)
    if not checked.data["valid"] or checked.data["self_intersections"] or mesh.bodies() != 1:
        raise CadError("E_GEOM_OP_FAILED", "pipe crosses itself", "move nonadjacent legs farther apart")
    data = {
        "length_mm": length,
        "bends": len(bends),
        "min_bend_ratio": radius / od if bends else None,
        "volume_mm3": mesh.volume_mm3(),
        "straight_mm": float(runs.sum()),
        "arcs": {"cols": ["corner", "angle_deg", "setback_mm", "length_mm", "center_mm"], "rows": bends},
    }
    return Result(
        models={"out": mesh},
        data=data,
        method="tess",
        accuracy={"abs_mm": tolerance, "length_mm": 1e-7},
        checks=[replace(check) for check in checked.checks],
        verdict=checked.verdict,
        summary=f"{str(checked.verdict).upper()} length {length:.6g} mm, {len(bends)} bend{'s'[: len(bends) != 1]}",
    )
