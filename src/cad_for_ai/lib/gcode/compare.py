"""Toolpath statistics and slice-to-slice comparison (section 8.13).

Statistics: time (the slicer's estimate from the file when there is one, else the feed-rate time), travel length,
retractions (a block of consecutive retracting rows, E-only or wipe, is one; plus G10), z hops (a non-printing rise
whose next height change is a fall before any extrusion), layers and per-feature volume, length and feed-rate time.

Comparison of toolpath a (before) with b (after): time, travel, filament mass, retractions and per-feature volumes;
per layer the solid fill (solid infill, top and bottom) on layers whose model section is unchanged, judged from the
outer walls (same total length within 0.5 % and the same bounding box within 0.05 mm), where b short by more than
0.02 mm3 + 0.5 % of a is a short layer; seams (outer-wall loop starts) of b farther than 1 mm from every seam of a
on the same layer have moved. Layers and seams are compared in the model frame: each toolpath is moved back by its
own recorded plate transform, so a slice placed or centred elsewhere on the plate compares as the same print
(layers pair by model height, nearest within half a layer). Without both transforms (or with placements that tilt
the model) they are compared on the plate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import register_finding
from cad_for_ai.kernel.toolpath import FEATURES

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
    "GCODE_SOLID_FILL_SHORT", unit="mm3", doc="an unchanged layer lays less solid fill than the last slice (mm3)"
)

SEAM_MOVED_MM = 1.0  # a seam farther than this from every seam of the other slice has moved
SOLID_FEATURES = ("solid_infill", "top", "bottom")
SHORT_ABS_MM3 = 0.02
SHORT_REL = 0.005
WALL_LEN_REL = 0.005
WALL_BOX_MM = 0.05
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


def compare_frame(a: ToolpathModel, b: ToolpathModel) -> tuple[np.ndarray, np.ndarray, str, str]:
    """The plate -> model transforms (4x4) that bring a and b into one frame, its name ("model" or "plate") and
    why the plate was used ("" when the model frame is)."""
    from cad_for_ai.lib.gcode.beads import turns_about_z_only

    eye = np.eye(4)
    pa, pb = a.plate_transform, b.plate_transform
    if pa is None or pb is None:
        which = "a and b have" if pa is None and pb is None else ("a has" if pa is None else "b has")
        return eye, eye, "plate", f"{which} no recorded plate transform"
    if not (turns_about_z_only(pa) and turns_about_z_only(pb)):
        if np.allclose(pa, pb, atol=1e-9):
            return eye, eye, "plate", ""
        return eye, eye, "plate", "a recorded placement tilts the model"
    return _inverse(pa), _inverse(pb), "model", ""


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
    """Per-layer facts of one toolpath, by print height."""

    z: np.ndarray  # print height (median nozzle z of the layer's extrusions; model frame when moved)
    h: np.ndarray  # layer height (median)
    layer: np.ndarray  # layer index
    volume: np.ndarray  # extruded mm3 (object features)
    solid: np.ndarray  # solid fill mm3 (solid infill, top, bottom)
    wall_len: np.ndarray  # outer-wall length mm
    wall_box: np.ndarray  # (n, 4) xmin ymin xmax ymax of the outer walls (nan without walls)


def layer_info(tp: ToolpathModel, xform: np.ndarray | None = None) -> LayerInfo:
    """Per-layer volumes, solid fill and outer-wall signature of a toolpath; xform (plate -> model, turning about
    z only) moves heights and wall boxes into the model frame."""
    from cad_for_ai.lib.gcode.beads import object_mask

    c = tp.cols
    kind = np.asarray(c["kind"])
    layer = np.asarray(c["layer"])
    feat = np.asarray(c["feature"])
    e = np.asarray(c["e_mm3"], dtype=np.float64) if "e_mm3" in c else np.zeros(len(kind))
    obj = object_mask(tp)
    ext = (kind == 1) & (layer >= 0)
    ids = np.unique(layer[ext])
    z1 = np.asarray(c["z1_mm"], dtype=np.float64)
    length = np.hypot(np.asarray(c["x1_mm"]) - np.asarray(c["x0_mm"]), np.asarray(c["y1_mm"]) - np.asarray(c["y0_mm"]))
    solid_ids = [FEATURES.index(f) for f in SOLID_FEATURES]
    outer = feat == FEATURES.index("outer_wall")
    hcol = np.asarray(c["height_mm"], dtype=np.float64) if "height_mm" in c else np.zeros(len(kind))
    m = np.eye(4) if xform is None else np.asarray(xform, dtype=np.float64)
    zs, hs, vol, solid, wl, wb = [], [], [], [], [], []
    order = np.argsort(layer, kind="stable")
    sorted_layers = layer[order]
    for k in ids:
        lo, hi = np.searchsorted(sorted_layers, [k, k + 1])
        rows = order[lo:hi]
        ek = rows[ext[rows]]
        zs.append(float(np.median(z1[ek])) + float(m[2, 3]))
        hs.append(float(np.median(hcol[ek])))
        vol.append(float(e[rows][obj[rows]].sum()))
        solid.append(float(e[ek][np.isin(feat[ek], solid_ids)].sum()))
        wk = ek[outer[ek]]
        wl.append(float(length[wk].sum()))
        if len(wk):
            xs = np.concatenate([np.asarray(c["x0_mm"])[wk], np.asarray(c["x1_mm"])[wk]])
            ys = np.concatenate([np.asarray(c["y0_mm"])[wk], np.asarray(c["y1_mm"])[wk]])
            pts = np.column_stack([xs, ys]) @ m[:2, :2].T + m[:2, 3]
            wb.append([pts[:, 0].min(), pts[:, 1].min(), pts[:, 0].max(), pts[:, 1].max()])
        else:
            wb.append([np.nan] * 4)
    return LayerInfo(
        z=np.asarray(zs),
        h=np.asarray(hs),
        layer=ids.astype(np.int64),
        volume=np.asarray(vol),
        solid=np.asarray(solid),
        wall_len=np.asarray(wl),
        wall_box=np.asarray(wb, dtype=np.float64).reshape(-1, 4),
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
    layers_compared: int
    unchanged_layers: int
    solid_fill_short_layers: int
    short: list[dict[str, float]]  # z_mm, delta_mm3, at (x, y) (compared frame)
    seams_moved: int
    moved: np.ndarray  # (n, 3) moved seams of b (compared frame)
    moved_plate: np.ndarray  # (n, 3) the same seams in b's plate frame
    features: list[list[Any]]  # feature, delta_mm3, delta_pct
    per_layer: list[list[float]]  # z_mm a_mm3 b_mm3 solid_a_mm3 solid_b_mm3 unchanged seams_moved
    frame: str = "model"  # model | plate: where layers and seams were compared
    plate_why: str = ""  # why the plate frame was used


def compare(a: ToolpathModel, b: ToolpathModel) -> Comparison:
    """Compare toolpath b with toolpath a (see the module docstring)."""
    sa, sb = toolpath_stats(a), toolpath_stats(b)
    da, db = density_of(a), density_of(b)
    density = db or da or DENSITY_G_CM3
    time_delta = (sb.time_s - sa.time_s) / sa.time_s * 100.0 if sa.time_s > 0 else 0.0
    xa, xb, frame, why = compare_frame(a, b)
    la, lb = layer_info(a, xa), layer_info(b, xb)
    hs = [float(np.median(x.h[x.h > 0])) for x in (la, lb) if np.any(x.h > 0)]
    ia, ib = _match_layers(la.z, lb.z, tol=0.5 * min(hs) - 1e-6 if hs else 1e-3)
    seams_a, lay_a, _ = seam_points(a)
    seams_b_plate, lay_b, _ = seam_points(b)
    seams_a = _moved(seams_a, xa)
    seams_b = _moved(seams_b_plate, xb)
    unchanged = 0
    short: list[dict[str, float]] = []
    per_layer: list[list[float]] = []
    moved_pts: list[np.ndarray] = []
    moved_plate: list[np.ndarray] = []
    for i, j in zip(ia, ib):
        same = _same_walls(la, i, lb, j)
        unchanged += int(same)
        delta = float(lb.solid[j] - la.solid[i])
        if same and delta < -(SHORT_ABS_MM3 + SHORT_REL * la.solid[i]):
            box = lb.wall_box[j]
            at = [float((box[0] + box[2]) / 2), float((box[1] + box[3]) / 2)] if np.isfinite(box).all() else [0, 0]
            short.append({"z_mm": float(lb.z[j]), "delta_mm3": delta, "x_mm": at[0], "y_mm": at[1]})
        ka, kb = int(la.layer[i]), int(lb.layer[j])
        pa = seams_a[lay_a == ka][:, :2]
        pb = seams_b[lay_b == kb]
        pb_plate = seams_b_plate[lay_b == kb]
        nmoved = 0
        if len(pb):
            if len(pa):
                d = np.min(np.hypot(pb[:, None, 0] - pa[None, :, 0], pb[:, None, 1] - pa[None, :, 1]), axis=1)
            else:
                d = np.full(len(pb), np.inf)
            far = d > SEAM_MOVED_MM
            nmoved = int(far.sum())
            if nmoved:
                moved_pts.append(pb[far])
                moved_plate.append(pb_plate[far])
        per_layer.append(
            [float(lb.z[j]), float(la.volume[i]), float(lb.volume[j]), float(la.solid[i]), float(lb.solid[j])]
            + [1.0 if same else 0.0, float(nmoved)]
        )
    moved = np.vstack(moved_pts) if moved_pts else np.zeros((0, 3))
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
        layers_compared=len(ia),
        unchanged_layers=unchanged,
        solid_fill_short_layers=len(short),
        short=short,
        seams_moved=len(moved),
        moved=moved,
        moved_plate=np.vstack(moved_plate) if moved_plate else np.zeros((0, 3)),
        features=feats,
        per_layer=per_layer,
        frame=frame,
        plate_why=why,
    )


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


def _same_walls(la: LayerInfo, i: int, lb: LayerInfo, j: int) -> bool:
    """Whether a layer's model section is unchanged, judged from its outer walls."""
    a_len, b_len = la.wall_len[i], lb.wall_len[j]
    if a_len <= 0 or b_len <= 0:
        return a_len <= 0 and b_len <= 0 and abs(la.volume[i] - lb.volume[j]) <= 1e-9 + 1e-6 * la.volume[i]
    if abs(a_len - b_len) > WALL_LEN_REL * a_len:
        return False
    box_a, box_b = la.wall_box[i], lb.wall_box[j]
    return bool(np.all(np.abs(box_a - box_b) <= WALL_BOX_MM))
