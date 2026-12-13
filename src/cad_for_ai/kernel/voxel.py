"""Voxels (section 4.10.6): occupancy from exact slices rasterised per layer with numpy; signed distance through
scipy.ndimage.distance_transform_edt (scipy imported inside).

A voxel is occupied when its centre lies inside the exact Manifold.slice section at the centre height (even-odd
rule, half-open crossings), so the occupied volume converges like a midpoint rule. Boundary voxels (occupied, with
an empty face neighbour) get the dominant surface label: the label with the most surface samples (spaced one voxel
apart on every triangle) inside the voxel, else the label of the nearest sample.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Vec3

if TYPE_CHECKING:
    import manifold3d

    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.model import Selection

__all__ = ["MAX_VOXELS", "VoxelGrid", "rasterize", "voxelize"]

MAX_VOXELS = 400_000_000  # E_TOO_LARGE beyond this many cells
_MAX_SAMPLES = 2_000_000


@dataclass
class VoxelGrid:
    """A regular occupancy grid: origin (corner of voxel 0,0,0), voxel size and a bool array (nx, ny, nz)."""

    origin_mm: Vec3
    voxel_mm: float
    occ: np.ndarray  # bool (nx, ny, nz)
    labels: np.ndarray | None = None  # dominant surface label per boundary voxel

    def centers(self, axis: int) -> np.ndarray:
        """Voxel centre coordinates along axis 0 (x), 1 (y) or 2 (z)."""
        return self.origin_mm[axis] + (np.arange(self.occ.shape[axis]) + 0.5) * self.voxel_mm

    def volume_mm3(self) -> float:
        """Occupied volume: count x voxel^3."""
        return float(self.occ.sum()) * self.voxel_mm**3

    def boundary(self) -> np.ndarray:
        """Occupied voxels with at least one empty face neighbour (outside the grid counts as empty)."""
        occ = self.occ
        pad = np.pad(occ, 1, constant_values=False)
        inner = (pad[:-2, 1:-1, 1:-1] & pad[2:, 1:-1, 1:-1] & pad[1:-1, :-2, 1:-1] & pad[1:-1, 2:, 1:-1]) & (
            pad[1:-1, 1:-1, :-2] & pad[1:-1, 1:-1, 2:]
        )
        return occ & ~inner

    def sdf_mm(self) -> np.ndarray:
        """Signed distance per voxel in mm (negative inside) via scipy.ndimage EDT: the distance between voxel
        centres to the nearest voxel of the other state, minus half a voxel (the surface lies between them)."""
        from scipy.ndimage import distance_transform_edt

        occ = np.asarray(self.occ, dtype=bool)
        v = float(self.voxel_mm)
        if not occ.any():
            return np.full(occ.shape, np.inf)
        if occ.all():
            return np.full(occ.shape, -np.inf)
        outside = distance_transform_edt(~occ)
        inside = distance_transform_edt(occ)
        return np.where(occ, -(inside - 0.5), outside - 0.5) * v


def rasterize(cs: manifold3d.CrossSection, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """bool (len(xs), len(ys)): points (x, y) inside the section (even-odd rule; crossings half-open in y)."""
    polys = [np.asarray(p, dtype=np.float64) for p in cs.to_polygons() if len(p) >= 3]
    out = np.zeros((len(xs), len(ys)), dtype=bool)
    if not polys:
        return out
    p0 = np.concatenate(polys)
    p1 = np.concatenate([np.roll(p, -1, axis=0) for p in polys])
    x0, y0, x1, y1 = p0[:, 0], p0[:, 1], p1[:, 0], p1[:, 1]
    keep = y0 != y1
    x0, y0, x1, y1 = x0[keep], y0[keep], x1[keep], y1[keep]
    if len(x0) == 0:
        return out
    xs = np.asarray(xs, dtype=np.float64)
    ys = np.asarray(ys, dtype=np.float64)
    rows = max(1, int(4_000_000 // max(1, len(x0))))
    for start in range(0, len(ys), rows):
        yy = ys[start : start + rows, None]
        cross = ((y0 <= yy) & (yy < y1)) | ((y1 <= yy) & (yy < y0))
        with np.errstate(divide="ignore", invalid="ignore"):
            xc = x0 + (yy - y0) * (x1 - x0) / (y1 - y0)
        xc = np.where(cross, xc, np.inf)
        xc.sort(axis=1)
        for j in range(xc.shape[0]):
            counts = np.searchsorted(xc[j], xs, side="right")
            out[:, start + j] = (counts % 2) == 1
    return out


def _surface_samples(
    verts: np.ndarray, tris: np.ndarray, labels: np.ndarray, spacing: float
) -> tuple[np.ndarray, np.ndarray]:
    """Points on every triangle on a barycentric grid about `spacing` apart, with their labels (deterministic)."""
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    longest = np.maximum(
        np.maximum(np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1)), np.linalg.norm(a - c, axis=1)
    )
    n_sub = np.maximum(1, np.ceil(longest / spacing)).astype(np.int64)
    total = int((n_sub * (n_sub + 1) // 2 + 1).sum())
    if total > _MAX_SAMPLES:
        n_sub = np.maximum(1, np.ceil(n_sub * math.sqrt(_MAX_SAMPLES / total))).astype(np.int64)
    pts, labs = [], []
    for n in np.unique(n_sub):
        idx = np.flatnonzero(n_sub == n)
        i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing="ij")
        m = (i + j) <= n
        u = (i[m] + 1 / 3) / (n + 1)
        w = (j[m] + 1 / 3) / (n + 1)
        bary = np.column_stack([1 - u - w, u, w])
        p = (
            bary[None, :, 0, None] * a[idx, None]
            + bary[None, :, 1, None] * b[idx, None]
            + bary[None, :, 2, None] * c[idx, None]
        )
        pts.append(p.reshape(-1, 3))
        labs.append(np.repeat(labels[idx], len(bary)))
    return np.concatenate(pts), np.concatenate(labs)


def voxelize(model: MeshModel, voxel_mm: float, *, region: Selection | None = None, pad: int = 2) -> VoxelGrid:
    """Occupancy of a mesh (or of a selected region) on a grid padded by `pad` voxels.

    region: a face Selection limits the grid to the bounding box of those faces (the solid's occupancy inside
    it); a body Selection voxelises only those bodies (ids index the model's one body order,
    MeshModel.body_manifolds(), which kernel.select's bodies and MeshModel.decompose() use too)."""
    v = float(voxel_mm)
    if not v > 0:
        raise CadError("E_PARAM_RANGE", f"voxel_mm must be > 0, not {voxel_mm}", "pass a positive voxel size")
    target = model
    lo, hi = (np.asarray(c, dtype=np.float64) for c in model.bbox())
    if region is not None:
        if region.kind == "body":
            bodies = model.decompose()
            bad = [i for i in region.ids if not 0 <= i < len(bodies)]
            if bad:
                raise CadError(
                    "E_REF_NOT_FOUND", f"body {bad[0]} does not exist ({len(bodies)} bodies)", "select bodies"
                )
            chosen = [bodies[i] for i in region.ids]
            if not chosen:
                raise CadError("E_REF_NOT_FOUND", "the region selects no body", "select at least one body")
            target = chosen[0] if len(chosen) == 1 else chosen[0].boolean(chosen[1:], "union", feature="region")
            lo, hi = (np.asarray(c, dtype=np.float64) for c in target.bbox())
        elif region.kind == "face":
            verts, tris, labels = model.arrays()
            sel = np.isin(labels, np.asarray(region.ids, dtype=np.uint32))
            if not sel.any():
                raise CadError("E_REF_NOT_FOUND", "the region selects no faces", "select at least one face")
            pts = verts[np.unique(tris[sel])]
            lo, hi = pts.min(axis=0), pts.max(axis=0)
        else:
            raise CadError(
                "E_PARAM_RANGE",
                f"voxelize regions are faces or bodies, not {region.kind}",
                "select faces or bodies",
                allowed=["face", "body"],
            )
    pad = max(0, int(pad))
    n = np.maximum(1, np.ceil((hi - lo) / v - 1e-9).astype(np.int64)) + 2 * pad
    if int(np.prod(n)) > MAX_VOXELS:
        raise CadError(
            "E_TOO_LARGE",
            f"{int(np.prod(n))} voxels at {v} mm exceed {MAX_VOXELS}",
            "use a larger voxel_mm",
            param="voxel_mm",
        )
    origin = lo - pad * v
    grid = VoxelGrid(
        origin_mm=(float(origin[0]), float(origin[1]), float(origin[2])),
        voxel_mm=v,
        occ=np.zeros(tuple(int(k) for k in n), dtype=bool),
    )
    xs, ys, zs = grid.centers(0), grid.centers(1), grid.centers(2)
    tlo, thi = target.bbox()
    m = target.manifold
    for k, z in enumerate(zs):
        if z <= tlo[2] or z >= thi[2]:
            continue
        grid.occ[:, :, k] = rasterize(m.slice(float(z)), xs, ys)
    grid.labels = _boundary_labels(target, grid)
    return grid


def _boundary_labels(model: MeshModel, grid: VoxelGrid) -> np.ndarray | None:
    verts, tris, labels = model.arrays()
    if not labels.any():
        return None
    out = np.zeros(grid.occ.shape, dtype=np.uint32)
    bnd = np.argwhere(grid.boundary())
    if len(bnd) == 0:
        return out
    pts, labs = _surface_samples(verts, tris.astype(np.int64), labels, grid.voxel_mm)
    origin = np.asarray(grid.origin_mm)
    shape = np.asarray(grid.occ.shape)
    cell = np.floor((pts - origin) / grid.voxel_mm).astype(np.int64)
    inside = np.all((cell >= 0) & (cell < shape), axis=1)
    flat = np.ravel_multi_index(cell[inside].T, grid.occ.shape)
    ulab, lab_idx = np.unique(labs[inside], return_inverse=True)
    if len(flat):
        key = flat * len(ulab) + lab_idx.reshape(-1)
        keys, counts = np.unique(key, return_counts=True)
        cells, which = keys // len(ulab), keys % len(ulab)
        order = np.lexsort((which, -counts, cells))
        first = np.concatenate([[True], cells[order][1:] != cells[order][:-1]])
        dom_cells = cells[order][first]
        dom_labels = ulab[which[order][first]]
        out.reshape(-1)[dom_cells] = dom_labels
    bflat = np.ravel_multi_index(bnd.T, grid.occ.shape)
    missing = bflat[out.reshape(-1)[bflat] == 0]
    if len(missing):
        from scipy.spatial import cKDTree

        centers = origin + (np.column_stack(np.unravel_index(missing, grid.occ.shape)) + 0.5) * grid.voxel_mm
        _, nearest = cKDTree(pts).query(centers)
        out.reshape(-1)[missing] = labs[nearest]
    keep = np.zeros(grid.occ.size, dtype=bool)
    keep[bflat] = True
    out.reshape(-1)[~keep] = 0
    return out
