"""Powder and resin cavities on voxels (check.sls, check.sla), wall thickness for every check that measures walls
(check.sla, check.sls, check.cnc, check.molding), and clearance between bodies.

Cavities. The model is voxelised by kernel.voxel (occupancy of voxel centres inside the exact sections); c is the
air's Euclidean distance transform in voxels (distance to the nearest solid voxel centre); a passage whose
narrowest clearance is e voxels is (2 e + HOLE_BIAS) v wide. Round holes of 2 to 8 mm read up to HOLE_ERROR voxels too
narrow, most of all when they are turned against the grid, and up to 1.3 voxels too wide.
- Sealed voids (air components that do not reach the grid's border) are trapped in full, whatever their width.
- Escape level e(x): the largest c that a path from outside the model's box to x keeps everywhere (grayscale
  reconstruction by dilation of c, seeded with c outside the solid's box, where moving away from the box only
  widens; 6-connected): the widest ball that leaves from x passes clearance e(x).
- Cavity cores: open air at least CORE_DELTA voxels wider than its way out (c - e >= CORE_DELTA), i.e. behind a
  constriction. A watershed of -c flooded from every core and from outside the box assigns each air voxel to a
  cavity or to the outside, so a cavity keeps its thin parts and concave edges; a thin void or a groove that only
  widens towards the outside has no core and is no cavity.
- A cavity is trapped when its widest way out (the largest e in it) is narrower than the minimum hole by more than
  that error; its holes are the connected parts of its border with the outside region, each as wide as its widest
  passage. A hole that reads narrower than the minimum, but not by more than the error, counts and is marked near.
  A cavity counts for the hole checks when its widest way out is narrower than HOLE_SPAN x the minimum (wider
  openings make it an open pocket, not a cavity).

Walls. The thinnest walls are measured exactly on the mesh: from surface samples a ray goes inward along the
facet's normal to where it leaves the material; the chord is across a wall when the exit normal lies within
OPPOSITE_DEG of the ray (faces nearly opposite: acute edges and the long axis of a part are not walls), thickness
d cos(alpha / 2) for faces alpha apart. Thick sections come from inscribed spheres: centres where the solid's
distance transform is a local maximum (staircase plateaus dropped), each measured by a chord through it along the
direction of its nearest air voxel when that chord crosses a wall (opposite normals) and agrees with the voxel
estimate 2 c v - v within 2 voxels, else the voxel estimate.

Clearance: the exact smallest distance between bodies (Manifold.min_gap).
"""

from __future__ import annotations

import math
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.kernel.guards import below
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
    "CORE_DELTA",
    "HOLE_SPAN",
    "MAX_CELLS",
    "OPPOSITE_DEG",
    "Cavities",
    "Walls",
    "body_clearance",
    "cavities",
    "choose_voxel",
    "grid_for",
    "process_profile",
    "round_up",
    "thin_rows",
    "walls",
]

MAX_CELLS = 6_000_000  # voxels per grid; the voxel grows (W_LOW_RESOLUTION) beyond
HOLE_SPAN = 3.0  # a cavity whose widest way out is narrower than HOLE_SPAN x the minimum hole counts for hole checks
MIN_CAVITY_VOXELS = 8  # sealed air smaller than this is voxelisation noise
HOLE_BIAS = 0.5  # voxels: a passage of escape level e is (2 e + HOLE_BIAS) v wide (calibrated)
HOLE_ERROR = 1.2  # voxels: a hole of exactly the minimum width reads up to this much narrower and must not fail
CORE_DELTA = 1.0  # voxels: air this much wider than its way out is a cavity core (staircase noise stays below)
OPPOSITE_DEG = 30.0  # a chord crosses a wall when its exit normal lies within this angle of the ray
MAX_RAYS = 60_000  # surface samples cast inward for the thinnest walls
MAX_SPHERES = 20_000  # inscribed-sphere centres measured on the mesh


@dataclass
class Cavity:
    """One sealed void or narrow watershed region and its direct openings to the exterior."""

    center: Spot
    openings: list[Spot]
    exit_mm: float | None
    trapped: bool

    @property
    def usable(self) -> int:
        return sum(bool(hole.value) for hole in self.openings)


@dataclass
class Cavities:
    """Trapped air and the holes of the cavities on one voxel grid."""

    voxel_mm: float
    trapped_volume_mm3: float = 0.0
    trapped_bound_mm3: float = 0.0
    trapped: list[Spot] = field(default_factory=list)  # one per trapped cavity: size = volume (mm3), value = bound
    holes: list[Spot] = field(default_factory=list)  # one per hole: value 1 when big enough, 0 when surely too small
    regions: list[Cavity] = field(default_factory=list)
    cavity_volume_mm3: float = 0.0  # cavities that count for the hole checks (sealed or narrow ways out)
    outside: Any = None  # bool grid: air connected to the border
    air: Any = None

    @property
    def minimum_holes(self) -> int | None:
        return min((region.usable for region in self.regions), default=None)

    def details(self) -> dict:
        """One row per region, retaining small openings and distinguishing no path from zero width."""
        rows = []
        for i, region in enumerate(self.regions, 1):
            s = region.center
            widths = [h.data["d_mm"] for h in region.openings]
            rows.append([i, [s.x, s.y, s.z], s.size, region.trapped, region.exit_mm, region.usable, widths])
        return {
            "cols": ["cavity", "center_mm", "volume_mm3", "trapped", "widest_exit_mm", "usable_holes", "openings_mm"],
            "rows": rows,
        }


@dataclass
class Walls:
    """Wall thickness: exact rays across the thinnest walls and inscribed spheres for the thick side."""

    voxel_mm: float
    min_mm: float | None = None
    max_mm: float | None = None
    samples: Any = None  # (n, 4): x, y, z, thickness of inscribed-sphere centres (thick side, median)
    thin: Any = None  # (m, 4): x, y, z, thickness of surface rays across a wall (exact thinnest walls)
    min_accuracy_mm: float = 1e-3  # of min_mm: exact chords; tapered walls may thin between samples
    ray_spacing_mm: float = 0.0


def round_up(x: float, digits: int = 3) -> float:
    """x rounded up to `digits` significant digits (accuracy bounds stay bounds, without float noise)."""
    x = float(x)
    if not math.isfinite(x) or x <= 0:
        return x
    scale = 10.0 ** (digits - 1 - math.floor(math.log10(x)))
    return math.ceil(x * scale - 1e-9) / scale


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


def _cross() -> np.ndarray:
    from scipy.ndimage import generate_binary_structure

    return generate_binary_structure(3, 1)


def _border_connected(air: np.ndarray) -> np.ndarray:
    from scipy.ndimage import label

    lab, n = label(air, _cross())
    if n == 0:
        return np.zeros_like(air)
    border = np.zeros(n + 1, dtype=bool)
    for sl in (lab[0], lab[-1], lab[:, 0], lab[:, -1], lab[:, :, 0], lab[:, :, -1]):
        border[np.unique(sl)] = True
    border[0] = False
    return border[lab]


def _box_frame(solid: np.ndarray) -> np.ndarray:
    """Voxels outside the bounding box of the solid voxels (all of them when there is no solid)."""
    frame = np.ones(solid.shape, dtype=bool)
    if not solid.any():
        return frame
    box = []
    for axis in range(3):
        other = tuple(a for a in range(3) if a != axis)
        hit = np.flatnonzero(solid.any(axis=other))
        box.append(slice(int(hit[0]), int(hit[-1]) + 1))
    frame[tuple(box)] = False
    return frame


def _surface_faces(mask: np.ndarray) -> int:
    """Voxel faces between the mask and the rest (the voxel surface of a region)."""
    m = np.pad(mask, 1, constant_values=False)
    total = 0
    for axis in range(3):
        total += int(np.count_nonzero(np.diff(m.astype(np.int8), axis=axis)))
    return total


def _region_spot(grid: VoxelGrid, mask: np.ndarray, offset: tuple[int, int, int], size: float, **kw: Any) -> Spot:
    idx = np.argwhere(mask) + np.asarray(offset)
    c = np.asarray(grid.origin_mm) + (idx.mean(axis=0) + 0.5) * grid.voxel_mm
    return Spot(float(c[0]), float(c[1]), float(c[2]), size, **kw)


def passage_mm(e_vox: float, voxel_mm: float) -> float:
    """The width of a passage whose escape level is e_vox voxels: (2 e + HOLE_BIAS) v."""
    return max(0.0, (2.0 * float(e_vox) + HOLE_BIAS) * float(voxel_mm))


def cavities(grid: VoxelGrid, min_hole_mm: float) -> Cavities:
    """Trapped air (sealed voids and cavities whose every way out is surely narrower than min_hole_mm) and the holes of
    every cavity (see the module doc)."""
    from scipy.ndimage import binary_dilation, distance_transform_edt, find_objects, label

    v = float(grid.voxel_mm)
    out = Cavities(voxel_mm=v)
    solid = np.asarray(grid.occ, dtype=bool)
    air = ~solid
    out.air = air
    out.outside = _border_connected(air)
    vol = v**3
    hole_min = float(min_hole_mm)
    sure = hole_min - HOLE_ERROR * v  # what reads narrower is too narrow, whatever the voxels cut off
    # sealed voids: trapped in full
    lab, _ = label(air & ~out.outside, _cross())
    for i, sl in enumerate(find_objects(lab), start=1):
        if sl is None:
            continue
        comp = lab[sl] == i
        count = int(comp.sum())
        if count < MIN_CAVITY_VOXELS:
            continue
        bound = _surface_faces(comp) * vol / 2.0
        offset = tuple(s.start for s in sl)
        spot = _region_spot(grid, comp, offset, count * vol, value=bound, data={"sealed": True})  # type: ignore[arg-type]
        out.trapped.append(spot)
        out.regions.append(Cavity(spot, [], None, True))
        out.trapped_volume_mm3 += count * vol
        out.trapped_bound_mm3 += bound
        out.cavity_volume_mm3 += count * vol
    if not out.outside.any() or not solid.any():
        return out
    # open air: escape levels, cavity cores, watershed
    frame = _box_frame(solid)
    if not (out.outside & ~frame).any():
        return out  # a box or a rod: no open air inside its bounds
    from skimage.morphology import reconstruction
    from skimage.segmentation import watershed

    c = distance_transform_edt(air)
    open_c = np.where(out.outside, c, 0.0)
    seed = np.where(frame, open_c, 0.0)
    with warnings.catch_warnings():  # skimage sets an array's shape, deprecated by numpy 2.5 (harmless)
        warnings.simplefilter("ignore", DeprecationWarning)
        e = reconstruction(seed, open_c, method="dilation", footprint=_cross())
    core = out.outside & ~frame & (c - e >= CORE_DELTA)
    if not core.any():
        return out
    clab, _ = label(core, _cross())
    markers = np.zeros(c.shape, dtype=np.int32)
    markers[frame & out.outside] = 1
    markers[core] = clab[core] + 1
    ws = watershed(-c, markers=markers, mask=out.outside, connectivity=1)
    # holes: the parts of each cavity's border with the outside region
    interface = (ws >= 2) & binary_dilation(ws == 1, structure=_cross())
    hlab, _ = label(interface, np.ones((3, 3, 3), dtype=bool))
    holes_of: dict[int, list[tuple[float, Spot]]] = {}
    for j, sl in enumerate(find_objects(hlab), start=1):
        if sl is None:
            continue
        comp = hlab[sl] == j
        owner = int(np.bincount(ws[sl][comp]).argmax())
        width = passage_mm(float(e[sl][comp].max()), v)
        offset = tuple(s.start for s in sl)
        data = {"d_mm": width, "near": sure <= width < hole_min}
        spot = _region_spot(grid, comp, offset, 1.0, value=1.0 if width >= sure else 0.0, data=data)  # type: ignore[arg-type]
        holes_of.setdefault(owner, []).append((width, spot))
    for k, sl in enumerate(find_objects(ws), start=1):
        if k < 2 or sl is None:
            continue
        region = ws[sl] == k
        count = int(region.sum())
        if count == 0:
            continue
        way_out = passage_mm(float(e[sl][region].max()), v)
        if way_out >= HOLE_SPAN * hole_min:
            continue  # an open pocket, not a cavity
        out.cavity_volume_mm3 += count * vol
        openings = [spot for _, spot in holes_of.get(k, [])]
        out.holes.extend(openings)
        trapped = way_out < sure
        bound = _surface_faces(region) * vol / 2.0 if trapped else 0.0
        offset = tuple(s.start for s in sl)
        spot = _region_spot(grid, region, offset, count * vol, value=bound, data={"way_out_mm": way_out})  # type: ignore[arg-type]
        out.regions.append(Cavity(spot, openings, way_out, trapped))
        if not trapped:
            continue
        out.trapped.append(spot)
        out.trapped_volume_mm3 += count * vol
        out.trapped_bound_mm3 += bound
    return out


# --- walls -------------------------------------------------------------------------------------------------------------


def _first_exit(model: MeshModel, pos: np.ndarray, dirs: np.ndarray, reach: float) -> tuple[np.ndarray, np.ndarray]:
    """(distance, outward normal) of the first surface each ray from an inside point meets (inf / nan without)."""
    dist = np.full(len(pos), np.inf)
    normal = np.full((len(pos), 3), np.nan)
    if len(pos) == 0:
        return dist, normal
    hits = model.ray_hits(pos, dirs, reach)
    if len(hits.ray):
        keep = hits.distance_mm > 1e-9
        r, d, nrm = hits.ray[keep], hits.distance_mm[keep], hits.normal[keep]
        if len(r):
            first_ray, first = np.unique(r, return_index=True)
            dist[first_ray] = d[first]
            normal[first_ray] = nrm[first]
    return dist, normal


def _ray_walls(model: MeshModel, voxel_mm: float) -> tuple[np.ndarray, float, float]:
    """(rows x, y, z, thickness of the surface samples whose inward ray crosses a wall, the sample spacing, the
    taper angle in deg at the thinnest sample)."""
    from cad_for_ai.lib.printcheck.cluster import surface_samples

    verts, tris, _ = model.arrays()
    t = np.asarray(tris, dtype=np.int64)
    if len(t) == 0:
        return np.zeros((0, 4)), 0.0, 0.0
    cr = np.cross(verts[t[:, 1]] - verts[t[:, 0]], verts[t[:, 2]] - verts[t[:, 0]])
    norm = np.linalg.norm(cr, axis=1)
    good = norm > 1e-12
    normals = cr / np.where(norm > 0, norm, 1.0)[:, None]
    area = float(norm.sum()) / 2.0
    spacing = max(float(voxel_mm) / 2.0, math.sqrt(area / MAX_RAYS), 1e-3)
    pts, owner = surface_samples(verts, t[good], spacing, max_samples=MAX_RAYS)
    owner = np.flatnonzero(good)[owner]
    n = normals[owner]
    lo, hi = (np.asarray(x, dtype=np.float64) for x in model.bbox())
    diag = float(np.linalg.norm(hi - lo))
    eps = 1e-6 * max(diag, 1.0)
    dist, exit_n = _first_exit(model, pts - n * eps, -n, 2.0 * diag + 1.0)
    cos_a = np.einsum("ij,ij->i", np.nan_to_num(exit_n), -n)
    ok = np.isfinite(dist) & (cos_a >= math.cos(math.radians(OPPOSITE_DEG)))
    if not ok.any():
        return np.zeros((0, 4)), spacing, 0.0
    thick = (dist[ok] + eps) * np.sqrt(np.clip((1.0 + cos_a[ok]) / 2.0, 0.0, 1.0))
    rows = np.column_stack([pts[ok], thick])
    taper = float(np.degrees(np.arccos(np.clip(cos_a[ok][int(np.argmin(thick))], -1.0, 1.0))))
    return rows, spacing, taper


def _sphere_walls(grid: VoxelGrid, model: MeshModel | None, max_samples: int) -> tuple[np.ndarray, np.ndarray]:
    """(rows x, y, z, thickness of inscribed-sphere centres, exact flags) on the voxel grid."""
    from scipy.ndimage import distance_transform_edt, maximum_filter

    v = float(grid.voxel_mm)
    solid = np.pad(np.asarray(grid.occ, dtype=bool), 1, constant_values=False)
    if not solid.any():
        return np.zeros((0, 4)), np.zeros(0, dtype=bool)
    dist, near_air = distance_transform_edt(solid, return_indices=True)
    near = maximum_filter(dist, size=3)
    wide = maximum_filter(dist, size=5)
    peak = (dist == near) & (dist >= wide - 0.5) & solid & (dist >= 1.0)
    if not peak.any():
        peak = solid & (dist == dist.max())
    idx = np.argwhere(peak)
    if len(idx) > max_samples:
        idx = idx[np.linspace(0, len(idx) - 1, max_samples).astype(np.int64)]
    est = np.maximum((2.0 * dist[tuple(idx.T)] - 1.0) * v, v)
    origin = np.asarray(grid.origin_mm)
    pos = origin + (idx - 1 + 0.5) * v
    exact = np.zeros(len(idx), dtype=bool)
    thick = est.copy()
    if model is not None and len(idx):
        target = near_air[(slice(None), *tuple(idx.T))].T  # nearest air voxel of each centre
        u = (target - idx).astype(np.float64)
        un = np.linalg.norm(u, axis=1)
        okd = un > 0
        u[okd] /= un[okd, None]
        thick, exact = _chords(model, pos, u, est, v, okd)
    return np.column_stack([pos, thick]), exact


def _chords(
    model: MeshModel, pos: np.ndarray, u: np.ndarray, est: np.ndarray, v: float, usable: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """The chord through each centre along u and -u when it crosses a wall (both exit normals opposite within
    OPPOSITE_DEG, the near face within 45 deg of u) and agrees with the voxel estimate within 2 voxels: its length
    times |u . n| (exact between parallel faces); otherwise the estimate."""
    out = np.array(est, dtype=np.float64)
    exact = np.zeros(len(pos), dtype=bool)
    rows = np.flatnonzero(usable)
    if len(rows) == 0:
        return out, exact
    lo, hi = (np.asarray(x, dtype=np.float64) for x in model.bbox())
    reach = 2.0 * float(np.linalg.norm(hi - lo)) + 1.0
    a, na = _first_exit(model, pos[rows], u[rows], reach)
    b, nb = _first_exit(model, pos[rows], -u[rows], reach)
    na0, nb0 = np.nan_to_num(na), np.nan_to_num(nb)
    cos_near = np.einsum("ij,ij->i", na0, u[rows])
    opposite = np.einsum("ij,ij->i", na0, nb0)
    t = (a + b) * np.abs(cos_near)
    ok = np.isfinite(a) & np.isfinite(b) & (cos_near >= math.cos(math.radians(45.0)))
    ok &= opposite <= -math.cos(math.radians(OPPOSITE_DEG))
    ok &= np.abs(t - est[rows]) <= 2.0 * v
    out[rows[ok]] = t[ok]
    exact[rows[ok]] = True
    return out, exact


def walls(grid: VoxelGrid, model: MeshModel | None = None, max_samples: int = MAX_SPHERES) -> Walls:
    """Wall thickness (see the module doc): min_mm from rays across the walls, max_mm and `samples` from inscribed
    spheres; without a mesh (or without a ray across any wall), the spheres give both."""
    v = float(grid.voxel_mm)
    out = Walls(voxel_mm=v)
    spheres, _ = _sphere_walls(grid, model, max_samples)
    out.samples = spheres if len(spheres) else None
    if model is not None:
        rays, spacing, taper = _ray_walls(model, v)
        out.ray_spacing_mm = spacing
        if len(rays):
            out.thin = rays
            out.min_mm = float(rays[:, 3].min())
            out.min_accuracy_mm = max(1e-3, spacing * math.tan(math.radians(taper)))
    if out.min_mm is None and len(spheres):
        out.min_mm = float(spheres[:, 3].min())
        out.min_accuracy_mm = v / 2.0
    if len(spheres):
        out.max_mm = float(spheres[:, 3].max())
    elif out.thin is not None:
        out.max_mm = float(np.percentile(out.thin[:, 3], 95))  # thinner than a voxel everywhere: no sphere centre
    return out


def thin_rows(wall: Walls, limit_mm: float) -> list[tuple[float, float, float, float]]:
    """(x, y, z, thickness) of every wall sample thinner than limit_mm (guards.below): the exact rays (the spheres when
    no ray crosses a wall), the same samples min_mm reads."""
    rows = wall.thin if wall.thin is not None else wall.samples
    if rows is None:
        return []
    return [(float(x), float(y), float(z), float(t)) for x, y, z, t in rows if below(t, limit_mm)]


# --- clearance and profiles ------------------------------------------------------------------------------------------


def body_clearance(
    model: MeshModel,
    search_mm: float = 10.0,
    *,
    check_cancel: Callable[[], None] | None = None,
) -> tuple[float | None, list[Spot]]:
    """Find the closest pair at any distance, retaining locations for every pair below search_mm."""
    bodies = model.body_manifolds()
    if len(bodies) < 2:
        return None, []
    best = math.inf
    spots: list[Spot] = []
    boxes = [np.asarray(b.bounding_box(), dtype=np.float64) for b in bodies]
    # body_manifolds sorts rounded bounding boxes. Use the exact X ordering
    # here so even micron-scale bounds can safely stop the inner loop.
    order = sorted(range(len(bodies)), key=lambda i: boxes[i][0])
    for row, i in enumerate(order):
        if check_cancel:
            check_cancel()
        for column in range(row + 1, len(order)):
            j = order[column]
            bi, bj = boxes[i], boxes[j]
            cap = max(search_mm, best)
            if bj[0] - bi[3] >= cap:
                break
            gap_box = np.maximum(0.0, np.maximum(bi[:3], bj[:3]) - np.minimum(bi[3:], bj[3:]))
            lower = float(np.linalg.norm(gap_box))
            if lower >= cap:
                continue
            # min_gap returns its search radius when no closer pair was found.
            # Expand up to a known upper bound. Never report a clipped radius
            # as a measured clearance, even when the profiles require >10 mm.
            span = np.maximum(bi[3:], bj[3:]) - np.minimum(bi[:3], bj[:3])
            upper = min(cap, math.hypot(*span) + 1.0)
            radius = min(upper, lower + max(0.01, min(search_mm, 1.0), math.ulp(lower)))
            while True:
                if check_cancel:
                    check_cancel()
                d = float(bodies[i].min_gap(bodies[j], radius))
                if d < math.nextafter(radius, 0.0) or radius >= upper:
                    break
                radius = min(upper, lower + 2 * (radius - lower))
            best = min(best, d)
            if d >= search_mm:
                continue
            lo = np.maximum(bi[:3], bj[:3])
            hi = np.minimum(bi[3:], bj[3:])
            mid = (lo + hi) / 2.0
            spots.append(Spot(float(mid[0]), float(mid[1]), float(mid[2]), d, value=d))
    return best, spots


def require_grid(model: MeshModel, voxel_mm: float) -> None:
    """E_TOO_LARGE before allocating a grid that would not fit MAX_CELLS (should not happen after choose_voxel)."""
    lo, hi = (np.asarray(c, dtype=np.float64) for c in model.bbox())
    cells = float(np.prod(np.ceil((hi - lo) / voxel_mm) + 8))
    if cells > 4 * MAX_CELLS:
        raise CadError("E_TOO_LARGE", f"{cells:.0f} voxels at {voxel_mm:g} mm", "use a coarser voxel")


def process_profile(
    ctx: Ctx, printer: str, process: str, own_default: str, op: str, fix: str | None = None
) -> tuple[str, Profile]:
    """The printer profile of `process` for a check op: the one passed, or, when the configured default printer
    (config "defaults", e.g. an FDM printer) arrived for an op of another process, the op's own default profile
    with W_CHECK_DEFAULT_PRINTER. A profile of another process passed explicitly is E_PARAM_RANGE (fix: `fix`)."""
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
        fix or f"pass a {process} printer profile such as {own_default}",
        param="printer",
        retry={"printer": own_default},
    )
