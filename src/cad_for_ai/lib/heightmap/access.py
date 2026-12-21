"""Directional tool visibility and sampled lathe profiles."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.lib.heightmap import cnc
from cad_for_ai.lib.heightmap import visibility as vis


def cnc5(ctx: Ctx, ref: Any, machine: str, tilt: float, step: float) -> Result:
    if not 0 <= tilt <= 90 or not 5 <= step <= 90:
        raise CadError(
            "E_PARAM_RANGE", "invalid spindle angles", "use tilt_max_deg from 0 to 90 and step_deg from 5 to 90"
        )
    profile = ctx.profile(machine)
    if profile.kind != "machine" or profile.get("process") != "mill" or profile.get("axes", 0) < 5:
        raise CadError(
            "E_PROFILE_INVALID",
            "a five-axis milling profile is required",
            "use machine:cnc_5axis_generic",
            param="machine",
        )
    tools = []
    for name in profile.get("tools", []):
        tool = ctx.profile(name)
        if tool.kind == "tool" and tool.get("type") in cnc.MILLING_TYPES:
            tools.append(tool)
    if not tools:
        raise CadError("E_PROFILE_INVALID", "no milling tools", "list milling cutters in the machine profile")
    mesh = ctx.load(ref, "mesh")
    # Start straight down, then the limiting tilt and successively smaller rings.
    # Include the cardinal directions on every ring.
    angles = [(0.0, 0.0)]
    for alpha in np.arange(tilt, 0.0, -step):
        n = 4 * math.ceil(90 / step * math.sin(math.radians(alpha)))
        angles.extend((float(alpha), 360 * i / n) for i in range(n))
    samples = vis.surface_points(mesh, max_samples=cnc.MAX_ACCESS_SAMPLES)
    if not len(samples):
        raise CadError("E_GEOM_EMPTY", "no surface samples", "check the solid")
    remaining = ~cnc.stock_mask(mesh, samples)
    initial = float(samples.area[remaining].sum())
    table = []
    tested = 0
    for i, (a, b) in enumerate(angles):
        if not remaining.any():
            break
        tested += 1
        ctx.progress(i / len(angles), f"checking direction {i + 1}/{len(angles)}")
        tilt_r, turn = math.radians(a), math.radians(b)
        s = math.sin(tilt_r)
        direction = np.array([s * math.cos(turn), s * math.sin(turn), -math.cos(tilt_r)])
        hit = vis.reached(mesh, samples, direction, parallel="test", mask=remaining)
        gained = float(samples.area[hit].sum())
        remaining &= ~hit
        if gained > 0 or i == 0:
            table.append([a, b, gained])
    inaccessible = float(samples.area[remaining].sum())
    uncertainty = vis.boundary_area(samples, remaining)
    findings = []
    if remaining.any():
        ids = np.flatnonzero(remaining)
        worst = int(ids[np.argmax(samples.area[ids])])
        findings.append(
            Finding(
                "CNC5_ACCESS",
                "fail",
                at=tuple(samples.pts[worst]),
                ref=mesh.names.name(samples.labels[worst]),
                size=inaccessible,
                value=inaccessible,
                limit=0.0,
                unit="mm2",
                hint="Review this face with finer angles or change the setup.",
            )
        )
    data = {
        "machine": machine,
        "samples": len(samples),
        "directions": tested,
        "inaccessible_area_mm2": inaccessible,
        "machined_area_mm2": initial,
        "boundary_area_mm2": uncertainty,
        "tool_d_min_mm": min(float(tool["d_mm"]) for tool in tools),
        "setups": {"cols": ["tilt_deg", "azimuth_deg", "newly_reached_mm2"], "rows": table},
    }
    return Result(
        data=data,
        checks=[Check("cnc5.inaccessible_area_mm2", inaccessible, 0.0, "<=", "mm2", tol=0.0)],
        findings=findings,
        method="sampled",
        accuracy={"abs_mm2": uncertainty},
        summary=f"{inaccessible:.6g} mm2 inaccessible, {data['directions']} sampled tool directions",
    )


def _radial_access(mesh, axis, origin):
    samples = vis.surface_points(mesh, max_samples=60000)
    p = samples.pts - origin
    ray = p - np.outer(p @ axis, axis)
    radius = np.linalg.norm(ray, axis=1)
    ray /= np.maximum(radius, 1e-12)[:, None]
    facing = np.sum(ray * samples.normals, axis=1)
    shadow = facing < -1e-6
    ids = np.flatnonzero(~shadow & (radius > 1e-8))
    if len(ids):
        hits = mesh.ray_hits(
            samples.pts[ids] + samples.normals[ids] * vis.EPS_MM, ray[ids], 2 * math.dist(*mesh.bbox()) + 1
        )
        shadow[ids[hits.ray[hits.distance_mm > vis.EPS_MM]]] = True
    return float(samples.area[shadow].sum()), samples.pts[shadow][0] if shadow.any() else None


def turning(ctx: Ctx, ref: Any, direction: Any, origin: Any, tol: float) -> Result:
    mesh = ctx.load(ref, "mesh")
    axis = vis.direction(direction)
    base = np.array(origin, float)
    x = np.eye(3)[np.argmin(abs(axis))]
    y = np.cross(axis, x)
    y /= np.linalg.norm(y)
    rot = np.vstack([np.cross(y, axis), y, axis])
    shape = mesh.manifold.transform(np.column_stack([rot, -rot @ base]))
    vertices = (mesh.arrays()[0] - base) @ rot.T
    diameter = 2 * float(np.linalg.norm(vertices[:, :2], axis=1).max())
    levels = np.unique(vertices[:, 2].round(9))
    if len(levels) < 2:
        raise CadError("E_GEOM_EMPTY", "no axial extent", "select a solid with length along the axis")
    zones = np.column_stack([levels[:-1], levels[1:]])
    subsampled = len(zones) > 256
    if subsampled:
        ctx.warn("W_LOW_RESOLUTION", "more than 256 different axial intervals. Narrow cuts could be missed")
        zones = zones[np.linspace(0, len(zones) - 1, 256, dtype=int)]
    rows = []
    worst = -1.0
    at = None
    for i, (low, high) in enumerate(zones):
        if i % 10 == 0:
            ctx.progress(i / len(zones), f"testing profile band {i + 1}/{len(zones)}")
        if high - low <= 1e-8:
            continue
        z = (low + high) / 2
        rings = shape.slice(z).simplify(1e-8).to_polygons()
        for points in rings:
            if len(points) < 3:
                continue
            radii = np.linalg.norm(points, axis=1)
            starts = points
            delta = np.roll(points, -1, axis=0) - points
            fraction = np.clip(-np.sum(starts * delta, axis=1) / np.maximum(1e-20, np.sum(delta * delta, axis=1)), 0, 1)
            nearest = starts + delta * fraction[:, None]
            inner = np.linalg.norm(nearest, axis=1)
            peak = float(radii.max())
            deviation = peak - float(inner.min())
            rows.append([float(z), peak, float(inner.min()), deviation])
            if deviation > worst:
                worst = deviation
                u, v = nearest[inner.argmin()]
                at = tuple((base + rot.T @ np.array([u, v, z])).tolist())
    if not rows:
        raise CadError("E_GEOM_EMPTY", "no solid cross sections found", "use a closed solid")
    area, point = _radial_access(mesh, axis, base)
    checks = [
        Check("turning.radial_error_mm", worst, tol, "<=", "mm", tol=1e-8, at=at),
        Check("turning.undercut_area_mm2", area, 0.0, "<=", "mm2", sev="warn", tol=0.0),
    ]
    findings = []
    if worst > tol:
        findings.append(
            Finding(
                "TURNING_PROFILE",
                "fail",
                at=at,
                size=worst,
                value=worst,
                limit=tol,
                unit="mm",
                hint="Check the axis centre, radial variation and mesh chord tolerance.",
            )
        )
    if point is not None:
        findings.append(
            Finding(
                "TURNING_UNDERCUT",
                "warn",
                at=tuple(point),
                size=area,
                value=area,
                limit=0.0,
                unit="mm2",
                hint="Review internal bores or surfaces requiring another tool approach.",
            )
        )
    data = {
        "turnable": worst <= tol,
        "max_d_mm": diameter,
        "undercut_area_mm2": area,
        "radial_error_mm": worst,
        "profile": {"cols": ["axis_mm", "outer_r_mm", "inner_r_mm", "error_mm"], "rows": rows},
        "sampled_bands": len(zones),
        "axis_origin_mm": base.tolist(),
        "axis": axis.tolist(),
    }
    return Result(
        data=data,
        checks=checks,
        findings=findings,
        method="sampled",
        accuracy={"abs_mm": 1e-6},
        summary=f"stock diameter {diameter:.6g} mm, max radial variation {worst:.5g} mm, {area:.5g} mm2 radial undercut",
    )
