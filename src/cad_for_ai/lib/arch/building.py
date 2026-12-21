"""Architectural plan geometry and wall openings in an exact, Z-up frame."""

from __future__ import annotations

import hashlib
import math
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.brep import BrepModel, face_props

_FIX = "provide a simple plan with positive spans and no overlaps"


def _points(path: list, minimum: int) -> np.ndarray:
    if not minimum <= len(path) <= 4000:
        raise CadError("E_PARAM_RANGE", f"expected {minimum} to 4000 points", _FIX)
    p = np.asarray(path, float)
    if not np.isfinite(p).all() or np.max(abs(p)) > 1.0e9 or np.any(np.linalg.norm(np.diff(p, axis=0), axis=1) < 1e-6):
        raise CadError("E_PARAM_RANGE", "invalid or repeated plan vertex", _FIX)
    return p


def _outline(ring):
    import build123d as bd

    return bd.Wire.make_polygon([(x, y, 0.0) for x, y in list(ring.coords)[:-1]], close=True)


def _prism(poly: Any, z: float, height: float):
    import build123d as bd

    if poly.geom_type != "Polygon" or not poly.is_valid or poly.is_empty or not poly.area > 1e-8:
        raise CadError("E_PARAM_RANGE", "invalid plan contour", _FIX)
    face = bd.Face(_outline(poly.exterior), [_outline(hole) for hole in poly.interiors])
    return bd.Pos(0, 0, z) * bd.Solid.extrude(face, (0.0, 0.0, height))


def _role(i, raw, origin):
    p = face_props(raw)
    if p.normal:
        if p.normal[2] > 0.999999:
            return "top", None
        if p.normal[2] < -0.999999:
            return "bottom", None
    return "side", None


def _finish(body, feature, parameters) -> BrepModel:
    if not body.is_valid or not body.volume > 0:
        raise CadError("E_GEOM_OP_FAILED", "invalid building solid", _FIX)
    model = BrepModel.from_shape(body, feature=feature, roles=_role)
    return _remember(model, parameters)


def _remember(model, parameters):
    # Rebuild the wall only while the stored shape matches its construction.
    stamp = hashlib.sha256(model.brep_bytes()).hexdigest()
    return model.evolve(meta={**model.meta, "architecture": {**parameters, "shape": stamp}})


def construction(model):
    record = model.meta.get("architecture")
    if (
        model.kind == "brep"
        and isinstance(record, dict)
        and record.get("shape") == hashlib.sha256(model.brep_bytes()).hexdigest()
    ):
        return dict(record)
    return {}


def _wall_shape(line, thickness, height, z):
    import shapely
    from shapely.geometry import LineString

    path = LineString(line)
    if not path.is_simple or path.length <= 0:
        raise CadError("E_PARAM_RANGE", "wall centre line crosses itself", _FIX, param="path_mm")
    poly = path.buffer(thickness / 2, join_style="mitre", cap_style="flat", mitre_limit=20)
    if (
        poly.is_empty
        or poly.geom_type != "Polygon"
        or not math.isclose(poly.area, path.length * thickness, rel_tol=1e-7)
    ):
        raise CadError(
            "E_PARAM_RANGE",
            "wall overlaps itself or a miter consumes a segment",
            "reduce the thickness or lengthen the short segment",
            param="path_mm",
        )
    return _prism(shapely.orient_polygons(poly) if hasattr(shapely, "orient_polygons") else poly, z, height), float(
        path.length
    )


def wall(ctx: Ctx, path: list, height: float, thickness: float, z: float) -> Result:
    line = _points(path, 2)
    shape, length = _wall_shape(line, thickness, height, z)
    model = _finish(
        shape,
        ctx.feature,
        {"kind": "wall", "path": line.tolist(), "height": height, "thickness": thickness, "base_z": z, "openings": []},
    )
    return Result(
        models={"out": model},
        data={"volume_mm3": float(shape.volume), "length_mm": length, "segments": len(line) - 1},
        method="exact_brep",
        accuracy={"rel": 1e-8},
    )


def slab(ctx: Ctx, outline: list, thickness: float, voids: list, z: float) -> Result:
    from shapely.geometry import Polygon

    if len(voids) > 500:
        raise CadError("E_TOO_LARGE", "too many slab cutouts", "use at most 500 voids")
    shape = Polygon(_points(outline, 3), [_points(ring, 3) for ring in voids])
    body = _prism(shape, z, -thickness)
    out = _finish(body, ctx.feature, {"kind": "slab", "thickness": thickness, "base_z": z})
    return Result(
        models={"out": out},
        data={"volume_mm3": float(body.volume), "area_mm2": shape.area, "voids": len(voids)},
        method="exact_brep",
        accuracy={"rel": 1e-8},
    )


def _rect_wall(model):
    from shapely.geometry import MultiPoint

    points = np.array([model.vertex_point(i) for i in range(len(model.vertices()))])
    rect = MultiPoint(points[:, :2]).minimum_rotated_rectangle
    if rect.geom_type != "Polygon":
        raise CadError("E_PARAM_TYPE", "cannot infer a rectangular wall", _FIX, param="wall")
    corners = np.asarray(rect.exterior.coords)
    segment = np.diff(corners, axis=0)
    lengths = np.linalg.norm(segment, axis=1)
    height = np.ptp(points[:, 2])
    if not math.isclose(float(model.b3d().volume), height * rect.area, rel_tol=1e-7):
        raise CadError(
            "E_PARAM_TYPE",
            "expected a wall made by arch.wall or a rectangular prism",
            "supply the current wall revision",
            param="wall",
        )
    step = segment[lengths.argmax()]
    if step[np.argmax(abs(step))] < 0:
        step = -step
    center = corners[:4].mean(axis=0)
    return {
        "kind": "wall",
        "path": [(center - step / 2).tolist(), (center + step / 2).tolist()],
        "thickness": float(lengths.min()),
        "height": float(height),
        "base_z": float(points[:, 2].min()),
        "openings": [],
    }


def _cut(body, info, position, width, height):
    import build123d as bd

    line = np.asarray(info["path"])
    spans = np.diff(line, axis=0)
    lengths = np.linalg.norm(spans, axis=1)
    station = position[0] + lengths.sum() / 2
    ends = np.cumsum(lengths)
    i = int(np.searchsorted(ends, station))
    start = 0 if i == 0 else ends[i - 1]
    if i >= len(spans) or station - width / 2 < start - 1e-7 or station + width / 2 > ends[i] + 1e-7:
        raise CadError(
            "E_PARAM_RANGE",
            "opening crosses an end or a corner",
            "place its full width on one straight wall",
            param="at_mm",
        )
    if position[1] < 0 or position[1] + height > info["height"] + 1e-7:
        raise CadError(
            "E_PARAM_RANGE", "opening lies outside wall height", "check sill height and head clearance", param="at_mm"
        )
    axis = spans[i] / lengths[i]
    xy = line[i] + (station - start) * axis
    thickness = info["thickness"]
    center = (*xy, info["base_z"] + position[1] + height / 2)
    plane = bd.Plane(origin=center, x_dir=(*axis, 0), z_dir=(0, 0, 1))
    # Limit the cutter's reach to this wall and leave other legs intact.
    tool = plane * bd.Box(width, thickness + max(1e-4, thickness * 1e-5), height)
    result = body - tool
    removed = float(body.volume - result.volume)
    if not result.solids() or not math.isclose(removed, width * height * thickness, rel_tol=1e-7, abs_tol=1e-5):
        raise CadError(
            "E_PARAM_CONFLICT",
            "opening intersects a corner, other opening or the entire wall",
            "choose a clear span and leave material at the sides",
            param="at_mm",
        )
    return result, removed, i, center


def opening(ctx: Ctx, ref: Any, position: tuple, width: float, height: float) -> Result:
    model = ctx.load(ref, "brep")
    info = construction(model)
    if not info:
        info = _rect_wall(model)
    if info.get("kind") != "wall":
        raise CadError("E_PARAM_TYPE", "opening requires a wall", "build the wall with arch.wall", param="wall")
    body, volume, segment, center = _cut(model.b3d(), info, position, width, height)
    if not body.is_valid:
        raise CadError("E_GEOM_OP_FAILED", "opening produced invalid geometry", "move it away from other cuts")

    def role(i, raw, origin):
        return "reveal", None

    updated = model.derive(body, getattr(body, "_history", None), feature=ctx.feature, roles=role, ctx=ctx)
    info["openings"] = [*info.get("openings", []), [list(position), width, height]]
    out = _remember(updated, info)
    return Result(
        models={"out": out},
        data={
            "removed_mm3": volume,
            "volume_mm3": float(body.volume),
            "segment": segment,
            "center_mm": list(map(float, center)),
        },
        method="exact_brep",
        accuracy={"rel": 1e-8},
    )


def stair(ctx: Ctx, rise: float, maximum: float, tread: float, width: float) -> Result:
    import build123d as bd

    if rise > 2000 * maximum:
        raise CadError("E_TOO_LARGE", "more than 2000 risers", "split into several flights")
    n = math.ceil(rise / maximum)
    h = rise / n
    pts = [(0.0, 0.0, 0.0)]
    for i in range(n):
        pts.extend([(i * tread, 0.0, (i + 1) * h), ((i + 1) * tread, 0.0, (i + 1) * h)])
    pts.append((n * tread, 0.0, 0.0))
    profile = bd.Face(bd.Wire.make_polygon(pts, close=True))
    solid = bd.Solid.extrude(profile, (0, width, 0))
    out = _finish(solid, ctx.feature, {"kind": "stair", "risers": n, "rise": rise, "tread": tread, "width": width})
    return Result(
        models={"out": out},
        data={"risers": n, "riser_mm": h, "run_mm": n * tread, "volume_mm3": float(solid.volume)},
        method="exact_brep",
        accuracy={"rel": 1e-8},
    )
