"""Split oversized models on indexed parallel planes, optionally drilling matched glue dowels."""

from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.prep.place import FIT_TOL_MM, bed_size, place_points

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx

_LIMIT = 128
_AXES = "xyz"


def _turn(model: MeshModel, bed: Sequence[float]) -> float | None:
    pts = model.arrays()[0]
    check = place_points(pts, bed)
    if check.fits:
        return 0.0
    if check.height_fits and check.turn_deg is not None and place_points(pts, bed, check.turn_deg).fits:
        return check.turn_deg
    return None


def _plans(size: np.ndarray, bed: Sequence[float]) -> list[tuple[int, int, int]]:
    """Fewest equal-spaced cutting planes first, then fewer tiles and cuts along the longer axis."""
    width, depth, height = bed_size(bed)
    x, y, z = map(float, size)

    def count(span: float, capacity: float) -> int:
        return max(1, math.ceil((span - FIT_TOL_MM) / capacity))

    nz = count(z, height)
    dx, dy = (count(span, math.hypot(width, depth)) for span in (x, y))
    limit = min(count(x, width) + count(y, depth), count(x, depth) + count(y, width))
    plans = [
        (nx, ny, nz)
        for nx in range(dx, min(limit, _LIMIT) + 1)
        for ny in range(dy, min(limit - nx, _LIMIT) + 1)
        if nx * ny * nz <= _LIMIT
    ]
    return sorted(plans, key=lambda p: (sum(p), math.prod(p), -(p[0] if x >= y else p[1]), p))


def _partition(ctx: Ctx, model: MeshModel, steps: tuple[int, ...]) -> tuple[list[MeshModel], list[list[Any]]]:
    lo, hi = np.asarray(model.bbox())
    parts = [model]
    cuts = []
    for axis in np.argsort(lo - hi, kind="stable"):
        axis = int(axis)
        n = steps[axis]
        normal = tuple(float(i == axis) for i in range(3))
        for k in range(1, n):
            ctx.check_cancel()
            at = float(lo[axis] + (hi[axis] - lo[axis]) * k / n)
            key = f"{ctx.feature}.cut[{len(cuts) + 1}]"
            next_parts = []
            for piece in parts:
                low, high = piece.bbox()
                if at <= low[axis] + FIT_TOL_MM or at >= high[axis] - FIT_TOL_MM:
                    next_parts.append(piece)
                    continue
                temp = f"{ctx.feature}_plane{len(cuts) + 1}"
                while piece.names.ids(f"{temp}.cut"):
                    temp += "_"
                above, below = piece.split_plane(normal, at, feature=temp)
                for side in (below, above):
                    table = side.names.copy()
                    ids = table.ids(f"{temp}.cut")
                    if ids:
                        table.add(key, ids)
                    next_parts.append(side.evolve(names=table))
            if len(next_parts) > len(parts):
                cuts.append([key, _AXES[axis], at])
            parts = next_parts
    return parts, cuts


def _fit(ctx: Ctx, model: MeshModel, bed: Sequence[float]) -> tuple[list[MeshModel], list[list[Any]], list[float]]:
    lo, hi = np.asarray(model.bbox())
    for attempt, plan in enumerate(_plans(hi - lo, bed)):
        if attempt >= 256:
            break
        parts, cuts = _partition(ctx, model, plan)
        turns = []
        for piece in parts:
            degrees = _turn(piece, bed)
            if degrees is None:
                break
            turns.append(degrees)
        if len(turns) == len(parts):
            return parts, cuts, turns
    raise CadError(
        "E_TOO_LARGE",
        "no feasible rectangular grid within 128 parts and 256 trials",
        "reorient the input, split a subassembly first or choose a larger bed",
        param="printer",
    )


def _caps(part: MeshModel, name: str, axis: int) -> Any:
    """Union projected cap triangles so a hole through the cut face stays excluded."""
    import shapely

    v, t, l = part.arrays()
    ids = part.names.ids(name)
    mask = np.isin(l, ids)
    if not mask.any():
        return None
    mapped = np.delete(v, axis, axis=1)
    return shapely.union_all(shapely.polygons(mapped[t[mask]]))


def _centres(area: Any, radius: float) -> list[tuple[float, float]]:
    """Try a separated pair, then interior points for skinny or nonconvex contacts."""
    from shapely import Point, get_parts

    usable = area.buffer(-radius)
    if usable.is_empty:
        return []
    choices = []
    for patch in sorted(get_parts(usable), key=lambda obj: -obj.area):
        x0, y0, x1, y1 = patch.bounds
        x, y = (x0 + x1) / 2, (y0 + y1) / 2
        if max(x1 - x0, y1 - y0) >= 4 * radius:
            for fraction in (0.25, 0.75):
                point = (
                    Point(x0 + (x1 - x0) * fraction, y) if x1 - x0 >= y1 - y0 else Point(x, y0 + (y1 - y0) * fraction)
                )
                if patch.covers(point):
                    choices.append(point)
        if patch.covers(patch.centroid):
            choices.append(patch.centroid)
        choices.append(patch.representative_point())
    return [(pt.x, pt.y) for pt in choices]


def _cylinder(axis: int, centre: Sequence[float], r: float, half: float) -> Any:
    cylinder = manifold3d.Manifold.cylinder(2 * half, r, r, 48, center=True)
    orientation = ((0, 90, 0), (-90, 0, 0), (0, 0, 0))[axis]
    return cylinder.rotate(orientation).translate(tuple(centre))


def _drill(
    ctx: Ctx, parts: list[MeshModel], cuts: list[list[Any]], diameter: float, gap: float
) -> tuple[dict[str, MeshModel], list[list[Any]]]:
    """Full-depth clearance cylinders must fit both pieces, including a remaining wall allowance."""
    pins = {}
    rows = []
    r = diameter / 2 + gap
    depth = 1.5 * diameter
    wall = max(0.6, diameter / 4)
    for name, letter, at in cuts:
        axis = _AXES.index(letter)
        normals = [_caps(p, name, axis) for p in parts]
        for i, j in itertools.combinations(range(len(parts)), 2):
            first, second = normals[i], normals[j]
            if first is None or second is None:
                continue
            if (parts[i].bbox()[0][axis] < at) == (parts[j].bbox()[0][axis] < at):
                continue
            contact = first.intersection(second)
            if contact.area <= 1e-10:
                continue
            ctx.check_cancel()
            placed: list[list[float]] = []
            for xy in _centres(contact, r + wall):
                center = list(xy)
                center.insert(axis, at)
                if any(math.dist(center, p) < 2 * (r + wall) for p in placed):
                    continue
                safe = _cylinder(axis, center, r + wall, depth + wall)
                half = safe.volume() / 2
                if any(not math.isclose((safe ^ parts[k].manifold).volume(), half, rel_tol=1e-7) for k in (i, j)):
                    continue
                pin_index = len(pins) + 1
                pin_name = f"pin{pin_index}"
                tool = MeshModel.from_manifold(_cylinder(axis, center, r, depth), feature=ctx.feature, role="socket")
                for k in (i, j):
                    before = parts[k].volume_mm3()
                    parts[k] = parts[k].boolean(tool, "cut", feature=ctx.feature, ctx=ctx)
                    if not math.isclose(before - parts[k].volume_mm3(), tool.volume_mm3() / 2, rel_tol=1e-6):
                        raise CadError(
                            "E_GEOM_OP_FAILED", "dowel hole is incomplete", "use smaller dowels or joint=flat"
                        )
                length = 2 * depth - min(diameter / 5, 0.4)
                pin = manifold3d.Manifold.cylinder(length, diameter / 2, diameter / 2, 48)
                pins[pin_name] = MeshModel.from_manifold(pin, feature=pin_name, role="pin")
                rows.append([pin_name, f"part{i + 1}", f"part{j + 1}", letter, center, diameter, length, depth, gap])
                placed.append(center)
                if len(placed) == 2:
                    break
            if not placed:
                raise CadError(
                    "E_GEOM_OP_FAILED",
                    f"{name} has no safe dowel location between part{i + 1} and part{j + 1}",
                    "use smaller dowel_mm, a different orientation or joint=flat",
                    param="joint",
                )
    return pins, rows


def split(
    ctx: Ctx, model: MeshModel, bed: Sequence[float], joint: str, diameter: float, gap: float
) -> tuple[dict[str, MeshModel], dict[str, Any]]:
    if joint == "dowel" and gap >= diameter / 2:
        raise CadError(
            "E_PARAM_RANGE",
            "clearance exceeds the pin radius",
            "choose a smaller radial clearance_mm",
            param="clearance_mm",
        )
    parts, cuts, turns = _fit(ctx, model, bed)
    input_volume = model.volume_mm3()
    before = math.fsum(p.volume_mm3() for p in parts)
    if not math.isclose(before, input_volume, rel_tol=1e-7):
        raise CadError("E_GEOM_OP_FAILED", "the split lost material", "repair the input or change its orientation")
    pins, holes = _drill(ctx, parts, cuts, diameter, gap) if joint == "dowel" else ({}, [])
    models = {f"part{i + 1}": piece for i, piece in enumerate(parts)}
    rows = []
    for (name, piece), angle in zip(models.items(), turns):
        position = place_points(piece.arrays()[0], bed, angle)
        if not position.fits:
            raise CadError("E_GEOM_OP_FAILED", "a final piece exceeds the bed", "choose a larger bed")
        dims = np.subtract(position.bbox_max, position.bbox_min)
        rows.append([name, angle, dims.tolist(), piece.volume_mm3()])
    for name, pin in pins.items():
        if _turn(pin, bed) is None:
            raise CadError("E_GEOM_OP_FAILED", f"{name} exceeds the bed", "try smaller dowels", param="dowel_mm")
    total = math.fsum(p.volume_mm3() for p in parts)
    data = {
        "parts": len(parts),
        "volume_mm3": total,
        "input_volume_mm3": input_volume,
        "socket_volume_mm3": max(0.0, before - total),
        "cuts": {"cols": ["name", "axis", "position_mm"], "rows": cuts},
        "pieces": {"cols": ["model", "rotate_deg", "size_mm", "volume_mm3"], "rows": rows},
        "pins": {
            "cols": [
                "model",
                "part_a",
                "part_b",
                "axis",
                "center_mm",
                "diameter_mm",
                "length_mm",
                "hole_depth_mm",
                "clearance_mm",
            ],
            "rows": holes,
        },
    }
    return {**models, **pins}, data
