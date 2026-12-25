"""Bead geometry (section 8.13): the extrusion rows of a toolpath as beads, centre segments with a width and a
height, plus the shared numerics of the twin: capsule rasters (a bead seen from above is its centre segment grown
by w / 2 with round ends), point samples along beads, exact segment distances, model sections and their insets.

Widths are the stadium widths of the toolpath's width_mm column (from the extruded volume, section 8.13). A bead
lies in the layer below its nozzle height: from z - h to z, with its mid-height at z - h / 2.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import manifold3d as m3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.toolpath import FEATURES
from cad_for_ai.lib.gcode.parse import OBJECT_FEATURES

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.toolpath import ToolpathModel

__all__ = [
    "OBJECT_IDS",
    "SAME_Z_MM",
    "Beads",
    "beads_of",
    "capsule_heights",
    "closest_point",
    "half_width_at",
    "inset",
    "layer_height",
    "object_mask",
    "plate_to_model",
    "point_segment_distance",
    "raster_capsules",
    "raster_section",
    "rigid2d",
    "sample_points",
    "section_at",
    "segment_distance",
    "setting",
    "shell_layers",
    "stands_at",
    "to_shapely",
    "turns_about_z_only",
]

OBJECT_IDS = np.array([FEATURES.index(f) for f in OBJECT_FEATURES], dtype=np.uint8)
_WALL_IDS = np.array([FEATURES.index(f) for f in ("outer_wall", "inner_wall")], dtype=np.uint8)
SAME_Z_MM = 0.005  # nozzle heights that agree this well are one layer
_BED_TOL_MM = 0.05  # a first layer that starts higher above a known bed than this is not the first one
_MAX_WINDOW_CELLS = 4_000_000  # cells evaluated per raster chunk


def object_mask(tp: ToolpathModel) -> np.ndarray:
    """Extrusion rows that print the object (walls, infill, top, bottom, bridges, ironing; no skirt, brim,
    support or custom code). A toolpath without feature names counts every extrusion of a layer >= 0."""
    cols = tp.cols
    kind = np.asarray(cols["kind"])
    feat = np.asarray(cols["feature"])
    ext = kind == 1
    if "e_mm3" in cols:
        ext &= np.asarray(cols["e_mm3"]) > 0
    mask = ext & np.isin(feat, OBJECT_IDS)
    if not mask.any():
        named = np.isin(feat, [FEATURES.index(f) for f in FEATURES if f not in ("travel", "other")])
        if not (ext & named).any():  # no feature names at all
            mask = ext & (np.asarray(cols["layer"]) >= 0)
    return mask


@dataclass(frozen=True)
class Beads:
    """Extrusion rows as beads (all arrays of one length n; points in mm, xy)."""

    rows: np.ndarray  # row indices into the toolpath
    p0: np.ndarray  # (n, 2)
    p1: np.ndarray  # (n, 2)
    z: np.ndarray  # nozzle height (top of the bead)
    h: np.ndarray  # layer height
    w: np.ndarray  # stadium width from the volume
    feature: np.ndarray  # FEATURES index
    layer: np.ndarray
    run: np.ndarray
    obj: np.ndarray
    e: np.ndarray  # mm3
    sw: np.ndarray  # the slicer's ;WIDTH (NaN where unknown)

    def __len__(self) -> int:
        return len(self.rows)

    @property
    def length(self) -> np.ndarray:
        """XY length of each bead (mm)."""
        return np.hypot(*(self.p1 - self.p0).T) if len(self) else np.zeros(0)

    @property
    def mid(self) -> np.ndarray:
        """XY midpoints (n, 2)."""
        return (self.p0 + self.p1) / 2.0

    def subset(self, mask: Any) -> Beads:
        """The beads selected by a boolean mask or an index array."""
        return Beads(
            rows=self.rows[mask],
            p0=self.p0[mask],
            p1=self.p1[mask],
            z=self.z[mask],
            h=self.h[mask],
            w=self.w[mask],
            feature=self.feature[mask],
            layer=self.layer[mask],
            run=self.run[mask],
            obj=self.obj[mask],
            e=self.e[mask],
            sw=self.sw[mask],
        )

    def transformed(self, m4: np.ndarray) -> Beads:
        """The beads moved by a rigid 4x4 whose rotation turns about z only (toolpath -> model frame)."""
        m = np.asarray(m4, dtype=np.float64)
        rot, shift = m[:2, :2], m[:2, 3]
        return Beads(
            rows=self.rows,
            p0=self.p0 @ rot.T + shift,
            p1=self.p1 @ rot.T + shift,
            z=self.z + m[2, 3],
            h=self.h,
            w=self.w,
            feature=self.feature,
            layer=self.layer,
            run=self.run,
            obj=self.obj,
            e=self.e,
            sw=self.sw,
        )

    def layer_ids(self) -> np.ndarray:
        """The distinct layers, sorted."""
        return np.unique(self.layer)

    def of_layer(self, k: int) -> Beads:
        """The beads of layer k."""
        return self.subset(self.layer == k)

    def features(self, names: Sequence[str]) -> np.ndarray:
        """Mask of the beads whose feature is one of names."""
        return np.isin(self.feature, [FEATURES.index(n) for n in names])


def beads_of(tp: ToolpathModel, mask: np.ndarray | None = None) -> Beads:
    """The beads of a toolpath: the rows of mask (default object_mask), with their stadium widths."""
    cols = tp.cols
    sel = object_mask(tp) if mask is None else np.asarray(mask, dtype=bool)
    rows = np.nonzero(sel)[0]
    p0 = np.column_stack([np.asarray(cols["x0_mm"])[rows], np.asarray(cols["y0_mm"])[rows]])
    p1 = np.column_stack([np.asarray(cols["x1_mm"])[rows], np.asarray(cols["y1_mm"])[rows]])
    z = np.maximum(np.asarray(cols["z0_mm"])[rows], np.asarray(cols["z1_mm"])[rows])
    n = len(rows)
    h = np.asarray(cols["height_mm"], dtype=np.float64)[rows] if "height_mm" in cols else np.zeros(n)
    w = np.asarray(cols["width_mm"], dtype=np.float64)[rows] if "width_mm" in cols else np.zeros(n)
    e = np.asarray(cols["e_mm3"], dtype=np.float64)[rows] if "e_mm3" in cols else np.zeros(n)
    sw = (
        np.asarray(cols["slicer_width_mm"], dtype=np.float64)[rows] if "slicer_width_mm" in cols else np.full(n, np.nan)
    )
    return Beads(
        rows=rows,
        p0=p0.reshape(-1, 2),
        p1=p1.reshape(-1, 2),
        z=z,
        h=h,
        w=w,
        feature=np.asarray(cols["feature"])[rows],
        layer=np.asarray(cols["layer"])[rows],
        run=np.asarray(cols["run"])[rows],
        obj=np.asarray(cols["object"])[rows],
        e=e,
        sw=sw,
    )


def layer_height(h: np.ndarray, feature: np.ndarray) -> float:
    """The height of a layer from the heights and features of its beads (mm; 0: unknown): the median of the walls,
    else the smallest. Other beads can be thicker than their layer: slicers lay bridges over sparse infill and walls
    over air about one nozzle diameter high."""
    known = h > 0
    walls = known & np.isin(feature, _WALL_IDS)
    if walls.any():
        return float(np.median(h[walls]))
    return float(h[known].min()) if known.any() else 0.0


def stands_at(tp: ToolpathModel, beads: Beads) -> float:
    """The nozzle height (mm) at which the lowest point of the model lies: the bed, or the top of a raft. The bed is at
    the printer's z_offset when the file names it, else at 0 or where the first layer starts, if that is less than half
    a layer higher. beads: those of the object. An object that starts higher without a raft lacks its first layers: the
    file lost them, or the part stands on a tip that is thinner than a line. One that starts lower lacks nothing."""
    if len(beads) == 0:
        return 0.0
    first = beads.of_layer(int(beads.layer.min()))
    h = layer_height(first.h, first.feature)
    base = float(np.median(first.z)) - h
    bed = setting(tp, "z_offset")
    if base < (h / 2.0 if bed is None else bed + _BED_TOL_MM):
        return base
    raft = setting(tp, "raft_layers")
    if raft is None:  # not a file that says so: whatever is printed under the object, but for a skirt, is one
        c = tp.cols
        x, y = ((np.asarray(c[f"{a}0_mm"]) + np.asarray(c[f"{a}1_mm"])) / 2.0 for a in "xy")
        ends = np.vstack([first.p0, first.p1])
        (x0, y0), (x1, y1) = ends.min(axis=0), ends.max(axis=0)
        under = (np.asarray(c["kind"]) == 1) & (np.asarray(c["z1_mm"]) <= base + 1e-3)
        under &= np.asarray(c["feature"]) != FEATURES.index("skirt")
        raft = float((under & (x0 <= x) & (x <= x1) & (y0 <= y) & (y <= y1)).any())
    return base if raft > 0 else (bed or 0.0)


def setting(tp: ToolpathModel, *keys: str, percent_of: float = 1.0) -> float | None:
    """The first of these settings that the file gives as a number; of a list, the first entry. A percentage counts as a
    share (15% is 0.15) or, for a length, of percent_of (mm)."""
    settings = tp.header.get("settings") or {}
    for key in keys:
        text = str(settings.get(key, "")).split(",")[0].strip()
        try:
            return float(text.rstrip("%")) * (percent_of / 100.0 if text.endswith("%") else 1.0)
        except ValueError:
            continue
    return None


def shell_layers(tp: ToolpathModel, side: str, h_mm: float, first_mm: float = 0.0) -> int | None:
    """How many solid layers the file's settings ask for at a surface of the part (side: top or bottom), at least as many
    as its shell thickness takes; None when it does not name them. first_mm: the height of the first one, when it is
    thicker than the others."""
    count = setting(tp, f"{side}_shell_layers", f"{side}_solid_layers")
    if count is None or count <= 0:
        return None if count is None else 0
    thick = (setting(tp, f"{side}_shell_thickness", f"{side}_solid_min_thickness") or 0.0) - max(first_mm - h_mm, 0.0)
    # files round the layer height: 0.08 mm can read 0.0799999
    return max(int(count), math.ceil(thick / h_mm - 1e-3) if h_mm > 0 else 0)


def half_width_at(w: np.ndarray, h: np.ndarray, u: float | np.ndarray) -> np.ndarray:
    """Half width of a stadium section of width w and height h at height u from its middle (|u| <= h / 2):
    (w - h) / 2 + sqrt((h / 2)^2 - u^2); 0 outside. A bead narrower than its height is taken as a circle."""
    w = np.asarray(w, dtype=np.float64)
    h = np.asarray(h, dtype=np.float64)
    hh = np.minimum(h, w) / 2.0
    u = np.asarray(u, dtype=np.float64)
    inside = np.abs(u) <= hh + 1e-12
    root = np.sqrt(np.clip(hh * hh - u * u, 0.0, None))
    return np.where(inside, np.maximum(w / 2.0 - hh, 0.0) + root, 0.0)


def raster_capsules(
    p0: np.ndarray,
    p1: np.ndarray,
    half_w: np.ndarray,
    origin: Sequence[float],
    pitch: float,
    shape: tuple[int, int],
    out: np.ndarray | None = None,
) -> np.ndarray:
    """bool (nx, ny): cells whose centres lie within half_w of a segment p0-p1 (capsules: segments grown with
    round ends). Cell (i, j) has its centre at origin + ((i + 0.5) pitch, (j + 0.5) pitch). Long segments are cut
    into pieces about as long as the bead is wide (at least 6 cells) so every piece is tested in a small window
    (vectorised in chunks)."""
    nx, ny = int(shape[0]), int(shape[1])
    occ = np.zeros((nx, ny), dtype=bool) if out is None else out
    p0 = np.asarray(p0, dtype=np.float64).reshape(-1, 2)
    p1 = np.asarray(p1, dtype=np.float64).reshape(-1, 2)
    hw = np.broadcast_to(np.asarray(half_w, dtype=np.float64), (len(p0),))
    keep = hw > 0
    if not keep.any() or nx == 0 or ny == 0:
        return occ
    p0, p1, hw = p0[keep], p1[keep], hw[keep]
    piece = max(6.0 * pitch, 2.0 * float(hw.max()))  # pieces about as long as the bead is wide
    seg = np.hypot(*(p1 - p0).T)
    npc = np.maximum(1, np.ceil(seg / piece)).astype(np.int64)
    rep = np.repeat(np.arange(len(p0)), npc)
    first = np.repeat(np.cumsum(npc) - npc, npc)
    k = np.arange(len(rep)) - first
    t0 = (k / npc[rep])[:, None]
    t1 = ((k + 1) / npc[rep])[:, None]
    d = p1[rep] - p0[rep]
    a = p0[rep] + t0 * d
    b = p0[rep] + t1 * d
    r = hw[rep]
    ox, oy = float(origin[0]), float(origin[1])
    lo_x = np.floor((np.minimum(a[:, 0], b[:, 0]) - r - ox) / pitch - 0.5).astype(np.int64)
    hi_x = np.ceil((np.maximum(a[:, 0], b[:, 0]) + r - ox) / pitch - 0.5).astype(np.int64)
    lo_y = np.floor((np.minimum(a[:, 1], b[:, 1]) - r - oy) / pitch - 0.5).astype(np.int64)
    hi_y = np.ceil((np.maximum(a[:, 1], b[:, 1]) + r - oy) / pitch - 0.5).astype(np.int64)
    inside_grid = (hi_x >= 0) & (lo_x < nx) & (hi_y >= 0) & (lo_y < ny)
    if not inside_grid.any():
        return occ
    sel = np.nonzero(inside_grid)[0]
    kx = int((hi_x[sel] - lo_x[sel]).max()) + 1
    ky = int((hi_y[sel] - lo_y[sel]).max()) + 1
    chunk = max(1, _MAX_WINDOW_CELLS // max(kx * ky, 1))
    ar_x = np.arange(kx)
    ar_y = np.arange(ky)
    for start in range(0, len(sel), chunk):
        idx = sel[start : start + chunk]
        ix = lo_x[idx, None] + ar_x[None, :]  # (m, kx)
        iy = lo_y[idx, None] + ar_y[None, :]  # (m, ky)
        cx = ox + (ix + 0.5) * pitch
        cy = oy + (iy + 0.5) * pitch
        ax, ay = a[idx, 0], a[idx, 1]
        dx, dy = (b[idx] - a[idx]).T
        len2 = dx * dx + dy * dy
        inv = np.where(len2 > 1e-24, 1.0 / np.where(len2 > 1e-24, len2, 1.0), 0.0)
        px = cx[:, :, None] - ax[:, None, None]  # (m, kx, 1)
        py = cy[:, None, :] - ay[:, None, None]  # (m, 1, ky)
        t = np.clip((px * dx[:, None, None] + py * dy[:, None, None]) * inv[:, None, None], 0.0, 1.0)
        qx = px - t * dx[:, None, None]
        qy = py - t * dy[:, None, None]
        rr = r[idx][:, None, None]
        hit = qx * qx + qy * qy <= rr * rr
        hit &= ((ix >= 0) & (ix < nx))[:, :, None] & ((iy >= 0) & (iy < ny))[:, None, :]
        m, i, j = np.nonzero(hit)
        occ[ix[m, i], iy[m, j]] = True
    return occ


def capsule_heights(
    p0: np.ndarray,
    p1: np.ndarray,
    w: np.ndarray,
    h: np.ndarray,
    origin: Sequence[float],
    pitch: float,
    shape: tuple[int, int],
    tag: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """For beads of one layer (one mid-height), per cell of the grid: the covered half-height U, the largest over
    the beads of sqrt(hh^2 - max(d - c, 0)^2) where d is the cell centre's distance to the bead's centre segment,
    hh = min(h, w) / 2 and c = w / 2 - hh (the stadium section of half_width_at, swept along the segment with round
    ends): the column through the cell lies inside some bead from mid - U to mid + U (0: no bead). Also returns,
    per cell, the tag (uint8, 255 where uncovered) of a bead reaching that U. Cells as in raster_capsules."""
    nx, ny = int(shape[0]), int(shape[1])
    u_out = np.zeros(nx * ny, dtype=np.float64)
    t_out = np.full(nx * ny, 255, dtype=np.uint8)
    p0 = np.asarray(p0, dtype=np.float64).reshape(-1, 2)
    p1 = np.asarray(p1, dtype=np.float64).reshape(-1, 2)
    w = np.broadcast_to(np.asarray(w, dtype=np.float64), (len(p0),))
    h = np.broadcast_to(np.asarray(h, dtype=np.float64), (len(p0),))
    tags = np.zeros(len(p0), dtype=np.uint8) if tag is None else np.asarray(tag, dtype=np.uint8).reshape(-1)
    hh_all = np.minimum(h, w) / 2.0
    keep = (hh_all > 0) & (w > 0)
    if not keep.any() or nx == 0 or ny == 0:
        return u_out.reshape(nx, ny), t_out.reshape(nx, ny)
    p0, p1, w, hh_all, tags = p0[keep], p1[keep], w[keep], hh_all[keep], tags[keep]
    core_all = np.maximum(w / 2.0 - hh_all, 0.0)
    reach = core_all + hh_all
    piece = max(6.0 * pitch, 2.0 * float(reach.max()))
    seg = np.hypot(*(p1 - p0).T)
    npc = np.maximum(1, np.ceil(seg / piece)).astype(np.int64)
    rep = np.repeat(np.arange(len(p0)), npc)
    first = np.repeat(np.cumsum(npc) - npc, npc)
    k = np.arange(len(rep)) - first
    d = p1[rep] - p0[rep]
    a = p0[rep] + (k / npc[rep])[:, None] * d
    b = p0[rep] + ((k + 1) / npc[rep])[:, None] * d
    r, core, hh, tg = reach[rep], core_all[rep], hh_all[rep], tags[rep]
    ox, oy = float(origin[0]), float(origin[1])
    lo_x = np.floor((np.minimum(a[:, 0], b[:, 0]) - r - ox) / pitch - 0.5).astype(np.int64)
    hi_x = np.ceil((np.maximum(a[:, 0], b[:, 0]) + r - ox) / pitch - 0.5).astype(np.int64)
    lo_y = np.floor((np.minimum(a[:, 1], b[:, 1]) - r - oy) / pitch - 0.5).astype(np.int64)
    hi_y = np.ceil((np.maximum(a[:, 1], b[:, 1]) + r - oy) / pitch - 0.5).astype(np.int64)
    sel = np.nonzero((hi_x >= 0) & (lo_x < nx) & (hi_y >= 0) & (lo_y < ny))[0]
    if len(sel) == 0:
        return u_out.reshape(nx, ny), t_out.reshape(nx, ny)
    kx = int((hi_x[sel] - lo_x[sel]).max()) + 1
    ky = int((hi_y[sel] - lo_y[sel]).max()) + 1
    chunk = max(1, _MAX_WINDOW_CELLS // max(kx * ky, 1))
    ar_x = np.arange(kx)
    ar_y = np.arange(ky)
    for start in range(0, len(sel), chunk):
        idx = sel[start : start + chunk]
        ix = lo_x[idx, None] + ar_x[None, :]
        iy = lo_y[idx, None] + ar_y[None, :]
        cx = ox + (ix + 0.5) * pitch
        cy = oy + (iy + 0.5) * pitch
        ax, ay = a[idx, 0], a[idx, 1]
        dx, dy = (b[idx] - a[idx]).T
        len2 = dx * dx + dy * dy
        inv = np.where(len2 > 1e-24, 1.0 / np.where(len2 > 1e-24, len2, 1.0), 0.0)
        px = cx[:, :, None] - ax[:, None, None]
        py = cy[:, None, :] - ay[:, None, None]
        t = np.clip((px * dx[:, None, None] + py * dy[:, None, None]) * inv[:, None, None], 0.0, 1.0)
        qx = px - t * dx[:, None, None]
        qy = py - t * dy[:, None, None]
        dist = np.sqrt(qx * qx + qy * qy)
        hit = dist <= r[idx][:, None, None]
        hit &= ((ix >= 0) & (ix < nx))[:, :, None] & ((iy >= 0) & (iy < ny))[:, None, :]
        m, i, j = np.nonzero(hit)
        if len(m) == 0:
            continue
        e = np.maximum(dist[m, i, j] - core[idx][m], 0.0)
        hm = hh[idx][m]
        vals = np.sqrt(np.clip(hm * hm - e * e, 0.0, None))
        flat = ix[m, i] * ny + iy[m, j]
        np.maximum.at(u_out, flat, vals)
        best = vals >= u_out[flat]
        t_out[flat[best]] = tg[idx][m][best]
    return u_out.reshape(nx, ny), t_out.reshape(nx, ny)


def raster_section(cs: m3d.CrossSection, origin: Sequence[float], pitch: float, shape: tuple[int, int]) -> np.ndarray:
    """bool (nx, ny): cells whose centres lie inside a CrossSection (even-odd, the core's rasterizer)."""
    from cad_for_ai.kernel.voxel import rasterize

    xs = float(origin[0]) + (np.arange(int(shape[0])) + 0.5) * pitch
    ys = float(origin[1]) + (np.arange(int(shape[1])) + 0.5) * pitch
    return rasterize(cs, xs, ys)


def sample_points(p0: np.ndarray, p1: np.ndarray, step: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Points along segments at most `step` apart (each segment cut into n equal pieces, one point at the middle
    of each piece): (points (m, 2), owner segment index (m,), piece length (m,))."""
    p0 = np.asarray(p0, dtype=np.float64).reshape(-1, 2)
    p1 = np.asarray(p1, dtype=np.float64).reshape(-1, 2)
    if len(p0) == 0:
        return np.zeros((0, 2)), np.zeros(0, dtype=np.int64), np.zeros(0)
    seg = np.hypot(*(p1 - p0).T)
    n = np.maximum(1, np.ceil(seg / step)).astype(np.int64)
    owner = np.repeat(np.arange(len(p0)), n)
    first = np.repeat(np.cumsum(n) - n, n)
    k = np.arange(len(owner)) - first
    t = ((k + 0.5) / n[owner])[:, None]
    pts = p0[owner] + t * (p1[owner] - p0[owner])
    return pts, owner, (seg / n)[owner]


def point_segment_distance(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Distance from points p (m, 2) to segments a-b (m, 2) (row by row)."""
    d = b - a
    len2 = (d * d).sum(axis=1)
    t = np.where(len2 > 1e-24, ((p - a) * d).sum(axis=1) / np.where(len2 > 1e-24, len2, 1.0), 0.0)
    t = np.clip(t, 0.0, 1.0)
    q = a + t[:, None] * d
    return np.hypot(*(p - q).T)


def segment_distance(a0: np.ndarray, a1: np.ndarray, b0: np.ndarray, b1: np.ndarray) -> np.ndarray:
    """Exact distance between 2D segments a0-a1 and b0-b1 (row by row): 0 when they cross, else the smallest of
    the four end-point distances."""
    a0 = np.asarray(a0, dtype=np.float64).reshape(-1, 2)
    a1 = np.asarray(a1, dtype=np.float64).reshape(-1, 2)
    b0 = np.asarray(b0, dtype=np.float64).reshape(-1, 2)
    b1 = np.asarray(b1, dtype=np.float64).reshape(-1, 2)

    def cross(o: np.ndarray, p: np.ndarray, q: np.ndarray) -> np.ndarray:
        return (p[:, 0] - o[:, 0]) * (q[:, 1] - o[:, 1]) - (p[:, 1] - o[:, 1]) * (q[:, 0] - o[:, 0])

    d1 = cross(b0, b1, a0)
    d2 = cross(b0, b1, a1)
    d3 = cross(a0, a1, b0)
    d4 = cross(a0, a1, b1)
    crossing = (((d1 > 0) & (d2 < 0)) | ((d1 < 0) & (d2 > 0))) & (((d3 > 0) & (d4 < 0)) | ((d3 < 0) & (d4 > 0)))
    dist = np.minimum.reduce(
        [
            point_segment_distance(a0, b0, b1),
            point_segment_distance(a1, b0, b1),
            point_segment_distance(b0, a0, a1),
            point_segment_distance(b1, a0, a1),
        ]
    )
    return np.where(crossing, 0.0, dist)


def closest_point(a0: np.ndarray, a1: np.ndarray, b0: np.ndarray, b1: np.ndarray) -> tuple[float, float]:
    """The middle between two 2D segments where they come closest (parallel ones: the middle of that stretch; crossing
    ones: where they cross)."""
    a0, a1, b0, b1 = (np.asarray(p, dtype=np.float64) for p in (a0, a1, b0, b1))
    da, db = a1 - a0, b1 - b0
    cross = float(da[0] * db[1] - da[1] * db[0])
    if abs(cross) > 1e-12:
        s = float((b0 - a0)[0] * db[1] - (b0 - a0)[1] * db[0]) / cross
        r = float((b0 - a0)[0] * da[1] - (b0 - a0)[1] * da[0]) / cross
        if 0.0 <= s <= 1.0 and 0.0 <= r <= 1.0:
            return float(a0[0] + s * da[0]), float(a0[1] + s * da[1])
    feet = []
    for p, q0, dq in ((a0, b0, db), (a1, b0, db), (b0, a0, da), (b1, a0, da)):
        len2 = float(dq @ dq)
        q = q0 + min(max(float((p - q0) @ dq) / len2, 0.0), 1.0) * dq if len2 > 1e-24 else q0
        feet.append((float(np.hypot(*(p - q))), (p + q) / 2.0))
    least = min(d for d, _ in feet)
    x, y = np.mean([m for d, m in feet if d <= least + 1e-6], axis=0)
    return float(x), float(y)


def section_at(mesh: MeshModel, z_mm: float) -> m3d.CrossSection:
    """The exact Manifold.slice section of a mesh at height z (model frame)."""
    return mesh.manifold.slice(float(z_mm))


def inset(cs: m3d.CrossSection, d_mm: float) -> m3d.CrossSection:
    """The section shrunk by d_mm (grown when negative) with mitred corners, as slicers offset perimeters."""
    if d_mm == 0 or cs.is_empty():
        return cs
    return cs.offset(-float(d_mm), m3d.JoinType.Miter, 3.0)


def to_shapely(cs: m3d.CrossSection) -> Any:
    """A shapely (Multi)Polygon of a CrossSection (its decomposed polygons: outer contour first, then holes)."""
    import shapely
    from shapely.geometry import Polygon

    polys = []
    for part in cs.decompose():
        rings = [np.asarray(r, dtype=np.float64) for r in part.to_polygons() if len(r) >= 3]
        if not rings:
            continue
        areas = [_ring_area(r) for r in rings]
        k = int(np.argmax(np.abs(areas)))
        outer = rings[k]
        holes = [r for i, r in enumerate(rings) if i != k]
        polys.append(Polygon(outer, holes).buffer(0))
    if not polys:
        return Polygon()
    return shapely.union_all(polys)


def _ring_area(r: np.ndarray) -> float:
    x, y = r[:, 0], r[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def turns_about_z_only(m4: Any, tol: float = 1e-6) -> bool:
    """Whether a 4x4 is a rigid placement on the bed: a proper rotation about z only (no tilt, mirror or scale)
    plus a shift."""
    m = np.asarray(m4, dtype=np.float64).reshape(4, 4)
    r = m[:3, :3]
    if not np.allclose(m[3], [0.0, 0.0, 0.0, 1.0], atol=tol):
        return False
    if not np.allclose(r.T @ r, np.eye(3), atol=tol) or np.linalg.det(r) <= 0:
        return False
    return bool(np.all(np.abs([r[2, 0], r[2, 1], r[0, 2], r[1, 2]]) <= tol) and r[2, 2] > 0)


def plate_to_model(plate_transform: Any, param: str = "toolpath") -> np.ndarray:
    """The inverse of a recorded model -> plate transform (plate -> model frame, 4x4); E_PARAM_RANGE when the
    placement tilts, mirrors or scales the model (the twin works with layers parallel to the bed)."""
    m = np.asarray(plate_transform, dtype=np.float64).reshape(4, 4)
    if not turns_about_z_only(m):
        raise CadError(
            "E_PARAM_RANGE",
            "the toolpath's plate transform tilts, mirrors or scales the model (only turns about z and shifts are "
            "supported)",
            "pass the model as placed on the plate (model.transform) and read the G-code without plate_transform",
            param=param,
        )
    out = np.eye(4)
    out[:3, :3] = m[:3, :3].T
    out[:3, 3] = -m[:3, :3].T @ m[:3, 3]
    return out


def rigid2d(theta_rad: float, tx: float, ty: float, about: Sequence[float] = (0.0, 0.0)) -> np.ndarray:
    """4x4 of a turn by theta about the vertical axis through `about` (x, y), then a shift (tx, ty)."""
    c, s = math.cos(theta_rad), math.sin(theta_rad)
    cx, cy = float(about[0]), float(about[1])
    m = np.eye(4)
    m[:2, :2] = [[c, -s], [s, c]]
    m[0, 3] = cx - (c * cx - s * cy) + tx
    m[1, 3] = cy - (s * cx + c * cy) + ty
    return m


def require_beads(beads: Beads, what: str) -> None:
    """E_GEOM_EMPTY when a toolpath has no object extrusions."""
    if len(beads) == 0:
        raise CadError(
            "E_GEOM_EMPTY",
            f"the toolpath has no extrusions of the object to {what}",
            "read a G-code file that prints the model (walls, infill)",
            param="toolpath",
        )
