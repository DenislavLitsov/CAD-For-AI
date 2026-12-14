"""The voxel grid of the FE and its node numbering (section 8.14 "Mesh").

Occupancy comes from exact layer sections (model mode: a voxel is solid when its centre lies inside the
Manifold.slice section at its centre height, kernel.voxel.rasterize) or from printed beads (printed mode: the grid
of gcode.voxelize with bead-direction bins and the print layer of every z-slice).

Elements are the solid voxels. Bodies are face-connected groups of voxels; two bodies never share nodes (an edge or
corner contact transmits nothing, like a printed gap). In printed mode the nodes on a layer interface are split into
a lower and an upper copy, tied only where a voxel column is solid on both sides of the interface: layers bond only
where beads overlap, so the bonded area (and the interface stiffness) scales with the overlap.

The default voxel edge is the thinnest wall / 6 (rays cast inward from the surface), at most half the smallest gap
between bodies, coarsened until the estimated DOFs fit max_dofs, and snapped so that the thinnest wall is a whole
number of voxels (a voxel is solid when its centre is inside, so a wall of n.5 voxels would come out n or n + 1
voxels thick). The resolution checks of the results (voxels through the thinnest wall, its voxelised thickness, the
voxel volume against the model's) read the same rays.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.fe.elements import CORNERS

__all__ = [
    "QUAD_CORNERS",
    "FeGrid",
    "FeMesh",
    "WallRays",
    "body_gaps",
    "body_voxels",
    "build_mesh",
    "default_voxel_mm",
    "estimate_dofs",
    "exposed_quads",
    "min_wall_mm",
    "model_grid",
    "occupancy_on",
    "shell_core",
    "voxel_for_dofs",
    "voxel_wall_ratio",
    "wall_rays",
]

# local corners of each voxel face: 0 -x, 1 +x, 2 -y, 3 +y, 4 -z, 5 +z
QUAD_CORNERS = np.array(
    [[0, 2, 4, 6], [1, 3, 5, 7], [0, 1, 4, 5], [2, 3, 6, 7], [0, 1, 2, 3], [4, 5, 6, 7]], dtype=np.int64
)
_NORMALS = np.array([[-1, 0, 0], [1, 0, 0], [0, -1, 0], [0, 1, 0], [0, 0, -1], [0, 0, 1]], dtype=np.int64)
MAX_GRID_CELLS = 400_000_000


@dataclass
class FeGrid:
    """Solid voxels on a regular grid: origin (corner of voxel 0,0,0), edge, occupancy, material bin per voxel
    (printed mode: bead-direction bin, else 0) and the print layer of every z-slice (printed mode)."""

    origin_mm: np.ndarray
    voxel_mm: float
    occ: np.ndarray
    mat: np.ndarray | None = None
    z_layer: np.ndarray | None = None
    frame: str = "model"
    infill_ratio: float | None = None  # homogenised infill: stiffness and strength factor of material 1

    def centers(self, axis: int) -> np.ndarray:
        """Voxel centre coordinates along an axis."""
        return self.origin_mm[axis] + (np.arange(self.occ.shape[axis]) + 0.5) * self.voxel_mm


@dataclass
class FeMesh:
    """Elements (solid voxels) and nodes of a grid."""

    grid: FeGrid
    elem_ijk: np.ndarray  # (n_el, 3) voxel indices
    conn: np.ndarray  # (n_el, 8) node ids, local corner order of elements.CORNERS
    node_xyz: np.ndarray  # (n_nodes, 3) mm
    comp: np.ndarray  # (n_el,) body id (face-connected group)
    n_comp: int
    elem_mat: np.ndarray  # (n_el,) material index
    vox_el: np.ndarray = field(repr=False)  # (nx, ny, nz) element id or -1
    interfaces: int = 0  # layer interfaces split (printed mode)

    @property
    def n_el(self) -> int:
        return len(self.conn)

    @property
    def n_nodes(self) -> int:
        return len(self.node_xyz)

    @property
    def dofs(self) -> int:
        return 3 * self.n_nodes

    def elem_centers(self) -> np.ndarray:
        """(n_el, 3) element centres in mm."""
        g = self.grid
        return np.asarray(g.origin_mm) + (self.elem_ijk + 0.5) * g.voxel_mm


def model_grid(mesh: Any, voxel_mm: float, *, progress: Any = None) -> FeGrid:
    """Occupancy of a mesh model from its exact z-sections at the voxel centre heights (no padding: the grid starts
    at the bounding box's minimum corner)."""
    v = float(voxel_mm)
    lo, hi = (np.asarray(c, dtype=np.float64) for c in mesh.bbox())
    n = np.maximum(1, np.ceil((hi - lo) / v - 1e-9)).astype(np.int64)
    cells = int(np.prod(n))
    if cells > MAX_GRID_CELLS:
        raise CadError(
            "E_TOO_LARGE",
            f"{cells} grid cells at voxel_mm {v:g} (limit {MAX_GRID_CELLS})",
            "use a coarser voxel_mm",
            param="voxel_mm",
            retry={"voxel_mm": _round_up(v * (cells / MAX_GRID_CELLS) ** (1.0 / 3.0) * 1.05)},
        )
    grid = FeGrid(origin_mm=lo.copy(), voxel_mm=v, occ=np.zeros(tuple(int(k) for k in n), dtype=bool))
    grid.occ[:] = occupancy_on(mesh, grid, progress=progress)
    grid.mat = np.zeros(grid.occ.shape, dtype=np.uint8)
    return grid


def occupancy_on(mesh: Any, grid: FeGrid, *, progress: Any = None) -> np.ndarray:
    """Voxels of `grid` whose centres lie inside `mesh` (exact Manifold.slice sections at the centre heights),
    looked at only within the mesh's bounding box."""
    from cad_for_ai.kernel.voxel import rasterize

    out = np.zeros(grid.occ.shape, dtype=bool)
    lo, hi = (np.asarray(c, dtype=np.float64) for c in mesh.bbox())
    xs, ys, zs = grid.centers(0), grid.centers(1), grid.centers(2)
    ix = np.flatnonzero((xs > lo[0]) & (xs < hi[0]))
    iy = np.flatnonzero((ys > lo[1]) & (ys < hi[1]))
    iz = np.flatnonzero((zs > lo[2]) & (zs < hi[2]))
    if len(ix) == 0 or len(iy) == 0:
        return out
    m = mesh.manifold
    for n, k in enumerate(iz):
        sec = rasterize(m.slice(float(zs[k])), xs[ix], ys[iy])
        out[ix[0] : ix[-1] + 1, iy[0] : iy[-1] + 1, k] = sec
        if progress is not None and n % 16 == 0:
            progress(0.05 + 0.1 * n / max(1, len(iz)), f"voxels {n + 1}/{len(iz)}")
    return out


def body_voxels(bodies: list[Any], grid: FeGrid) -> np.ndarray:
    """int32 per voxel: the index of the body (in `bodies`, MeshModel.decompose order) whose solid holds the voxel
    centre, -1 for none (empty voxels, or printed voxels outside the model)."""
    out = np.full(grid.occ.shape, -1, dtype=np.int32)
    for b, body in enumerate(bodies):
        out[occupancy_on(body, grid) & np.asarray(grid.occ, dtype=bool)] = b
    return out


def body_gaps(bodies: list[Any], search_mm: float) -> list[tuple[int, int, float]]:
    """(a, b, gap_mm) of the body pairs closer than search_mm (exact Manifold.min_gap; bounding boxes first)."""
    boxes = [tuple(np.asarray(c, dtype=np.float64) for c in b.bbox()) for b in bodies]
    out = []
    for a in range(len(bodies)):
        for b in range(a + 1, len(bodies)):
            (lo_a, hi_a), (lo_b, hi_b) = boxes[a], boxes[b]
            sep = np.maximum(0.0, np.maximum(lo_a - hi_b, lo_b - hi_a))
            if float(np.linalg.norm(sep)) >= search_mm:
                continue
            gap = bodies[a].min_gap(bodies[b], search_mm)
            if gap < search_mm:
                out.append((a, b, float(gap)))
    return out


def build_mesh(grid: FeGrid, *, split_layers: bool = False) -> FeMesh:
    """Elements and nodes: bodies never share nodes; with split_layers, nodes on a print-layer interface are shared
    only around voxel columns solid on both sides (see the module docstring)."""
    from scipy.ndimage import label

    occ = np.asarray(grid.occ, dtype=bool)
    nx, ny, nz = occ.shape
    elem_ijk = np.argwhere(occ).astype(np.int64)
    if len(elem_ijk) == 0:
        raise CadError("E_GEOM_EMPTY", "the voxel grid holds no solid voxel", "use a finer voxel_mm or a solid model")
    labels, n_comp = label(occ)
    comp = labels[elem_ijk[:, 0], elem_ijk[:, 1], elem_ijk[:, 2]].astype(np.int64) - 1
    shape_p = (nx + 1, ny + 1, nz + 1)
    groups = 2 * int(n_comp)
    upper = np.zeros((len(elem_ijk), 8), dtype=np.int64)
    interfaces = 0
    if split_layers and grid.z_layer is not None and nz > 1:
        zl = np.asarray(grid.z_layer)
        starts = [k for k in range(1, nz) if zl[k] != zl[k - 1] and zl[k] >= 0 and zl[k - 1] >= 0]
        interfaces = len(starts)
        if starts:
            tied = np.zeros(shape_p, dtype=bool)  # grid points (i, j, k) of interface planes that stay shared
            for k in starts:
                bonded = occ[:, :, k - 1] & occ[:, :, k]
                pad = np.zeros((nx + 2, ny + 2), dtype=bool)
                pad[1:-1, 1:-1] = bonded
                tied[:, :, k] = pad[:-1, :-1] | pad[1:, :-1] | pad[:-1, 1:] | pad[1:, 1:]
            first = np.zeros(nz, dtype=bool)
            first[starts] = True
            on_first = first[elem_ijk[:, 2]]
            for c in range(4):  # bottom corners (dz = 0) of elements in the first slice of a layer
                dx, dy, _ = CORNERS[c]
                pi, pj, pk = elem_ijk[:, 0] + dx, elem_ijk[:, 1] + dy, elem_ijk[:, 2]
                upper[:, c] = (on_first & ~tied[pi, pj, pk]).astype(np.int64)
    keys = np.empty((len(elem_ijk), 8), dtype=np.int64)
    for c in range(8):
        dx, dy, dz = CORNERS[c]
        p = np.ravel_multi_index((elem_ijk[:, 0] + dx, elem_ijk[:, 1] + dy, elem_ijk[:, 2] + dz), shape_p)
        keys[:, c] = p * groups + 2 * comp + upper[:, c]
    uniq, inv = np.unique(keys.reshape(-1), return_inverse=True)
    conn = inv.reshape(-1, 8).astype(np.int64)
    pts = np.column_stack(np.unravel_index(uniq // groups, shape_p)).astype(np.float64)
    node_xyz = np.asarray(grid.origin_mm, dtype=np.float64) + pts * grid.voxel_mm
    vox_el = np.full(occ.shape, -1, dtype=np.int64)
    vox_el[elem_ijk[:, 0], elem_ijk[:, 1], elem_ijk[:, 2]] = np.arange(len(elem_ijk))
    mat = grid.mat
    elem_mat = (
        np.zeros(len(elem_ijk), dtype=np.int64)
        if mat is None
        else np.asarray(mat)[elem_ijk[:, 0], elem_ijk[:, 1], elem_ijk[:, 2]].astype(np.int64)
    )
    return FeMesh(
        grid=grid,
        elem_ijk=elem_ijk,
        conn=conn,
        node_xyz=node_xyz,
        comp=comp,
        n_comp=int(n_comp),
        elem_mat=elem_mat,
        vox_el=vox_el,
        interfaces=interfaces,
    )


@dataclass(frozen=True)
class Quads:
    """Exposed voxel faces: element, direction (0 -x, 1 +x, 2 -y, 3 +y, 4 -z, 5 +z), centre and node ids."""

    elem: np.ndarray  # (n_q,)
    direction: np.ndarray  # (n_q,)
    center: np.ndarray  # (n_q, 3) mm
    normal: np.ndarray  # (n_q, 3) unit, outward
    nodes: np.ndarray  # (n_q, 4)


def exposed_quads(fem: FeMesh) -> Quads:
    """Voxel faces of solid voxels whose neighbour across the face is empty or outside the grid."""
    occ = fem.grid.occ
    pad = np.pad(np.asarray(occ, dtype=bool), 1, constant_values=False)
    ijk = fem.elem_ijk + 1
    elems, dirs = [], []
    for d in range(6):
        n = _NORMALS[d]
        nb = pad[ijk[:, 0] + n[0], ijk[:, 1] + n[1], ijk[:, 2] + n[2]]
        idx = np.flatnonzero(~nb)
        elems.append(idx)
        dirs.append(np.full(len(idx), d, dtype=np.int64))
    elem = np.concatenate(elems)
    direction = np.concatenate(dirs)
    v = fem.grid.voxel_mm
    normal = _NORMALS[direction].astype(np.float64)
    center = fem.elem_centers()[elem] + normal * (v / 2.0)
    nodes = fem.conn[elem[:, None], QUAD_CORNERS[direction]]
    return Quads(elem=elem, direction=direction, center=center, normal=normal, nodes=nodes)


@dataclass(frozen=True)
class WallRays:
    """Rays cast inward from triangle centroids to the opposite surface: origins (on the surface), unit directions,
    wall thickness along each ray (NaN: no hit) and the area of the triangle each ray stands for."""

    origins: np.ndarray
    dirs: np.ndarray
    thick: np.ndarray
    areas: np.ndarray

    def min_wall_mm(self, fallback: float) -> float:
        """The area-weighted 2nd percentile of the thicknesses (single grazing rays near concave edges ignored)."""
        ok = np.isfinite(self.thick)
        if not ok.any():
            return fallback
        th, w = self.thick[ok], self.areas[ok]
        srt = np.argsort(th)
        cum = np.cumsum(w[srt]) / w.sum()
        return float(th[srt][min(np.searchsorted(cum, 0.02), len(srt) - 1)])


def wall_rays(mesh: Any, *, max_rays: int = 4000) -> WallRays:
    """Inward rays from the centroids of the largest triangles (up to max_rays, spread over the area ranking)."""
    verts, tris, _ = mesh.arrays()
    verts = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64)
    a, b, c = verts[t[:, 0]], verts[t[:, 1]], verts[t[:, 2]]
    cross = np.cross(b - a, c - a)
    area2 = np.linalg.norm(cross, axis=1)
    keep = area2 > 0
    if not keep.any():
        raise CadError("E_GEOM_EMPTY", "the model has no surface", "pass a closed solid")
    cents = ((a + b + c) / 3.0)[keep]
    normals = cross[keep] / area2[keep, None]
    areas = area2[keep] / 2.0
    order = np.argsort(-areas, kind="stable")
    if len(order) > max_rays:
        step = len(order) / max_rays
        order = order[(np.arange(max_rays) * step).astype(np.int64)]
    lo, hi = (np.asarray(x, dtype=np.float64) for x in mesh.bbox())
    diag = float(np.linalg.norm(hi - lo)) or 1.0
    eps = 1e-6 * diag
    origins = cents[order] - normals[order] * eps
    dirs = -normals[order]
    hits = mesh.ray_hits(origins, dirs, 2.0 * diag)
    thick = np.full(len(order), np.nan)
    if len(hits.ray):
        valid = hits.distance_mm > 10 * eps
        rays, dist = hits.ray[valid], hits.distance_mm[valid]
        first = np.full(len(order), np.inf)
        np.minimum.at(first, rays, dist)
        thick = np.where(np.isfinite(first), first + eps, np.nan)
    return WallRays(origins=origins, dirs=dirs, thick=thick, areas=areas[order])


def min_wall_mm(mesh: Any, *, max_rays: int = 4000) -> float:
    """Thinnest wall: rays cast inward from triangle centroids to the opposite surface; the area-weighted 2nd
    percentile of the hit distances (single grazing rays near concave edges are ignored)."""
    lo, hi = (np.asarray(x, dtype=np.float64) for x in mesh.bbox())
    ext = hi - lo
    fallback = float(np.min(ext[ext > 0])) if (ext > 0).any() else 1.0
    return wall_rays(mesh, max_rays=max_rays).min_wall_mm(fallback)


def voxel_wall_ratio(grid: FeGrid, rays: WallRays, wall_mm: float, *, band: float = 1.25) -> float | None:
    """Voxelised over true thickness of the thinnest walls: the median, over the rays whose wall is within `band`
    x the thinnest, of the solid length the voxel grid shows along the ray (sampled every voxel / 16 from one voxel
    before the wall to one voxel after it) divided by the wall thickness. None without such rays."""
    th = rays.thick
    sel = np.flatnonzero(np.isfinite(th) & (th <= band * float(wall_mm)))
    if len(sel) == 0:
        return None
    v = float(grid.voxel_mm)
    step = v / 16.0
    occ = np.asarray(grid.occ, dtype=bool)
    shape = np.asarray(occ.shape)
    origin = np.asarray(grid.origin_mm, dtype=np.float64)
    ratios = np.empty(len(sel))
    for n, i in enumerate(sel):
        s = np.arange(-v + step / 2, th[i] + v, step)  # mid-points: voxel planes never fall on a sample
        pts = rays.origins[i] + s[:, None] * rays.dirs[i]
        ijk = np.floor((pts - origin) / v).astype(np.int64)
        inside = np.all((ijk >= 0) & (ijk < shape), axis=1)
        solid = np.zeros(len(s), dtype=bool)
        solid[inside] = occ[ijk[inside, 0], ijk[inside, 1], ijk[inside, 2]]
        ratios[n] = float(solid.sum()) * step / float(th[i])
    return float(np.median(ratios))


def shell_core(occ: np.ndarray, voxel_mm: float, shell_xy_mm: float, shell_z_mm: float) -> np.ndarray:
    """Solid voxels deeper than the printed shells: the voxel centre lies more than shell_xy_mm from the surface
    sideways and shell_z_mm from it vertically (one distance transform with the axes scaled by the two depths)."""
    from scipy.ndimage import distance_transform_edt

    v = float(voxel_mm)
    sxy, sz = max(float(shell_xy_mm), 1e-9), max(float(shell_z_mm), 1e-9)
    pad = np.pad(np.asarray(occ, dtype=bool), 1, constant_values=False)
    # distance between voxel centres in shell units; the surface lies half a voxel before the empty centre
    dist = distance_transform_edt(pad, sampling=(v / sxy, v / sxy, v / sz))[1:-1, 1:-1, 1:-1]
    half = 0.5 * v / max(sxy, sz)
    return np.asarray(occ, dtype=bool) & (dist - half > 1.0)


def estimate_dofs(volume_mm3: float, area_mm2: float, voxel_mm: float) -> int:
    """About 3 x (solid voxels + half the exposed voxel faces) for a solid of this volume and surface."""
    v = float(voxel_mm)
    return int(3 * (volume_mm3 / v**3 + 0.75 * area_mm2 / v**2 + 1))


def voxel_for_dofs(volume_mm3: float, area_mm2: float, target_dofs: float, *, scale: float = 1.0) -> float:
    """The finest voxel edge whose estimate_dofs x scale (the measured over estimated DOFs of a mesh already
    built, 1 before) fits target_dofs (bisection on the monotone estimate)."""
    target = max(1.0, float(target_dofs))
    lo, hi = 1e-6, max(1e-3, (float(volume_mm3) + float(area_mm2)) ** (1.0 / 3.0)) * 4.0
    while estimate_dofs(volume_mm3, area_mm2, hi) * scale > target:
        hi *= 2.0
    for _ in range(80):
        mid = math.sqrt(lo * hi)
        if estimate_dofs(volume_mm3, area_mm2, mid) * scale > target:
            lo = mid
        else:
            hi = mid
    return hi


def default_voxel_mm(
    mesh: Any, max_dofs: int, *, wall_mm: float | None = None, gap_mm: float | None = None
) -> tuple[float, float, str]:
    """(voxel edge, thinnest wall, what set the edge: "wall", "gap" or "dofs"): wall / 6 and at most gap / 2 (the
    smallest gap between bodies), coarsened until the estimated DOFs fit 90 % of max_dofs, then snapped to a
    whole number of voxels through the thinnest wall (finer when set by the wall or a gap, coarser when set by the
    DOF cap, so the estimate still fits). wall_mm: the thinnest wall when already measured (min_wall_mm)."""
    wall = float(wall_mm) if wall_mm is not None else min_wall_mm(mesh)
    v = wall / 6.0
    why = "wall"
    if gap_mm is not None and 0.0 < gap_mm / 2.0 < v:
        v, why = gap_mm / 2.0, "gap"
    vol = float(mesh.volume_mm3())
    area = float(mesh.area_mm2())
    if estimate_dofs(vol, area, v) > 0.9 * max_dofs:
        v, why = voxel_for_dofs(vol, area, 0.9 * max_dofs), "dofs"
    n = wall / v
    if why == "dofs":
        k = math.floor(n + 1e-9)
        v = wall / k if k >= 1 else v
    else:
        v = wall / max(1, math.ceil(n - 1e-9))
    return float(v), wall, why


def _round_up(x: float) -> float:
    """Round up to 3 significant digits (readable retry voxel sizes that still fit)."""
    if x <= 0 or not math.isfinite(x):
        return x
    k = 2 - math.floor(math.log10(x))
    return math.ceil(x * 10**k) / 10**k
