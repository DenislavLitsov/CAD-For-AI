"""Deterministic bottom-left packing of projected outlines on rectangular stock."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.flat import FlatModel
from cad_for_ai.kernel.plate import project_footprint


def _outline(ctx: Ctx, ref: Any) -> Any:
    import shapely

    from cad_for_ai.kernel.sketch import entity_loops

    obj = ctx.load(ref)
    if obj.kind == "brep" and obj.sheet is not None:
        obj = ctx.call("sheet.unfold", model=obj).models["out"]
    if obj.kind in ("mesh", "brep"):
        poly = project_footprint(ctx.load(obj, "mesh"))
    elif obj.kind in ("flat", "sketch"):
        if obj.kind == "sketch":
            entities = obj.entities
        else:
            layer = next((k for k in ("CUT", "OUTLINE") if k in obj.layers), None)
            if not layer or "paper" in obj.meta:
                raise CadError(
                    "E_PARAM_TYPE",
                    "drawing needs a CUT or OUTLINE layer in part coordinates",
                    "use sheet.unfold or a closed profile",
                    param="parts",
                )
            entities = obj.layers[layer]
        loops, opened = entity_loops(entities, 0.01)
        if opened or not loops:
            raise CadError(
                "E_GEOM_EMPTY",
                "expected closed cutting contours",
                "close the contours and remove open lines",
                param="parts",
            )
        poly = shapely.build_area(shapely.MultiLineString([shapely.LinearRing(x) for x, _ in loops]))
    else:
        raise CadError(
            "E_KERNEL_MISMATCH",
            "unsupported part kind",
            "pass sketches, flat patterns, meshes or B-reps",
            param="parts",
        )
    if (
        poly.geom_type not in ("Polygon", "MultiPolygon")
        or poly.is_empty
        or not poly.is_valid
        or not 1e-10 < poly.area < math.inf
    ):
        raise CadError("E_GEOM_EMPTY", "missing or invalid area", "repair the outlines", param="parts")
    if shapely.get_num_coordinates(poly) > 50000:
        raise CadError("E_TOO_LARGE", "too many outline segments", "simplify the part")
    return poly


@dataclass
class Pose:
    shape: Any
    guard: Any
    angle: float
    dx: float
    dy: float
    anchors: np.ndarray
    w: float
    h: float


@dataclass
class Placed:
    index: int
    pose: Pose
    x: float
    y: float
    geometry: Any
    obstacle: Any


def _anchors(poly: Any) -> np.ndarray:
    import shapely

    a = shapely.get_coordinates(poly)
    limit = 32
    if len(a) > limit:
        indices = np.concatenate([a.argmin(axis=0), a.argmax(axis=0), np.linspace(0, len(a) - 1, limit, dtype=int)])
        a = a[indices]
    return np.unique(a, axis=0)


def _poses(poly: Any, rotations: int, rect: bool, w: float, h: float, margin: float) -> list:
    from shapely import affinity, box

    poses = []
    for i in range(rotations):
        angle = i * (90 if rect else 360 / rotations)
        turned = affinity.rotate(poly, angle, origin=(0, 0))
        left, bottom, right, top = turned.bounds
        a, b = right - left, top - bottom
        if a > w - 2 * margin + 1e-8 or b > h - 2 * margin + 1e-8:
            continue
        shape = affinity.translate(turned, -left, -bottom)
        guard = box(0, 0, a, b) if rect else shape
        if any(
            guard.equals_exact(p.guard, 1e-9) or (rect and abs(p.w - a) < 1e-9 and abs(p.h - b) < 1e-9) for p in poses
        ):
            continue
        anchors = (
            np.empty((0, 2)) if rect else _anchors(guard.buffer(margin / 2, join_style="mitre") if margin else guard)
        )
        poses.append(Pose(shape, guard, angle, -left, -bottom, anchors, a, b))
    return poses


def _candidates(placed: list[Placed], pose: Pose, w: float, h: float, gap: float) -> list:
    # Translations use the lower-left of the turned bounds. Bounding corners
    # cover straight rows. Vertex contacts include re-entrant edges and holes.
    positions = {(gap, gap)}
    for item in placed:
        x, y = item.x, item.y
        x1, y1 = x + item.pose.w, y + item.pose.h
        positions.update(
            (
                (x1 + gap, gap),
                (gap, y1 + gap),
                (x1 + gap, y),
                (x, y1 + gap),
                (x1 + gap, y1 - pose.h),
                (x1 - pose.w, y1 + gap),
            )
        )
        if pose.anchors.size:
            offsets = item.pose.anchors[:, None, :] - pose.anchors[None, :, :] + [x, y]
            offsets = offsets.reshape(-1, 2)
            inside = (
                (offsets[:, 0] >= gap - 1e-8)
                & (offsets[:, 0] <= w - pose.w - gap + 1e-8)
                & (offsets[:, 1] >= gap - 1e-8)
                & (offsets[:, 1] <= h - pose.h - gap + 1e-8)
            )
            positions.update(map(tuple, offsets[inside].round(9).tolist()))
    return [
        (x, y)
        for x, y in positions
        if gap - 1e-08 <= x <= w - pose.w - gap + 1e-08 and gap - 1e-08 <= y <= h - pose.h - gap + 1e-08
    ]


def _find(
    ctx: Ctx, index: int, items: list[Placed], poses: list[Pose], w: float, h: float, gap: float
) -> Placed | None:
    from shapely import affinity

    best = None
    key = None
    boxes = np.array([[p.x, p.y, p.x + p.pose.w, p.y + p.pose.h] for p in items]).reshape(-1, 4)
    used_x = max((item.x + item.pose.w for item in items), default=0.0)
    used_y = max((item.y + item.pose.h for item in items), default=0.0)
    for pose in poses:
        ctx.check_cancel()
        # Prefer adding a part within the current stock envelope before
        # growing a new row. This also pairs complementary sloped rims.
        locations = _candidates(items, pose, w, h, gap)

        def priority(p, current=pose):
            x, y = p
            area = max(used_x, x + current.w) * max(used_y, y + current.h)
            if current.anchors.size and items:
                # Favor using the open corners of the most recently placed
                # outline. The collision check still uses the entire polygon.
                a, b, c, d = boxes[-1]
                area -= max(0.0, min(x + current.w, c) - max(x, a)) * max(0.0, min(y + current.h, d) - max(y, b))
            return round(float(area), 7), round(y, 8), round(x, 8), round(current.h, 8), current.angle, y, x

        locations.sort(key=priority)
        for ordinal, (x, y) in enumerate(locations):
            score = priority((x, y))
            if key is not None and score >= key:
                break
            if ordinal % 100 == 0:
                ctx.check_cancel()
            # A broad phase on bounds avoids polygon work along straight shelves.
            nearby = np.flatnonzero(
                (boxes[:, 2] > x - gap + 1e-8)
                & (boxes[:, 3] > y - gap + 1e-8)
                & (boxes[:, 0] < x + pose.w + gap - 1e-8)
                & (boxes[:, 1] < y + pose.h + gap - 1e-8)
            )
            if len(nearby) and not pose.anchors.size:
                continue
            guard = affinity.translate(pose.guard, x, y)
            if any(_collide(guard, items[j].obstacle, gap) for j in nearby):
                continue
            key = score
            best = Placed(index, pose, x, y, affinity.translate(pose.shape, x, y), guard)
            break
    return best


def _collide(a: Any, b: Any, gap: float) -> bool:
    if gap > 0 and a.distance(b) < gap - 1e-8:
        return True
    return a.intersects(b) and a.intersection(b).area > 1e-9 * min(a.area, b.area)


def pack(ctx: Ctx, parts: list, stock: tuple, gap: float, *, rect: bool, rotations: int) -> Result:
    import shapely

    w, h = stock
    if not 0 <= 2 * gap < min(w, h) or max(w, h) > 1e7:
        raise CadError(
            "E_PARAM_RANGE",
            "invalid stock or edge allowance",
            "use positive sheet dimensions exceeding twice the gap",
            param="sheet_mm",
        )
    if not 1 <= len(parts) <= 256 or not 1 <= rotations <= 36:
        raise CadError("E_PARAM_RANGE", "invalid nesting budget", "supply 1 to 256 parts and 1 to 36 rotations")
    instances = []
    cache = {}
    hashes = []
    vertices = 0
    for i, ref in enumerate(parts):
        part = ctx.load(ref)
        digest = part.version_hash()
        hashes.append(digest)
        if digest not in cache:
            poly = _outline(ctx, part)
            variants = _poses(poly, rotations, rect, w, h, gap)
            if not variants:
                raise CadError(
                    "E_PARAM_RANGE",
                    f"part {i} does not fit on an empty sheet",
                    "use a larger sheet, smaller gap or more rotations",
                    param="parts",
                )
            cache[digest] = poly, variants
        poly, variants = cache[digest]
        vertices += shapely.get_num_coordinates(poly)
        if vertices > 500000:
            raise CadError("E_TOO_LARGE", "too many contour points", "simplify the cutting contours")
        instances.append((i, poly.area, variants))
    sheets = []
    for rank, (idx, area, variants) in enumerate(sorted(instances, key=lambda row: (-row[1], row[0]))):
        ctx.progress(rank / len(parts), f"placing area-ranked part {rank + 1}/{len(parts)}")
        for sheet in sheets:
            found = _find(ctx, idx, sheet, variants, w, h, gap)
            if found:
                sheet.append(found)
                break
        else:
            placement = _find(ctx, idx, [], variants, w, h, gap)
            if placement is None:
                raise CadError("E_GEOM_OP_FAILED", "placement failed on an empty sheet", "check stock and gap")
            sheets.append([placement])
    layers = {}
    rows = []
    edge = min(w, h)
    nearest = None
    for sheet_id, items in enumerate(sheets, 1):
        layer = f"SHEET_{sheet_id}"
        output = []
        for k, item in enumerate(items):
            poly = item.geometry
            x0, y0, x1, y1 = poly.bounds
            edge = min(edge, x0, y0, w - x1, h - y1)
            for other in items[:k]:
                if _collide(poly, other.geometry, gap):
                    raise CadError(
                        "E_GEOM_OP_FAILED",
                        "cutting contours overlap or violate clearance",
                        "increase sheet size or gap",
                    )
                dist = poly.distance(other.geometry)
                nearest = dist if nearest is None else min(nearest, dist)
            for p in shapely.get_parts(poly):
                for ring in [p.exterior, *p.interiors]:
                    pts = np.array(ring.coords)[:-1]
                    output.append(
                        {
                            "id": f"e{len(output)}",
                            "type": "polyline",
                            "pts": pts.tolist(),
                            "closed": True,
                            "part": item.index,
                        }
                    )
            rows.append(
                [item.index, sheet_id, item.pose.angle, [item.pose.dx + item.x, item.pose.dy + item.y], poly.area]
            )
        layers[layer] = output
    if edge + 1e-8 < gap:
        raise CadError("E_GEOM_OP_FAILED", "placement exceeds the usable area", "increase the sheet size")
    placement = {"cols": ["part", "sheet", "rotation_deg", "translate_mm", "area_mm2"], "rows": sorted(rows)}
    usage = math.fsum(item[1] for item in instances) / (len(sheets) * w * h)
    flat = FlatModel(
        layers=layers, meta={"layout": placement, "sheet_mm": [w, h], "input_hashes": hashes, "gap_mm": gap}
    )
    return Result(
        models={"out": flat},
        data={
            "placed": len(rows),
            "sheets": len(sheets),
            "utilisation_ratio": min(usage, 1.0),
            "placements": placement,
            "min_edge_mm": max(edge, 0.0),
            "min_gap_mm": nearest,
        },
        method="sampled",
        accuracy={"abs_mm": max(0.01, float(getattr(ctx.settings, "tess_tol_mm", 0.01)))},
        summary=f"{len(rows)} parts on {len(sheets)} sheets, {usage * 100:.5g}% material use",
    )
