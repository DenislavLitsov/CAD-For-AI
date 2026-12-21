"""Piecewise conformal charts with per-corner UV seams and explicit area distortion."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.kernel.parameterize import parameterize
from cad_for_ai.kernel.surface import SurfaceModel
from cad_for_ai.lib.meshops.decimate import edge_neighbours


@dataclass
class Chart:
    rows: np.ndarray
    uv: np.ndarray
    stretch: float
    w: float
    h: float


def _groups(tris: np.ndarray, normals: np.ndarray, threshold: float = 0.5) -> list:
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import connected_components

    neighbours = edge_neighbours(tris)
    a = np.repeat(np.arange(len(tris)), 3)
    b = neighbours.ravel()
    take = (a != b) & (np.sum(normals[a] * normals[b], axis=1) >= threshold)
    graph = csr_matrix((np.ones(int(take.sum())), (a[take], b[take])), shape=(len(tris), len(tris)))
    _, groups = connected_components(graph, directed=False)
    order = np.argsort(groups, kind="stable")
    return np.split(order, np.flatnonzero(np.diff(groups[order])) + 1)


def _chart(points, faces, normals, areas, ids, limit):
    first = normals[ids[0]]
    if np.min(normals[ids] @ first) > 1 - 1e-10:
        axis = np.eye(3)[np.argmin(abs(first))]
        y = np.cross(first, axis)
        y /= np.linalg.norm(y)
        basis = np.array([np.cross(y, first), y])
        corner = points[faces[ids]]
        uv = (corner - corner[0, 0]) @ basis.T
    else:
        if len(ids) > 10000:
            return None
        try:
            _, tri, coords, _, _, _ = parameterize(points, faces[ids], tube=True)
        except CadError as err:
            if err.code not in ("E_GEOM_OP_FAILED", "E_TOO_LARGE", "E_GEOM_EMPTY"):
                raise
            return None
        uv = coords[tri]
    a, b, c = uv.transpose(1, 0, 2)
    u, v = b - a, c - a
    flat = (u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]) / 2
    if np.min(flat) <= 0:
        return None
    scale = areas[ids].sum() / flat.sum()
    stretch = float(np.max(abs(flat * scale / areas[ids] - 1)))
    if stretch < 1e-10:
        stretch = 0.0
    if stretch > limit:
        return None
    uv *= math.sqrt(scale)
    uv -= uv.min(axis=(0, 1))
    w, h = uv.max(axis=(0, 1))
    if w < h:
        uv = np.stack((uv[:, :, 1], w - uv[:, :, 0]), axis=-1)
        w, h = h, w
    return Chart(ids, uv, stretch, float(w), float(h))


def _layout(charts: list[Chart], size: float, border: float):
    # Decreasing-height shelves, in original length units.
    x = y = border
    height = 0.0
    positions = []
    for chart in charts:
        if x + chart.w + border > size:
            y += height + 2 * border
            x = border
            height = 0.0
        if x + chart.w + border > size or y + chart.h + border > size:
            return None
        positions.append((x, y))
        height = max(height, chart.h)
        x += chart.w + 2 * border
    return positions


def unwrap(ctx: Ctx, surf: SurfaceModel, limit: float, padding: float) -> Result:
    if not 0 <= limit <= 1 or not 0 <= padding <= 0.1:
        raise CadError(
            "E_PARAM_RANGE", "invalid stretch or padding", "use max_stretch_ratio in [0,1] and padding_ratio in [0,0.1]"
        )
    if not 1 <= len(surf.tris) <= 250000:
        raise CadError(
            "E_TOO_LARGE" if len(surf.tris) else "E_GEOM_EMPTY",
            "expected 1 to 250,000 triangles",
            "simplify the surface before unwrapping",
        )
    points, inv = np.unique(surf.verts, axis=0, return_inverse=True)
    faces = inv.ravel()[surf.tris]
    a, b, c = points[faces].transpose(1, 0, 2)
    cross = np.cross(b - a, c - a)
    areas = np.linalg.norm(cross, axis=1) / 2
    if not np.all(np.isfinite(areas)) or np.min(areas) < 1e-12:
        raise CadError("E_MODEL_INVALID", "degenerate input faces", "use mesh.repair before unwrapping")
    normals = cross / (2 * areas[:, None])
    pending = _groups(faces, normals)
    charts = []
    allocated = 0
    centers = (a + b + c) / 3
    while pending:
        ctx.check_cancel()
        if len(charts) + len(pending) > 20000:
            raise CadError("E_TOO_LARGE", "too many islands", "simplify the surface or increase max_stretch_ratio")
        ids = pending.pop()
        chart = _chart(points, faces, normals, areas, ids, limit)
        if chart is not None:
            charts.append(chart)
            allocated += len(ids)
            if len(charts) % 25 == 0:
                ctx.progress(0.9 * allocated / len(faces), f"parameterized {len(charts)} charts")
            continue
        if len(ids) < 2:
            raise CadError("E_GEOM_OP_FAILED", "an island would collapse", "remove sliver triangles")
        direction = int(np.argmax(np.ptp(centers[ids], axis=0)))
        ordered = ids[np.argsort(centers[ids, direction], kind="stable")]
        for subset in np.array_split(ordered, 2):
            pending.extend(subset[g] for g in _groups(faces[subset], normals[subset]))
    charts.sort(key=lambda c: (-round(c.h, 9), -round(c.w, 9), int(c.rows.min())))
    border = math.sqrt(float(areas.sum())) * padding
    occupied = sum((c.w + 2 * border) * (c.h + 2 * border) for c in charts)
    lo = max(math.sqrt(occupied), max(c.w for c in charts) + 2 * border)
    hi = lo * 2
    while _layout(charts, hi, border) is None:
        hi *= 2
    for _ in range(32):
        mid = (hi + lo) / 2.0
        if _layout(charts, mid, border) is not None:
            hi = mid
        else:
            lo = mid
    positions = _layout(charts, hi, border)
    uv = np.empty((len(faces), 3, 2))
    peak = max(c.stretch for c in charts)
    for chart, pos in zip(charts, positions, strict=True):
        uv[chart.rows] = (chart.uv + pos) / hi
    occupied_uv = float(areas.sum()) / hi**2
    values = uv.reshape(-1, 2)
    # A fully disconnected triangle soup may have exactly 3m vertices.
    # Preserve the attribute convention in that case, even after reordering.
    if len(surf.verts) == len(values):
        per_vertex = np.zeros_like(values)
        per_vertex[surf.tris.ravel()] = values
        if not np.allclose(per_vertex[surf.tris.ravel()], values, rtol=0, atol=1e-12):
            raise CadError(
                "E_MODEL_INVALID",
                "unused vertices conflict with per-corner UVs",
                "remove unused vertices before unwrapping",
            )
        values = per_vertex
    if any(mat.texture for mat in surf.materials):
        ctx.warn(
            "W_ATTRIBUTES_LOST",
            "new UV coordinates replace the previous texture mapping. Bake from the original surface.",
        )
    out = surf.evolve(attrs={**surf.attrs, "uv": values})
    return Result(
        models={"out": out},
        data={
            "islands": len(charts),
            "stretch_ratio": peak,
            "coverage_ratio": occupied_uv,
            "atlas_scale_mm": hi,
            "padding_ratio": border / hi,
        },
        method="analytic",
        accuracy={"rel": 1e-9},
    )
