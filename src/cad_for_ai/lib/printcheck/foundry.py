"""Casting section modulus indicators and metal powder-bed checks: supports, walls and trapped powder."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Check, Finding, Result
from cad_for_ai.kernel.guards import below
from cad_for_ai.kernel.layers import LayerPlan
from cad_for_ai.lib.printcheck import fdm, sls
from cad_for_ai.lib.printcheck.cluster import LabelNamer, length_check, surface_samples
from cad_for_ai.lib.printcheck.envelope import build_volume, cavity_review, positive_dimensions, powder_findings


def _wall_data(ctx, mesh, limit, process, key):
    v, coarse = sls.choose_voxel(mesh, limit)
    if coarse:
        ctx.warn("W_LOW_RESOLUTION", f"{process} wall grid coarsened to {v:.4g} mm")
    grid = sls.grid_for(mesh, v)
    wall = sls.walls(grid, mesh)
    checks = []
    issues = []
    if wall.min_mm is None:
        ctx.warn("W_LOW_RESOLUTION", "no usable thickness samples")
    else:
        samples = wall.thin if wall.thin is not None else wall.samples
        at = tuple(float(x) for x in samples[samples[:, 3].argmin(), :3])
        checks.append(
            length_check(
                process + "." + key, wall.min_mm, limit, accuracy=wall.min_accuracy_mm, near_policy="fail", at=at
            )
        )
        if below(wall.min_mm, limit):
            issues.append(
                Finding(
                    process.upper() + "_WALL",
                    "fail",
                    at=at,
                    ref=LabelNamer(mesh).name(at),
                    size=limit - wall.min_mm,
                    value=wall.min_mm,
                    limit=limit,
                    unit="mm",
                    hint="Thicken the wall or review the qualified process minimum.",
                )
            )
    return grid, wall, checks, issues


def casting(ctx: Ctx, ref: Any, pull: tuple, minimum: float, draft_limit: float, ratio: float) -> Result:
    from scipy.ndimage import distance_transform_edt, find_objects, label, maximum_filter

    if not 0 <= draft_limit < 90 or not 0 < ratio <= 100:
        raise CadError(
            "E_PARAM_RANGE",
            "invalid draft or hot spot radius multiplier",
            "choose a draft from 0 to below 90 and a positive multiplier up to 100",
        )
    part = ctx.load(ref)
    mesh = ctx.load(part, "mesh")
    draft = ctx.call("measure.draft", model=part, pull=pull, min_draft_deg=draft_limit).data
    grid, wall, checks, issues = _wall_data(ctx, mesh, minimum, "casting", "wall_min_mm")
    v = grid.voxel_mm
    ctx.progress(0.6, "finding inscribed sphere peaks")
    # Distance to air is measured between grid centres. The first air
    # centre is approximately half a cell beyond a planar boundary.
    radius = np.maximum(0, (distance_transform_edt(grid.occ) - 0.5) * v)
    peaks = (radius == maximum_filter(radius, size=5)) & (radius > ratio * minimum)
    groups, n = label(peaks, structure=np.ones((3, 3, 3), int))
    if n > 10000:
        raise CadError("E_TOO_LARGE", "too many hot spot regions", "split the casting into smaller bodies")
    rows = []
    for group, window in enumerate(find_objects(groups), 1):
        ids = np.argwhere(groups[window] == group) + np.array([sl.start for sl in window])
        loc = ids[np.linalg.norm(ids - ids.mean(axis=0), axis=1).argmin()]
        point = np.asarray(grid.origin_mm) + (loc + 0.5) * v
        rows.append([float(radius[tuple(loc)]), point.tolist()])
    rows.sort(key=lambda row: (-row[0], row[1]))
    for r, at in rows[:20]:
        issues.append(
            Finding(
                "CASTING_HOT_SPOT",
                "warn",
                at=tuple(at),
                size=r,
                value=r,
                limit=ratio * minimum,
                unit="mm",
                hint="Review this heavy section for feeding, coring and local shrinkage.",
            )
        )
    area = draft["area_below_mm2"]
    checks.extend(
        [
            Check("casting.hot_spots", n, 0, sev="warn", tol=0.0),
            Check("casting.area_below_draft_mm2", area, 0.0, "<=", "mm2", tol=0.0),
        ]
    )
    return Result(
        data={
            "wall_min_mm": wall.min_mm,
            "hot_spots": n,
            "area_below_draft_mm2": area,
            "hot_spot_limit_mm": ratio * minimum,
            "peaks": {"cols": ["radius_mm", "at_mm"], "rows": rows},
            "voxel_mm": v,
        },
        method="voxel",
        accuracy={"voxel_mm": v, "wall_min_mm": wall.min_accuracy_mm, "abs_mm": v},
        checks=checks,
        findings=issues,
        verdict="incomplete" if wall.min_mm is None else None,
    )


def _unsupported(mesh, angle: float, support, gap: float, layer: float):
    verts, tris, labels = mesh.arrays()
    pts = verts[tris]
    cross = np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0])
    areas = np.linalg.norm(cross, axis=1) / 2
    normal_z = cross[:, 2] / np.maximum(2 * areas, 1e-24)
    risky = (normal_z < -math.sin(math.radians(angle)) - 1e-8) & (pts[:, :, 2].max(axis=1) > mesh.bbox()[0][2] + 1e-6)
    if not risky.any():
        return 0.0, 0.0, None, None
    possible = float(areas[risky].sum())
    if support is None:
        worst = int(np.argmax(np.where(risky, areas, 0.0)))
        return possible, possible, pts[worst].mean(axis=0), mesh.names.name(labels[worst])
    if (support.manifold ^ mesh.manifold).volume() > max(1e-7, 1e-9 * mesh.volume_mm3()):
        raise CadError(
            "E_PARAM_CONFLICT",
            "support overlaps the solid part",
            "place supports outside the part in its model frame",
            param="supports",
        )
    points, owners = surface_samples(verts, tris[risky], max(0.2, 2 * layer), max_samples=100000)
    weight = areas[risky][owners] / np.bincount(owners)[owners]
    hits = support.ray_hits(points + [0, 0, 1e-5], np.broadcast_to([0.0, 0.0, -1.0], points.shape).copy(), gap + 2e-5)
    unsupported = np.ones(len(points), bool)
    unsupported[hits.ray] = False
    if not unsupported.any():
        return possible, 0.0, None, None
    worst = int(np.argmax(weight * unsupported))
    return possible, float(weight[unsupported].sum()), points[worst], mesh.names.name(labels[risky][owners[worst]])


def dmls(ctx: Ctx, ref: Any, printer: str, supports: Any, gap: float) -> Result:
    profile = ctx.profile(printer)
    if profile.kind != "printer" or profile.get("process") != "dmls":
        raise CadError(
            "E_PROFILE_INVALID", "a DMLS printer profile is required", "use printer:dmls_generic", param="printer"
        )
    positive_dimensions(profile, ("layer_mm", "min_wall_mm", "min_escape_hole_mm"))
    h = profile["layer_mm"]
    angle = profile.get("overhang_deg")
    if type(angle) not in (int, float) or not 0 <= angle <= 90:
        raise CadError(
            "E_PROFILE_INVALID", "invalid overhang angle", "set overhang_deg between 0 and 90 in the profile"
        )
    mesh = ctx.load(ref, "mesh")
    capacity, bed_check, bed_issue = build_volume(mesh, printer, profile, "dmls")
    first = profile.get("first_layer_mm", h)
    if not first > 0 or (mesh.bbox()[1][2] - mesh.bbox()[0][2]) / h > 20000:
        raise CadError("E_TOO_LARGE", "invalid or excessive layer count", "check layer_mm and the model size")
    layers = fdm.build_layers(mesh, LayerPlan(first, h), tick=ctx.progress)
    values, _, _, bound = fdm.overhang_layers(layers, fdm.FdmRules(overhang_deg=angle))
    projected = math.fsum(values)
    support = ctx.load(supports, "mesh") if supports is not None else None
    down, unsupported, at, name = _unsupported(mesh, angle, support, gap, h)
    grid, wall, checks, issues = _wall_data(ctx, mesh, profile["min_wall_mm"], "dmls", "thin_wall_min_mm")
    hole = float(profile["min_escape_hole_mm"])
    powder = sls.cavities(grid, hole)
    namer = LabelNamer(mesh)
    chambers, outlets, too_few = cavity_review(powder, namer, "dmls", hole)
    trapped = powder.trapped_volume_mm3
    checks.extend(
        [
            bed_check,
            Check("dmls.unsupported_downskin_mm2", unsupported, 0.0, "<=", "mm2", tol=0.0),
            Check("dmls.trapped_powder_volume_mm3", trapped, 0.0, "<=", "mm3", tol=0.0),
            *outlets,
        ]
    )
    issues += powder_findings(powder, namer, "dmls", hole) + too_few
    if bed_issue:
        issues.append(bed_issue)
    if at is not None:
        issues.append(
            Finding(
                "DMLS_DOWN_SKIN",
                "fail",
                at=tuple(at),
                ref=name,
                size=unsupported,
                value=unsupported,
                limit=0.0,
                unit="mm2",
                hint="Reorient this surface or check the proposed support geometry.",
            )
        )
    return Result(
        data={
            **capacity,
            **chambers,
            "trapped_powder_volume_mm3": trapped,
            "escape_holes": sum(bool(opening.value) for opening in powder.holes),
            "overhang_mm2": projected,
            "thin_wall_min_mm": wall.min_mm,
            "unsupported_downskin_mm2": unsupported,
            "downskin_mm2": down,
            "layers": len(values),
            "overhang_deg": angle,
            "layer_mm": h,
            "overhang_layers": {
                "cols": ["layer", "z_mm", "area_mm2"],
                "rows": [[i + 1, float(layers.zs[i]), a] for i, a in enumerate(values) if a > 0],
            },
        },
        checks=checks,
        findings=issues,
        method="sampled",
        accuracy={
            "voxel_mm": grid.voxel_mm,
            "overhang_mm2": bound,
            "thin_wall_min_mm": wall.min_accuracy_mm,
            "trapped_powder_volume_mm3": sls.round_up(max(powder.trapped_bound_mm3, grid.voxel_mm**3)),
        },
        verdict="incomplete" if wall.min_mm is None else None,
    )
