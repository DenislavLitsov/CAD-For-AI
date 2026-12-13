"""Projected views of meshes (section 8.3, draw.views): feature edges (dihedral above 30 deg, plus boundary and
non-manifold edges) and silhouette edges (the sign of n.v changes across the edge), split into pieces of at most
0.5 mm; a piece is hidden when a ray from its midpoint toward the viewer hits the model (MeshModel.ray_hits). The
ray starts 1e-6 x the model size toward the viewer and as far out along the edge's mean facet normal, so the edge's
own facets do not count, also a facet seen edge-on next to a silhouette. Pieces are projected on the view axes,
consecutive pieces of one edge with the same visibility are merged, hidden pieces lying on a visible line are
dropped (a visible line wins, as in drafting; the visible pieces of one straight line are merged into intervals
first, as curved outlines project into many short collinear pieces), duplicate visible lines are kept once, and
collinear lines meeting end to end are joined. Visibility changes are located within the piece length (method
"sampled").
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

import numpy as np

__all__ = ["FEATURE_DEG", "PIECE_MM", "mesh_view_edges"]

FEATURE_DEG = 30.0
PIECE_MM = 0.5


def _edges(verts: np.ndarray, tris: np.ndarray, f: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(feature and silhouette edges as (k, 2) vertex index pairs of the welded mesh, the unit mean normal of the
    facets on each)."""
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    n = np.cross(b - a, c - a)
    ln = np.linalg.norm(n, axis=1)
    n = n / np.where(ln > 0, ln, 1.0)[:, None]
    pairs = np.vstack([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    owner = np.tile(np.arange(len(tris)), 3)
    key = np.sort(pairs, axis=1)
    order = np.lexsort((key[:, 1], key[:, 0]))
    key, owner = key[order], owner[order]
    uniq, start, counts = np.unique(key, axis=0, return_index=True, return_counts=True)
    keep = np.zeros(len(uniq), dtype=bool)
    two = counts == 2
    t1 = owner[start[two]]
    t2 = owner[start[two] + 1]
    cosang = np.einsum("ij,ij->i", n[t1], n[t2])
    feature = cosang < math.cos(math.radians(FEATURE_DEG))
    s1, s2 = n[t1] @ f, n[t2] @ f
    silhouette = (s1 * s2 < 0) | ((s1 == 0) != (s2 == 0))
    keep[np.flatnonzero(two)] = feature | silhouette
    keep[counts != 2] = True  # boundary and non-manifold edges
    mean = np.zeros((len(uniq), 3))
    np.add.at(mean, np.repeat(np.arange(len(uniq)), counts), n[owner])
    ln = np.linalg.norm(mean, axis=1)
    mean = mean / np.where(ln > 1e-12, ln, 1.0)[:, None]
    return uniq[keep], mean[keep]


def _weld(verts: np.ndarray, tris: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    size = float(np.linalg.norm(verts.max(axis=0) - verts.min(axis=0))) if len(verts) else 1.0
    q = max(size, 1.0) * 1e-9
    keys = np.round(verts / q).astype(np.int64)
    _u, first, inv = np.unique(keys, axis=0, return_index=True, return_inverse=True)
    return verts[first], inv.reshape(-1)[tris]


def _on_segment(p: np.ndarray, a: np.ndarray, b: np.ndarray, eps: float) -> bool:
    d = b - a
    dd = float(d @ d)
    t = float((p - a) @ d) / dd if dd > 0 else 0.0
    if t < -1e-9 or t > 1 + 1e-9:
        return False
    return float(np.linalg.norm(p - (a + t * d))) <= eps


class _LineCover:
    """The union of segments per straight line (direction within 1e-6 rad, offset within eps), for asking whether a
    segment lies on the union: collinear pieces that only together cover it count."""

    def __init__(self, eps: float) -> None:
        self.eps = eps
        self.lines: dict[tuple[int, int], list[tuple[np.ndarray, float, list[tuple[float, float]]]]] = {}

    def _frame(self, a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, float, tuple[int, int]] | None:
        d = b - a
        ln = float(np.linalg.norm(d))
        if ln <= self.eps:
            return None
        u = d / ln
        if u[0] < 0 or (u[0] == 0 and u[1] < 0):
            u = -u
        off = float(a[0] * -u[1] + a[1] * u[0])
        ang = math.atan2(u[1], u[0])
        return u, off, (round(ang / 1e-6), round(off / self.eps))

    def add(self, a: np.ndarray, b: np.ndarray) -> None:
        got = self._frame(a, b)
        if got is None:
            return
        u, off, key = got
        t = sorted((float(a @ u), float(b @ u)))
        bucket = self.lines.setdefault(key, [])
        for k, (u2, off2, ivs) in enumerate(bucket):
            if abs(off2 - off) <= self.eps and float(u2 @ u) > 1 - 1e-12:
                bucket[k] = (u2, off2, _merge([*ivs, (t[0], t[1])], self.eps))
                return
        bucket.append((u, off, [(t[0], t[1])]))

    def covers(self, a: np.ndarray, b: np.ndarray) -> bool:
        got = self._frame(a, b)
        if got is None:
            return True
        u, off, (ka, ko) = got
        t0, t1 = sorted((float(a @ u), float(b @ u)))
        for da in (-1, 0, 1):
            for do in (-1, 0, 1):
                for u2, off2, ivs in self.lines.get((ka + da, ko + do), ()):
                    if abs(off2 - off) > self.eps or abs(float(u2 @ u)) < 1 - 1e-12:
                        continue
                    if any(lo - self.eps <= t0 and t1 <= hi + self.eps for lo, hi in ivs):
                        return True
        return False


def _merge(ivs: list[tuple[float, float]], eps: float) -> list[tuple[float, float]]:
    """Overlapping or touching intervals merged (within eps)."""
    out: list[tuple[float, float]] = []
    for lo, hi in sorted(ivs):
        if out and lo <= out[-1][1] + eps:
            out[-1] = (out[-1][0], max(out[-1][1], hi))
        else:
            out.append((lo, hi))
    return out


class _SegIndex:
    """A grid over 2D segments for coverage queries."""

    def __init__(self, cell: float) -> None:
        self.cell = cell
        self.grid: dict[tuple[int, int], list[int]] = {}
        self.segs: list[tuple[np.ndarray, np.ndarray]] = []

    def add(self, a: np.ndarray, b: np.ndarray) -> None:
        """Register the segment in every cell it passes through (sampled at a quarter cell)."""
        k = len(self.segs)
        self.segs.append((a, b))
        n = max(1, math.ceil(float(np.linalg.norm(b - a)) / (self.cell / 4)))
        cells = set()
        for j in range(n + 1):
            p = a + (b - a) * (j / n)
            gx, gy = math.floor(p[0] / self.cell), math.floor(p[1] / self.cell)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    cells.add((gx + dx, gy + dy))
        for cell in cells:
            self.grid.setdefault(cell, []).append(k)

    def covers(self, a: np.ndarray, b: np.ndarray, eps: float) -> bool:
        mid = (a + b) / 2
        cell = (math.floor(mid[0] / self.cell), math.floor(mid[1] / self.cell))
        for k in self.grid.get(cell, ()):
            sa, sb = self.segs[k]
            if _on_segment(a, sa, sb, eps) and _on_segment(b, sa, sb, eps):
                return True
        return False


def _join_collinear(segs: list[tuple[np.ndarray, np.ndarray]], eps: float) -> list[tuple[np.ndarray, np.ndarray]]:
    """Join segments that meet end to end on one straight line (vertices of exactly two collinear segments)."""
    segs = [(a, b) for a, b in segs if float(np.linalg.norm(b - a)) > eps]
    changed = True
    while changed:
        changed = False
        ends: dict[tuple[int, int], list[int]] = {}
        q = max(eps, 1e-12)
        for i, (a, b) in enumerate(segs):
            for p in (a, b):
                ends.setdefault((round(p[0] / q), round(p[1] / q)), []).append(i)
        used: set[int] = set()
        out: list[tuple[np.ndarray, np.ndarray]] = []
        for idx in ends.values():
            if len(idx) != 2 or idx[0] == idx[1] or idx[0] in used or idx[1] in used:
                continue
            i, j = idx
            (a1, b1), (a2, b2) = segs[i], segs[j]
            d1, d2 = b1 - a1, b2 - a2
            cross = abs(d1[0] * d2[1] - d1[1] * d2[0]) / (np.linalg.norm(d1) * np.linalg.norm(d2))
            if cross > 1e-9:
                continue
            pts = [a1, b1, a2, b2]
            u = d1 / np.linalg.norm(d1)
            proj = [float(p @ u) for p in pts]
            lo, hi = pts[int(np.argmin(proj))], pts[int(np.argmax(proj))]
            out.append((lo, hi))
            used.update((i, j))
            changed = True
        out.extend(s for k, s in enumerate(segs) if k not in used)
        segs = out
    return segs


def mesh_view_edges(
    model: Any, f: np.ndarray, right: np.ndarray, up: np.ndarray, *, hidden: bool = True
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], float]:
    """(visible line bodies, hidden line bodies, hidden length in mm) of a MeshModel seen along f."""
    verts, tris, _labels = model.arrays()
    verts = np.asarray(verts, dtype=float)
    verts, tris = _weld(verts, np.asarray(tris, dtype=np.int64))
    edges, normals = _edges(verts, tris, f)
    size = max(1.0, float(np.linalg.norm(verts.max(axis=0) - verts.min(axis=0))))
    a3, b3 = verts[edges[:, 0]], verts[edges[:, 1]]
    lengths = np.linalg.norm(b3 - a3, axis=1)
    pieces = np.maximum(1, np.ceil(lengths / PIECE_MM).astype(int))
    eidx = np.repeat(np.arange(len(edges)), pieces)
    k = np.concatenate([np.arange(p) for p in pieces]) if len(pieces) else np.zeros(0, dtype=int)
    t0 = k / pieces[eidx]
    t1 = (k + 1) / pieces[eidx]
    pa = a3[eidx] + (b3[eidx] - a3[eidx]) * t0[:, None]
    pb = a3[eidx] + (b3[eidx] - a3[eidx]) * t1[:, None]
    mids = (pa + pb) / 2
    hid = np.zeros(len(mids), dtype=bool)
    if len(mids):
        origins = mids + (normals[eidx] - f) * (1e-6 * size)
        hits = model.ray_hits(origins, np.repeat((-f)[None, :], len(mids), axis=0), 4.0 * size)
        hid[np.unique(hits.ray)] = True
    p2a = np.column_stack([pa @ right, pa @ up])
    p2b = np.column_stack([pb @ right, pb @ up])
    eps = 1e-6 * size
    runs: list[tuple[bool, np.ndarray, np.ndarray]] = []
    start = 0
    for i in range(1, len(mids) + 1):
        if i == len(mids) or eidx[i] != eidx[start] or hid[i] != hid[start]:
            a, b = p2a[start], p2b[i - 1]
            if float(np.linalg.norm(b - a)) > eps:
                runs.append((bool(hid[start]), a, b))
            start = i
    visible = sorted([(a, b) for h, a, b in runs if not h], key=lambda s: -float(np.linalg.norm(s[1] - s[0])))
    cell = max(PIECE_MM, size / 64)
    index = _SegIndex(cell)
    cover = _LineCover(eps)
    kept: list[tuple[np.ndarray, np.ndarray]] = []
    for a, b in visible:
        if not index.covers(a, b, eps):
            index.add(a, b)
            kept.append((a, b))
            cover.add(a, b)
    hidden_segs: list[tuple[np.ndarray, np.ndarray]] = []
    if hidden:
        hidx = _SegIndex(cell)
        for h, a, b in runs:
            if not h:
                continue
            # split into pieces so partial coverage by visible lines is resolved piece by piece
            n = max(1, math.ceil(float(np.linalg.norm(b - a)) / PIECE_MM))
            for j in range(n):
                pa2, pb2 = a + (b - a) * (j / n), a + (b - a) * ((j + 1) / n)
                if cover.covers(pa2, pb2) or hidx.covers(pa2, pb2, eps):
                    continue
                hidx.add(pa2, pb2)
                hidden_segs.append((pa2, pb2))
    vis_lines = _join_collinear(kept, eps)
    hid_lines = _join_collinear(hidden_segs, eps)

    def body(s: Sequence[np.ndarray]) -> dict[str, Any]:
        return {
            "type": "line",
            "p0": [float(s[0][0]) + 0.0, float(s[0][1]) + 0.0],
            "p1": [float(s[1][0]) + 0.0, float(s[1][1]) + 0.0],
        }

    hidden_len = float(sum(np.linalg.norm(b - a) for a, b in hid_lines))
    return [body(s) for s in vis_lines], [body(s) for s in hid_lines], hidden_len
