"""Inspect flat cut contours without adding closing lines or counting drawing annotations."""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Vec3

SAGITTA = 0.001
GRID = 1e-7
XY = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))


@dataclass
class Drawing:
    entities: Sequence[Mapping[str, Any]]
    frame: tuple[Vec3, Vec3, Vec3]
    thickness: float | None = None

    def point(self, xy: Sequence[float]) -> Vec3:
        o, x, n = (np.array(p) for p in self.frame)
        px, py, pz = o + xy[0] * x + xy[1] * np.cross(n, x)
        return float(px), float(py), float(pz)


def drawing(ctx: Ctx, target: Any, plane: str | None) -> Drawing:
    if target.kind in ("flat", "sketch"):
        source = getattr(target.provenance, "units_source", None) or target.meta.get("units_source")
        if source == "assumed" and not any(w["code"] == "W_UNITS_ASSUMED" for w in ctx.warnings):
            ctx.warn("W_UNITS_ASSUMED", "Imported drawing units were assumed to be mm.", units="mm")
        if plane is not None:
            raise CadError(
                "E_PARAM_CONFLICT",
                "plane applies only to solid sections",
                "omit plane for flats and sketches",
                param="plane",
            )
        if target.kind == "sketch":
            return Drawing(target.entities, target.plane)
        layer = next((name for name in ("CUT", "SECTION", "VISIBLE") if target.layers.get(name)), None)
        if layer is None:
            raise CadError("E_GEOM_EMPTY", "no cutting layer", "add outlines on the CUT layer", param="target")
        p = target.meta.get("plane", {})
        frame = (
            (p["origin_mm"], p["x_dir"], p["normal"])
            if isinstance(p, Mapping) and all(k in p for k in ("origin_mm", "x_dir", "normal"))
            else XY
        )
        return Drawing(target.layers[layer], frame, target.meta.get("thickness_mm"))

    if target.kind not in ("brep", "mesh"):
        raise CadError(
            "E_KERNEL_MISMATCH", "target has no cut profile", "supply a sketch, flat or closed solid", param="target"
        )
    lo, hi = map(np.array, target.bbox())
    if plane is None:
        # Ties (e.g. a tube with height equal to diameter) favor the XY section.
        axis = 2 - int(np.argmin((hi - lo)[::-1]))
        plane = f"plane:{'xyz'[axis]}={(hi[axis] + lo[axis]) / 2}"
    flat = ctx.call("measure.section", model=target, plane=plane).models["section"]
    profile = drawing(ctx, flat, None)
    normal = np.abs(profile.frame[2])
    profile.thickness = float((hi - lo) @ normal) if max(normal) > 1 - 1e-10 else None
    return profile


def _paths(d: Drawing) -> tuple[list, list, float]:
    from shapely import LineString, line_merge, multilinestrings

    from cad_for_ai.kernel.sketch import _segment_points

    segments = {}
    duplicates = []
    length = 0.0
    for e in d.entities:
        if e.get("construction"):
            continue
        coords = _segment_points(e, SAGITTA)
        if coords is None:
            continue
        points, closed = coords
        if closed:
            points = np.vstack([points, points[0]])
        if e["type"] == "circle":
            length += math.tau * e["r"]
        elif e["type"] == "arc":
            length += math.radians((e["a1_deg"] - e["a0_deg"]) % 360 or 360) * e["r"]
        else:
            length += float(np.linalg.norm(np.diff(points, axis=0), axis=1).sum())
        nodes = [tuple(pt) for pt in np.rint(points / GRID).astype(np.int64).tolist()]
        for a, b in itertools.pairwise(nodes):
            if a == b:
                continue
            key = (a, b) if a < b else (b, a)
            if key in segments:
                duplicates.append(d.point(np.mean(key, axis=0) * GRID))
            else:
                segments[key] = LineString(np.asarray(key) * GRID)
    if not segments:
        raise CadError("E_GEOM_EMPTY", "no cutting paths", "provide lines, circles, arcs or polylines", param="target")
    merged = line_merge(multilinestrings(list(segments.values())))
    paths = [merged] if merged.geom_type == "LineString" else list(merged.geoms)
    return paths, duplicates, length


def _width(poly: Any) -> float:
    """Minimum caliper width. On a convex ring the opposite vertex is where
    the tangent first turns through pi. Find it for each edge in linear space.
    """
    ring = poly.convex_hull.exterior
    points = np.asarray(ring.coords)[:-1]
    if not ring.is_ccw:
        points = points[::-1]
    edges = np.roll(points, -1, axis=0) - points
    tangent = np.unwrap(np.arctan2(edges[:, 1], edges[:, 0]))
    opposite = np.searchsorted(np.concatenate((tangent, tangent + math.tau)), tangent + math.pi)
    delta = points[opposite % len(points)] - points
    area = edges[:, 0] * delta[:, 1] - edges[:, 1] * delta[:, 0]
    return float(np.min(area / np.linalg.norm(edges, axis=1)))


def _neck(poly: Any, width: float) -> tuple[float, Any] | None:
    """First erosion that separates lobes of a concave outline. Narrow channels
    and webs within one outline can be missed by comparing distinct rings alone.
    """
    from shapely.ops import nearest_points

    if poly.equals(poly.convex_hull):
        return None
    # Find a split before both ends disappear, then refine the first split.
    low = 0.0
    for high in np.linspace(width / 32, width, 32):
        eroded = poly.buffer(-high / 2)
        if eroded.is_empty:
            break
        if eroded.geom_type == "MultiPolygon":
            while high - low > SAGITTA:
                mid = (low + high) / 2
                candidate = poly.buffer(-mid / 2)
                if candidate.geom_type == "MultiPolygon":
                    high, eroded = mid, candidate
                else:
                    low = mid
            a, b = nearest_points(eroded.geoms[0], eroded.geoms[1])
            return float(high), ((a.x + b.x) / 2, (a.y + b.y) / 2)
        low = high
    return None


def _extent_points(d: Drawing, *, turns: bool) -> np.ndarray:
    """Include circular extrema in each queried direction, even between sampled contour vertices."""
    from cad_for_ai.kernel.sketch import _segment_points

    axes = np.arange(0.0, 360.0, 1.0 if turns else 90.0)
    points = []
    for item in d.entities:
        if item.get("construction"):
            continue
        kind = item.get("type")
        if kind in ("arc", "circle"):
            degrees = axes
            if kind == "arc":
                start, end = item["a0_deg"], item["a1_deg"]
                width = (end - start) % 360 or 360
                degrees = np.r_[start, end, axes[((axes - start) % 360) <= width]]
            angles = np.radians(degrees)
            points.append(np.asarray(item["c"]) + item["r"] * np.column_stack((np.cos(angles), np.sin(angles))))
        elif (segment := _segment_points(item, SAGITTA)) is not None:
            points.append(segment[0])
    return np.vstack(points)


def footprint(d: Drawing, bed: Sequence[float] | None) -> tuple[dict, Vec3 | None]:
    """Current centreline extents, with a possible in-plane turn for a specified bed."""
    from cad_for_ai.kernel.bed import bed_fit_report

    points = _extent_points(d, turns=False)
    size = np.ptp(points, axis=0)
    data = {
        "size_mm": size.tolist(),
        "bed_mm": None,
        "fits_bed": None,
        "fits_bed_rotated_deg": None,
        "bed_excess_mm": None,
    }
    if bed is None:
        return data, None
    if (
        not isinstance(bed, (list, tuple))
        or len(bed) != 2
        or any(type(v) not in (float, int) or not math.isfinite(v) or v <= 0 for v in bed)
    ):
        raise CadError(
            "E_PROFILE_INVALID", "Invalid cutting bed.", "Supply two positive dimensions in bed_mm.", param="cut2d"
        )
    # When a turn is needed, include support points of arcs for each sampled
    # orientation. Full circles must not appear narrower between chord endpoints.
    fits, angle, over = bed_fit_report(points if np.all(size <= bed) else _extent_points(d, turns=True), 0, bed)
    data.update(bed_mm=list(bed), fits_bed=fits, fits_bed_rotated_deg=angle, bed_excess_mm=over)
    if fits:
        return data, None
    axis = int(np.argmax(size - np.asarray(bed)))
    return data, d.point(points[points[:, axis].argmax()])


def analyze(d: Drawing) -> tuple[dict, dict]:
    from shapely import Polygon, STRtree
    from shapely.ops import nearest_points

    paths, duplicates, length = _paths(d)
    rings = []
    open_ends = []
    invalid = []
    for path in paths:
        if not path.is_closed:
            open_ends.append(d.point(path.coords[0]))
        if not path.is_simple:
            invalid.append(d.point(path.coords[0]))
        elif path.is_closed:
            rings.append(path)

    # Distinct contours must stay separated. Use a spatial index to avoid all-pairs geometry calls.
    gaps = []
    tree = STRtree(paths)
    for i, path in enumerate(paths):
        nearest, distances = tree.query_nearest(path, exclusive=True, return_distance=True)
        for j, gap in zip(nearest, distances):
            if j <= i:
                continue
            a, b = nearest_points(path, paths[j])
            spot = d.point(((a.x + b.x) / 2, (a.y + b.y) / 2))
            if gap < GRID:
                invalid.append(spot)
            else:
                gaps.append((float(gap), spot))
    # Containment parity handles an island inside a hole. Keep the outer diameter out of min_hole_d.
    polys = [Polygon(r) for r in rings]
    tree = STRtree(polys)
    widths = []
    holes = []
    circles = {
        (round(e["c"][0], 6), round(e["c"][1], 6), round(e["r"], 6)): 2 * e["r"]
        for e in d.entities
        if e["type"] == "circle" and not e.get("construction")
    }
    for i, (ring, poly) in enumerate(zip(rings, polys)):
        hole = sum(j != i for j in tree.query(ring, predicate="within")) % 2
        origin = poly.centroid
        width = None
        if circles:
            radius = float(np.linalg.norm(np.asarray(ring.coords[0]) - [origin.x, origin.y]))
            width = circles.get((round(origin.x, 6), round(origin.y, 6), round(radius, 6)))
        width = width if width is not None else _width(poly)
        record = (float(width), d.point(ring.coords[0]))
        widths.append(record)
        if hole:
            holes.append(record)
        elif split := _neck(poly, width):
            gaps.append((split[0], d.point(split[1])))
    data = {
        "cut_length_mm": length,
        "pierces": len(paths),
        "open_contours": len(open_ends),
        "duplicate_segments": len(duplicates),
        "intersections": len(invalid),
    }
    locations = {"open_contours": open_ends, "duplicate_segments": duplicates, "intersections": invalid}
    for key, candidates in (("min_feature_mm", widths), ("min_hole_d_mm", holes), ("min_web_mm", gaps)):
        data[key] = min(candidates)[0] if candidates else None
        locations[key] = [min(candidates)[1]] if candidates else []
    return data, locations
