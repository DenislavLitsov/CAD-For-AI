"""Plan three-axis cutting moves in the model frame with retracts between distinct runs."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Check, Finding, Result, expected_verdict
from cad_for_ai.kernel.plate import project_footprint
from cad_for_ai.lib.cam.motion import MAX_MOVES, Path, metrics
from cad_for_ai.lib.cam.reach import leftover

_QUADRANT = 256
_LIMIT = 4000


def _positive(value: float, name: str) -> None:
    if not 0 < value <= 1e6:
        raise CadError("E_PARAM_RANGE", f"invalid {name}", "choose a positive finite value", param=name)


def _machine(
    ctx: Ctx,
    ref: Any,
    tool: str,
    drill: bool,
    feed: float | None,
    plunge: float | None,
    rpm: float | None,
    clearance: float,
):
    model = ctx.load(ref)
    if model.kind not in ("mesh", "brep"):
        raise CadError("E_KERNEL_MISMATCH", "CNC planning requires a solid", "pass a mesh or B-rep", param="model")
    if model.kind == "brep" and model.sheet is not None:
        raise CadError("E_KERNEL_MISMATCH", "the sheet is a reference shell", "supply the thickened solid")
    profile = ctx.profile(tool)
    if (
        profile.kind != "tool"
        or profile.get("type") != ("drill" if drill else "endmill")
        or profile.get("corner_r_mm", 0)
    ):
        raise CadError(
            "E_PROFILE_INVALID",
            "wrong cutter type",
            "select a twist drill" if drill else "use a flat end mill",
            param="tool",
        )
    for field in ("d_mm", "flute_length_mm"):
        if type(profile.get(field)) not in (int, float) or not 1e-5 < profile[field] < 1e5:
            raise CadError("E_PROFILE_INVALID", f"invalid {field}", "specify positive tool dimensions", param="tool")
    preview = feed is None or rpm is None or (plunge is None and not drill)
    if feed is None:
        feed = 1.0 if drill else 10.0
    if plunge is None:
        plunge = feed if drill else feed / 3
    _positive(feed, "feed_mm_s")
    _positive(plunge, "plunge_mm_s")
    _positive(clearance, "clearance_mm")
    if rpm is not None:
        _positive(rpm, "spindle_rpm")
    if preview:
        ctx.warn(
            "W_ESTIMATE", "Preview settings. Verify feed, plunge, spindle speed, origin and clearances for the machine."
        )
    mesh = ctx.load(model, "mesh")
    _, hi = np.asarray(mesh.bbox())
    path = Path()
    path.tool = 1
    path.rpm = 0 if rpm is None else float(rpm)
    path.spindle = 0 if rpm is None else 1
    safe = float(hi[2] + clearance)
    path.go((0, 0, safe))
    header = {
        "source": ctx.op,
        "model_hash": model.version_hash(),
        "tool_profile": tool,
        "diameter_mm": profile["d_mm"],
        "safe_z_mm": safe,
        "preview": preview,
        "feed_mm_s": feed,
        "plunge_mm_s": plunge,
    }
    return model, mesh, profile, path, header


def _result(path: Path, settings: dict, data: dict, tol: float = 1e-6) -> Result:
    tp = path.finish(**settings)
    data.update(metrics(tp), safe_z_mm=settings["safe_z_mm"], preview=settings["preview"])
    return Result(
        models={"out": tp},
        data=data,
        method="toolpath",
        accuracy={"abs_mm": float(tol)},
        verdict="warn" if settings["preview"] else None,
    )


def _judge_uncut(result: Result, region: Any, swept: Any, r: float, z: float, text: str) -> Result:
    """Compare what the cutter leaves of `region` with the inner corners that it always rounds. `text` begins the
    summary."""
    left = leftover(region, swept, r)
    result.data["uncut_area_mm2"] = left.area_mm2
    result.checks = [
        Check(
            "cam.uncut_area_mm2",
            left.area_mm2,
            left.corners_mm2,
            unit="mm2",
            sev="warn",
            tol=0.0,
            why="limit: the rounded inner corners. The rest is too narrow for the cutter",
        )
    ]
    result.findings = [
        Finding(
            "CAM_UNCUT",
            "warn",
            at=(x, y, z),
            size=area,
            hint=f"Too narrow for the {2 * r:g} mm cutter. Cut this place with a smaller one.",
        )
        for x, y, area in left.places[:20]
    ]
    verdict = expected_verdict(result.checks, result.findings, result.verdict)
    result.summary = f"{str(verdict).upper()} {text}, uncut {left.area_mm2:.4g} mm2"
    if left.places:
        result.summary += f", {left.area_mm2 - left.corners_mm2:.4g} mm2 of it too narrow for the cutter"
    return result


def _finish_pass(path: Path, settings: dict, xy: Any, z: float) -> None:
    points = np.asarray(xy)
    x, y = points[0]
    safe = settings["safe_z_mm"]
    path.run += 1
    path.go((x, y, safe))
    path.go((x, y, z), settings["plunge_mm_s"], plunge=True)
    for x, y in points[1:]:
        path.go((x, y, z), settings["feed_mm_s"])
    path.go((x, y, safe))


def _depths(mesh: Any, tool: Any, depth: float, stepdown: float | None) -> list:
    lo, hi = mesh.bbox()
    if depth > min(tool["flute_length_mm"], hi[2] - lo[2]) + 1e-6:
        raise CadError(
            "E_PARAM_RANGE",
            "depth exceeds tool flute length or stock height",
            "choose a shallower cut or a longer tool",
            param="depth_mm",
        )
    if stepdown is not None and depth > stepdown * 1000:
        raise CadError("E_TOO_LARGE", "too many depth levels", "increase stepdown_mm")
    n = math.ceil(depth / (stepdown or depth))
    return [hi[2] - min(i * (stepdown or depth), depth) for i in range(1, n + 1)]


def _top(mesh: Any, label: int | None = None) -> Any:
    import shapely

    v, t, labels = mesh.arrays()
    if label is not None:
        t = t[labels == label]
    top = float(mesh.bbox()[1][2])
    tris = v[t]
    chosen = np.all(abs(tris[:, :, 2] - top) < 1e-6, axis=1)
    if not chosen.any() or (label is not None and not chosen.all()):
        raise CadError(
            "E_PARAM_TYPE",
            "the region must be a horizontal top face",
            "orient the machining setup along +Z",
            param="face",
        )
    if chosen.sum() > 100000:
        raise CadError("E_TOO_LARGE", "the selected top faces are too complex", "simplify the input mesh")
    region = shapely.union_all(shapely.polygons(tris[chosen, :, :2]))
    if region.is_empty or not region.is_valid or region.area < 1e-10:
        raise CadError("E_GEOM_EMPTY", "empty machining face", "choose a planar top face")
    return region


def _polygon_paths(geometry: Any) -> list:
    from shapely import get_parts

    lines = []
    for p in get_parts(geometry):
        if p.geom_type == "Polygon" and not p.is_empty:
            lines.extend([np.asarray(r.coords) for r in (p.exterior, *p.interiors)])
    return lines


def _stepover(value: float, d: float, span: float) -> int:
    if value > d:
        raise CadError(
            "E_PARAM_RANGE",
            "stepover exceeds the cutter diameter",
            "choose stepover_mm <= tool diameter",
            param="stepover_mm",
        )
    if span > _LIMIT * value:
        raise CadError("E_TOO_LARGE", "too many stepovers", "increase stepover_mm or use a wider tool")
    return max(1, math.ceil(span / value))


def _play(ctx: Ctx, path: Path, info: dict, lines: list, levels: list) -> None:
    if not lines:
        raise CadError("E_GEOM_EMPTY", "no tool centre paths", "use a smaller tool")
    if sum(len(p) + 2 for p in lines) * len(levels) > MAX_MOVES:
        raise CadError("E_TOO_LARGE", "motion budget exceeded", "use fewer depth levels or simplify the shape")
    for q, z in enumerate(levels):
        ctx.progress(0.6 + 0.35 * q / len(levels), f"building depth level {q + 1}/{len(levels)}")
        path.level = q
        for line in lines:
            _finish_pass(path, info, line, z)


def _swept(lines: list, r: float) -> Any:
    import shapely

    if len(lines) > _LIMIT:
        raise CadError("E_TOO_LARGE", "too many separate paths", "simplify the outline")
    return shapely.union_all([shapely.buffer(shapely.LineString(line), r, quad_segs=_QUADRANT) for line in lines])


def face(ctx, ref, tool, step, depth, feed, plunge, rpm, clearance, stepdown) -> Result:
    _, mesh, p, path, info = _machine(ctx, ref, tool, False, feed, plunge, rpm, clearance)
    levels = _depths(mesh, p, depth, stepdown)
    surface = _top(mesh)
    x0, y0, x1, y1 = surface.bounds
    r = p["d_mm"] / 2
    passes = _stepover(step, r * 2, y1 - y0)
    lines = []
    for i in range(passes):
        y = y0 + (i + 0.5) * (y1 - y0) / passes
        run = [(x0 - r, y), (x1 + r, y)]
        lines.append(run[::-1] if i % 2 else run)
    _play(ctx, path, info, lines, levels)
    # Across the entire face each cutter disk sweeps a horizontal band.
    # Measure the covered area independently of the number of passes.
    from shapely import box, union_all

    bands = union_all([box(x0, line[0][1] - r, x1, line[0][1] + r) for line in lines])
    ratio = surface.intersection(bands).area / surface.area
    return _result(
        path, info, {"passes": passes * len(levels), "coverage_ratio": min(1.0, ratio), "levels": len(levels)}
    )


def _removed(mesh: Any, region: Any, depth: float) -> float:
    import manifold3d as m3d
    from shapely import get_parts
    from shapely.geometry.polygon import orient

    rings = [
        np.asarray(edge.coords)[:-1]
        for poly in get_parts(region)
        if poly.geom_type == "Polygon"
        for shaped in [orient(poly)]
        for edge in (shaped.exterior, *shaped.interiors)
    ]
    section = m3d.CrossSection(rings)
    swept = m3d.Manifold.extrude(section, depth).translate((0, 0, float(mesh.bbox()[1][2] - depth)))
    solid = mesh.manifold ^ swept
    if solid.is_empty() or solid.status() != m3d.Error.NoError:
        raise CadError(
            "E_GEOM_OP_FAILED", "could not intersect swept tool with stock", "verify the pocket depth and stock"
        )
    return float(solid.volume())


def pocket(ctx, ref, selection, tool, step, depth, feed, plunge, rpm, clearance, stepdown) -> Result:
    import shapely

    model, mesh, p, path, info = _machine(ctx, ref, tool, False, feed, plunge, rpm, clearance)
    levels = _depths(mesh, p, depth, stepdown)
    sel = ctx.entities(selection, model, one=True)
    if sel.kind != "face" or (sel.model is not model and sel.model.version_hash() != model.version_hash()):
        raise CadError(
            "E_PARAM_TYPE",
            "pocket target must be one face of this model",
            "select a single horizontal face",
            param="face",
        )
    surface = _top(mesh, sel.ids[0] + int(model.kind == "brep"))
    r = p["d_mm"] / 2
    region = shapely.buffer(surface, -r, quad_segs=_QUADRANT)
    if region.is_empty:
        raise CadError("E_PARAM_RANGE", "no room for this cutter", "use a smaller flat end mill", param="tool")
    x0, y0, x1, y1 = region.bounds
    count = _stepover(step, r * 2, y1 - y0)
    lines = []
    for i in range(count):
        if i % 16 == 0:
            ctx.check_cancel()
        y = y0 + (i + 0.5) * (y1 - y0) / count
        across = shapely.LineString([(x0 - r, y), (x1 + r, y)])
        for segment in shapely.get_parts(region.intersection(across)):
            if segment.geom_type == "LineString" and segment.length > 1e-8:
                pts = np.asarray(segment.coords)
                lines.append(pts[::-1] if i % 2 else pts)
    # A final perimeter pass clears between the raster ends and the wall.
    lines.extend(_polygon_paths(region))
    _play(ctx, path, info, lines, levels)
    swept = _swept(lines, r)
    tolerance = max(1e-7, r * (1 - math.cos(math.pi / (4 * _QUADRANT))))
    if swept.difference(surface).area > surface.length * tolerance * 2:
        raise CadError("E_GEOM_OP_FAILED", "swept tool crosses the wall", "check for islands or choose a smaller tool")
    cut = swept.intersection(surface)
    volume = _removed(mesh, cut, depth)
    distance = shapely.MultiLineString(lines).distance(surface.boundary)
    data = {
        "removed_mm3": volume,
        "min_wall_distance_mm": distance,
        "coverage_ratio": min(1.0, cut.area / surface.area),
        "levels": len(levels),
    }
    result = _result(path, info, data, tolerance)
    return _judge_uncut(result, surface, cut, r, float(mesh.bbox()[1][2]), f"removed {volume:.6g} mm3")


def contour(ctx, ref, tool, depth, side, feed, plunge, rpm, clearance, stepdown) -> Result:
    import shapely

    _, mesh, p, path, info = _machine(ctx, ref, tool, False, feed, plunge, rpm, clearance)
    levels = _depths(mesh, p, depth, stepdown)
    region = project_footprint(mesh)
    r = p["d_mm"] / 2
    # Follow the outer silhouettes. Internal rings are separate features.
    outline = shapely.union_all([shapely.Polygon(poly.exterior) for poly in shapely.get_parts(region)])
    offset = shapely.buffer(outline, r if side == "outside" else -r, quad_segs=_QUADRANT)
    if offset.is_empty:
        raise CadError("E_PARAM_RANGE", "tool diameter exceeds inside contour", "choose a smaller cutter", param="tool")
    lines = _polygon_paths(offset)
    _play(ctx, path, info, lines, levels)
    length = sum(shapely.LineString(line).length for line in lines) * len(levels)
    result = _result(
        path,
        info,
        {"path_length_mm": length, "levels": len(levels)},
        max(1e-7, r * (1 - math.cos(math.pi / (4 * _QUADRANT)))),
    )
    # Between the outline and the centre line everything should go. Inside, what the line encloses drops out.
    beside = offset.difference(outline) if side == "outside" else outline.difference(offset)
    swept = shapely.buffer(offset.boundary, r, quad_segs=_QUADRANT)
    return _judge_uncut(result, beside, swept, r, float(mesh.bbox()[1][2]), f"path {length:.6g} mm")


def drill(ctx, ref, holes, tool, feed, rpm, clearance) -> Result:
    model, mesh, p, path, info = _machine(ctx, ref, tool, True, feed, feed, rpm, clearance)
    sel = ctx.entities(holes, model)
    if sel.kind != "face" or (sel.model is not model and sel.model.version_hash() != model.version_hash()):
        raise CadError(
            "E_PARAM_TYPE", "select hole wall faces of the same model", "use a cylinder wall selector", param="holes"
        )
    if not 1 <= len(sel.ids) <= 2000:
        raise CadError("E_PARAM_RANGE", "select 1 to 2000 hole walls", "narrow the selection", param="holes")
    tip_angle = p.get("tip_angle_deg")
    if type(tip_angle) not in (int, float) or not 0 < tip_angle <= 180:
        raise CadError("E_PROFILE_INVALID", "invalid drill point angle", "check tip_angle_deg", param="tool")
    tip = (p["d_mm"] / 2) / math.tan(math.radians(tip_angle / 2))
    xyz, tri, labels = mesh.arrays()
    bottom, top = (row[2] for row in mesh.bbox())
    cycles = []
    for index in sel.ids:
        prop = model.face_props(index)
        if prop.type != "cyl" or prop.convex is not False or abs(prop.axis[2]) < 1 - 1e-7:
            raise CadError(
                "E_PARAM_TYPE",
                "expected a vertical cylindrical bore",
                "select only bore walls parallel to Z",
                param="holes",
            )
        if not math.isclose(2 * prop.radius_mm, p["d_mm"], rel_tol=1e-5, abs_tol=1e-5):
            raise CadError(
                "E_PARAM_CONFLICT",
                "drill diameter differs from the selected hole",
                "choose a matching drill profile",
                param="tool",
            )
        pts = xyz[tri[labels == (index + int(model.kind == "brep"))].ravel()]
        if not len(pts) or abs(float(pts[:, 2].max()) - top) > 1e-5:
            raise CadError(
                "E_PARAM_TYPE",
                "the bore does not start on top",
                "select vertical holes entered from the top face",
                param="holes",
            )
        end = float(pts[:, 2].min())
        through = abs(end - bottom) <= 1e-5
        cylinder = top - end
        if not math.isclose(prop.area_mm2, math.pi * p["d_mm"] * cylinder, rel_tol=0.03):
            raise CadError(
                "E_PARAM_TYPE",
                "expected a complete cylindrical hole",
                "exclude partial cylinders or split faces",
                param="holes",
            )
        depth = cylinder + (tip if through else 0)
        if depth > p["flute_length_mm"] + 1e-6:
            raise CadError(
                "E_PARAM_RANGE", "hole exceeds drill flute length", "choose a longer matching drill", param="tool"
            )
        x, y = map(float, prop.axis_point_mm[:2])
        cycles.append((x, y, float(depth), through, prop.name or str(index)))
    for x, y, depth, _, _ in sorted(cycles):
        _finish_pass(path, info, [(x, y)], top - depth)
    return _result(
        path,
        info,
        {
            "cycles": len(cycles),
            "depth_mm": max(c[2] for c in cycles),
            "tip_mm": tip,
            "holes": {
                "cols": ["x_mm", "y_mm", "depth_mm", "through", "ref"],
                "rows": [list(c) for c in sorted(cycles)],
            },
        },
    )
