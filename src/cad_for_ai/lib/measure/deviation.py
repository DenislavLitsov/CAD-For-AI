"""Distances between surfaces, point clouds and outlines (measure.deviation, measure.clearance) and the geometry
helpers the advanced measurements share: stratified area-weighted surface samples, exact closest points on triangle
and segment sets (cKDTree candidates plus exact point-triangle distances), exact B-rep projection of samples, PCA and
ICP alignment (SVD), and 2D outline comparison (shapely).

Conventions: deviations are positive where `b` lies outside `a` (along a's outward normal, section 2.5 rule 7);
samples are deterministic (stratified along the cumulative area, a golden-ratio sequence across each triangle), so
results and golden files do not depend on a random seed. scipy, shapely and OCP are imported inside functions.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

if TYPE_CHECKING:
    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable

__all__ = [
    "Geom",
    "Samples",
    "SegmentIndex",
    "SurfaceIndex",
    "apply_transform",
    "closest_pair",
    "deviation_3d",
    "icp_align",
    "outline_deviation",
    "pca_align",
    "point_segment",
    "point_triangle",
    "project_to_brep",
    "refine_to_brep",
    "rotation_to",
    "surface_samples",
    "tri_geometry",
    "weighted_quantile",
]

GOLDEN = 0.6180339887498949  # golden-ratio conjugate: the low-discrepancy second sample coordinate
_CHUNK_PAIRS = 2_000_000  # point-primitive pairs evaluated per vectorised batch


# --- triangles and samples -------------------------------------------------------------------------------------------


def tri_geometry(verts: np.ndarray, tris: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(unit normals, areas, centroids) per triangle; degenerate triangles get a zero normal."""
    v = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    cr = np.cross(b - a, c - a)
    norm = np.linalg.norm(cr, axis=1)
    safe = np.where(norm > 0, norm, 1.0)
    return cr / safe[:, None], 0.5 * norm, (a + b + c) / 3.0


@dataclass(frozen=True)
class Samples:
    """Surface samples: points, outward unit normals, source triangle, its label, and the area each represents."""

    points: np.ndarray
    normals: np.ndarray
    tri: np.ndarray
    labels: np.ndarray
    weight: np.ndarray

    def __len__(self) -> int:
        return len(self.points)

    def subset(self, keep: np.ndarray) -> Samples:
        """The samples where `keep` (bool mask or indices) holds."""
        return Samples(self.points[keep], self.normals[keep], self.tri[keep], self.labels[keep], self.weight[keep])


def surface_samples(
    verts: np.ndarray, tris: np.ndarray, labels: np.ndarray | None, n: int, *, mask: np.ndarray | None = None
) -> Samples:
    """n area-weighted samples of a triangle surface, deterministic: sample j sits at the cumulative-area position
    (j + 1/2) A / n (stratified), its second barycentric coordinate follows the golden-ratio sequence, so every sample
    represents A / n mm2. `mask` (bool per triangle) restricts the surface; normals are the facet normals."""
    v = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
    lab = np.zeros(len(t), dtype=np.uint32) if labels is None else np.asarray(labels).astype(np.uint32)
    normals, areas, _ = tri_geometry(v, t)
    idx = np.arange(len(t))
    if mask is not None:
        idx = idx[np.asarray(mask, dtype=bool)]
    idx = idx[areas[idx] > 0]
    total = float(areas[idx].sum())
    n = int(n)
    if n <= 0 or total <= 0 or len(idx) == 0:
        z3 = np.zeros((0, 3))
        return Samples(z3, z3.copy(), np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.uint32), np.zeros(0))
    cum = np.concatenate([[0.0], np.cumsum(areas[idx])])
    u = (np.arange(n) + 0.5) * (total / n)
    k = np.clip(np.searchsorted(cum, u, side="right") - 1, 0, len(idx) - 1)
    tri = idx[k]
    s = np.clip((u - cum[k]) / areas[tri], 0.0, 1.0)
    w = np.mod((np.arange(n) + 1) * GOLDEN, 1.0)
    flip = s + w > 1.0
    s = np.where(flip, 1.0 - s, s)
    w = np.where(flip, 1.0 - w, w)
    a, b, c = v[t[tri, 0]], v[t[tri, 1]], v[t[tri, 2]]
    pts = a + s[:, None] * (b - a) + w[:, None] * (c - a)
    return Samples(pts, normals[tri], tri, lab[tri], np.full(n, total / n))


def weighted_quantile(values: np.ndarray, weights: np.ndarray, q: float) -> float:
    """The weighted q-quantile (lower value at the cumulative weight q x total)."""
    vals = np.asarray(values, dtype=np.float64)
    w = np.asarray(weights, dtype=np.float64)
    if len(vals) == 0:
        return math.nan
    order = np.argsort(vals, kind="stable")
    cum = np.cumsum(w[order])
    target = float(q) * float(cum[-1])
    i = int(np.searchsorted(cum, target - 1e-12 * float(cum[-1]), side="left"))
    return float(vals[order[min(i, len(vals) - 1)]])


# --- exact closest points ---------------------------------------------------------------------------------------------


def point_triangle(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Closest points on triangles (a, b, c) to points p, row by row (Ericson, Real-Time Collision Detection 5.1.5;
    vectorised); every argument is (n, 3)."""
    ab, ac, ap = b - a, c - a, p - a
    d1 = np.einsum("ij,ij->i", ab, ap)
    d2 = np.einsum("ij,ij->i", ac, ap)
    bp = p - b
    d3 = np.einsum("ij,ij->i", ab, bp)
    d4 = np.einsum("ij,ij->i", ac, bp)
    cp = p - c
    d5 = np.einsum("ij,ij->i", ab, cp)
    d6 = np.einsum("ij,ij->i", ac, cp)
    va = d3 * d6 - d5 * d4
    vb = d5 * d2 - d1 * d6
    vc = d1 * d4 - d3 * d2
    denom = va + vb + vc
    with np.errstate(divide="ignore", invalid="ignore"):
        v = np.where(denom != 0, vb / denom, 0.0)
        w = np.where(denom != 0, vc / denom, 0.0)
        t_ab = np.where(d1 - d3 != 0, d1 / (d1 - d3), 0.0)
        t_ac = np.where(d2 - d6 != 0, d2 / (d2 - d6), 0.0)
        e = (d4 - d3) + (d5 - d6)
        t_bc = np.where(e != 0, (d4 - d3) / e, 0.0)
    out = a + ab * v[:, None] + ac * w[:, None]
    m_bc = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)
    m_ac = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
    m_ab = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
    m_c = (d6 >= 0) & (d5 <= d6)
    m_b = (d3 >= 0) & (d4 <= d3)
    m_a = (d1 <= 0) & (d2 <= 0)
    out = np.where(m_bc[:, None], b + (c - b) * t_bc[:, None], out)
    out = np.where(m_ac[:, None], a + ac * t_ac[:, None], out)
    out = np.where(m_ab[:, None], a + ab * t_ab[:, None], out)
    out = np.where(m_c[:, None], c, out)
    out = np.where(m_b[:, None], b, out)
    return np.where(m_a[:, None], a, out)


def point_segment(p: np.ndarray, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Closest points on segments (a, b) to points p, row by row (any dimension)."""
    ab = b - a
    den = np.einsum("ij,ij->i", ab, ab)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = np.where(den > 0, np.einsum("ij,ij->i", p - a, ab) / den, 0.0)
    return a + ab * np.clip(t, 0.0, 1.0)[:, None]


_ROT = np.array([[0, 1, 2], [1, 2, 0], [2, 0, 1]])  # rotation that makes edge j the corners (0, 1)


def _edges3(c: np.ndarray) -> np.ndarray:
    """Edge lengths (m, 3) of triangles (m, 3, 3): edge j joins corners j and j + 1."""
    return np.stack(
        [
            np.linalg.norm(c[:, 1] - c[:, 0], axis=1),
            np.linalg.norm(c[:, 2] - c[:, 1], axis=1),
            np.linalg.norm(c[:, 0] - c[:, 2], axis=1),
        ],
        axis=1,
    )


def _ladder(c: np.ndarray, m: int) -> np.ndarray:
    """Slivers cut into 2m - 1 triangles across their two long sides: corners 0, 1 hold the short edge, corner 2 is
    the apex; the long sides are divided into m equal parts and joined by rungs."""
    a, b, apex = c[:, 0], c[:, 1], c[:, 2]
    f = np.arange(m + 1) / m
    p = apex[:, None, :] + (a - apex)[:, None, :] * f[None, :, None]  # (k, m+1, 3), p[0] = apex
    q = apex[:, None, :] + (b - apex)[:, None, :] * f[None, :, None]
    tris = [np.stack([apex, p[:, 1], q[:, 1]], axis=1)]
    for i in range(1, m):
        tris.append(np.stack([p[:, i], p[:, i + 1], q[:, i + 1]], axis=1))
        tris.append(np.stack([p[:, i], q[:, i + 1], q[:, i]], axis=1))
    return np.stack(tris, axis=1).reshape(-1, 3, 3)


def _split_long(verts: np.ndarray, tris: np.ndarray, max_edge: float, max_tris: int) -> tuple[np.ndarray, np.ndarray]:
    """Triangles cut until no edge is much longer than max_edge (or the count would pass max_tris): slivers (shortest
    edge <= max_edge / 2) into ladders along their long sides, other triangles into four by their edge midpoints.
    Returns (corners (m, 3, 3), parent triangle index). The surface is unchanged, so closest-point queries stay exact
    while the candidate radius shrinks; the ladders keep the count linear in the long side for the thin facets of
    tessellated cylinders."""
    corners = np.asarray(verts, dtype=np.float64)[np.asarray(tris, dtype=np.int64)]
    parent = np.arange(len(corners))
    done_c: list[np.ndarray] = []
    done_p: list[np.ndarray] = []
    total = 0
    for _ in range(24):
        if not len(corners):
            break
        e = _edges3(corners)
        longest = e.max(axis=1)
        ok = longest <= max_edge
        done_c.append(corners[ok])
        done_p.append(parent[ok])
        total += int(ok.sum())
        rest_c, rest_p, rest_e = corners[~ok], parent[~ok], e[~ok]
        if not len(rest_c):
            corners = rest_c
            break
        shortest_j = np.argmin(rest_e, axis=1)
        sliver = rest_e[np.arange(len(rest_e)), shortest_j] <= max_edge / 2.0
        steps = np.ceil(rest_e.max(axis=1) / max_edge).astype(np.int64)
        growth = int(np.where(sliver, 2 * steps - 1, 4).sum())
        if total + growth > max_tris:
            corners, parent = rest_c, rest_p
            break
        nxt_c: list[np.ndarray] = []
        nxt_p: list[np.ndarray] = []
        if sliver.any():
            sc = np.take_along_axis(rest_c[sliver], _ROT[shortest_j[sliver]][:, :, None], axis=1)
            sp, sm = rest_p[sliver], steps[sliver]
            for m in np.unique(sm):
                g = sm == m
                done_c.append(_ladder(sc[g], int(m)))
                done_p.append(np.repeat(sp[g], 2 * int(m) - 1))
                total += int(g.sum()) * (2 * int(m) - 1)
        quad = ~sliver
        if quad.any():
            q = rest_c[quad]
            m01, m12, m20 = 0.5 * (q[:, 0] + q[:, 1]), 0.5 * (q[:, 1] + q[:, 2]), 0.5 * (q[:, 2] + q[:, 0])
            four = np.stack(
                [
                    np.stack([q[:, 0], m01, m20], axis=1),
                    np.stack([m01, q[:, 1], m12], axis=1),
                    np.stack([m20, m12, q[:, 2]], axis=1),
                    np.stack([m01, m12, m20], axis=1),
                ],
                axis=1,
            )
            nxt_c.append(four.reshape(-1, 3, 3))
            nxt_p.append(np.repeat(rest_p[quad], 4))
        corners = np.concatenate(nxt_c) if nxt_c else np.zeros((0, 3, 3))
        parent = np.concatenate(nxt_p) if nxt_p else np.zeros(0, dtype=np.int64)
    done_c.append(corners)
    done_p.append(parent)
    return np.concatenate(done_c), np.concatenate(done_p).astype(np.int64)


class SurfaceIndex:
    """Exact closest points on a triangle set: long triangles are cut (the surface does not change, see _split_long),
    a cKDTree over the centroids gives the k nearest centroids of each query point, which are tested exactly; the
    answer is proven when the best distance is at most (k-th centroid distance - R), R being the largest
    centroid-to-corner distance, else every triangle whose centroid lies within best + R is tested."""

    K_NEAREST = 32

    def __init__(
        self,
        verts: np.ndarray,
        tris: np.ndarray,
        labels: np.ndarray | None = None,
        *,
        max_edge: float | None = None,
        max_tris: int = 2_000_000,
    ) -> None:
        from scipy.spatial import cKDTree

        v = np.asarray(verts, dtype=np.float64)
        t = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
        if len(t) == 0:
            raise ValueError("SurfaceIndex needs at least one triangle")
        self.source_labels = None if labels is None else np.asarray(labels).astype(np.uint32)
        if max_edge is None:
            lo, hi = v.min(axis=0), v.max(axis=0)
            size = float(np.linalg.norm(hi - lo)) or 1.0
            max_edge = size / 20.0
        corners, parent = _split_long(v, t, float(max_edge), int(max_tris))
        self.a = np.ascontiguousarray(corners[:, 0])
        self.b = np.ascontiguousarray(corners[:, 1])
        self.c = np.ascontiguousarray(corners[:, 2])
        self.parent = parent
        cent = (self.a + self.b + self.c) / 3.0
        self.radius = float(np.max(np.linalg.norm(corners - cent[:, None, :], axis=2))) if len(cent) else 0.0
        self.tree = cKDTree(cent)
        self.count = len(cent)

    def _exact(
        self, p: np.ndarray, ti: np.ndarray, pi: np.ndarray, dist: np.ndarray, best: np.ndarray, tri: np.ndarray
    ) -> None:
        """Test the (point, triangle) pairs (pi, ti), grouped by point (pi non-decreasing), and keep each point's
        closest triangle in dist/best/tri."""
        for s0 in range(0, len(ti), _CHUNK_PAIRS):
            t_, p_ = ti[s0 : s0 + _CHUNK_PAIRS], pi[s0 : s0 + _CHUNK_PAIRS]
            q = point_triangle(p[p_], self.a[t_], self.b[t_], self.c[t_])
            d = np.sqrt(np.einsum("ij,ij->i", q - p[p_], q - p[p_]))
            starts = np.flatnonzero(np.concatenate([[True], p_[1:] != p_[:-1]]))
            seg_min = np.minimum.reduceat(d, starts)
            seg_of = np.repeat(np.arange(len(starts)), np.diff(np.append(starts, len(d))))
            hits = np.flatnonzero(d == seg_min[seg_of])
            first = hits[np.concatenate([[True], seg_of[hits][1:] != seg_of[hits][:-1]])]  # first minimum per point
            pts_i, d_sel = p_[first], d[first]
            better = d_sel < dist[pts_i]
            dist[pts_i[better]] = d_sel[better]
            best[pts_i[better]] = q[first][better]
            tri[pts_i[better]] = t_[first][better]

    def query(
        self, points: np.ndarray, *, upper: np.ndarray | float | None = None
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(distance, closest point, source triangle index) per point. `upper` (optional) bounds the search: points
        farther than it get inf and no closest point (nan)."""
        p = np.asarray(points, dtype=np.float64).reshape(-1, 3)
        n = len(p)
        dist = np.full(n, np.inf)
        best = np.full((n, 3), np.nan)
        tri = np.full(n, -1, dtype=np.int64)
        if n == 0:
            return dist, best, tri
        k = min(self.K_NEAREST, self.count)
        lower = np.full(n, -np.inf)  # no triangle outside the k tested ones is closer than this
        step = max(1, _CHUNK_PAIRS // k)
        for s0 in range(0, n, step):
            s1 = min(n, s0 + step)
            m = s1 - s0
            dc, ic = self.tree.query(p[s0:s1], k=k)
            dc = dc.reshape(m, k)
            ic = ic.reshape(m, k)
            flat = ic.reshape(-1)
            rep = np.repeat(p[s0:s1], k, axis=0)
            q = point_triangle(rep, self.a[flat], self.b[flat], self.c[flat])
            d = np.sqrt(np.einsum("ij,ij->i", q - rep, q - rep)).reshape(m, k)
            j = np.argmin(d, axis=1)
            rows = np.arange(m)
            dist[s0:s1] = d[rows, j]
            best[s0:s1] = q.reshape(m, k, 3)[rows, j]
            tri[s0:s1] = ic[rows, j]
            lower[s0:s1] = np.inf if k >= self.count else dc[:, -1] - self.radius
        unproven = dist > lower
        if upper is not None:
            unproven &= lower <= np.broadcast_to(np.asarray(upper, dtype=np.float64), (n,))
        rest = np.flatnonzero(unproven)
        for s0 in range(0, len(rest), 2048):
            idx = rest[s0 : s0 + 2048]
            cands = self.tree.query_ball_point(p[idx], r=dist[idx] + self.radius + 1e-12, return_sorted=False)
            counts = np.fromiter((len(c) for c in cands), dtype=np.int64, count=len(cands))
            total = int(counts.sum())
            if total:
                flat = np.fromiter((i for c in cands for i in c), dtype=np.int64, count=total)
                self._exact(p, flat, np.repeat(idx, counts), dist, best, tri)
        src = np.where(tri >= 0, self.parent[np.maximum(tri, 0)], -1)
        if upper is not None:
            far = dist > np.asarray(upper, dtype=np.float64)
            dist = np.where(far, np.inf, dist)
            best[far] = np.nan
            src = np.where(far, -1, src)
        return dist, best, src

    def labels_of(self, src: np.ndarray) -> np.ndarray:
        """Source labels of source triangle indices (0 where unknown)."""
        if self.source_labels is None:
            return np.zeros(len(src), dtype=np.uint32)
        out = np.zeros(len(src), dtype=np.uint32)
        ok = src >= 0
        out[ok] = self.source_labels[src[ok]]
        return out


class SegmentIndex:
    """Exact closest points on a set of 2D or 3D segments (cKDTree over midpoints, as SurfaceIndex)."""

    def __init__(self, a: np.ndarray, b: np.ndarray, *, max_len: float | None = None) -> None:
        from scipy.spatial import cKDTree

        a = np.asarray(a, dtype=np.float64)
        b = np.asarray(b, dtype=np.float64)
        if len(a) == 0:
            raise ValueError("SegmentIndex needs at least one segment")
        parent = np.arange(len(a))
        if max_len is not None and max_len > 0:
            length = np.linalg.norm(b - a, axis=1)
            pieces = np.maximum(1, np.ceil(length / max_len)).astype(np.int64)
            rep = np.repeat(np.arange(len(a)), pieces)
            k = np.concatenate([np.arange(m) for m in pieces]) if len(pieces) else np.zeros(0, dtype=np.int64)
            m = pieces[rep]
            a, b = a[rep] + (b[rep] - a[rep]) * (k / m)[:, None], a[rep] + (b[rep] - a[rep]) * ((k + 1) / m)[:, None]
            parent = rep
        self.a, self.b, self.parent = a, b, parent
        mid = 0.5 * (a + b)
        self.radius = float(np.max(np.linalg.norm(b - a, axis=1)) / 2.0)
        self.tree = cKDTree(mid)

    def query(self, points: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(distance, closest point, source segment index) per point."""
        p = np.asarray(points, dtype=np.float64).reshape(len(points), -1)
        n = len(p)
        _, i0 = self.tree.query(p, k=1)
        q0 = point_segment(p, self.a[i0], self.b[i0])
        dist = np.linalg.norm(q0 - p, axis=1)
        best = q0.copy()
        seg = i0.astype(np.int64)
        cands = self.tree.query_ball_point(p, r=dist + self.radius + 1e-12, return_sorted=False)
        counts = np.fromiter((len(c) for c in cands), dtype=np.int64, count=n)
        total = int(counts.sum())
        if total:
            flat = np.fromiter((i for c in cands for i in c), dtype=np.int64, count=total)
            owner = np.repeat(np.arange(n), counts)
            for s0 in range(0, total, _CHUNK_PAIRS):
                s1 = min(total, s0 + _CHUNK_PAIRS)
                si, pi = flat[s0:s1], owner[s0:s1]
                q = point_segment(p[pi], self.a[si], self.b[si])
                d = np.linalg.norm(q - p[pi], axis=1)
                order = np.lexsort((d, pi))
                first = np.concatenate([[True], pi[order][1:] != pi[order][:-1]])
                sel = order[first]
                pts_i, d_sel = pi[sel], d[sel]
                better = d_sel < dist[pts_i]
                dist[pts_i[better]] = d_sel[better]
                best[pts_i[better]] = q[sel][better]
                seg[pts_i[better]] = si[sel][better]
        return dist, best, self.parent[seg]


# --- exact B-rep projection ------------------------------------------------------------------------------------------


def _surface_params(face: Any) -> tuple[str, dict[str, Any]]:
    """The analytic surface of a B-rep face (with its location) for vectorised projection."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus

    def vec(p: Any) -> np.ndarray:
        return np.array([p.X(), p.Y(), p.Z()], dtype=np.float64)

    ad = BRepAdaptor_Surface(face, True)
    t = ad.GetType()
    if t == GeomAbs_Plane:
        pl = ad.Plane()
        return "plane", {"o": vec(pl.Location()), "n": vec(pl.Axis().Direction())}
    if t == GeomAbs_Cylinder:
        cy = ad.Cylinder()
        ax = cy.Axis()
        return "cyl", {"o": vec(ax.Location()), "d": vec(ax.Direction()), "r": float(cy.Radius())}
    if t == GeomAbs_Sphere:
        sp = ad.Sphere()
        return "sphere", {"o": vec(sp.Location()), "r": float(sp.Radius())}
    if t == GeomAbs_Cone:
        co = ad.Cone()
        ax = co.Axis()
        return "cone", {
            "o": vec(ax.Location()),
            "d": vec(ax.Direction()),
            "r0": float(co.RefRadius()),
            "a": float(co.SemiAngle()),
        }
    if t == GeomAbs_Torus:
        to = ad.Torus()
        ax = to.Axis()
        return "torus", {
            "o": vec(ax.Location()),
            "d": vec(ax.Direction()),
            "R": float(to.MajorRadius()),
            "r": float(to.MinorRadius()),
        }
    return "other", {}


def _unit_rows(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v, axis=1)
    return v / np.where(n > 0, n, 1.0)[:, None]


def _radial(w: np.ndarray, d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(axial coordinate, radial vector) of offsets w from an axis with unit direction d."""
    h = w @ d
    return h, w - np.outer(h, d)


def _project_analytic(kind: str, prm: dict[str, Any], p: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
    """(points on the surface, surface normals with an arbitrary sign) of points p; None for other surfaces."""
    if kind == "plane":
        n = prm["n"] / np.linalg.norm(prm["n"])
        off = (p - prm["o"]) @ n
        return p - np.outer(off, n), np.broadcast_to(n, p.shape).copy()
    if kind == "cyl":
        d = prm["d"] / np.linalg.norm(prm["d"])
        h, rad = _radial(p - prm["o"], d)
        u = _unit_rows(rad)
        return prm["o"] + np.outer(h, d) + prm["r"] * u, u
    if kind == "sphere":
        u = _unit_rows(p - prm["o"])
        return prm["o"] + prm["r"] * u, u
    if kind == "cone":
        d = prm["d"] / np.linalg.norm(prm["d"])
        h, rad = _radial(p - prm["o"], d)
        u = _unit_rows(rad)
        rho = np.linalg.norm(rad, axis=1)
        a = prm["a"]
        # meridian line rho = r0 + h tan(a): through (r0, 0) with direction (sin a, cos a); normal (cos a, -sin a)
        s = (rho - prm["r0"]) * math.sin(a) + h * math.cos(a)
        foot_rho = prm["r0"] + s * math.sin(a)
        foot_h = s * math.cos(a)
        pts = prm["o"] + np.outer(foot_h, d) + foot_rho[:, None] * u
        nrm = math.cos(a) * u - math.sin(a) * d[None, :]
        return pts, nrm
    if kind == "torus":
        d = prm["d"] / np.linalg.norm(prm["d"])
        _, rad = _radial(p - prm["o"], d)
        u = _unit_rows(rad)
        centre = prm["o"] + prm["R"] * u
        w = _unit_rows(p - centre)
        return centre + prm["r"] * w, w
    return None


def project_to_brep(
    brep: BrepModel, points: np.ndarray, normals: np.ndarray, labels: np.ndarray, *, max_other: int = 4000
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Samples of a tessellated B-rep moved onto its exact faces: (points, outward unit normals, exact mask).

    `labels` are tessellation labels (B-rep face id + 1). Planes, cylinders, spheres, cones and tori are projected in
    closed form; other faces through GeomAPI_ProjectPointOnSurf (at most `max_other` points, the rest keep their
    facet point and normal). Normal signs follow the facet normals, which point outward."""
    p = np.asarray(points, dtype=np.float64).copy()
    nrm = np.asarray(normals, dtype=np.float64).copy()
    exact = np.zeros(len(p), dtype=bool)
    faces = brep.faces() if brep.sheet is None else []
    if not faces:
        return p, nrm, exact
    lab = np.asarray(labels, dtype=np.int64)
    budget = int(max_other)
    for label in np.unique(lab):
        fid = int(label) - 1
        if not 0 <= fid < len(faces):
            continue
        sel = np.flatnonzero(lab == label)
        kind, prm = _surface_params(faces[fid])
        got = _project_analytic(kind, prm, p[sel])
        if got is None:
            if budget <= 0:
                continue
            take = sel[:budget]
            budget -= len(take)
            got_pts, got_n = _project_generic(faces[fid], p[take])
            sel = take
        else:
            got_pts, got_n = got
        ok = np.all(np.isfinite(got_pts), axis=1) & np.all(np.isfinite(got_n), axis=1)
        ok &= np.linalg.norm(got_n, axis=1) > 0.5
        sign = np.where(np.einsum("ij,ij->i", got_n, nrm[sel]) < 0, -1.0, 1.0)
        p[sel[ok]] = got_pts[ok]
        nrm[sel[ok]] = got_n[ok] * sign[ok, None]
        exact[sel[ok]] = True
    return p, nrm, exact


def _project_generic(face: Any, pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    from OCP.BRep import BRep_Tool
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCP.GeomLProp import GeomLProp_SLProps
    from OCP.gp import gp_Pnt

    surf = BRep_Tool.Surface_s(face)
    out_p = np.full_like(pts, np.nan)
    out_n = np.full_like(pts, np.nan)
    for i, q in enumerate(pts):
        got = _project_one(surf, q, GeomAPI_ProjectPointOnSurf, GeomLProp_SLProps, gp_Pnt)
        if got is not None:
            out_p[i], out_n[i] = got
    return out_p, out_n


def _project_one(surf: Any, q: np.ndarray, projector: Any, props_cls: Any, pnt: Any) -> tuple[Any, Any] | None:
    """(point, normal) of the projection of q onto a Geom surface, or None when OCCT finds none."""
    try:
        proj = projector(pnt(float(q[0]), float(q[1]), float(q[2])), surf)
        if proj.NbPoints() == 0:
            return None
        u, v = proj.LowerDistanceParameters()
        props = props_cls(surf, u, v, 1, 1e-9)
        if not props.IsNormalDefined():
            return None
    except Exception:  # noqa: BLE001  OCP failures have no common base class
        return None
    pp, nn = props.Value(), props.Normal()
    return (pp.X(), pp.Y(), pp.Z()), (nn.X(), nn.Y(), nn.Z())


# --- transforms and alignment ----------------------------------------------------------------------------------------


def apply_transform(m4: np.ndarray, points: np.ndarray) -> np.ndarray:
    """Points moved by a 4x4 affine transform."""
    m = np.asarray(m4, dtype=np.float64)
    return np.asarray(points, dtype=np.float64) @ m[:3, :3].T + m[:3, 3]


def rotation_to(src: Sequence[float], dst: Sequence[float]) -> np.ndarray:
    """The 3x3 rotation turning unit vector src onto dst (the half-turn about a perpendicular axis when opposite)."""
    a = np.asarray(src, dtype=np.float64)
    b = np.asarray(dst, dtype=np.float64)
    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    v = np.cross(a, b)
    c = float(np.dot(a, b))
    if c > 1.0 - 1e-15:
        return np.eye(3)
    if c < -1.0 + 1e-15:
        perp = np.cross(a, [1.0, 0.0, 0.0])
        if np.linalg.norm(perp) < 1e-6:
            perp = np.cross(a, [0.0, 1.0, 0.0])
        perp /= np.linalg.norm(perp)
        return 2.0 * np.outer(perp, perp) - np.eye(3)
    vx = np.array([[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]])
    return np.eye(3) + vx + vx @ vx / (1.0 + c)


def _frame(points: np.ndarray, weights: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(weighted centroid, principal axes as rows by decreasing variance, variances)."""
    w = np.asarray(weights, dtype=np.float64)
    w = w / w.sum()
    c = (points * w[:, None]).sum(axis=0)
    q = points - c
    cov = (q * w[:, None]).T @ q
    vals, vecs = np.linalg.eigh(cov)
    order = np.argsort(vals)[::-1]
    return c, vecs[:, order].T, vals[order]


def kabsch(src: np.ndarray, dst: np.ndarray, weights: np.ndarray | None = None) -> np.ndarray:
    """The proper rigid 4x4 transform minimising the weighted squared distances from src to dst (SVD)."""
    w = np.ones(len(src)) if weights is None else np.asarray(weights, dtype=np.float64)
    w = w / w.sum()
    cs = (src * w[:, None]).sum(axis=0)
    cd = (dst * w[:, None]).sum(axis=0)
    h = ((src - cs) * w[:, None]).T @ (dst - cd)
    u, _, vt = np.linalg.svd(h)
    d = np.sign(np.linalg.det(vt.T @ u.T)) or 1.0
    r = vt.T @ np.diag([1.0, 1.0, d]) @ u.T
    m = np.eye(4)
    m[:3, :3] = r
    m[:3, 3] = cd - r @ cs
    return m


def pca_align(src: np.ndarray, src_w: np.ndarray, dst: np.ndarray, dst_w: np.ndarray, score: Any) -> np.ndarray:
    """The 4x4 transform taking src's centroid and principal axes onto dst's; of the four proper sign choices of the
    axes, the one with the smallest score(transform) wins."""
    cs, axs, _ = _frame(src, src_w)
    cd, axd, _ = _frame(dst, dst_w)
    best, best_score = np.eye(4), math.inf
    for s0, s1 in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
        s2 = s0 * s1 * np.sign(np.linalg.det(axs)) * np.sign(np.linalg.det(axd))
        signs = np.array([s0, s1, s2], dtype=np.float64)
        r = axd.T @ np.diag(signs) @ axs
        if np.linalg.det(r) < 0:
            continue
        m = np.eye(4)
        m[:3, :3] = r
        m[:3, 3] = cd - r @ cs
        val = float(score(m))
        if val < best_score - 1e-12:
            best, best_score = m, val
    return best


def icp_align(
    src: np.ndarray,
    index: SurfaceIndex | Any,
    init: np.ndarray | None = None,
    *,
    iters: int = 60,
    tol_mm: float = 1e-7,
) -> np.ndarray:
    """Point-to-point ICP: the rigid 4x4 transform moving src onto the surface (or cloud) of `index`, refined from
    `init` by repeated closest points and SVD (Kabsch) until the mean distance changes by less than tol_mm."""
    m = np.eye(4) if init is None else np.asarray(init, dtype=np.float64).copy()
    prev = math.inf
    for _ in range(int(iters)):
        moved = apply_transform(m, src)
        d, q, _ = index.query(moved)
        ok = np.isfinite(d)
        if ok.sum() < 3:
            break
        mean = float(d[ok].mean())
        step = kabsch(moved[ok], q[ok])
        m = step @ m
        if abs(prev - mean) < tol_mm:
            break
        prev = mean
    return m


# --- geometries and 3D deviation -------------------------------------------------------------------------------------


@dataclass
class Geom:
    """A 3D geometry for distance queries: a triangle surface (mesh, surface or tessellated B-rep, with labels and
    names) or a point cloud. `solid` is the closed MeshModel when there is one (winding numbers, volumes); `brep` the
    exact B-rep whose faces samples are projected onto; tess_tol_mm the chord tolerance of a tessellated B-rep."""

    kind: str  # "surface" or "cloud"
    verts: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))
    tris: np.ndarray = field(default_factory=lambda: np.zeros((0, 3), dtype=np.int64))
    labels: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.uint32))
    points: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))
    normals: np.ndarray | None = None
    solid: MeshModel | None = None
    brep: BrepModel | None = None
    names: NameTable | None = None
    tess_tol_mm: float = 0.0
    _index: Any = field(default=None, repr=False)

    def index(self) -> Any:
        """The closest-point index of this geometry (SurfaceIndex, or a cKDTree wrapper for clouds)."""
        if self._index is None:
            if self.kind == "surface":
                self._index = SurfaceIndex(self.verts, self.tris, self.labels)
            else:
                self._index = _CloudIndex(self.points)
        return self._index

    def samples(self, n: int) -> Samples:
        """Area-weighted samples (exact on B-rep faces), or the cloud's points (weight 1 each)."""
        if self.kind == "cloud":
            pts = self.points
            nrm = self.normals if self.normals is not None else np.zeros_like(pts)
            idx = np.arange(len(pts))
            return Samples(pts, nrm, idx, np.zeros(len(pts), dtype=np.uint32), np.ones(len(pts)))
        s = surface_samples(self.verts, self.tris, self.labels, n)
        if self.brep is not None and len(s):
            pts, nrm, _ = project_to_brep(self.brep, s.points, s.normals, s.labels)
            s = Samples(pts, nrm, s.tri, s.labels, s.weight)
        return s

    def name_of(self, label: int) -> str | None:
        """The entity name of a label."""
        if self.names is None or not label:
            return None
        return self.names.name(int(label))

    def signs(self, points: np.ndarray, closest: np.ndarray, src: np.ndarray) -> np.ndarray | None:
        """+1 where points lie outside this geometry, -1 inside: the winding number of the closed solid, else the
        side of the closest triangle's (or cloud point's) normal; None when there is no normal."""
        if self.solid is not None:
            inside = self.solid.winding(points) != 0
            return np.where(inside, -1.0, 1.0)
        if self.kind == "surface":
            normals, _, _ = tri_geometry(self.verts, self.tris)
            n = normals[np.maximum(src, 0)]
            side = np.einsum("ij,ij->i", points - closest, n)
            return np.where(side < 0, -1.0, 1.0)
        if self.normals is not None:
            n = self.normals[np.maximum(src, 0)]
            side = np.einsum("ij,ij->i", points - closest, n)
            return np.where(side < 0, -1.0, 1.0)
        return None


class _CloudIndex:
    """Nearest points of a point cloud (cKDTree), with the SurfaceIndex query signature."""

    def __init__(self, points: np.ndarray) -> None:
        from scipy.spatial import cKDTree

        self.points = np.asarray(points, dtype=np.float64)
        self.tree = cKDTree(self.points)

    def query(self, points: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        d, i = self.tree.query(np.asarray(points, dtype=np.float64), k=1)
        return d, self.points[i], i.astype(np.int64)


def refine_to_brep(
    brep: Any, points: np.ndarray, dist: np.ndarray, closest: np.ndarray, labels: np.ndarray, tol_mm: float
) -> tuple[np.ndarray, np.ndarray]:
    """Distances to a tessellated B-rep made exact: each point is projected onto the exact surface of the face its
    nearest triangle belongs to (labels = face id + 1); the projection replaces the tessellation's closest point when
    it lies within tol_mm of it (near face boundaries it may not, and the tessellation distance stays)."""
    p = np.asarray(points, dtype=np.float64)
    q = np.asarray(closest, dtype=np.float64)
    ok = np.isfinite(dist) & np.all(np.isfinite(q), axis=1)
    if not ok.any():
        return dist, closest
    approx = q[ok] - p[ok]
    nrm = approx / np.maximum(np.linalg.norm(approx, axis=1), 1e-300)[:, None]
    proj, _, exact = project_to_brep(brep, p[ok], nrm, labels[ok])
    near = exact & (np.linalg.norm(proj - q[ok], axis=1) <= tol_mm)
    out_d, out_q = np.array(dist, dtype=np.float64), np.array(q)
    idx = np.flatnonzero(ok)[near]
    out_q[idx] = proj[near]
    out_d[idx] = np.linalg.norm(proj[near] - p[idx], axis=1)
    return out_d, out_q


@dataclass
class DeviationResult:
    """Distances of a 3D comparison: per-sample values of b against a and of a against b, plus summary numbers."""

    b_points: np.ndarray
    b_dev: np.ndarray  # signed (or unsigned) deviation of b's samples from a
    b_weight: np.ndarray
    b_ref_labels: np.ndarray  # a's label at the nearest point
    a_dev: np.ndarray  # signed (or unsigned) deviation of a's samples (b relative to a)
    a_weight: np.ndarray
    signed: bool
    transform: np.ndarray


def deviation_3d(
    a: Geom,
    b: Geom,
    *,
    samples: int,
    align: str = "none",
    signed: bool = True,
) -> DeviationResult:
    """Deviation of b from a: b's samples against a's surface (sign: outside a is positive) and a's samples against
    b's surface (sign: b outside a is positive, read along a's normal); b is moved by the alignment first."""
    sb = b.samples(samples)
    sa = a.samples(samples)
    if len(sb) == 0 or len(sa) == 0:
        raise ValueError("no samples")
    ia = a.index()
    transform = np.eye(4)
    if align in ("pca", "icp"):

        def score(m: np.ndarray) -> float:
            moved = apply_transform(m, sb.points[:: max(1, len(sb) // 2000)])
            return float(np.mean(ia.query(moved)[0]))

        transform = pca_align(sb.points, sb.weight, sa.points, sa.weight, score)
        if align == "icp":
            sub = sb.points[:: max(1, len(sb) // 5000)]
            transform = icp_align(sub, ia, transform)
    pb = apply_transform(transform, sb.points)
    db, qb, src_b = ia.query(pb)
    if a.brep is not None and isinstance(ia, SurfaceIndex):
        db, qb = refine_to_brep(a.brep, pb, db, qb, ia.labels_of(src_b), 3.0 * a.tess_tol_mm + 1e-6)
    sign_b = a.signs(pb, qb, src_b) if signed else None
    dev_b = db * sign_b if sign_b is not None else db
    labels_b = ia.labels_of(src_b) if isinstance(ia, SurfaceIndex) else np.zeros(len(pb), dtype=np.uint32)
    # a's samples against the moved b
    if b.kind == "surface":
        moved_b = Geom(kind="surface", verts=apply_transform(transform, b.verts), tris=b.tris, labels=b.labels)
    else:
        nb = None if b.normals is None else b.normals @ transform[:3, :3].T
        moved_b = Geom(kind="cloud", points=apply_transform(transform, b.points), normals=nb)
    ib = moved_b.index()
    da, qa, src_a = ib.query(sa.points)
    if b.brep is not None and isinstance(ib, SurfaceIndex) and np.allclose(transform, np.eye(4)):
        da, qa = refine_to_brep(b.brep, sa.points, da, qa, ib.labels_of(src_a), 3.0 * b.tess_tol_mm + 1e-6)
    dev_a = da
    if signed and a.kind == "surface":
        side = np.einsum("ij,ij->i", qa - sa.points, sa.normals)
        dev_a = np.where(side < 0, -da, da)
    return DeviationResult(
        b_points=pb,
        b_dev=dev_b,
        b_weight=sb.weight,
        b_ref_labels=labels_b,
        a_dev=dev_a,
        a_weight=sa.weight,
        signed=bool(signed and sign_b is not None),
        transform=transform,
    )


# --- closest pairs between primitive sets (clearance) ----------------------------------------------------------------


@dataclass
class Prims:
    """A primitive set for closest-pair queries: triangles (with labels), segments and points, in one frame."""

    tris: np.ndarray = field(default_factory=lambda: np.zeros((0, 3, 3)))
    tri_labels: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.uint32))
    segs: np.ndarray = field(default_factory=lambda: np.zeros((0, 2, 3)))
    seg_names: list[str] = field(default_factory=list)
    points: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))

    def vertices(self) -> np.ndarray:
        parts = [self.tris.reshape(-1, 3), self.segs.reshape(-1, 3), self.points]
        allv = np.concatenate([p for p in parts if len(p)]) if any(len(p) for p in parts) else np.zeros((0, 3))
        return np.unique(allv, axis=0) if len(allv) else allv

    def edges(self) -> np.ndarray:
        """Unique segments: triangle edges plus the polyline segments, (k, 2, 3)."""
        out = []
        if len(self.tris):
            e = np.concatenate([self.tris[:, [0, 1]], self.tris[:, [1, 2]], self.tris[:, [2, 0]]])
            a, b = e[:, 0], e[:, 1]
            gt = (a[:, 0] > b[:, 0]) | (
                (a[:, 0] == b[:, 0]) & ((a[:, 1] > b[:, 1]) | ((a[:, 1] == b[:, 1]) & (a[:, 2] > b[:, 2])))
            )
            key = np.hstack([np.where(gt[:, None], b, a), np.where(gt[:, None], a, b)])
            _, first = np.unique(key, axis=0, return_index=True)
            out.append(e[np.sort(first)])
        if len(self.segs):
            out.append(self.segs)
        return np.concatenate(out) if out else np.zeros((0, 2, 3))


def _segment_segment(p1: np.ndarray, q1: np.ndarray, p2: np.ndarray, q2: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Closest points between segments (p1, q1) and (p2, q2), row by row (Ericson 5.1.9, vectorised)."""
    d1, d2, r = q1 - p1, q2 - p2, p1 - p2
    a = np.einsum("ij,ij->i", d1, d1)
    e = np.einsum("ij,ij->i", d2, d2)
    f = np.einsum("ij,ij->i", d2, r)
    c = np.einsum("ij,ij->i", d1, r)
    b = np.einsum("ij,ij->i", d1, d2)
    denom = a * e - b * b
    eps = 1e-300
    with np.errstate(divide="ignore", invalid="ignore"):
        s = np.where(denom > eps, np.clip((b * f - c * e) / denom, 0.0, 1.0), 0.0)
        s = np.where(a <= eps, 0.0, s)
        t = np.where(e > eps, (b * s + f) / e, 0.0)
        s = np.where(t < 0.0, np.where(a > eps, np.clip(-c / a, 0.0, 1.0), 0.0), s)
        s = np.where(t > 1.0, np.where(a > eps, np.clip((b - c) / a, 0.0, 1.0), 0.0), s)
    t = np.clip(t, 0.0, 1.0)
    return p1 + d1 * s[:, None], p2 + d2 * t[:, None]


def closest_pair(
    a: Prims, b: Prims, search_mm: float
) -> tuple[float, np.ndarray | None, np.ndarray | None, int | None, int | None]:
    """(distance, point on a, point on b, a's triangle index or None, b's triangle index or None) of the closest
    pair between two primitive sets, exact (vertex-triangle and edge-edge pairs); (inf, None, ...) beyond
    search_mm."""
    best = (math.inf, None, None, None, None)

    def side(src: Prims, dst: Prims, flip: bool) -> None:
        nonlocal best
        verts = src.vertices()
        if len(verts) == 0:
            return
        if len(dst.tris):
            idx = SurfaceIndex(dst.tris.reshape(-1, 3), np.arange(len(dst.tris) * 3).reshape(-1, 3))
            d, q, t = idx.query(verts, upper=float(search_mm))
            if np.isfinite(d).any():
                i = int(np.nanargmin(np.where(np.isfinite(d), d, np.nan)))
                if d[i] < best[0]:
                    pa, pb = (q[i], verts[i]) if flip else (verts[i], q[i])
                    ta, tb = (int(t[i]), None) if flip else (None, int(t[i]))
                    best = (float(d[i]), pa, pb, ta, tb)
        targets = []
        if len(dst.segs):
            targets.append(dst.segs)
        if targets:
            segs = np.concatenate(targets)
            idx2 = SegmentIndex(segs[:, 0], segs[:, 1])
            d, q, _ = idx2.query(verts)
            i = int(np.argmin(d))
            if d[i] < best[0] and d[i] <= search_mm:
                pa, pb = (q[i], verts[i]) if flip else (verts[i], q[i])
                best = (float(d[i]), pa, pb, None, None)
        if len(dst.points):
            from scipy.spatial import cKDTree

            d, j = cKDTree(dst.points).query(verts, k=1)
            i = int(np.argmin(d))
            if d[i] < best[0] and d[i] <= search_mm:
                pa, pb = (dst.points[j[i]], verts[i]) if flip else (verts[i], dst.points[j[i]])
                best = (float(d[i]), pa, pb, None, None)

    side(a, b, False)
    side(b, a, True)
    ea, eb = a.edges(), b.edges()
    if len(ea) and len(eb):
        from scipy.spatial import cKDTree

        reach = (best[0] if math.isfinite(best[0]) else float(search_mm)) + 1e-9
        ra = float(np.max(np.linalg.norm(ea[:, 1] - ea[:, 0], axis=1))) / 2.0
        rb = float(np.max(np.linalg.norm(eb[:, 1] - eb[:, 0], axis=1))) / 2.0
        ta = cKDTree(ea.mean(axis=1))
        tb = cKDTree(eb.mean(axis=1))
        pairs = ta.query_ball_tree(tb, r=reach + ra + rb)
        ii = np.fromiter((i for i, js in enumerate(pairs) for _ in js), dtype=np.int64)
        jj = np.fromiter((j for js in pairs for j in js), dtype=np.int64)
        for s0 in range(0, len(ii), _CHUNK_PAIRS):
            i_, j_ = ii[s0 : s0 + _CHUNK_PAIRS], jj[s0 : s0 + _CHUNK_PAIRS]
            ca, cb = _segment_segment(ea[i_, 0], ea[i_, 1], eb[j_, 0], eb[j_, 1])
            d = np.linalg.norm(ca - cb, axis=1)
            k = int(np.argmin(d)) if len(d) else -1
            if k >= 0 and d[k] < best[0] - 1e-12:
                best = (float(d[k]), ca[k], cb[k], None, None)
    if not math.isfinite(best[0]) or best[0] > search_mm:
        return math.inf, None, None, None, None
    return best


# --- 2D outlines -----------------------------------------------------------------------------------------------------


def _boundary_samples(geom: Any, spacing: float) -> tuple[np.ndarray, list[np.ndarray]]:
    """Points along a shapely (multi)polygon's boundary rings at about `spacing`, every vertex included; and the
    rings as (k, 2) arrays."""
    rings: list[np.ndarray] = []
    polys = list(getattr(geom, "geoms", [geom]))
    for poly in polys:
        if poly.is_empty:
            continue
        rings.append(np.asarray(poly.exterior.coords, dtype=np.float64))
        rings.extend(np.asarray(r.coords, dtype=np.float64) for r in poly.interiors)
    pts = []
    for ring in rings:
        a, b = ring[:-1], ring[1:]
        length = np.linalg.norm(b - a, axis=1)
        k = np.maximum(1, np.ceil(length / spacing)).astype(np.int64)
        for i in range(len(a)):
            t = np.arange(k[i]) / k[i]
            pts.append(a[i] + (b[i] - a[i]) * t[:, None])
    return (np.concatenate(pts) if pts else np.zeros((0, 2))), rings


def outline_deviation(a_geom: Any, b_geom: Any, *, samples: int = 20000) -> dict[str, Any]:
    """Compare two 2D regions (shapely geometries): outline distances (a_to_b over a's boundary, b_to_a over b's,
    exact point-to-segment distances on dense boundary samples with every vertex), signed b deviations (+ outside
    a), and overlap_ratio = area(a and b) / area(a or b)."""
    if a_geom.is_empty or b_geom.is_empty:
        raise ValueError("an outline is empty")
    perim = float(a_geom.length + b_geom.length)
    spacing = max(perim / max(int(samples), 100), 1e-6)
    pa, rings_a = _boundary_samples(a_geom, spacing)
    pb, rings_b = _boundary_samples(b_geom, spacing)
    seg_a = np.concatenate([np.stack([r[:-1], r[1:]], axis=1) for r in rings_a])
    seg_b = np.concatenate([np.stack([r[:-1], r[1:]], axis=1) for r in rings_b])
    ia = SegmentIndex(seg_a[:, 0], seg_a[:, 1])
    ib = SegmentIndex(seg_b[:, 0], seg_b[:, 1])
    d_ab, _, _ = ib.query(pa)
    d_ba, _, _ = ia.query(pb)
    import shapely

    inside = shapely.contains_xy(a_geom, pb[:, 0], pb[:, 1])
    signed = np.where(inside, -d_ba, d_ba)
    inter = float(a_geom.intersection(b_geom).area)
    union = float(a_geom.union(b_geom).area)
    # each boundary sample represents the length to the next sample
    w = np.full(len(pb), float(b_geom.length) / max(len(pb), 1))
    return {
        "a_to_b": d_ab,
        "b_to_a": d_ba,
        "b_signed": signed,
        "b_points": pb,
        "b_weight": w,
        "overlap_ratio": inter / union if union > 0 else 0.0,
    }


# --- clearance between two entity sets -------------------------------------------------------------------------------


@dataclass
class Operand:
    """One side of a clearance query, already placed in the common frame.

    kind is solid (bodies or parts), faces, edges or points. B-rep operands carry `shape` (a TopoDS shape moved by
    the frame) and `brep` (to name the faces it touches); every operand carries `prims` (triangles, segments,
    points) and, for solids, `manifolds` (closed meshes for the interference volume). `names` maps triangle labels
    to entity names; `prefix` is the part qualifier ("lid/") of assembly parts."""

    kind: str
    prims: Prims
    names: Any = None
    manifolds: list[Any] = field(default_factory=list)
    shape: Any = None
    brep: Any = None
    prefix: str = ""
    tess_tol_mm: float = 0.0
    frame: np.ndarray | None = None  # placement of a B-rep part (its shape was moved by it)

    def name_of(self, label: int | None) -> str | None:
        if label is None or self.names is None or not label:
            return None
        nm = self.names.name(int(label))
        return None if nm is None else self.prefix + nm


@dataclass
class ClearanceResult:
    """Smallest gap (0 when the solids overlap), interference volume, closest points and the entities there."""

    min_gap_mm: float
    interference_mm3: float
    point_a: np.ndarray | None
    point_b: np.ndarray | None
    ref_a: str | None
    ref_b: str | None
    exact: bool


def _manifold_volume_common(a: Sequence[Any], b: Sequence[Any]) -> tuple[float, np.ndarray | None]:
    """(volume, centroid) of the intersection of the unions of two lists of manifolds."""
    import manifold3d

    if not a or not b:
        return 0.0, None
    ua = a[0] if len(a) == 1 else manifold3d.Manifold.batch_boolean(list(a), manifold3d.OpType.Add)
    ub = b[0] if len(b) == 1 else manifold3d.Manifold.batch_boolean(list(b), manifold3d.OpType.Add)
    common = manifold3d.Manifold.batch_boolean([ua, ub], manifold3d.OpType.Intersect)
    vol = float(common.volume())
    if vol <= 0 or common.is_empty():
        return 0.0, None
    mm = common.to_mesh64()
    v = np.asarray(mm.vert_properties, dtype=np.float64)[:, :3]
    t = np.asarray(mm.tri_verts, dtype=np.int64)
    p0, p1, p2 = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    w = np.einsum("ij,ij->i", p0, np.cross(p1, p2)) / 6.0
    cen = ((p0 + p1 + p2) / 4.0 * w[:, None]).sum(axis=0) / w.sum() if w.sum() != 0 else v.mean(axis=0)
    return vol, cen


def _brep_common_volume(a: Any, b: Any) -> tuple[float, np.ndarray | None]:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    op = BRepAlgoAPI_Common(a, b)
    if not op.IsDone():
        return 0.0, None
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(op.Shape(), props)
    vol = float(props.Mass())
    if vol <= 0:
        return 0.0, None
    c = props.CentreOfMass()
    return vol, np.array([c.X(), c.Y(), c.Z()])


def _face_normal_at(face: Any, point: np.ndarray) -> np.ndarray | None:
    """The outward unit normal of a B-rep face at the projection of `point` (face orientation honoured)."""
    from OCP.BRep import BRep_Tool
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCP.GeomLProp import GeomLProp_SLProps
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_REVERSED

    got = _project_one(BRep_Tool.Surface_s(face), point, GeomAPI_ProjectPointOnSurf, GeomLProp_SLProps, gp_Pnt)
    if got is None:
        return None
    n = np.asarray(got[1], dtype=np.float64)
    return -n if face.Orientation() == TopAbs_REVERSED else n


def _brep_support_name(operand: Operand, support: Any, point: np.ndarray, toward: np.ndarray) -> str | None:
    """The name of the face of a (moved) B-rep operand at a closest point: the support face itself, or, when the
    support is an edge or a vertex, its adjacent face whose outward normal points most along `toward` (matched by
    TShape, IsPartner, so the placement does not matter)."""
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX

    brep = operand.brep
    if brep is None:
        return None
    topo = brep._topo()
    kind = support.ShapeType()
    candidates: list[int] = []
    if kind == TopAbs_FACE:
        candidates = [i for i, f in enumerate(brep.faces()) if f.IsPartner(support)]
    elif kind == TopAbs_EDGE:
        for i, e in enumerate(brep.edges()):
            if e.IsPartner(support):
                candidates = sorted(set(topo.edge_faces[i]))
                break
    elif kind == TopAbs_VERTEX:
        vfaces, _ = topo.vertex_adjacency()
        for i, v in enumerate(brep.vertices()):
            if v.IsPartner(support):
                candidates = list(vfaces[i])
                break
    if not candidates:
        return None
    if len(candidates) > 1:
        frame = operand.frame
        local, direction = np.asarray(point, dtype=np.float64), np.asarray(toward, dtype=np.float64)
        if frame is not None:
            rot = frame[:3, :3]
            local = rot.T @ (local - frame[:3, 3])
            direction = rot.T @ direction
        faces = brep.faces()
        scores = []
        for fid in candidates:
            n = _face_normal_at(faces[fid], local)
            scores.append(-np.inf if n is None else float(n @ direction))
        candidates = [candidates[int(np.argmax(scores))]]
    nm = brep.names.name(candidates[0])
    return None if nm is None else operand.prefix + nm


def clearance(a: Operand, b: Operand, search_mm: float) -> ClearanceResult:
    """The clearance between two operands: exact B-rep (BRepExtrema_DistShapeShape, BRepAlgoAPI_Common) when both
    are B-reps, else on meshes (Manifold.min_gap for solids, exact vertex-triangle and edge-edge closest pairs for
    the points, Manifold intersection for the interference volume). Gaps beyond search_mm read search_mm."""
    if a.shape is not None and b.shape is not None:
        return _clearance_brep(a, b, search_mm)
    return _clearance_mesh(a, b, search_mm)


def _clearance_brep(a: Operand, b: Operand, search_mm: float) -> ClearanceResult:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape, BRepExtrema_IsInFace

    dist = BRepExtrema_DistShapeShape(a.shape, b.shape)
    if not dist.IsDone() or dist.NbSolution() == 0:
        return ClearanceResult(float(search_mm), 0.0, None, None, None, None, True)
    value = float(dist.Value())
    # every solution has the same distance: prefer one whose supports are faces on both sides (names of faces)
    best, best_score = 1, -1
    for i in range(1, dist.NbSolution() + 1):
        score = int(dist.SupportTypeShape1(i) == BRepExtrema_IsInFace) + int(
            dist.SupportTypeShape2(i) == BRepExtrema_IsInFace
        )
        if score > best_score:
            best, best_score = i, score
    pa, pb = dist.PointOnShape1(best), dist.PointOnShape2(best)
    point_a = np.array([pa.X(), pa.Y(), pa.Z()])
    point_b = np.array([pb.X(), pb.Y(), pb.Z()])
    ref_a = _brep_support_name(a, dist.SupportOnShape1(best), point_a, point_b - point_a)
    ref_b = _brep_support_name(b, dist.SupportOnShape2(best), point_b, point_a - point_b)
    vol = 0.0
    if a.kind == "solid" and b.kind == "solid" and value <= 1e-7 * (1.0 + float(search_mm)):
        vol, cen = _brep_common_volume(a.shape, b.shape)
        if vol > 0 and cen is not None and dist.InnerSolution():
            point_a = point_b = cen
    if vol > 0:
        value = 0.0
    if value > search_mm:
        return ClearanceResult(float(search_mm), vol, None, None, None, None, True)
    return ClearanceResult(value, vol, point_a, point_b, ref_a, ref_b, True)


def _clearance_mesh(a: Operand, b: Operand, search_mm: float) -> ClearanceResult:
    vol, cen = 0.0, None
    if a.kind == "solid" and b.kind == "solid" and a.manifolds and b.manifolds:
        vol, cen = _manifold_volume_common(a.manifolds, b.manifolds)
    if vol > 0 and cen is not None:
        ref_a = _nearest_name(a, cen)
        ref_b = _nearest_name(b, cen)
        return ClearanceResult(0.0, vol, cen, cen.copy(), ref_a, ref_b, False)
    d, pa, pb, _, _ = closest_pair(a.prims, b.prims, float(search_mm))
    if a.kind == "solid" and b.kind == "solid" and a.manifolds and b.manifolds:
        gap = min(float(ma.min_gap(mb, float(search_mm))) for ma in a.manifolds for mb in b.manifolds)
        if math.isfinite(d):
            d = min(d, gap) if gap < d - 1e-9 else d
        elif gap < search_mm:
            d = gap
    if not math.isfinite(d) or pa is None or pb is None:
        return ClearanceResult(float(search_mm) if not math.isfinite(d) else d, 0.0, None, None, None, None, False)
    ref_a = _facing_name(a, pa, pb - pa)
    ref_b = _facing_name(b, pb, pa - pb)
    return ClearanceResult(float(d), 0.0, pa, pb, ref_a, ref_b, False)


def _facing_name(operand: Operand, point: np.ndarray, toward: np.ndarray) -> str | None:
    """The name of the operand's face at `point` whose outward normal points most along `toward` (a closest point
    on an edge or corner touches several faces); None for operands without named triangles."""
    tris = operand.prims.tris
    if not len(tris) or not len(operand.prims.tri_labels):
        return None
    p = np.asarray(point, dtype=np.float64).reshape(1, 3)
    q = point_triangle(np.repeat(p, len(tris), axis=0), tris[:, 0], tris[:, 1], tris[:, 2])
    d = np.linalg.norm(q - p, axis=1)
    near = np.flatnonzero(d <= float(d.min()) + 1e-9 * (1.0 + float(np.abs(tris).max())))
    normals, _, _ = tri_geometry(tris.reshape(-1, 3), np.arange(len(tris) * 3).reshape(-1, 3))
    t = np.asarray(toward, dtype=np.float64)
    norm = float(np.linalg.norm(t))
    if norm > 0 and len(near) > 1:
        near = near[np.argsort(-(normals[near] @ (t / norm)), kind="stable")]
    return operand.name_of(int(operand.prims.tri_labels[near[0]]))


def _nearest_name(operand: Operand, point: np.ndarray) -> str | None:
    """The name of the operand's triangle nearest to a point."""
    return _facing_name(operand, point, np.zeros(3))
