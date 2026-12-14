"""Voxels of the printed beads (section 8.13, 2.4 "toolpath -> voxels"): the as-printed solid for printed-mode FE.

Each bead is a stadium section (width w from its extruded volume, height h) swept along its centre segment, from
z - h to z, with round ends (lib/gcode/beads.half_width_at). The beads are rasterised per layer: for every cell of
the xy grid the column through the cell centre lies inside the layer's beads from mid - U to mid + U, U the
covered half-height (lib/gcode/beads.capsule_heights; mid the layer's mid-height). A voxel is occupied when the
layers overlapping its z-slab cover at least half of its height at its centre: voxels much thinner than a layer
follow the stadium's rounded sides, voxels of one or several layer heights read solid wherever the beads touch
(neighbouring beads one stadium spacing apart cover 0.62 of every layer height between them). Every occupied voxel
keeps the direction of the bead covering most of it, in 12 bins of 15 deg over 0..180 deg (bin = floor(angle /
15); 255: empty), and every z-slice the print layer covering most of it, so FE can rotate an orthotropic material
to the beads and bond layers where beads overlap.

The file (npz): occ bool (nx, ny, nz), dir_bin uint8 (nx, ny, nz), z_layer int32 (nz,), origin_mm (3,) (corner of
voxel 0,0,0), voxel_mm, frame ("model" or "plate").
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.gcode.beads import Beads, capsule_heights

__all__ = ["DIR_BINS", "MAX_CELLS", "Voxels", "coarsest_fit", "footprint_ratio", "volume_of", "voxelize_beads"]

DIR_BINS = 12
MAX_CELLS = 200_000_000
MAX_LAYER_CELLS = 25_000_000  # cells of one z-slice (the per-layer fields are float64)


@dataclass
class Voxels:
    """Occupancy, bead direction bins and layer of each z-slice."""

    origin_mm: np.ndarray  # (3,)
    voxel_mm: float
    occ: np.ndarray  # bool (nx, ny, nz)
    dir_bin: np.ndarray  # uint8 (nx, ny, nz), 255 where empty
    z_layer: np.ndarray  # int32 (nz,), -1 where no layer
    frame: str

    def centers(self, axis: int) -> np.ndarray:
        """Voxel centre coordinates along an axis."""
        return self.origin_mm[axis] + (np.arange(self.occ.shape[axis]) + 0.5) * self.voxel_mm

    def to_npz(self) -> bytes:
        """The file form (np.savez_compressed, no pickles)."""
        buf = io.BytesIO()
        np.savez_compressed(
            buf,
            occ=self.occ,
            dir_bin=self.dir_bin,
            z_layer=self.z_layer,
            origin_mm=self.origin_mm,
            voxel_mm=np.array(self.voxel_mm),
            frame=np.array(self.frame),
        )
        return buf.getvalue()


def coarsest_fit(voxel_mm: float, cells: float, limit: float) -> float:
    """The voxel edge that brings `cells` voxels of voxel_mm under `limit` (count ~ 1 / v^3), rounded up to two
    significant digits."""
    v = float(voxel_mm) * (float(cells) / float(limit)) ** (1.0 / 3.0) * 1.001
    step = 10.0 ** (math.floor(math.log10(v)) - 1)
    return round(math.ceil(v / step) * step, 12)


def voxelize_beads(
    beads: Beads,
    voxel_mm: float,
    *,
    bounds: tuple[np.ndarray, np.ndarray] | None = None,
    frame: str = "plate",
    progress: object = None,
) -> Voxels:
    """Voxelise beads (see the module docstring); bounds (lo, hi) crop the grid (default: the beads' extent)."""
    v = float(voxel_mm)
    if len(beads) == 0:
        raise CadError("E_GEOM_EMPTY", "no beads to voxelise", "pass a toolpath with extrusions", param="toolpath")
    r = beads.w / 2.0
    if bounds is None:
        lo = np.array(
            [
                float(np.minimum(beads.p0[:, 0], beads.p1[:, 0]).min() - r.max()),
                float(np.minimum(beads.p0[:, 1], beads.p1[:, 1]).min() - r.max()),
                float((beads.z - beads.h).min()),
            ]
        )
        hi = np.array(
            [
                float(np.maximum(beads.p0[:, 0], beads.p1[:, 0]).max() + r.max()),
                float(np.maximum(beads.p0[:, 1], beads.p1[:, 1]).max() + r.max()),
                float(beads.z.max()),
            ]
        )
    else:
        lo, hi = (np.asarray(b, dtype=np.float64) for b in bounds)
    n = np.maximum(1, np.ceil((hi - lo) / v - 1e-9)).astype(np.int64)
    cells = int(n[0]) * int(n[1]) * int(n[2])
    layer_cells = int(n[0]) * int(n[1])
    if cells > MAX_CELLS or layer_cells > MAX_LAYER_CELLS:
        fit = max(coarsest_fit(v, cells, MAX_CELLS), coarsest_fit(v, layer_cells**1.5, MAX_LAYER_CELLS**1.5))
        raise CadError(
            "E_TOO_LARGE",
            f"{cells} voxels at {v:g} mm (limit {MAX_CELLS}; {layer_cells} per slice, limit {MAX_LAYER_CELLS})",
            "use a coarser voxel_mm or crop with region",
            param="voxel_mm",
            retry={"voxel_mm": fit},
        )
    nx, ny, nz = (int(x) for x in n)
    occ = np.zeros((nx, ny, nz), dtype=bool)
    dir_bin = np.full(occ.shape, 255, dtype=np.uint8)
    z_layer = np.full(nz, -1, dtype=np.int32)
    d = beads.p1 - beads.p0
    angle = np.degrees(np.arctan2(d[:, 1], d[:, 0])) % 180.0
    bins = np.minimum((angle // (180.0 / DIR_BINS)).astype(np.int64), DIR_BINS - 1).astype(np.uint8)
    origin2 = (float(lo[0]), float(lo[1]))
    shape2 = (nx, ny)
    groups = _layer_groups(beads)
    # the slabs each group (one print layer: one top z and height) overlaps
    per_slab: list[list[int]] = [[] for _ in range(nz)]
    last_use: dict[int, int] = {}
    for gi, (top, h, _rows, _layer) in enumerate(groups):
        k0 = max(0, math.floor(((top - h) - lo[2]) / v + 1e-9))
        k1 = min(nz - 1, math.ceil((top - lo[2]) / v - 1e-9) - 1)
        for iz in range(k0, k1 + 1):
            per_slab[iz].append(gi)
        if k1 >= k0:
            last_use[gi] = k1
    fields: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    for iz in range(nz):
        z_lo = float(lo[2]) + iz * v
        z_hi = z_lo + v
        if not per_slab[iz]:
            continue
        frac = np.zeros(shape2, dtype=np.float64)
        best = np.zeros(shape2, dtype=np.float64)
        best_bin = np.full(shape2, 255, dtype=np.uint8)
        dominant: tuple[float, int] | None = None
        for gi in per_slab[iz]:
            top, h, rows, layer = groups[gi]
            if gi not in fields:
                fields[gi] = capsule_heights(
                    beads.p0[rows], beads.p1[rows], beads.w[rows], beads.h[rows], origin2, v, shape2, bins[rows]
                )
            u, tags = fields[gi]
            mid = top - h / 2.0
            cov = np.clip(np.minimum(mid + u, z_hi) - np.maximum(mid - u, z_lo), 0.0, None)
            cov[u <= 0] = 0.0
            frac += cov
            better = cov > best
            best[better] = cov[better]
            best_bin[better] = tags[better]
            share = min(top, z_hi) - max(top - h, z_lo)
            if dominant is None or share > dominant[0] + 1e-12:
                dominant = (share, layer)
            if last_use.get(gi) == iz:
                fields.pop(gi, None)
        filled = frac >= 0.5 * v - 1e-12
        occ[:, :, iz] = filled
        dir_bin[:, :, iz][filled] = best_bin[filled]
        if dominant is not None:
            z_layer[iz] = dominant[1]
        if progress is not None and iz % 16 == 0:
            progress(0.1 + 0.8 * iz / max(nz, 1), f"slice {iz + 1}/{nz}")  # type: ignore[operator]
    return Voxels(origin_mm=lo, voxel_mm=v, occ=occ, dir_bin=dir_bin, z_layer=z_layer, frame=frame)


def _layer_groups(beads: Beads) -> list[tuple[float, float, np.ndarray, int]]:
    """Beads grouped by print layer (same top z and height within 1e-4 mm): (top z, height, row indices into the
    beads, the group's most common layer id), lowest first; beads without a height or width are left out."""
    ok = np.nonzero((beads.h > 0) & (beads.w > 0))[0]
    if len(ok) == 0:
        return []
    key_z = np.round(beads.z[ok] / 1e-4).astype(np.int64)
    key_h = np.round(beads.h[ok] / 1e-4).astype(np.int64)
    order = np.lexsort((key_h, key_z))
    kz, kh = key_z[order], key_h[order]
    cut = np.nonzero((np.diff(kz) != 0) | (np.diff(kh) != 0))[0] + 1
    out: list[tuple[float, float, np.ndarray, int]] = []
    for part in np.split(order, cut):
        rows = ok[part]
        layers, counts = np.unique(beads.layer[rows], return_counts=True)
        top = float(np.median(beads.z[rows]))
        h = float(np.median(beads.h[rows]))
        out.append((top, h, rows, int(layers[np.argmax(counts)])))
    return out


def footprint_ratio(vox: Voxels) -> float:
    """Occupied voxels over the voxels inside each slice's printed outline (holes of the slice filled)."""
    from scipy.ndimage import binary_fill_holes

    occ = vox.occ
    filled = 0
    for iz in range(occ.shape[2]):
        sl = occ[:, :, iz]
        if sl.any():
            filled += int(binary_fill_holes(sl).sum())
    return float(occ.sum()) / filled if filled else 0.0


def volume_of(vox: Voxels) -> float:
    """Occupied volume (mm3)."""
    return float(vox.occ.sum()) * vox.voxel_mm**3
