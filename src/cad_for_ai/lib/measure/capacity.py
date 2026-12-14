"""Capacity of open containers: how much liquid a solid holds when filled from above until it spills.

The liquid at a fill level h is the empty space below h, inside the solid's padded bounding box, that is not
connected to the outside (the box's sides and bottom) within the slab below h, and that reaches the free surface
(sealed voids hold nothing: they are filled first). h rises until liquid that was held escapes: the spill level.

Two stages:
1. a voxel scan finds the basins: occupancy is conservative (a cell the solid touches anywhere is solid: the exact
   footprint of the solid within each layer's slab, Manifold.project, grown by half a cell diagonal), so walls
   thinner than a cell still hold; scipy.ndimage.label per layer finds the layers where held liquid escapes and a
   seed (the lowest escaping cell, truly empty) in each such basin;
2. exact refinement on the mesh, per seed: bisection of the spill height from the seed up to above the solid with
   manifold booleans (box below h minus the solid, decompose, is the seed's component enclosed?), so a leak the
   voxels closed (a hole narrower than a cell) is found where it is; the first spill over all seeds wins, snapped to
   the height of a vertex (the saddle where the basin opens is a vertex of a polyhedron). The liquid volume is the
   enclosed components' exact volume just below the spill height plus the free-surface area times that offset.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

BISECT_STEPS = 48
MAX_SCAN_VOXELS = 6_000_000  # the voxel scan is coarsened beyond this many cells
MAX_BASINS = 8  # escape events of the voxel scan refined exactly


@dataclass
class Capacity:
    """The liquid held at the first spill; points are in the frame where up is +z. exact is False when the voxel scan
    found no basin (nothing wider than about two cells holds liquid; the zero is the scan's)."""

    volume_mm3: float
    spill_z_mm: float | None
    floor_z_mm: float | None
    spill_at: np.ndarray | None
    free_area_mm2: float
    exact: bool
    voxel_mm: float


def fill_voids(verts: np.ndarray, tris: np.ndarray) -> Any:
    """A manifold of the solid with its sealed voids filled: triangle shells with a negative signed volume (inner,
    inverted shells) are dropped."""
    import manifold3d
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    t = np.asarray(tris, dtype=np.int64)
    v = np.asarray(verts, dtype=np.float64)
    rows = np.concatenate([t[:, 0], t[:, 1], t[:, 2]])
    cols = np.concatenate([t[:, 1], t[:, 2], t[:, 0]])
    graph = coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(len(v), len(v)))
    _, comp = connected_components(graph, directed=False)
    shell = comp[t[:, 0]]
    p0, p1, p2 = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    signed = np.einsum("ij,ij->i", p0, np.cross(p1, p2)) / 6.0
    vol = np.bincount(shell, weights=signed)
    keep = vol[shell] > 0
    mesh = manifold3d.Mesh64(vert_properties=np.ascontiguousarray(v), tri_verts=np.ascontiguousarray(t[keep]))
    mesh.merge()
    return manifold3d.Manifold(mesh)


def occupancy(solid: Any, voxel_mm: float, pad: int = 2) -> tuple[np.ndarray, np.ndarray]:
    """(bool occupancy (nx, ny, nz), origin): the cells the solid touches, on a grid padded by `pad` cells. Per
    layer, the exact footprint of the solid within the layer's slab (Manifold.project of the solid cut to the slab)
    grown by half a cell diagonal is rasterised at the cell centres (kernel.voxel.rasterize): conservative, so a
    wall thinner than a cell closes its cells and the scan cannot leak through it."""
    import manifold3d

    from cad_for_ai.kernel.voxel import rasterize

    bb = solid.bounding_box()
    lo, hi = np.asarray(bb[:3], dtype=np.float64), np.asarray(bb[3:], dtype=np.float64)
    v = float(voxel_mm)
    n = np.maximum(1, np.ceil((hi - lo) / v - 1e-9).astype(np.int64)) + 2 * pad
    origin = lo - pad * v
    occ = np.zeros(tuple(int(k) for k in n), dtype=bool)
    xs, ys = (origin[a] + (np.arange(n[a]) + 0.5) * v for a in range(2))
    width = (float(hi[0] - lo[0]) + 4.0 * v, float(hi[1] - lo[1]) + 4.0 * v)
    grow = 0.5 * math.sqrt(2.0) * v
    for k in range(int(n[2])):
        z0 = float(origin[2] + k * v)
        if z0 + v <= lo[2] or z0 >= hi[2]:
            continue
        slab = manifold3d.Manifold.cube((width[0], width[1], v)).translate((lo[0] - 2.0 * v, lo[1] - 2.0 * v, z0))
        shadow = (solid ^ slab).project()
        if shadow.is_empty():
            continue
        occ[:, :, k] = rasterize(shadow.offset(grow, manifold3d.JoinType.Round), xs, ys)
    return occ, origin


def _escape_events(occ: np.ndarray, limit: int = MAX_BASINS) -> list[tuple[int, np.ndarray]]:
    """The layers k at which liquid held in the slab of layers < k escapes once layer k joins, each with a seed
    voxel (i, j, k) of the escaping basin (its lowest cell), rising; at most `limit`."""
    from scipy import ndimage

    empty = ~occ
    held_before: np.ndarray | None = None
    events: list[tuple[int, np.ndarray]] = []
    for k in range(1, occ.shape[2]):
        lab, n = ndimage.label(empty[:, :, : k + 1])
        if n == 0:
            held_before = None
            continue
        outside = np.unique(
            np.concatenate(
                [
                    lab[0, :, :].ravel(),
                    lab[-1, :, :].ravel(),
                    lab[:, 0, :].ravel(),
                    lab[:, -1, :].ravel(),
                    lab[:, :, 0].ravel(),
                ]
            )
        )
        held = (lab > 0) & ~np.isin(lab, outside)
        if held_before is not None:
            lost = held_before & ~held[:, :, :k]
            if lost.any():
                cells = np.argwhere(lost)
                events.append((k, cells[np.lexsort((cells[:, 1], cells[:, 0], cells[:, 2]))[0]]))
                if len(events) >= limit:
                    break
        held_before = held
    return events


class _Exact:
    """Booleans of the solid with a box below h, in the frame where up is +z."""

    def __init__(self, solid: Any, lo: np.ndarray, hi: np.ndarray, pad: float) -> None:
        self.solid = solid
        self.pad = pad
        self.lo = lo - pad
        self.hi = hi + pad
        self.eps = 1e-9 * float(np.linalg.norm(self.hi - self.lo))

    def parts(self, h: float) -> list[tuple[Any, bool, bool]]:
        """(component, enclosed, reaches the free surface) of the empty space below h."""
        import manifold3d

        size = (self.hi[0] - self.lo[0], self.hi[1] - self.lo[1], h - self.lo[2])
        box = manifold3d.Manifold.cube(size).translate(tuple(float(x) for x in self.lo))
        out = []
        for comp in (box - self.solid).decompose():
            bb = comp.bounding_box()
            enclosed = (
                bb[0] > self.lo[0] + self.eps
                and bb[1] > self.lo[1] + self.eps
                and bb[2] > self.lo[2] + self.eps
                and bb[3] < self.hi[0] - self.eps
                and bb[4] < self.hi[1] - self.eps
            )
            out.append((comp, enclosed, bb[5] >= h - 1e3 * self.eps))
        return out

    def held(self, h: float, seed: np.ndarray) -> bool:
        """Is the empty component containing the seed enclosed below h?"""
        p = np.ascontiguousarray(np.asarray(seed, dtype=np.float64).reshape(1, 3))
        for comp, enclosed, _ in self.parts(h):
            if np.asarray(comp.winding_number(p))[0] != 0:
                return enclosed
        return False


def capacity(solid: Any, verts: np.ndarray, voxel_mm: float, grid_occ: np.ndarray, origin: np.ndarray) -> Capacity:
    """The liquid held at the first spill. `solid` is the void-filled manifold (up = +z), `verts` its vertices,
    `grid_occ` its conservative voxel occupancy (origin = the centre of cell 0 minus half a voxel)."""
    lo = np.asarray(solid.bounding_box()[:3], dtype=np.float64)
    hi = np.asarray(solid.bounding_box()[3:], dtype=np.float64)
    occ = grid_occ.copy()
    _fill_sealed(occ)
    events = _escape_events(occ)
    if not events:
        return Capacity(0.0, None, None, None, 0.0, False, voxel_mm)
    size = float(np.linalg.norm(hi - lo))
    ex = _Exact(solid, lo, hi, pad=max(2.0 * voxel_mm, 1e-3 * size))
    best: tuple[float, float] | None = None
    for _, cell in events:
        seed = origin + (np.asarray(cell, dtype=np.float64) + 0.5) * voxel_mm
        bracket = _spill_bracket(ex, seed, float(hi[2]) + voxel_mm, size)
        if bracket is not None and (best is None or sum(bracket) < sum(best)):
            best = bracket
    if best is None:  # every basin the voxels saw leaks below its seed (an opening narrower than a cell)
        return Capacity(0.0, None, None, None, 0.0, True, voxel_mm)
    h_lo, h_hi = best
    zs = np.asarray(verts, dtype=np.float64)[:, 2]
    near = np.flatnonzero(np.abs(zs - 0.5 * (h_lo + h_hi)) <= (h_hi - h_lo) + 1e3 * ex.eps)
    spill = float(zs[near].mean()) if len(near) else 0.5 * (h_lo + h_hi)
    delta = max(1e-6 * size, 1e3 * ex.eps)
    level = spill - delta
    volume, area, floor = 0.0, 0.0, math.inf
    for comp, enclosed, top in ex.parts(level):
        if not (enclosed and top):
            continue
        volume += float(comp.volume())
        area += float(comp.slice(level - 0.5 * delta).area())
        floor = min(floor, float(comp.bounding_box()[2]))
    volume += area * delta
    at = None
    if len(near):
        pts = np.asarray(verts, dtype=np.float64)[near]
        at = pts[np.lexsort((pts[:, 2], pts[:, 1], pts[:, 0]))[0]]
    return Capacity(volume, spill, floor if math.isfinite(floor) else None, at, area, True, voxel_mm)


def _spill_bracket(ex: _Exact, seed: np.ndarray, top: float, size: float) -> tuple[float, float] | None:
    """(held, not held) heights around the exact spill height of the basin holding `seed`, bisected
    BISECT_STEPS times between just above the seed and above the solid (held(h) only falls as h rises: once the
    seed's empty component reaches the outside, a higher level keeps it there); None when the basin holds nothing
    even just above the seed."""
    h_lo = float(seed[2]) + max(1e-6 * size, 1e3 * ex.eps)
    h_hi = top + ex.pad
    if not ex.held(h_lo, seed) or ex.held(h_hi, seed):
        return None
    for _ in range(BISECT_STEPS):
        mid = 0.5 * (h_lo + h_hi)
        if ex.held(mid, seed):
            h_lo = mid
        else:
            h_hi = mid
    return h_lo, h_hi


def _fill_sealed(occ: np.ndarray) -> None:
    """Mark empty cells that no path joins to the grid's sides or bottom (sealed voids) as solid."""
    from scipy import ndimage

    lab, n = ndimage.label(~occ)
    if n == 0:
        return
    border = np.unique(
        np.concatenate(
            [
                lab[0].ravel(),
                lab[-1].ravel(),
                lab[:, 0].ravel(),
                lab[:, -1].ravel(),
                lab[:, :, 0].ravel(),
                lab[:, :, -1].ravel(),
            ]
        )
    )
    occ |= (lab > 0) & ~np.isin(lab, border)


def brep_liquid(shape: Any, lo: np.ndarray, hi: np.ndarray, pad: float, level: float, delta: float) -> float:
    """The exact liquid volume of a B-rep (up = +z) filled to `level` + `delta`: the enclosed solids of the padded
    box below `level` minus the shape that reach the free surface (BRepAlgoAPI_Cut, BRepGProp), plus their free
    surface area times delta."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    lo_p, hi_p = lo - pad, hi + pad
    box = BRepPrimAPI_MakeBox(
        gp_Pnt(*[float(x) for x in lo_p]), gp_Pnt(float(hi_p[0]), float(hi_p[1]), float(level))
    ).Shape()
    cut = BRepAlgoAPI_Cut(box, shape)
    if not cut.IsDone():
        raise ValueError("the B-rep cut failed")
    eps = 1e-7 * float(np.linalg.norm(hi_p - lo_p))
    volume = area = 0.0
    ex = TopExp_Explorer(cut.Shape(), TopAbs_SOLID)
    while ex.More():
        solid = ex.Current()
        bb = Bnd_Box()
        BRepBndLib.AddOptimal_s(solid, bb, False, False)
        x0, y0, z0, x1, y1, z1 = _bounds(bb)
        enclosed = (
            x0 > lo_p[0] + eps
            and y0 > lo_p[1] + eps
            and z0 > lo_p[2] + eps
            and x1 < hi_p[0] - eps
            and y1 < hi_p[1] - eps
        )
        if enclosed and z1 >= level - 1e3 * eps:
            props = GProp_GProps()
            BRepGProp.VolumeProperties_s(solid, props)
            volume += float(props.Mass())
            fx = TopExp_Explorer(solid, TopAbs_FACE)
            while fx.More():
                face = fx.Current()
                fb = Bnd_Box()
                BRepBndLib.AddOptimal_s(face, fb, False, False)
                fz = _bounds(fb)
                if abs(fz[2] - level) <= 1e3 * eps and abs(fz[5] - level) <= 1e3 * eps:
                    fp = GProp_GProps()
                    BRepGProp.SurfaceProperties_s(face, fp)
                    area += float(fp.Mass())
                fx.Next()
        ex.Next()
    return volume + area * delta


def _bounds(box: Any) -> tuple[float, float, float, float, float, float]:
    lo, hi = box.CornerMin(), box.CornerMax()
    return lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z()
