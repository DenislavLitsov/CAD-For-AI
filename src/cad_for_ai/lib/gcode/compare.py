"""Toolpath statistics and slice-to-slice comparison (section 8.13).

Statistics: time (the slicer's estimate from the file when there is one, else the feed-rate time), travel length,
retractions (a block of consecutive retracting rows, E-only or wipe, is one; plus G10), z hops (a non-printing rise
whose next height change is a fall before any extrusion), layers and per-feature volume, length and feed-rate time.

Comparison of toolpath a (before) with b (after): time, travel, filament mass, retractions and per-feature volumes.

Layers are compared by height above the bed, never by number. A layer is a print height with plastic of the object,
from its top minus the layer height to its top, whichever object printed it and in whichever order. A raft and the
printer's z offset are taken off (beads.stands_at).
- Missing: heights that a prints and b does not, or prints without an outer wall, below, between or above the layers
  of b. The caller can tell where the model of b has material (`material`): a part made lower on purpose misses
  nothing. A dot at a tip (under 0.05 mm3) does not count. The reverse, heights only b prints, are added layers. Two
  prints of one part may end up to half a layer of each apart when their layers lie at other heights; that much is no
  difference.
- Plastic: judged on unchanged layers. A layer is unchanged when its outer walls are (total length within 0.5 %, bounding
  box within 0.05 mm) and those of the layers above and below that decide where the slicer fills solid (the shell layers
  of the file's settings, else 5, and one more).
  - At the same place on the plate b may lack 0.02 mm3 + 0.5 % of its walls, solid lines and bridges, and a tenth of its
    infill, where a line that just touches an edge may come or go. When no outline of the part changed, its infill is the
    same line by line and may lack no more than the others: a tenth can be all the infill of a small part of a plate.
  - Elsewhere slicers round differently, so that lines lie up to 0.09 mm beside and small spots of solid ones come and go.
    The pattern of the infill starts from the middle of the part. When the outer size or the turn on the plate changed, it
    lies elsewhere, and with it the solid lines and bridges that rest on it. Then the walls may lack 2 %, and the rest
    together as much as one line along the outline holds.
  - Files that ask for other walls or infill (`settings_changed`) say little about each other: the infill is not compared,
    and less of the rest is a doubt.
  - Lines of another kind may take the place of those that are missing. And a hole that moved, or that got a little wider,
    leaves length and box of the outlines as they are. So before a layer counts as short, the outer walls of all these
    layers are compared line by line, across the gap at a seam with the straight continuation of the loop.
  - Layers of another height or at another height are compared in their solid lines (solid infill, top and bottom) per mm,
    where the outline stays the same all the way through those layers; they may differ by 2 % and by what the walls take
    from the infill at another layer height (up to the difference in height along the outline).
- Seams (outer-wall loop starts) of b farther than 1 mm from every seam of a on the same layer have moved.

Layers and seams are compared in the model frame of b. a is brought there by its own recorded plate transform (the
same place of the model) or by b's (the same place on the plate: the part was moved in its own coordinates only),
whichever lets more layers be judged and leaves fewer to one of the two prints. Without both transforms (or with
placements that tilt the model) they are compared on the plate.
"""

from __future__ import annotations

import itertools
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from typing import TYPE_CHECKING, Any, NamedTuple

import numpy as np

from cad_for_ai.core.errors import register_finding
from cad_for_ai.kernel.toolpath import FEATURES
from cad_for_ai.lib.gcode.beads import (
    SAME_Z_MM,
    Beads,
    beads_of,
    layer_height,
    shell_layers,
    stands_at,
    turns_about_z_only,
)

if TYPE_CHECKING:
    from cad_for_ai.kernel.toolpath import ToolpathModel

__all__ = [
    "SEAM_MOVED_MM",
    "LayerInfo",
    "ToolpathStats",
    "compare",
    "compare_frame",
    "layer_info",
    "retraction_count",
    "row_lengths",
    "row_times",
    "seam_points",
    "toolpath_stats",
    "z_hop_count",
]

register_finding(
    "GCODE_SOLID_FILL_SHORT",
    unit="mm3",
    doc="an unchanged layer holds less plastic than in the last slice (size: the shortfall)",
)
register_finding(
    "GCODE_LAYER_MISSING",
    unit="count",
    doc="layers of the last slice that the new one does not print, or prints without an outer wall (size: layers)",
)

SEAM_MOVED_MM = 1.0  # a seam farther than this from every seam of the other slice has moved
SOLID_FEATURES = ("solid_infill", "top", "bottom")
SHORT_ABS_MM3 = 0.02
SHORT_REL = 0.005
SHORT_REL_PER_MM = 0.02  # layers of other heights: line spacing and top surfaces differ a little
WALLS_REL = 0.02  # walls of a print at another place on the plate, or turned (right ones differ by 0.007)
SPARSE_REL = 0.1  # right infill of the same pattern at the same place differs by up to 0.06
WALL_LEN_REL = 0.005
WALL_BOX_MM = 0.05
WALL_APART_MM = 0.1  # lines of the same outline lie closer, wherever it is printed and also where a loop has its gap
WALL_BESIDE_MM = 0.008  # at the same place not even so far beside (right ones 0.006); 0.01 in a bore 0.02 mm wider
ARC_BESIDE_MM = 0.015  # the same for files with arcs, which are read as chords (right ones 0.012)
SHELL_LAYERS = 5  # solid layers above and below an outline change when the file names none
DOT_MM3 = 0.05  # plastic of a dot at a tip, which one slice prints and the next may leave out
DENSITY_G_CM3 = 1.24  # PLA, used when the file names no filament density


def row_lengths(tp: ToolpathModel) -> np.ndarray:
    """3D length of every row (mm)."""
    c = tp.cols
    return np.sqrt(
        (np.asarray(c["x1_mm"]) - np.asarray(c["x0_mm"])) ** 2
        + (np.asarray(c["y1_mm"]) - np.asarray(c["y0_mm"])) ** 2
        + (np.asarray(c["z1_mm"]) - np.asarray(c["z0_mm"])) ** 2
    )


def row_times(tp: ToolpathModel, lengths: np.ndarray | None = None) -> np.ndarray:
    """Feed-rate time of every row (s): length / feed; E-only rows |E volume| / filament area / feed; 0 without
    a feed."""
    c = tp.cols
    length = row_lengths(tp) if lengths is None else lengths
    feed = np.asarray(c["feed_mm_s"], dtype=np.float64)
    kind = np.asarray(c["kind"])
    dist = length.copy()
    if "e_mm3" in c:
        d = float(tp.header.get("filament_diameter_mm") or 1.75)
        e_len = np.abs(np.asarray(c["e_mm3"], dtype=np.float64)) / (np.pi * d * d / 4.0)
        dist = np.where(kind == 2, e_len, dist)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(feed > 0, dist / np.where(feed > 0, feed, 1.0), 0.0)
    return t


def retraction_count(tp: ToolpathModel) -> int:
    """Retraction events: blocks of consecutive retracting rows (E-only or wipe with negative E), plus G10."""
    c = tp.cols
    kind = np.asarray(c["kind"])
    e = np.asarray(c["e_mm3"], dtype=np.float64) if "e_mm3" in c else np.zeros(len(kind))
    retracting = ((kind == 2) | (kind == 3)) & (e < 0)
    starts = retracting & ~np.concatenate([[False], retracting[:-1]])
    return int(starts.sum()) + int(tp.header.get("retract_cmds", 0) or 0)


def z_hop_count(tp: ToolpathModel) -> int:
    """Non-printing rises whose next height change is a fall, with no extrusion between them."""
    c = tp.cols
    z0 = np.asarray(c["z0_mm"], dtype=np.float64)
    z1 = np.asarray(c["z1_mm"], dtype=np.float64)
    kind = np.asarray(c["kind"])
    ext = kind == 1
    up = ~ext & (z1 > z0 + 1e-6)
    down = z1 < z0 - 1e-6
    events = np.nonzero(up | down | ext)[0]
    if len(events) < 2:
        return 0
    is_up = up[events]
    nxt_down = np.concatenate([down[events[1:]] & ~ext[events[1:]], [False]])
    return int((is_up & nxt_down).sum())


@dataclass(frozen=True)
class ToolpathStats:
    """gcode.stats of one toolpath."""

    time_s: float
    time_source: str
    travel_m: float
    retractions: int
    z_hops: int
    layers: int
    extruded_mm3: float
    features: dict[str, dict[str, float]] = field(default_factory=dict)  # name -> extruded_mm3, length_m, time_s


def toolpath_stats(tp: ToolpathModel) -> ToolpathStats:
    """Statistics of a toolpath (see the module docstring)."""
    c = tp.cols
    kind = np.asarray(c["kind"])
    feat = np.asarray(c["feature"])
    layer = np.asarray(c["layer"])
    e = np.asarray(c["e_mm3"], dtype=np.float64) if "e_mm3" in c else np.zeros(len(kind))
    length = row_lengths(tp)
    times = row_times(tp, length)
    ext = kind == 1
    travel = kind == 0
    features: dict[str, dict[str, float]] = {}
    for idx in sorted(set(feat[ext].tolist())):
        m = ext & (feat == idx)
        features[FEATURES[idx]] = {
            "extruded_mm3": float(e[m].sum()),
            "length_m": float(length[m].sum()) / 1000.0,
            "time_s": float(times[m].sum()),
        }
    if travel.any():
        features["travel"] = {
            "extruded_mm3": 0.0,
            "length_m": float(length[travel].sum()) / 1000.0,
            "time_s": float(times[travel].sum()),
        }
    header_time = tp.header.get("time_s")
    if isinstance(header_time, (int, float)) and header_time > 0:
        time_s, source = float(header_time), str(tp.header.get("time_source") or "header")
    else:
        time_s, source = float(times.sum()), "feed"
    return ToolpathStats(
        time_s=time_s,
        time_source=source,
        travel_m=float(length[travel].sum()) / 1000.0,
        retractions=retraction_count(tp),
        z_hops=z_hop_count(tp),
        layers=len(np.unique(layer[ext & (layer >= 0)])),
        extruded_mm3=float(e[ext].sum()),
        features=features,
    )


def seam_points(tp: ToolpathModel) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Seams: the start of every continuous extrusion path (run) that prints some outer wall: (points (n, 3) as
    x, y and the bead's mid-height, layer (n,), row index (n,))."""
    c = tp.cols
    kind = np.asarray(c["kind"])
    run = np.asarray(c["run"])
    feat = np.asarray(c["feature"])
    ext = (kind == 1) & (run >= 0)
    outer = np.unique(run[ext & (feat == FEATURES.index("outer_wall"))])
    if len(outer) == 0:
        return np.zeros((0, 3)), np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
    rows = np.nonzero(ext)[0]
    first = rows[np.concatenate([[True], run[rows[1:]] != run[rows[:-1]]])]
    first = first[np.isin(run[first], outer)]
    h = np.asarray(c["height_mm"], dtype=np.float64)[first] if "height_mm" in c else np.zeros(len(first))
    z = np.maximum(np.asarray(c["z0_mm"])[first], np.asarray(c["z1_mm"])[first]) - h / 2.0
    pts = np.column_stack([np.asarray(c["x0_mm"])[first], np.asarray(c["y0_mm"])[first], z])
    return pts, np.asarray(c["layer"])[first].astype(np.int64), first


def compare_frame(a: ToolpathModel, b: ToolpathModel) -> tuple[list[np.ndarray], np.ndarray, str, str]:
    """The plate -> model transforms (4x4) that may bring a into b's model frame (by a's own placement, by b's, and
    the turn and shift of one with the height of the other), the one of b, the frame's name ("model" or "plate")
    and why the plate was used ("" when the model frame is)."""
    eye = np.eye(4)
    pa, pb = a.plate_transform, b.plate_transform
    if pa is None or pb is None:
        which = "a and b have" if pa is None and pb is None else ("a has" if pa is None else "b has")
        return [eye], eye, "plate", f"{which} no recorded plate transform"
    if not (turns_about_z_only(pa) and turns_about_z_only(pb)):
        if np.allclose(pa, pb, atol=1e-9):
            return [eye], eye, "plate", ""
        return [eye], eye, "plate", "a recorded placement tilts the model"
    ma, mb = _inverse(pa), _inverse(pb)
    ways = []
    for xy, z in itertools.product((ma, mb), repeat=2):
        way = xy.copy()
        way[2, 3] = z[2, 3]
        if not any(np.allclose(way, w, atol=1e-9) for w in ways):
            ways.append(way)
    return ways, mb, "model", ""


def _inverse(m4: np.ndarray) -> np.ndarray:
    m = np.asarray(m4, dtype=np.float64)
    out = np.eye(4)
    out[:3, :3] = m[:3, :3].T
    out[:3, 3] = -m[:3, :3].T @ m[:3, 3]
    return out


def _moved(pts: np.ndarray, m4: np.ndarray) -> np.ndarray:
    """(n, 3) points moved by a rigid 4x4 turning about z only."""
    out = np.asarray(pts, dtype=np.float64).copy()
    if len(out):
        out[:, :2] = out[:, :2] @ m4[:2, :2].T + m4[:2, 3]
        out[:, 2] = out[:, 2] + m4[2, 3]
    return out


@dataclass(frozen=True)
class LayerInfo:
    """Per-layer facts of one toolpath, lowest layer first (see the module docstring)."""

    z: np.ndarray  # top of the layer (nozzle height; model frame when moved, a raft taken off)
    h: np.ndarray  # layer height
    volume: np.ndarray  # extruded mm3 (object features)
    solid: np.ndarray  # solid fill mm3 (solid infill, top, bottom)
    sparse: np.ndarray  # sparse infill mm3
    walls: np.ndarray  # walls mm3
    line: np.ndarray  # section of a line of infill mm2 (of an outer wall, where there is no infill)
    wall_len: np.ndarray  # outer-wall length mm
    wall_box: np.ndarray  # (n, 4) xmin ymin xmax ymax of the outer walls (nan without walls)
    rim_len: np.ndarray  # outer-wall length with the stretches printed as overhang
    ids: np.ndarray  # layer numbers of the toolpath
    group: np.ndarray  # the layer of each number (several objects printed one after the other share heights)

    def __len__(self) -> int:
        return len(self.z)

    @property
    def low(self) -> np.ndarray:
        """Bottom of each layer."""
        return self.z - self.h

    @property
    def rest(self) -> np.ndarray:
        """Bridges, gap filling and ironing mm3."""
        return self.volume - self.solid - self.sparse - self.walls

    def of(self, numbers: np.ndarray) -> np.ndarray:
        """The layer of each toolpath layer number (-1: it prints nothing of the object)."""
        if not len(self.ids):
            return np.full(len(numbers), -1, dtype=np.int64)
        k = np.minimum(np.searchsorted(self.ids, numbers), len(self.ids) - 1)
        return np.where(self.ids[k] == numbers, self.group[k], -1)


def layer_info(tp: ToolpathModel, xform: np.ndarray | None = None) -> LayerInfo:
    """Per-layer volumes, solid fill and outer-wall signature of a toolpath; xform (plate -> model, turning about
    z only) moves heights and wall boxes into the model frame."""
    b = beads_of(tp)
    b = b.subset(b.layer >= 0)
    base = stands_at(tp, b)
    if xform is not None:
        b = b.transformed(xform)
    ids, inv = np.unique(b.layer, return_inverse=True)
    rows = np.split(np.argsort(inv, kind="stable"), np.cumsum(np.bincount(inv))[:-1]) if len(ids) else []
    tops = np.array([float(np.median(b.z[r])) for r in rows])
    heights = np.array([layer_height(b.h[r], b.feature[r]) or 0.2 for r in rows])
    by_z = np.argsort(tops, kind="stable")
    group = np.zeros(len(ids), dtype=np.int64)
    if len(ids):
        group[by_z] = np.concatenate([[0], np.cumsum(np.diff(tops[by_z]) > SAME_Z_MM)])
    n = int(group.max()) + 1 if len(ids) else 0
    z, h = np.zeros(n), np.zeros(n)
    z[group], h[group] = tops - base, heights
    g = group[inv]
    outer = b.features(["outer_wall"])
    ends = np.vstack([b.p0[outer], b.p1[outer]])
    lo, hi = np.full((n, 2), np.inf), np.full((n, 2), -np.inf)
    np.minimum.at(lo, np.tile(g[outer], 2), ends)
    np.maximum.at(hi, np.tile(g[outer], 2), ends)
    box = np.hstack([lo, hi])
    box[~np.isfinite(box)] = np.nan

    def total(values: np.ndarray, *names: str) -> np.ndarray:
        mask = b.features(names) if names else np.ones(len(b), dtype=bool)
        return np.bincount(g[mask], weights=values[mask], minlength=n)

    def section(name: str) -> np.ndarray:
        return total(b.e, name) / np.maximum(total(b.length, name), 1e-9)

    sparse = total(b.e, "sparse_infill")
    return LayerInfo(
        z=z,
        h=h,
        volume=total(b.e),
        solid=total(b.e, *SOLID_FEATURES),
        sparse=sparse,
        walls=total(b.e, "outer_wall", "inner_wall", "overhang_wall"),
        line=np.where(sparse > 0, section("sparse_infill"), section("outer_wall")),
        wall_len=total(b.length, "outer_wall"),
        wall_box=box,
        rim_len=total(b.length, "outer_wall", "overhang_wall"),
        ids=ids.astype(np.int64),
        group=group,
    )


def density_of(tp: ToolpathModel) -> float | None:
    """filament_density (g/cm3) named in the file's settings, else None."""
    settings = tp.header.get("settings") or {}
    for key in ("filament_density", "material_density"):
        text = settings.get(key) if isinstance(settings, dict) else None
        if text:
            try:
                d = float(str(text).split(",")[0].split(";")[0])
                if d > 0:
                    return d
            except ValueError:
                continue
    return None


@dataclass
class Comparison:
    """What compare returns (see the module docstring)."""

    time_a_s: float
    time_b_s: float
    time_delta_pct: float
    travel_delta_m: float
    filament_delta_g: float
    density_g_cm3: float
    density_assumed: bool
    retractions_delta: int
    layer_mm: tuple[float, float]  # the usual layer height of a and of b
    layers_a: int
    layers_b: int
    layers_compared: int  # layers of b at heights a prints too
    judged_layers: int  # unchanged layers of b: their plastic was compared
    outlines_changed: int  # compared layers of b with other outer walls
    layers_missing: int
    missing: list[dict[str, Any]]  # z_mm (low, high), layers, at (x, y), printed: b lays plastic but no outer wall
    layers_added: int  # layers of b at heights a does not print
    settings_changed: list[str] | None  # of walls and infill: with any, a short layer is a doubt (None: none named)
    solid_fill_short_layers: int
    short: list[dict[str, Any]]  # z_mm, delta_mm3, what lacks most, at (x, y) (compared frame)
    seams_moved: int
    moved: np.ndarray  # (n, 3) moved seams of b (compared frame)
    moved_plate: np.ndarray  # (n, 3) the same seams in b's plate frame
    features: list[list[Any]]  # feature, delta_mm3, delta_pct
    per_layer: list[list[Any]]  # z_mm a_mm3 b_mm3 solid_a_mm3 solid_b_mm3 unchanged seams_moved state
    frame: str = "model"  # model | plate: where layers and seams were compared
    plate_why: str = ""  # why the plate frame was used


def compare(a: ToolpathModel, b: ToolpathModel, material: Callable[[float], bool] | None = None) -> Comparison:
    """Compare toolpath b with toolpath a (see the module docstring). material: whether the model of b has a section
    at a height above its lowest point; without it every height that a prints and b does not is missing."""
    sa, sb = toolpath_stats(a), toolpath_stats(b)
    da, db = density_of(a), density_of(b)
    density = db or da or DENSITY_G_CM3
    time_delta = (sb.time_s - sa.time_s) / sa.time_s * 100.0 if sa.time_s > 0 else 0.0
    ways, xb, frame, why = compare_frame(a, b)
    lb = layer_info(b, xb)
    laid = [layer_info(a, w) for w in ways]
    usual = tuple(float(np.median(x.h)) if len(x) else 0.0 for x in (laid[0], lb))
    shells = [max(_shell_layers(tp, side, h) for tp, h in ((a, usual[0]), (b, usual[1]))) for side in ("top", "bottom")]
    changed = _settings_changed(a, b)
    found = [_expected_solid(la, lb, *shells) for la in laid]
    alone = [(_only_in(la, lb), _only_in(lb, la)) for la in laid]
    # a's own placement (the first way) unless the layers agree better in another one: more of them can be judged, or
    # fewer are printed by only one of the two
    agree = [int(np.isfinite(f.solid).sum()) - sum(map(len, (*x, *y))) for f, (x, y) in zip(found, alone)]
    best = agree.index(max(agree))
    la, xa, like, (gone, new) = laid[best], ways[best], found[best], alone[best]
    judged = np.isfinite(like.solid)
    here = np.allclose(xa[:2], xb[:2], atol=1e-3)
    at_place = here and not changed and np.allclose(_extent(la), _extent(lb), atol=WALL_BOX_MM)
    arcs = a.header.get("arcs") or b.header.get("arcs")
    beside = WALL_APART_MM if not here else ARC_BESIDE_MM if arcs else WALL_BESIDE_MM
    on_a = _same_lines(a, b, la, lb, like.pair, xa, xb, beside)
    same_part = cache(lambda: not gone and bool(like.same.all()) and all(on_a(k) for k in range(len(lb))))
    short: list[dict[str, Any]] = []
    for j in np.nonzero(judged)[0]:
        if like.pair[j] >= 0:
            what, less = _lost(la, like.pair[j], lb, j, at_place, bool(changed), same_part)
            if less > 0.0 and not all(on_a(k) for k in range(max(0, j - like.down), min(len(lb), j + like.up + 1))):
                judged[j], less = False, 0.0
        else:
            what, less = "solid infill", float(like.solid[j] - lb.solid[j])
            less = less if less > like.slack[j] else 0.0
        if less > 0.0:
            x, y = _centre(lb, j)
            short.append({"z_mm": float(lb.z[j]), "delta_mm3": -less, "what": what, "x_mm": x, "y_mm": y})
    named = any(name not in ("travel", "other") for name in sb.features)  # else nobody knows which lines are walls
    missing = _missing(la, lb, gone, named, None if material is None else lambda z: material(z - float(xb[2, 3])))
    added = np.zeros(len(lb), dtype=bool)
    added[[j for run in new for j in run]] = True
    moved, moved_plate, moved_on = _moved_seams(a, b, la, lb, xa, xb)
    vol_a, solid_a = _at_heights(la, lb, la.volume), _at_heights(la, lb, la.solid)
    state = np.where(judged, "judged", np.where(added, "added", "changed"))
    per_layer: list[list[Any]] = [
        [float(lb.z[j]), float(vol_a[j]), float(lb.volume[j]), float(solid_a[j]), float(lb.solid[j])]
        + [float(judged[j]), float(moved_on[j]), str(state[j])]
        for j in range(len(lb))
    ]
    per_layer += [
        [float(la.z[i]), float(la.volume[i]), 0.0, float(la.solid[i]), 0.0, 0.0, 0.0, "not printed"]
        for run in gone
        for i in run
    ]
    per_layer.sort(key=lambda row: row[0])
    feats: list[list[Any]] = []
    for name in FEATURES:
        if name == "travel":
            continue
        va = sa.features.get(name, {}).get("extruded_mm3", 0.0)
        vb = sb.features.get(name, {}).get("extruded_mm3", 0.0)
        if va == 0.0 and vb == 0.0:
            continue
        pct = (vb - va) / va * 100.0 if va > 0 else None
        feats.append([name, vb - va, pct])
    return Comparison(
        time_a_s=sa.time_s,
        time_b_s=sb.time_s,
        time_delta_pct=time_delta,
        travel_delta_m=sb.travel_m - sa.travel_m,
        filament_delta_g=(sb.extruded_mm3 - sa.extruded_mm3) * density / 1000.0,
        density_g_cm3=density,
        density_assumed=db is None and da is None,
        retractions_delta=sb.retractions - sa.retractions,
        layer_mm=(usual[0], usual[1]),
        layers_a=len(la),
        layers_b=len(lb),
        layers_compared=int((~added).sum()),
        judged_layers=int(judged.sum()),
        outlines_changed=int((~like.same & ~added).sum()),
        layers_missing=sum(m["layers"] for m in missing),
        missing=missing,
        layers_added=int(added.sum()),
        settings_changed=changed,
        solid_fill_short_layers=len(short),
        short=short,
        seams_moved=len(moved),
        moved=moved,
        moved_plate=moved_plate,
        features=feats,
        per_layer=per_layer,
        frame=frame,
        plate_why=why,
    )


# settings that decide how much plastic a layer holds, by the words in their names (OrcaSlicer, PrusaSlicer)
_AMOUNT = re.compile(
    "wall|perimeter|fill|shell|solid|surface|bridg|overhang|width|flow|multiplier|density|layer_height|print_height"
    "|compensation|nozzle_dia|raft_layers|resolution|closing|slicing|precise|arc_fit|fuzzy|spiral|ironing|polyhole"
    "|feature_size|length_factor|gyroid|lattice|lightning|zaa_|seam_gap|seam_slope"
)
_NO_AMOUNT = re.compile(
    "speed|slow|accel|jerk|(^|_)fan|support|brim|tower|flush|retract|pressure|cross|_id$|extruder$|filament_density"
    "|^m(ax|in)_layer|small_perimeter|bridge_length"
)


def _settings_changed(a: ToolpathModel, b: ToolpathModel) -> list[str] | None:
    """The settings of walls and infill that the two files give differently, or only one of them gives. None when neither
    file names any (other slicers write none, or in another form): then nobody knows."""
    sa, sb = ((tp.header.get("settings") or {}) for tp in (a, b))
    names = [k for k in dict.fromkeys([*sa, *sb]) if _AMOUNT.search(k) and not _NO_AMOUNT.search(k)]
    return [k for k in names if sa.get(k) != sb.get(k)] if names else None


def _extent(info: LayerInfo) -> np.ndarray:
    """The box around all outer walls (zeros without any)."""
    box = info.wall_box[np.isfinite(info.wall_box).all(axis=1)]
    return np.concatenate([box[:, :2].min(axis=0), box[:, 2:].max(axis=0)]) if len(box) else np.zeros(4)


def _lost(
    la: LayerInfo, i: int, lb: LayerInfo, j: int, at_place: bool, changed: bool, same_part: Callable[[], bool]
) -> tuple[str, float]:
    """What layer j of b lacks of the same layer i of a: the lines that lack most and the plastic in all (mm3; 0:
    nothing). See the module docstring. at_place: both prints lie at the same place, and so does their infill; changed: a
    file asks for other walls or infill; same_part: whether no outline of the part changed (slow, so asked only when it
    decides)."""
    less, most = {}, {}
    for kind, name in {"walls": "walls", "solid infill": "solid", "bridges": "rest", "infill": "sparse"}.items():
        had = float(getattr(la, name)[i])
        less[kind] = had - float(getattr(lb, name)[j])
        most[kind] = SHORT_ABS_MM3 + SHORT_REL * had
    if not (at_place and less["infill"] > most["infill"] and same_part()):
        most["infill"] = SHORT_ABS_MM3 + SPARSE_REL * float(la.sparse[i])
    if at_place:
        lost = {kind: amount for kind, amount in less.items() if amount > most[kind]}
    else:
        walls = less["walls"] > SHORT_ABS_MM3 + WALLS_REL * float(la.walls[i])
        lost = {"walls": less["walls"]} if walls else {}
        inside = ["solid infill", "bridges"] + ([] if changed else ["infill"])
        a_line = float(la.rim_len[i]) * max(float(la.line[i]), float(lb.line[j]))
        if (total := sum(less[kind] for kind in inside)) > sum(most[kind] for kind in inside) + a_line:
            lost[max(inside, key=lambda kind: less[kind])] = total
    whole, amount = float(la.volume[i] - lb.volume[j]), sum(lost.values())
    if not lost or whole < amount / 2.0:  # lines of another kind took their place
        return "", 0.0
    return max(lost, key=lambda kind: lost[kind]), min(amount, whole)


def _same_lines(
    a: ToolpathModel,
    b: ToolpathModel,
    la: LayerInfo,
    lb: LayerInfo,
    pair: np.ndarray,
    xa: np.ndarray,
    xb: np.ndarray,
    beside: float,
) -> Callable[[int], bool]:
    """Whether the outer walls of a layer of b lie on those of the same layer of a, wherever their seams are (True for a
    layer that a does not have). beside: how far sideways of a line the next one may lie. The lines are only looked at
    when it is asked."""
    import shapely

    @cache
    def walls(first: bool) -> tuple[Beads, np.ndarray]:
        """The outer walls, layer after layer, and where each layer begins."""
        tp, info, way = (a, la, xa) if first else (b, lb, xb)
        lines = beads_of(tp).transformed(way)
        lines = lines.subset(lines.features(["outer_wall"]))
        layer = info.of(lines.layer)
        order = np.argsort(layer, kind="stable")
        return lines.subset(order), np.searchsorted(layer[order], np.arange(len(info) + 1))

    @cache
    def same(j: int) -> bool:
        if pair[j] < 0:
            return True
        one, other = (
            lines.subset(slice(*begin[k : k + 2])) for (lines, begin), k in ((walls(True), pair[j]), (walls(False), j))
        )
        for these, those in ((one, other), (other, one)):
            tree = shapely.STRtree(shapely.linestrings(np.stack([those.p0, those.p1], axis=1)))
            i, k = tree.query(shapely.points(these.mid), predicate="dwithin", distance=WALL_APART_MM)
            along, to = those.p1[k] - those.p0[k], these.mid[i] - those.p0[k]
            off = np.abs(along[:, 0] * to[:, 1] - along[:, 1] * to[:, 0]) / np.maximum(those.length[k], 1e-9)
            if len(np.unique(i[off <= beside])) < len(these):
                return False
        return True

    return same


def _moved_seams(
    a: ToolpathModel, b: ToolpathModel, la: LayerInfo, lb: LayerInfo, xa: np.ndarray, xb: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The seams of b over SEAM_MOVED_MM from every seam of a on the nearest layer (within half a layer height), in
    the compared frame and on b's plate, and their number per layer of b."""
    count = np.zeros(len(lb), dtype=np.int64)
    if not len(la) or not len(lb):
        return np.zeros((0, 3)), np.zeros((0, 3)), count
    pa, on_a, _ = seam_points(a)
    plate, on_b, _ = seam_points(b)
    pa, pb = _moved(pa, xa), _moved(plate, xb)
    on_a, on_b = la.of(on_a), lb.of(on_b)
    far = np.zeros(len(pb), dtype=bool)
    ia, ib = _match_layers(la.z, lb.z, tol=0.5 * min(float(np.median(la.h)), float(np.median(lb.h))) - 1e-6)
    for i, j in zip(ia, ib):
        here = np.nonzero(on_b == j)[0]
        there = pa[on_a == i][:, :2]
        if not len(here):
            continue
        d = np.full(len(here), np.inf)
        if len(there):
            d = np.min(np.linalg.norm(pb[here, None, :2] - there[None, :, :], axis=2), axis=1)
        far[here] = d > SEAM_MOVED_MM
        count[j] = int(far[here].sum())
    return pb[far], plate[far], count


def _match_layers(za: np.ndarray, zb: np.ndarray, tol: float = 1e-3) -> tuple[list[int], list[int]]:
    """Index pairs of layers with the same print height: for every layer of b the nearest of a within tol."""
    ia: list[int] = []
    ib: list[int] = []
    if len(za) == 0 or len(zb) == 0:
        return ia, ib
    order = np.argsort(za)
    zs = za[order]
    for j, z in enumerate(zb):
        k = int(np.searchsorted(zs, z))
        best = None
        for cand in (k - 1, k):
            if 0 <= cand < len(zs) and abs(zs[cand] - z) <= tol and (best is None or abs(zs[cand] - z) < best[0]):
                best = (abs(zs[cand] - z), cand)
        if best is not None:
            ia.append(int(order[best[1]]))
            ib.append(j)
    return ia, ib


def _pairs(la: LayerInfo, lb: LayerInfo) -> tuple[np.ndarray, np.ndarray]:
    """For every layer of b the same layer of a (top and height agree; -1: none), and whether it has the same outer
    walls."""
    if not len(la) or not len(lb):
        return np.full(len(lb), -1, dtype=np.int64), np.zeros(len(lb), dtype=bool)
    above = np.clip(np.searchsorted(la.z, lb.z), 0, len(la) - 1)
    below = np.maximum(above - 1, 0)
    near = np.where(np.abs(la.z[below] - lb.z) <= np.abs(la.z[above] - lb.z), below, above)
    twin = (np.abs(la.z[near] - lb.z) <= SAME_Z_MM) & (np.abs(la.h[near] - lb.h) <= SAME_Z_MM)
    return np.where(twin, near, -1), twin & _same_walls(la, near, lb, np.arange(len(lb)))


def _same_walls(la: LayerInfo, i: np.ndarray, lb: LayerInfo, j: Any) -> np.ndarray:
    """Whether layers have the same model section, judged from their outer walls (without any: from the volume)."""
    a_len, b_len = la.wall_len[i], lb.wall_len[j]
    both = (a_len > 0) & (b_len > 0) & (np.abs(a_len - b_len) <= WALL_LEN_REL * a_len)
    both &= np.all(np.abs(la.wall_box[i] - lb.wall_box[j]) <= WALL_BOX_MM, axis=1)
    volume = la.volume[i]
    none = (a_len <= 0) & (b_len <= 0) & (np.abs(volume - lb.volume[j]) <= 1e-9 + 1e-6 * volume)
    return both | none


def _shell_layers(tp: ToolpathModel, side: str, h_mm: float) -> int:
    """How many layers on one side (top: above, bottom: below) of a layer decide whether a slicer fills it solid: the
    file's shell layers, or as many as its shell thickness takes, else SHELL_LAYERS; and one more, because the layer
    next to the last solid one often gets some solid lines too."""
    layers = shell_layers(tp, side, h_mm)
    return (SHELL_LAYERS if layers is None else layers) + 1


class _Like(NamedTuple):
    """What a says about each layer of b."""

    solid: np.ndarray  # the solid fill (mm3) that a lays at its height, nan where that says nothing about b
    slack: np.ndarray  # how much less b may lay
    same: np.ndarray  # whether a has the same outer walls at its height
    pair: np.ndarray  # the same layer of a (-1: none)
    up: int  # so many layers above and below must be unchanged too
    down: int


def _expected_solid(la: LayerInfo, lb: LayerInfo, top: int, bottom: int) -> _Like:
    """What a says about the layers of b. top and bottom: see _shell_layers. Where everything is solid, only the next
    layer counts (it decides about top and bottom surfaces)."""
    n = len(lb)
    expected, slack = np.full(n, np.nan), np.zeros(n)
    pair, same = _pairs(la, lb)
    all_solid = all((x.solid > 0).all() and not x.sparse.any() for x in (la, lb))
    up, down = (1, 1) if all_solid else (top, bottom)
    if not n or not len(la):
        return _Like(expected, slack, same, pair, up, down)
    # layers that both slices have: the next ones must be the same in both, or missing in both
    known = same.copy()
    index = np.arange(n)
    for d in (*range(1, up + 1), *range(-down, 0)):
        jb, ia = index + d, pair + d
        in_a, in_b = (ia >= 0) & (ia < len(la)), (jb >= 0) & (jb < n)
        twin = in_a & in_b
        twin[twin] = (pair[jb[twin]] == ia[twin]) & same[jb[twin]]
        known &= twin | (~in_a & ~in_b)
    expected[known] = la.solid[pair[known]] / la.h[pair[known]] * lb.h[known]
    slack[known] = SHORT_ABS_MM3 + SHORT_REL * expected[known]
    # other heights: amounts per mm, where one outline goes all the way through
    for j in np.nonzero(pair < 0)[0]:
        part = _overlap(la, lb, j)
        same[j] = part.sum() >= 0.5 * lb.h[j] and bool(_same_walls(la, np.nonzero(part > SAME_Z_MM)[0], lb, j).all())
        if not same[j]:
            continue
        h = max(float(la.h.max()), float(lb.h[j]))
        low, high = float(lb.low[j]), float(lb.z[j])
        if not all_solid:
            low, high = low - bottom * h, high + top * h
            if low < max(la.low[0], lb.low[0]) - SAME_Z_MM or high > min(la.z[-1], lb.z[-1]) + SAME_Z_MM:
                continue
        near_a, near_b = (np.nonzero((x.low < high - SAME_Z_MM) & (x.z > low + SAME_Z_MM))[0] for x in (la, lb))
        if not (_same_walls(la, near_a, lb, j).all() and _same_walls(lb, near_b, lb, j).all()):
            continue
        share = part / part.sum()
        expected[j] = float((la.solid / la.h * share).sum() * lb.h[j])
        walls = abs(float((la.h * share).sum() - lb.h[j])) * float(lb.wall_len[j]) * float(lb.h[j])
        slack[j] = SHORT_ABS_MM3 + SHORT_REL_PER_MM * expected[j] + walls
    return _Like(expected, slack, same, pair, up, down)


def _overlap(la: LayerInfo, lb: LayerInfo, j: int) -> np.ndarray:
    """How many mm of layer j of b lie in each layer of a."""
    return np.clip(np.minimum(la.z, lb.z[j]) - np.maximum(la.low, lb.low[j]), 0.0, None)


def _at_heights(la: LayerInfo, lb: LayerInfo, values: np.ndarray) -> np.ndarray:
    """What a lays (values per layer of a) in the height of every layer of b."""
    if not len(la):
        return np.zeros(len(lb))
    return np.array([float((values / la.h * _overlap(la, lb, j)).sum()) for j in range(len(lb))])


def _only_in(x: LayerInfo, y: LayerInfo) -> list[np.ndarray]:
    """Runs of layers of x at heights that y does not print. Where the material of x ends, y may end up to half a
    layer of each earlier: slicers print a layer when its middle lies in the part. Not so where both print the same
    layers up to there, or stand on the bed: then every layer of x beside them counts."""
    if not len(x):
        return []
    if not len(y):
        return [np.arange(len(x))]
    cuts = np.nonzero(x.low[1:] - x.z[:-1] > SAME_Z_MM)[0] + 1
    solid = [(float(x.low[r[0]]), float(x.z[r[-1]])) for r in np.split(np.arange(len(x)), cuts)]
    twin = _pairs(x, y)[0] >= 0  # layers of y that x prints too
    empty = [(-np.inf, float(y.low[0]), 0, True)]
    empty += [(float(y.z[k]), float(y.low[k + 1]), k + 1, twin[k] and twin[k + 1]) for k in range(len(y) - 1)]
    empty += [(float(y.z[-1]), np.inf, len(y) - 1, twin[-1])]
    middle = x.z - x.h / 2.0
    out = []
    for low, high, k, flush in empty:
        for start, end in solid:
            z0, z1 = max(low, start), min(high, end)
            if z1 - z0 <= SAME_Z_MM:
                continue
            inside = np.nonzero((middle > z0) & (middle < z1))[0]
            if not len(inside):
                inside = np.array([int(np.argmin(np.abs(middle - (z0 + z1) / 2.0)))])
            if flush:
                least = float(x.h[inside].min()) / 2.0
            elif start <= low and end >= high:
                least = y.h[k] / 2.0
            else:
                least = (float(np.median(x.h[inside])) + y.h[k]) / 2.0
            if z1 - z0 >= least - SAME_Z_MM:
                out.append(inside)
    return out


def _missing(
    la: LayerInfo, lb: LayerInfo, gone: list[np.ndarray], named: bool, material: Callable[[float], bool] | None
) -> list[dict[str, Any]]:
    """The places where b lacks layers of a: runs of layers that b does not print (gone) although its model has
    material there, and those that it prints without any outer wall (when b names its features)."""
    runs = [(run, False) for run in gone]
    bare = [_overlap(la, lb, j) > 0.5 * lb.h[j] for j in np.nonzero(lb.rim_len <= 0)[0]] if named else []
    lost = np.nonzero(np.any(bare, axis=0) & (la.rim_len > 0))[0] if bare else np.zeros(0, dtype=np.int64)
    if len(lost):
        runs += [(run, True) for run in np.split(lost, np.nonzero(np.diff(lost) > 1)[0] + 1)]
    out = []
    for run, printed in runs:
        if material is not None:
            run = np.array([i for i in run if material(float(la.z[i] - la.h[i] / 2.0))], dtype=np.int64)
        if not len(run) or la.volume[run].sum() < DOT_MM3:
            continue
        x, y = _centre(la, run[len(run) // 2])
        z = (float(la.low[run[0]]), float(la.z[run[-1]]))
        out.append({"z_mm": z, "layers": len(run), "x_mm": x, "y_mm": y, "printed": printed})
    return sorted(out, key=lambda m: m["z_mm"])


def _centre(info: LayerInfo, k: int) -> tuple[float, float]:
    """The middle of a layer's outer walls (0, 0 without walls)."""
    box = info.wall_box[k]
    return (float((box[0] + box[2]) / 2), float((box[1] + box[3]) / 2)) if np.isfinite(box).all() else (0.0, 0.0)
