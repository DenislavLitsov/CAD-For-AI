"""Powder and resin cavities on voxels (check.sls, check.sla): trapped volume, escape or drain holes, wall
thickness from inscribed spheres, and clearance between bodies.

The model is voxelised by kernel.voxel (occupancy of voxel centres inside the exact sections). With r = the
profile's minimum hole diameter / 2:
- air = empty voxels of the padded grid; outside = air connected to the grid's border (6-connectivity).
- Holes smaller than the minimum are plugged by a morphological closing of the solid with a ball of radius r
  (dilate, then erode, both through Euclidean distance transforms). Trapped volume = the original air inside air
  components of the plugged model that no longer reach the border (sealed voids, and voids drained only by holes
  below the minimum; narrow outer grooves the closing fills are not counted).
- Holes: a closing with a larger ball (HOLE_SPAN x r) plugs every hole up to that size; the original air it fills
  next to an enclosed cavity and to the outside is the set of hole passages, one connected component per hole. A
  hole is big enough when its passage stays open in the r-closing.
- Walls: the inside distance transform's ridge (local maxima, staircase plateaus dropped) gives centres of maximal
  inscribed spheres; through each, the wall is measured exactly on the mesh (nearest surface point plus a ray to
  the opposite surface). min wall, max wall and thick sections read them.
- Clearance: the exact smallest distance between bodies (Manifold.min_gap).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.lib.printcheck.cluster import Spot

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.core.profiles import Profile
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.voxel import VoxelGrid

register_error(
    "W_CHECK_DEFAULT_PRINTER",
    exit=0,
    fix="pass printer= explicitly (a profile of the op's process)",
    doc="the configured default printer is for another process; the op used its own default printer profile",
)

__all__ = [
    "HOLE_SPAN",
    "MAX_CELLS",
    "Cavities",
    "Walls",
    "body_clearance",
    "cavities",
    "choose_voxel",
    "grid_for",
    "process_profile",
    "walls",
]

MAX_CELLS = 6_000_000  # voxels per grid; the voxel grows (W_LOW_RESOLUTION) beyond
HOLE_SPAN = 3.0  # holes up to HOLE_SPAN x the minimum hole are recognised as holes of a cavity
MIN_CAVITY_VOXELS = 8  # enclosed air smaller than this is voxelisation noise


@dataclass
class Cavities:
    """Trapped air and the holes of the cavities on one voxel grid."""

    voxel_mm: float
    trapped_volume_mm3: float = 0.0
    trapped_bound_mm3: float = 0.0
    trapped: list[Spot] = field(default_factory=list)  # one per trapped component: size = volume (mm3)
    holes: list[Spot] = field(default_factory=list)  # one per hole: value 1 when big enough, 0 when too small
    cavity_volume_mm3: float = 0.0
    outside: Any = None  # bool grid: air connected to the border
    air: Any = None


@dataclass
class Walls:
    """Inscribed-sphere wall thickness samples."""

    voxel_mm: float
    min_mm: float | None = None
    max_mm: float | None = None
    samples: Any = None  # (n, 4): x, y, z, thickness


def choose_voxel(model: MeshModel, feature_mm: float, max_cells: int = MAX_CELLS) -> tuple[float, bool]:
    """(voxel size, coarsened): a sixth of the smallest feature of interest, at most diag / 120, at least diag / 400;
    grown until the padded grid has at most max_cells voxels (coarsened True)."""
    lo, hi = (np.asarray(c, dtype=np.float64) for c in model.bbox())
    size = np.maximum(hi - lo, 1e-9)
    diag = float(np.linalg.norm(size))
    v = min(float(feature_mm) / 6.0, diag / 120.0)
    v = max(v, diag / 400.0)
    coarse = False
    while float(np.prod(np.ceil(size / v) + 8)) > max_cells:
        v *= 1.25
        coarse = True
    return v, coarse


def grid_for(model: MeshModel, voxel_mm: float) -> VoxelGrid:
    """kernel.voxel.voxelize with a 2-voxel air margin."""
    from cad_for_ai.kernel.voxel import voxelize

    return voxelize(model, voxel_mm, pad=2)


def _border_connected(air: np.ndarray) -> np.ndarray:
    from scipy.ndimage import label

    lab, n = label(air)
    if n == 0:
        return np.zeros_like(air)
    border = np.zeros(n + 1, dtype=bool)
    for sl in (lab[0], lab[-1], lab[:, 0], lab[:, -1], lab[:, :, 0], lab[:, :, -1]):
        border[np.unique(sl)] = True
    border[0] = False
    return border[lab]


def _close(solid: np.ndarray, r_vox: float) -> np.ndarray:
    """Morphological closing of a solid by a ball of radius r_vox (voxels), through distance transforms; the grid
    is padded by r + 2 voxels of air so the closing never reaches the border."""
    from scipy.ndimage import distance_transform_edt

    if r_vox <= 0:
        return solid.copy()
    pad = int(math.ceil(r_vox)) + 2
    s = np.pad(solid, pad, constant_values=False)
    dil = distance_transform_edt(~s) <= r_vox
    closed = distance_transform_edt(dil) > r_vox
    return closed[pad:-pad, pad:-pad, pad:-pad]


def _centres(grid: VoxelGrid, mask: np.ndarray) -> np.ndarray:
    idx = np.argwhere(mask)
    return np.asarray(grid.origin_mm) + (idx + 0.5) * grid.voxel_mm


def cavities(grid: VoxelGrid, min_hole_mm: float) -> Cavities:
    """Trapped air (voids not drained by a hole of at least min_hole_mm) and the holes of every cavity."""
    from scipy.ndimage import binary_dilation, label

    v = float(grid.voxel_mm)
    out = Cavities(voxel_mm=v)
    solid = np.asarray(grid.occ, dtype=bool)
    air = ~solid
    out.air = air
    out.outside = _border_connected(air)
    r = max(0.0, float(min_hole_mm) / 2.0 / v)
    plugged = _close(solid, r)
    plugged_out = _border_connected(~plugged)
    enclosed = ~plugged & ~plugged_out
    trapped = air & enclosed
    lab, n = label(trapped)
    vol = v**3
    for i in range(1, n + 1):
        comp = lab == i
        count = int(comp.sum())
        if count < MIN_CAVITY_VOXELS:
            trapped[comp] = False
            continue
        c = _centres(grid, comp).mean(axis=0)
        faces = _surface_faces(comp)
        out.trapped.append(Spot(float(c[0]), float(c[1]), float(c[2]), count * vol, value=faces * v * v * v / 2.0))
    out.trapped_volume_mm3 = float(trapped.sum()) * vol
    out.trapped_bound_mm3 = float(sum(s.value or 0.0 for s in out.trapped))
    # holes of cavities: passages the larger closing fills between a cavity and the outside
    big = _close(solid, HOLE_SPAN * max(r, 1.0))
    cavity = air & ~big & ~_border_connected(~big)
    out.cavity_volume_mm3 = float(cavity.sum()) * vol
    if not cavity.any():
        return out
    passages = air & big
    open_out = air & ~big & _border_connected(~big)
    lab, n = label(passages)
    near_cavity = binary_dilation(cavity)
    near_out = binary_dilation(open_out)
    for i in range(1, n + 1):
        comp = lab == i
        if not (comp & near_cavity).any() or not (comp & near_out).any():
            continue
        c = _centres(grid, comp).mean(axis=0)
        # big enough: its mouth at the cavity still reaches the outside once smaller holes are plugged
        ok = bool((comp & near_cavity & plugged_out).any())
        out.holes.append(Spot(float(c[0]), float(c[1]), float(c[2]), 1.0, value=1.0 if ok else 0.0))
    return out


def _surface_faces(mask: np.ndarray) -> int:
    """Voxel faces between the mask and the rest (the voxel surface of a region)."""
    m = np.pad(mask, 1, constant_values=False)
    total = 0
    for axis in range(3):
        total += int(np.count_nonzero(np.diff(m.astype(np.int8), axis=axis)))
    return total


def walls(grid: VoxelGrid, model: MeshModel | None = None, max_samples: int = 50_000) -> Walls:
    """Wall thickness at the centres of maximal inscribed spheres: voxels where the inside distance transform is a
    local maximum (26 neighbours) and not exceeded by more than half a voxel within two voxels (plateaus of the
    voxel staircase near sharp edges are dropped). With the mesh, each sample is measured exactly: the distance to
    the nearest surface point plus the ray distance to the surface on the opposite side; else 2 x distance - v/2."""
    from scipy.ndimage import distance_transform_edt, maximum_filter

    v = float(grid.voxel_mm)
    out = Walls(voxel_mm=v)
    solid = np.pad(np.asarray(grid.occ, dtype=bool), 1, constant_values=False)
    if not solid.any():
        return out
    dist = distance_transform_edt(solid)
    near = maximum_filter(dist, size=3)
    wide = maximum_filter(dist, size=5)
    peak = (dist == near) & (dist >= wide - 0.5) & solid & (dist >= 1.0)
    if not peak.any():
        peak = solid & (dist == dist.max())
    idx = np.argwhere(peak)
    if len(idx) > max_samples:
        idx = idx[np.linspace(0, len(idx) - 1, max_samples).astype(np.int64)]
    est = 2.0 * dist[tuple(idx.T)] * v - v / 2.0
    pos = np.asarray(grid.origin_mm) + (idx - 1 + 0.5) * v
    thick = est
    if model is not None:
        thick = _two_sided(model, pos, est, v)
    out.samples = np.column_stack([pos, thick])
    out.min_mm = float(thick.min())
    out.max_mm = float(thick.max())
    return out


def _ray_dist(model: MeshModel, pos: np.ndarray, dirs: np.ndarray, reach: float) -> np.ndarray:
    """Distance along each ray to the first surface hit (inf without a hit within reach)."""
    out = np.full(len(pos), np.inf)
    if len(pos) == 0:
        return out
    hits = model.ray_hits(pos, dirs, reach)
    if len(hits.ray):
        np.minimum.at(out, hits.ray, hits.distance_mm)
    return out


def _two_sided(model: MeshModel, pos: np.ndarray, est: np.ndarray, v: float) -> np.ndarray:
    """Exact wall thickness through each inside point: the distance to the nearest surface point (dense surface
    samples) plus the distance to the surface the opposite way (ray). Where that chord is not across the wall (the
    opposite surface is farther than the nearest one plus 1.5 voxels: wall ends, where the nearest surface is the
    end face), the shortest chord along x, y or z is used when it is within 2 voxels of 2 x nearest (every chord
    through the point is at least that long), else 2 x nearest + v/2."""
    from scipy.spatial import cKDTree

    from cad_for_ai.lib.printcheck.cluster import surface_samples

    verts, tris, _ = model.arrays()
    pts, _ = surface_samples(verts, tris, max(v / 4.0, 1e-3), max_samples=600_000)
    d1, nearest = cKDTree(pts).query(pos)
    away = pos - pts[nearest]
    norm = np.linalg.norm(away, axis=1)
    out = np.array(est, dtype=np.float64)
    ok = norm > 1e-9
    if not ok.any():
        return out
    reach = float(max(est.max(), v)) * 4.0 + 2.0 * v
    rows = np.flatnonzero(ok)
    d2 = _ray_dist(model, pos[rows], away[rows] / norm[rows, None], reach)
    across = d2 <= d1[rows] + 1.5 * v
    out[rows[across]] = d1[rows[across]] + d2[across]
    rest = rows[~across]
    if len(rest):
        best = np.full(len(rest), np.inf)
        for axis in range(3):
            e = np.zeros((len(rest), 3))
            e[:, axis] = 1.0
            chord = _ray_dist(model, pos[rest], e, reach) + _ray_dist(model, pos[rest], -e, reach)
            best = np.minimum(best, chord)
        # every chord through p is at least 2 x nearest; one within 2 voxels of that crosses the wall
        twice = 2.0 * d1[rest]
        out[rest] = np.where(best <= twice + 2.0 * v, best, twice + v / 2.0)
    return out


def body_clearance(model: MeshModel, search_mm: float = 10.0) -> tuple[float | None, list[Spot]]:
    """The smallest exact distance between bodies (Manifold.min_gap within search_mm) and a spot per close pair
    (size = gap, at the middle of the two bodies' facing boxes)."""
    bodies = model.body_manifolds()
    if len(bodies) < 2:
        return None, []
    best: float | None = None
    spots: list[Spot] = []
    boxes = [np.asarray(b.bounding_box(), dtype=np.float64) for b in bodies]
    for i in range(len(bodies)):
        for j in range(i + 1, len(bodies)):
            bi, bj = boxes[i], boxes[j]
            gap_box = np.maximum(0.0, np.maximum(bi[:3], bj[:3]) - np.minimum(bi[3:], bj[3:]))
            if float(np.linalg.norm(gap_box)) > search_mm:
                continue
            d = float(bodies[i].min_gap(bodies[j], float(search_mm)))
            if d >= search_mm:
                continue
            lo = np.maximum(bi[:3], bj[:3])
            hi = np.minimum(bi[3:], bj[3:])
            mid = (lo + hi) / 2.0
            spots.append(Spot(float(mid[0]), float(mid[1]), float(mid[2]), d, value=d))
            best = d if best is None else min(best, d)
    return best, spots


def require_grid(model: MeshModel, voxel_mm: float) -> None:
    """E_TOO_LARGE before allocating a grid that would not fit MAX_CELLS (should not happen after choose_voxel)."""
    lo, hi = (np.asarray(c, dtype=np.float64) for c in model.bbox())
    cells = float(np.prod(np.ceil((hi - lo) / voxel_mm) + 8))
    if cells > 4 * MAX_CELLS:
        raise CadError("E_TOO_LARGE", f"{cells:.0f} voxels at {voxel_mm:g} mm", "use a coarser voxel")


def process_profile(ctx: Ctx, printer: str, process: str, own_default: str, op: str) -> tuple[str, Profile]:
    """The printer profile of `process` for a check op: the one passed, or, when the configured default printer
    (config "defaults", e.g. an FDM printer) arrived for an op of another process, the op's own default profile
    with W_CHECK_DEFAULT_PRINTER. A profile of another process passed explicitly is E_PARAM_RANGE."""
    prof = ctx.profile(printer)
    found = str(prof.data.get("process", "fdm"))
    if found == process:
        return printer, prof
    configured = (getattr(ctx.settings, "defaults", None) or {}).get("printer")
    if printer == configured and printer != own_default:
        ctx.warn(
            "W_CHECK_DEFAULT_PRINTER",
            f"the default printer {printer} is a {found} printer; {op} used {own_default}",
        )
        return own_default, ctx.profile(own_default)
    raise CadError(
        "E_PARAM_RANGE",
        f"{op} needs a {process} printer profile; {printer} is process {found}",
        f"pass a {process} printer profile such as {own_default}",
        param="printer",
        retry={"printer": own_default},
    )
