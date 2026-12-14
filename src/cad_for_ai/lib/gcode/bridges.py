"""Unsupported beads (section 8.13): stretches of bead laid over nothing.

Every bead above the first object layer, except sparse infill (it crosses open cells by design), ironing and
support, is sampled every 0.1 mm. The layer below is found by print height, not by layer number: the beads (any
extrusion, support included) whose nozzle height lies within half a layer of the layer's own height below it (none
there, as above a layer the toolpath skipped: nothing carries the layer). A sample is carried when such a bead
overlaps it by at least a quarter of its own width: its distance to that bead's centre line is at most
w_below / 2 + w / 4 (exact point-segment distances). Consecutive uncarried samples of one continuous path form a
stretch; stretches of at least MIN_STRETCH_MM count, anchored when the path is carried just before and just after
(a bridge), free otherwise (a cantilever: worse).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from cad_for_ai.core.errors import register_finding
from cad_for_ai.kernel.toolpath import FEATURES
from cad_for_ai.lib.gcode.beads import Beads, point_segment_distance, sample_points

__all__ = ["MIN_STRETCH_MM", "Stretch", "unsupported"]

register_finding("GCODE_UNSUPPORTED", unit="mm", doc="a stretch of bead laid over nothing (bridge or cantilever)")

MIN_STRETCH_MM = 1.0
STEP_MM = 0.1
_SKIP = ("sparse_infill", "ironing", "support", "skirt")


@dataclass(frozen=True)
class Stretch:
    """An unsupported stretch of one continuous path."""

    layer: int
    length_mm: float
    feature: str
    anchored: bool  # carried just before and just after
    at: tuple[float, float, float]  # middle of the stretch (bead mid-height)
    z_top_mm: float


def unsupported(tested: Beads, below_all: Beads, *, min_len: float = MIN_STRETCH_MM) -> list[Stretch]:
    """Unsupported stretches of the tested beads (object features) against every bead of the layer below."""
    from scipy.spatial import cKDTree

    out: list[Stretch] = []
    if len(tested) == 0:
        return out
    skip = np.isin(tested.feature, [FEATURES.index(f) for f in _SKIP])
    first = int(tested.layer.min())
    keep = np.nonzero(~skip)[0]
    t_order = keep[np.argsort(tested.layer[keep], kind="stable")]
    t_layers = tested.layer[t_order]
    b_order = np.argsort(below_all.z, kind="stable")
    b_z = below_all.z[b_order]
    for k in np.unique(t_layers):
        if int(k) == first:
            continue
        lo, hi = np.searchsorted(t_layers, [k, k + 1])
        cur = tested.subset(t_order[lo:hi])
        z_k = float(np.median(cur.z))
        h_k = float(np.median(cur.h)) if np.any(cur.h > 0) else 0.2
        blo, bhi = np.searchsorted(b_z, [z_k - 1.5 * h_k, z_k - 0.5 * h_k], side="left")
        under = below_all.subset(b_order[blo:bhi])
        pts, owner, seg = sample_points(cur.p0, cur.p1, STEP_MM)
        if len(pts) == 0:
            continue
        carried = np.zeros(len(pts), dtype=bool)
        if len(under):
            upts, uown, _ = sample_points(under.p0, under.p1, STEP_MM)
            tree = cKDTree(upts)
            kk = min(6, len(upts))
            _, nn = tree.query(pts, k=kk)
            nn = np.asarray(nn).reshape(len(pts), -1)
            limit_self = cur.w[owner] / 4.0
            for col in range(nn.shape[1]):
                bi = uown[nn[:, col]]
                d = point_segment_distance(pts, under.p0[bi], under.p1[bi])
                carried |= d <= under.w[bi] / 2.0 + limit_self
        out.extend(_stretches(cur, pts, owner, seg, carried, int(k), min_len))
    return out


def _stretches(
    cur: Beads, pts: np.ndarray, owner: np.ndarray, seg: np.ndarray, carried: np.ndarray, k: int, min_len: float
) -> list[Stretch]:
    """Blocks of consecutive uncarried samples of one run, at least min_len long."""
    run = cur.run[owner]
    unc = ~carried
    same_prev = np.concatenate([[False], run[1:] == run[:-1]])
    same_next = np.concatenate([run[1:] == run[:-1], [False]])
    prev_unc = np.concatenate([[False], unc[:-1]])
    next_unc = np.concatenate([unc[1:], [False]])
    starts = np.nonzero(unc & ~(prev_unc & same_prev))[0]
    ends = np.nonzero(unc & ~(next_unc & same_next))[0]
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    lengths = cum[ends + 1] - cum[starts]
    out: list[Stretch] = []
    for i, j, length in zip(starts.tolist(), ends.tolist(), lengths.tolist()):
        if length < min_len:
            continue
        before = bool(same_prev[i] and carried[i - 1])
        after = bool(same_next[j] and carried[j + 1])
        mid = (i + j) // 2
        bead = int(owner[mid])
        z_mid = float(cur.z[bead]) - float(cur.h[bead]) / 2.0
        out.append(
            Stretch(
                layer=k,
                length_mm=float(length),
                feature=FEATURES[int(cur.feature[bead])],
                anchored=before and after,
                at=(float(pts[mid, 0]), float(pts[mid, 1]), z_mid),
                z_top_mm=float(cur.z[bead]),
            )
        )
    return out
