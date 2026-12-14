"""Distances between surfaces, point clouds and outlines (measure.deviation, measure.clearance) and the geometry
helpers the advanced measurements share: stratified area-weighted surface samples, exact closest points on triangle
and segment sets (cKDTree candidates plus exact point-triangle distances), exact B-rep projection of samples, PCA and
ICP alignment (SVD), 2D outline comparison (shapely), B-rep ids and adjacency from the model's public face, edge and
vertex lists, and the clearance operands and algorithms.

Conventions: deviations are positive where `b` lies outside `a`, read along a's outward normal (b bulging out of a
is +, b sunk into a is -); samples are deterministic (stratified along the cumulative area, a golden-ratio sequence
across each triangle), so results and golden files do not depend on a random seed. scipy, shapely and OCP are
imported inside functions.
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
    "BrepTopo",
    "ClearanceResult",
    "Geom",
    "Operand",
    "Prims",
    "Samples",
    "SegmentIndex",
    "SurfaceIndex",
    "apply_transform",
    "clearance",
    "clearance_operand",
    "closest_pair",
    "deviation_3d",
    "first_crossing",
    "icp_align",
    "is_brep_selection",
    "manifold_prims",
    "outline_deviation",
    "part_names",
    "pca_align",
    "point_segment",
    "point_triangle",
    "project_to_brep",
    "refine_to_brep",
    "rotation_to",
    "shape_list",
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


def sig2_up(x: float) -> float:
    """A declared accuracy bound rounded up to 2 significant digits (5.8855e-05 -> 5.9e-05, 0.025 -> 0.025), so
    envelopes carry no float noise and the bound never shrinks."""
    v = float(x)
    if not math.isfinite(v) or v <= 0.0:
        return v
    q = 10.0 ** (math.floor(math.log10(v)) - 1)
    return float(f"{math.ceil(v / q - 1e-9) * q:.2g}")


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
        self,
        points: np.ndarray,
        *,
        upper: np.ndarray | float | None = None,
        early: np.ndarray | float | None = None,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(distance, closest point, source triangle index) per point. `upper` (optional) bounds the search: points
        farther than it get inf and no closest point (nan). `early` (optional): a point whose nearest candidates
        already hold a surface point closer than early[i] returns that point unproven (a point inside a ball of
        that radius, not necessarily the closest: what the shrinking-ball iteration needs)."""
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
        if early is not None:
            unproven &= ~(dist < np.broadcast_to(np.asarray(early, dtype=np.float64), (n,)))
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


MAX_GENERIC = 20_000  # points projected onto faces without a closed form (OCCT, about 0.6 ms each) per call


def project_to_brep(
    brep: BrepModel, points: np.ndarray, normals: np.ndarray, labels: np.ndarray, *, max_other: int = MAX_GENERIC
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Samples of a tessellated B-rep moved onto its exact faces: (points, outward unit normals, exact mask).

    `labels` are tessellation labels (B-rep face id + 1). Planes, cylinders, spheres, cones and tori are projected in
    closed form; other faces through GeomAPI_ProjectPointOnSurf (at most `max_other` points; the rest, and points
    OCCT cannot project, keep their facet point and normal and are False in the exact mask: callers count them).
    Normal signs follow the facet normals, which point outward."""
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
    """(points, surface normals) of points projected onto a face's surface by OCCT (one projector initialised on
    the face's UV bounds, reused for every point); nan rows where OCCT finds no projection."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepTools import BRepTools
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCP.GeomLProp import GeomLProp_SLProps
    from OCP.gp import gp_Pnt

    surf = BRep_Tool.Surface_s(face)
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    out_p = np.full_like(pts, np.nan)
    out_n = np.full_like(pts, np.nan)
    try:
        proj = GeomAPI_ProjectPointOnSurf()
        proj.Init(surf, u0, u1, v0, v1)
    except Exception:  # noqa: BLE001  OCP failures have no common base class
        return out_p, out_n
    for i, q in enumerate(np.asarray(pts, dtype=np.float64)):
        got = _perform(proj, surf, q, GeomLProp_SLProps, gp_Pnt)
        if got is not None:
            out_p[i], out_n[i] = got
    return out_p, out_n


def _perform(proj: Any, surf: Any, q: np.ndarray, props_cls: Any, pnt: Any) -> tuple[Any, Any] | None:
    """(point, normal) of q projected by an initialised GeomAPI_ProjectPointOnSurf, or None when OCCT finds none."""
    try:
        proj.Perform(pnt(float(q[0]), float(q[1]), float(q[2])))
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
    inexact: int = 0  # B-rep samples left on the tessellation (no exact projection): within tess_tol_mm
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
            pts, nrm, exact = project_to_brep(self.brep, s.points, s.normals, s.labels)
            self.inexact += int((~exact).sum())
            s = Samples(pts, nrm, s.tri, s.labels, s.weight)
        return s

    def vertices(self) -> np.ndarray:
        """Points where a one-sided maximum can hide between samples: a mesh's vertices (a spike's tip is one); a
        B-rep's vertices and points along its edges (sagitta 0.01 mm, at most 5 deg a step; its smooth faces are
        covered by the samples); a cloud's points."""
        if self.kind == "cloud":
            return self.points
        if self.brep is not None:
            return _brep_corner_points(self.brep)
        used = np.unique(np.asarray(self.tris, dtype=np.int64))
        return np.asarray(self.verts, dtype=np.float64)[used]

    def cover_radius(self, samples: Samples) -> float:
        """About how far the largest sampled distance from this surface may lie below the true one: the sample
        spacing sqrt(2 A / n) (each of the n area-weighted samples stands for A / n mm2; distances are 1-Lipschitz).
        0 for clouds (every point is measured)."""
        if self.kind == "cloud" or not len(samples):
            return 0.0
        return float(math.sqrt(2.0 * float(np.sum(samples.weight)) / len(samples)))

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


def _brep_corner_points(brep: Any) -> np.ndarray:
    """The vertices of a B-rep and points along its edges (circles in steps of at most 5 deg and 0.01 mm sagitta,
    other curves by deflection), from the public edge and vertex lists."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line

    pts: list[tuple[float, float, float]] = [tuple(brep.vertex_point(i)) for i in range(len(brep.vertices()))]
    for edge in brep.edges():
        ad = BRepAdaptor_Curve(edge)
        u0, u1 = float(ad.FirstParameter()), float(ad.LastParameter())
        kind = ad.GetType()
        if kind == GeomAbs_Line:
            continue  # its ends are vertices
        if kind == GeomAbs_Circle:
            r = float(ad.Circle().Radius())
            step = math.radians(5.0)
            if r > 0.01:
                step = min(step, 2.0 * math.acos(1.0 - 0.01 / r))
            params = list(np.linspace(u0, u1, max(2, math.ceil(abs(u1 - u0) / step - 1e-9)) + 1))
        else:
            disc = GCPnts_QuasiUniformDeflection(ad, 0.01, u0, u1)
            params = [disc.Parameter(i) for i in range(1, disc.NbPoints() + 1)] if disc.IsDone() else [u0, u1]
        for u in params:
            q = ad.Value(float(u))
            pts.append((q.X(), q.Y(), q.Z()))
    return np.asarray(pts, dtype=np.float64).reshape(-1, 3)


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
    brep: Any,
    points: np.ndarray,
    dist: np.ndarray,
    closest: np.ndarray,
    labels: np.ndarray,
    tol_mm: float,
    index: SurfaceIndex | None = None,
) -> tuple[np.ndarray, np.ndarray, int]:
    """Distances to a tessellated B-rep made exact: each point is projected onto the exact surface of the face its
    nearest triangle belongs to (labels = face id + 1); the projection replaces the tessellation's closest point when
    it lies within tol_mm of it, or (with the tessellation's `index`) within tol_mm of the tessellation itself, so
    on the trimmed face (off it, beyond a face boundary, the tessellation distance stays). Returns
    (distances, closest points, how many points kept a tessellation distance off a planar face: those are within
    the chord tolerance; a planar face's tessellation is exact)."""
    p = np.asarray(points, dtype=np.float64)
    q = np.asarray(closest, dtype=np.float64)
    ok = np.isfinite(dist) & np.all(np.isfinite(q), axis=1)
    if not ok.any():
        return dist, closest, 0
    approx = q[ok] - p[ok]
    nrm = approx / np.maximum(np.linalg.norm(approx, axis=1), 1e-300)[:, None]
    lab = np.asarray(labels)[ok]
    proj, _, exact = project_to_brep(brep, p[ok], nrm, lab)
    near = exact & (np.linalg.norm(proj - q[ok], axis=1) <= tol_mm)
    if index is not None and (exact & ~near).any():
        recheck = np.flatnonzero(exact & ~near)
        on, _, _ = index.query(proj[recheck], upper=tol_mm)
        near[recheck[np.isfinite(on)]] = True
    out_d, out_q = np.array(dist, dtype=np.float64), np.array(q)
    idx = np.flatnonzero(ok)[near]
    out_q[idx] = proj[near]
    out_d[idx] = np.linalg.norm(proj[near] - p[idx], axis=1)
    faces = brep.faces() if brep.sheet is None else []
    planar = {
        int(x): 0 <= int(x) - 1 < len(faces) and _surface_params(faces[int(x) - 1])[0] == "plane"
        for x in np.unique(lab)
    }
    kept = ~near & ~np.array([planar[int(x)] for x in lab], dtype=bool)
    return out_d, out_q, int(kept.sum())


@dataclass
class DeviationResult:
    """Distances of a 3D comparison. The deviation statistics are read at `points` (b's samples or points; a's
    points when a is a point cloud and b a surface) with signed (or unsigned) values of b relative to a; plus both
    one-sided maxima (samples and vertices, or every point of a cloud) and how far each may lie below the truth."""

    points: np.ndarray
    dev: np.ndarray  # deviation of b relative to a at `points` (+ where b lies outside a)
    weight: np.ndarray
    ref_labels: np.ndarray  # a's label at the nearest point (0 when unknown)
    a_to_b_max: float  # largest distance from a (samples and vertices, or every point) to b
    b_to_a_max: float
    a_cover: float  # the true a_to_b maximum lies at most this much above a_to_b_max (0: every point measured)
    b_cover: float
    signed: bool
    transform: np.ndarray
    inexact: int  # samples and points left with a tessellation distance (within the chord tolerance)


def _query_exact(
    geom: Geom, index: Any, points: np.ndarray, moved: bool
) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """(distance, closest point, source, inexact count) of points against a geometry's index, made exact on its
    B-rep faces (only when the geometry was not moved by an alignment)."""
    d, q, src = index.query(points)
    kept = 0
    if geom.brep is not None and isinstance(index, SurfaceIndex) and not moved:
        d, q, kept = refine_to_brep(geom.brep, points, d, q, index.labels_of(src), 3.0 * geom.tess_tol_mm + 1e-6, index)
    return d, q, src, kept


def _vertex_max(target: Geom, index: Any, verts: np.ndarray, moved: bool, sampled: np.ndarray) -> tuple[float, int]:
    """(the largest distance over the exact samples and the vertices, inexact count): a vertex's tessellation
    distance is within the chord of the exact one, so only vertices that could beat the samples' maximum are
    projected exactly (few, so the OCCT budget is not spent on the rest)."""
    floor = float(np.nanmax(np.abs(sampled))) if len(sampled) else 0.0
    d, q, src = index.query(verts)
    if target.brep is None or not isinstance(index, SurfaceIndex) or moved:
        return max(floor, float(np.nanmax(d)) if len(d) else 0.0), 0
    margin = 3.0 * target.tess_tol_mm + 1e-6
    cand = np.flatnonzero(d >= floor - margin)
    if not len(cand):
        return floor, 0
    dc, _, kept = refine_to_brep(target.brep, verts[cand], d[cand], q[cand], index.labels_of(src[cand]), margin, index)
    return max(floor, float(np.nanmax(dc))), kept


def deviation_3d(
    a: Geom,
    b: Geom,
    *,
    samples: int,
    align: str = "none",
    signed: bool = True,
) -> DeviationResult:
    """Deviation of b from a, b moved by the alignment first. The statistics are b's samples against a's surface
    (sign: outside a is positive); when a is a point cloud and b a surface, a's points against b's surface instead
    (the cloud's points are the data; the sign is b's, flipped: a point inside b means b lies outside a). Both
    one-sided maxima also measure the vertices of a surface (a spike's tip is a vertex)."""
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
    aligned = not np.allclose(transform, np.eye(4))
    pb = apply_transform(transform, sb.points)
    db, qb, src_b, kept_b = _query_exact(a, ia, pb, False)
    # a's samples against the moved b
    if b.kind == "surface":
        moved_b = Geom(
            kind="surface",
            verts=apply_transform(transform, b.verts),
            tris=b.tris,
            labels=b.labels,
            solid=None if aligned else b.solid,
            brep=b.brep,
            tess_tol_mm=b.tess_tol_mm,
        )
    else:
        nb = None if b.normals is None else b.normals @ transform[:3, :3].T
        moved_b = Geom(kind="cloud", points=apply_transform(transform, b.points), normals=nb)
    ib = moved_b.index()
    da, qa, src_a, kept_a = _query_exact(moved_b, ib, sa.points, aligned)
    # vertices: the one-sided maxima are taken over samples and vertices
    b_to_a, kept_vb = (
        _vertex_max(a, ia, apply_transform(transform, b.vertices()), False, db)
        if b.kind == "surface"
        else (float(np.nanmax(np.abs(db))), 0)
    )
    a_to_b, kept_va = (
        _vertex_max(moved_b, ib, a.vertices(), aligned, da)
        if a.kind == "surface"
        else (float(np.nanmax(np.abs(da))), 0)
    )
    inexact = a.inexact + b.inexact + kept_a + kept_b + kept_va + kept_vb
    if a.kind == "cloud" and b.kind == "surface":
        # the cloud's points are the data: read them against b's surface, b's sign flipped
        side = moved_b.signs(sa.points, qa, src_a) if signed else None
        dev = da if side is None else -side * da
        return DeviationResult(
            points=sa.points,
            dev=dev,
            weight=sa.weight,
            ref_labels=np.zeros(len(sa.points), dtype=np.uint32),
            a_to_b_max=a_to_b,
            b_to_a_max=b_to_a,
            a_cover=0.0,
            b_cover=b.cover_radius(sb),
            signed=bool(signed and side is not None),
            transform=transform,
            inexact=inexact,
        )
    sign_b = a.signs(pb, qb, src_b) if signed else None
    dev_b = db * sign_b if sign_b is not None else db
    labels_b = ia.labels_of(src_b) if isinstance(ia, SurfaceIndex) else np.zeros(len(pb), dtype=np.uint32)
    return DeviationResult(
        points=pb,
        dev=dev_b,
        weight=sb.weight,
        ref_labels=labels_b,
        a_to_b_max=a_to_b,
        b_to_a_max=b_to_a,
        a_cover=a.cover_radius(sa),
        b_cover=b.cover_radius(sb),
        signed=bool(signed and sign_b is not None),
        transform=transform,
        inexact=inexact,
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


def _segment_triangle_hits(
    p0: np.ndarray, p1: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """(hit mask, hit points) of segments (p0, p1) against triangles (a, b, c), row by row (Moller-Trumbore,
    vectorised); a segment lying in a triangle's plane is no hit (its crossing shows as an edge-edge distance 0)."""
    d = p1 - p0
    e1, e2 = b - a, c - a
    h = np.cross(d, e2)
    det = np.einsum("ij,ij->i", e1, h)
    scale = np.linalg.norm(d, axis=1) * np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1)
    ok = np.abs(det) > 1e-12 * np.maximum(scale, 1e-300)
    with np.errstate(divide="ignore", invalid="ignore"):
        f = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
        s = p0 - a
        u = f * np.einsum("ij,ij->i", s, h)
        q = np.cross(s, e1)
        v = f * np.einsum("ij,ij->i", d, q)
        t = f * np.einsum("ij,ij->i", e2, q)
    eps = 1e-12
    hit = ok & (u >= -eps) & (v >= -eps) & (u + v <= 1.0 + eps) & (t >= -eps) & (t <= 1.0 + eps)
    return hit, p0 + d * np.clip(t, 0.0, 1.0)[:, None]


def first_crossing(segs: np.ndarray, tris: np.ndarray) -> np.ndarray | None:
    """A point where one of the segments (k, 2, 3) pierces one of the triangles (m, 3, 3), or None (the smallest such
    point in (x, y, z) order, so the answer is deterministic). Long segments are cut into pieces no longer than the
    triangle index's cell size; a piece can only cross the surface when an end lies within half its length of it,
    and only triangles whose centroid lies within half the piece plus the triangle radius are tested exactly."""
    segs = np.asarray(segs, dtype=np.float64).reshape(-1, 2, 3)
    tris = np.asarray(tris, dtype=np.float64).reshape(-1, 3, 3)
    if not len(segs) or not len(tris):
        return None
    allp = np.concatenate([segs.reshape(-1, 3), tris.reshape(-1, 3)])
    size = float(np.linalg.norm(allp.max(axis=0) - allp.min(axis=0))) or 1.0
    index = SurfaceIndex(tris.reshape(-1, 3), np.arange(len(tris) * 3).reshape(-1, 3), max_edge=size / 20.0)
    piece = size / 20.0
    length = np.linalg.norm(segs[:, 1] - segs[:, 0], axis=1)
    count = np.maximum(1, np.ceil(length / piece)).astype(np.int64)
    rep = np.repeat(np.arange(len(segs)), count)
    k = np.concatenate([np.arange(m) for m in count])
    frac0, frac1 = (k / count[rep])[:, None], ((k + 1) / count[rep])[:, None]
    d = segs[rep, 1] - segs[rep, 0]
    p0, p1 = segs[rep, 0] + d * frac0, segs[rep, 0] + d * frac1
    half = 0.5 * np.linalg.norm(p1 - p0, axis=1)
    reach = float(half.max()) + 1e-12
    d0, _, _ = index.query(p0, upper=reach)
    d1, _, _ = index.query(p1, upper=reach)
    cand = np.flatnonzero(np.minimum(d0, d1) <= half + 1e-12)
    if not len(cand):
        return None
    mids = 0.5 * (p0[cand] + p1[cand])
    found: list[np.ndarray] = []
    for s0 in range(0, len(cand), 2048):
        idx = cand[s0 : s0 + 2048]
        near = index.tree.query_ball_point(mids[s0 : s0 + 2048], r=half[idx] + index.radius + 1e-12)
        counts = np.fromiter((len(x) for x in near), dtype=np.int64, count=len(near))
        total = int(counts.sum())
        if not total:
            continue
        ti = np.fromiter((j for x in near for j in x), dtype=np.int64, count=total)
        si = np.repeat(idx, counts)
        for c0 in range(0, total, _CHUNK_PAIRS):
            t_, s_ = ti[c0 : c0 + _CHUNK_PAIRS], si[c0 : c0 + _CHUNK_PAIRS]
            hit, pts = _segment_triangle_hits(p0[s_], p1[s_], index.a[t_], index.b[t_], index.c[t_])
            if hit.any():
                found.append(pts[hit])
    if not found:
        return None
    pts = np.concatenate(found)
    return pts[np.lexsort((pts[:, 2], pts[:, 1], pts[:, 0]))[0]]


def closest_pair(
    a: Prims, b: Prims, search_mm: float
) -> tuple[float, np.ndarray | None, np.ndarray | None, int | None, int | None]:
    """(distance, point on a, point on b, a's triangle index or None, b's triangle index or None) of the closest
    pair between two primitive sets, exact: vertex-triangle and edge-edge pairs, and 0 where an edge of one set
    pierces a triangle of the other (two crossing surfaces touch no vertex); (inf, None, ...) beyond search_mm."""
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
    if not best[0] <= 0.0:
        hit = first_crossing(ea, b.tris) if len(ea) and len(b.tris) else None
        if hit is None and len(eb) and len(a.tris):
            hit = first_crossing(eb, a.tris)
        if hit is not None:
            return 0.0, hit, hit.copy(), None, None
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


# --- B-rep topology from the public face, edge and vertex lists ------------------------------------------------------


def shape_list(shape: Any, kind: Any) -> list[Any]:
    """The sub-shapes of one kind (TopAbs_SOLID, TopAbs_FACE, ...) of a shape in TopExp.MapShapes order, each once
    (the order the kernel numbers bodies, faces and edges in)."""
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
    from OCP.TopExp import TopExp

    m = IndexedMap()
    TopExp.MapShapes_s(shape, kind, m)
    return [m.FindKey(i) for i in range(1, m.Extent() + 1)]


class BrepTopo:
    """Ids and adjacency of a BrepModel, built from its public faces(), edges() and vertices() lists (an id is the
    index in that list): face_id, edge_id and vertex_id of a sub-shape, the faces of every edge (a seam edge lists
    its face twice) and of every vertex, and the faces of each solid of model.solid() (solids in TopExp order)."""

    def __init__(self, model: Any) -> None:
        from OCP.collections import IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as DMap
        from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
        from OCP.TopExp import TopExp

        self.model = model
        self.faces = model.faces()
        self.edges = model.edges()
        self.vertices = model.vertices()
        self._maps = []
        for items in (self.faces, self.edges, self.vertices):
            m = IndexedMap()
            for s in items:
                m.Add(s)
            self._maps.append(m)
        ef = DMap()
        TopExp.MapShapesAndAncestors_s(model.shape, TopAbs_EDGE, TopAbs_FACE, ef)
        self.edge_faces = [self._face_ids(ef, e) for e in self.edges]
        vf = DMap()
        TopExp.MapShapesAndUniqueAncestors_s(model.shape, TopAbs_VERTEX, TopAbs_FACE, vf)
        self.vertex_faces = [sorted(set(self._face_ids(vf, v))) for v in self.vertices]

    def _face_ids(self, dmap: Any, key: Any) -> list[int]:
        if not dmap.Contains(key):
            return []
        return [i for i in (self.face_id(f) for f in dmap.FindFromKey(key)) if i >= 0]

    def face_id(self, face: Any) -> int:
        """The face id of a TopoDS_Face (-1 when it is not a face of the model)."""
        return int(self._maps[0].FindIndex(face)) - 1

    def edge_id(self, edge: Any) -> int:
        """The edge id of a TopoDS_Edge (-1 for degenerate or foreign edges)."""
        return int(self._maps[1].FindIndex(edge)) - 1

    def vertex_id(self, vertex: Any) -> int:
        """The vertex id of a TopoDS_Vertex (-1 when foreign)."""
        return int(self._maps[2].FindIndex(vertex)) - 1

    def solid_faces(self, ids: Sequence[int]) -> set[int]:
        """Face ids of the selected solids (body ids) of model.solid()."""
        from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID

        solids = shape_list(self.model.solid(), TopAbs_SOLID)
        out: set[int] = set()
        for i in ids:
            if 0 <= int(i) < len(solids):
                out.update(j for j in (self.face_id(f) for f in shape_list(solids[int(i)], TopAbs_FACE)) if j >= 0)
        return out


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
    ref: str | None = None  # the entity's own name when the operand is one named edge or vertex
    _topo: Any = field(default=None, repr=False)

    def name_of(self, label: int | None) -> str | None:
        if label is None or self.names is None or not label:
            return None
        nm = self.names.name(int(label))
        return None if nm is None else self.prefix + nm

    def topo(self) -> BrepTopo | None:
        """The B-rep topology of `brep` (built once)."""
        if self.brep is None:
            return None
        if self._topo is None:
            self._topo = BrepTopo(self.brep)
        return self._topo


def is_brep_selection(sel: Any) -> bool:
    """Whether a Selection measures exactly on B-reps: points, B-rep entities, assembly parts that are all B-reps."""
    if sel.kind == "point":
        return True
    model = sel.model
    if sel.kind == "part" and model is not None and model.kind == "asm":
        return all(model.part_model(n).kind == "brep" for n in part_names(model, sel.ids))
    return model is not None and model.kind == "brep"


def part_names(asm: Any, ids: Sequence[int]) -> list[str]:
    """The part names of part ids (the sorted part order of selections)."""
    names = sorted(asm.parts)
    return [names[i] for i in ids if 0 <= i < len(names)]


def clearance_operand(sel: Any, pose: dict[str, Any], exact: bool, param: str, tessellate: Any) -> Operand:
    """An Operand from a Selection, placed by its frame (assembly parts at the pose). `exact`: both sides are
    B-reps (TopoDS shapes are kept); `tessellate(model)` returns (mesh, chord tolerance) for the mesh path."""
    from cad_for_ai.core.errors import CadError

    if sel.kind == "point":
        at = np.asarray(sel.geometry["at_mm"], dtype=np.float64).reshape(1, 3)
        shape = _vertex_shape(at[0]) if exact else None
        return Operand(kind="points", prims=Prims(points=at), shape=shape)
    if sel.kind in ("plane", "axis"):
        raise CadError(
            "E_PARAM_TYPE",
            f"{param} selects a {sel.kind}; clearance needs solids, faces, edges or points",
            "select bodies, faces, edges or vertices",
            param=param,
        )
    if sel.kind == "part":
        asm = sel.model
        placements = asm.pose(pose or {})
        parts = [
            _model_operand(
                asm.part_model(name),
                "body",
                None,
                np.asarray(placements[name], dtype=np.float64),
                f"{name}/",
                exact,
                tessellate,
            )
            for name in part_names(asm, sel.ids)
        ]
        return parts[0] if len(parts) == 1 else _merge(parts)
    model = sel.model
    if model is None or model.kind not in ("mesh", "brep"):
        kind = None if model is None else model.kind
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"{param}: clearance measures meshes, B-reps and assembly parts, not a {kind} model",
            "pass solids or their entities",
            param=param,
        )
    frame = None if sel.frame is None else np.asarray(sel.frame, dtype=np.float64)
    prefix = f"{sel.qual}/" if sel.qual else ""
    operand = _model_operand(model, sel.kind, sel.ids, frame, prefix, exact, tessellate)
    if sel.kind in ("edge", "vertex") and len(sel.ids) == 1 and sel.names and sel.names[0]:
        operand.ref = prefix + str(sel.names[0])
    return operand


def _merge(parts: list[Operand]) -> Operand:
    """Several part operands as one (no face names: labels of different parts would collide)."""
    tris = np.concatenate([p.prims.tris for p in parts]) if parts else np.zeros((0, 3, 3))
    shapes = [p.shape for p in parts if p.shape is not None]
    shape = None
    if len(shapes) == len(parts) and shapes:
        shape = _compound(shapes)
    return Operand(
        kind="solid",
        prims=Prims(tris=tris, tri_labels=np.zeros(len(tris), dtype=np.uint32)),
        manifolds=[m for p in parts for m in p.manifolds],
        shape=shape,
        tess_tol_mm=max(p.tess_tol_mm for p in parts),
    )


def _compound(shapes: Sequence[Any]) -> Any:
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    builder = BRep_Builder()
    out = TopoDS_Compound()
    builder.MakeCompound(out)
    for s in shapes:
        builder.Add(out, s)
    return out


def _labels_of(manifold: Any) -> set[int]:
    return {int(x) for x in np.unique(np.asarray(manifold.to_mesh64().face_id))}


def manifold_prims(manifolds: Sequence[Any]) -> Prims:
    """The triangles (with their labels) of closed manifolds: exactly the bodies' own triangles."""
    tris, labels = [], []
    for m in manifolds:
        mm = m.to_mesh64()
        v = np.asarray(mm.vert_properties, dtype=np.float64)[:, :3]
        t = np.asarray(mm.tri_verts, dtype=np.int64)
        fid = np.asarray(mm.face_id)
        tris.append(v[t])
        labels.append(fid.astype(np.uint32) if len(fid) == len(t) else np.zeros(len(t), dtype=np.uint32))
    if not tris:
        return Prims()
    return Prims(tris=np.concatenate(tris), tri_labels=np.concatenate(labels))


def _model_operand(
    model: Any,
    kind: str,
    ids: Sequence[int] | None,
    frame: np.ndarray | None,
    prefix: str,
    exact: bool,
    tessellate: Any,
) -> Operand:
    from cad_for_ai.core.errors import CadError

    if exact and model.kind == "brep":
        return _brep_operand(model, kind, ids, frame, prefix)
    mesh, tess = tessellate(model)
    brep_labels = model.kind == "brep"
    if kind == "body":
        # the chosen bodies' own triangles (labels may be shared between bodies: one label per file or per role)
        bodies = mesh.body_manifolds()
        if ids is None:
            chosen = list(bodies)
        elif brep_labels:
            wanted = {i + 1 for i in BrepTopo(model).solid_faces(ids)}
            chosen = [b for b in bodies if _labels_of(b) & wanted]
        else:
            chosen = [bodies[i] for i in ids if 0 <= i < len(bodies)]
        if frame is not None:
            chosen = [m.transform(np.ascontiguousarray(frame[:3, :])) for m in chosen]
        return Operand(
            kind="solid",
            prims=manifold_prims(chosen),
            names=mesh.names,
            manifolds=chosen,
            prefix=prefix,
            tess_tol_mm=tess,
        )
    verts, tris, labels = mesh.arrays()
    verts = verts if frame is None else verts @ frame[:3, :3].T + frame[:3, 3]
    t = np.asarray(tris, dtype=np.int64)
    if kind == "face":
        wanted_ids = np.asarray(ids, dtype=np.int64) + (1 if brep_labels else 0)
        keep = np.isin(labels.astype(np.int64), wanted_ids)
        prims = Prims(tris=verts[t[keep]], tri_labels=labels[keep])
        return Operand(kind="faces", prims=prims, names=mesh.names, prefix=prefix, tess_tol_mm=tess)
    if kind == "edge":
        segs = _edge_segments(model, ids or ())
        if frame is not None:
            segs = segs @ frame[:3, :3].T + frame[:3, 3]
        return Operand(kind="edges", prims=Prims(segs=segs), names=mesh.names, prefix=prefix, tess_tol_mm=tess)
    if kind == "vertex":
        pts = _vertex_points(model, ids or ())
        if frame is not None:
            pts = pts @ frame[:3, :3].T + frame[:3, 3]
        return Operand(kind="points", prims=Prims(points=pts), prefix=prefix, tess_tol_mm=tess)
    raise CadError("E_PARAM_TYPE", f"clearance cannot use a {kind} selection", "select bodies, faces, edges or points")


def _edge_segments(model: Any, ids: Sequence[int]) -> np.ndarray:
    polys = model.edge_names()
    if model.kind == "brep":
        names = model.edge_name_list()
        chosen = [polys[names[i]] for i in ids if names[i] in polys]
    else:
        items = sorted(polys.items())
        chosen = [items[i][1] for i in ids if 0 <= i < len(items)]
    segs = [np.stack([p[:-1], p[1:]], axis=1) for p in chosen if len(p) > 1]
    return np.concatenate(segs) if segs else np.zeros((0, 2, 3))


def _vertex_points(model: Any, ids: Sequence[int]) -> np.ndarray:
    if model.kind == "brep":
        return np.array([model.vertex_point(i) for i in ids], dtype=np.float64).reshape(-1, 3)
    verts = model.arrays()[0]
    return np.asarray(verts, dtype=np.float64)[list(ids)].reshape(-1, 3)


def _trsf(frame: np.ndarray) -> Any:
    from OCP.gp import gp_Trsf

    t = gp_Trsf()
    m = np.asarray(frame, dtype=np.float64)
    t.SetValues(*[float(x) for x in m[0, :4]], *[float(x) for x in m[1, :4]], *[float(x) for x in m[2, :4]])
    return t


def _brep_operand(model: Any, kind: str, ids: Sequence[int] | None, frame: np.ndarray | None, prefix: str) -> Operand:
    """A B-rep operand: its solids (bodies), faces, edges or vertices as one shape, moved by the frame."""
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopLoc import TopLoc_Location

    from cad_for_ai.core.errors import CadError

    if kind == "body":
        solids = shape_list(model.solid(), TopAbs_SOLID)
        if solids:
            subs = solids if ids is None else [solids[i] for i in ids if 0 <= i < len(solids)]
            op_kind = "solid"
        else:  # a shell without a solid: a surface
            subs, op_kind = [model.solid()], "faces"
    elif kind == "face":
        faces = model.faces()
        subs, op_kind = [faces[i] for i in ids or ()], "faces"
    elif kind == "edge":
        edges = model.edges()
        subs, op_kind = [edges[i] for i in ids or ()], "edges"
    elif kind == "vertex":
        verts = model.vertices()
        subs, op_kind = [verts[i] for i in ids or ()], "points"
    else:
        raise CadError("E_PARAM_TYPE", f"clearance cannot use a {kind} selection", "select bodies, faces or edges")
    shape = subs[0] if len(subs) == 1 else _compound(subs)
    if frame is not None and not np.allclose(frame, np.eye(4)):
        shape = shape.Moved(TopLoc_Location(_trsf(frame)))
    return Operand(kind=op_kind, prims=Prims(), shape=shape, brep=model, prefix=prefix, frame=frame)


def _vertex_shape(at: np.ndarray) -> Any:
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.gp import gp_Pnt

    return BRepBuilderAPI_MakeVertex(gp_Pnt(float(at[0]), float(at[1]), float(at[2]))).Vertex()


@dataclass
class ClearanceResult:
    """Smallest gap (0 when the solids overlap), interference volume, closest points and the entities there; the
    points are None when the gap exceeds search_mm (min_gap_mm then reads search_mm, a lower bound)."""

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

    topo = operand.topo()
    if topo is None:
        return None
    brep = operand.brep
    kind = support.ShapeType()
    candidates: list[int] = []
    if kind == TopAbs_FACE:
        candidates = [i for i, f in enumerate(topo.faces) if f.IsPartner(support)]
    elif kind == TopAbs_EDGE:
        for i, e in enumerate(topo.edges):
            if e.IsPartner(support):
                candidates = sorted(set(topo.edge_faces[i]))
                break
    elif kind == TopAbs_VERTEX:
        for i, v in enumerate(topo.vertices):
            if v.IsPartner(support):
                candidates = list(topo.vertex_faces[i])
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
        scores = []
        for fid in candidates:
            n = _face_normal_at(topo.faces[fid], local)
            scores.append(-np.inf if n is None else float(n @ direction))
        candidates = [candidates[int(np.argmax(scores))]]
    nm = brep.names.name(candidates[0])
    return None if nm is None else operand.prefix + nm


def clearance(a: Operand, b: Operand, search_mm: float) -> ClearanceResult:
    """The clearance between two operands: exact B-rep (BRepExtrema_DistShapeShape, BRepAlgoAPI_Common) when both
    are B-reps, else on meshes (Manifold.min_gap for solids, exact vertex-triangle, edge-edge and edge-through-
    triangle tests, Manifold intersection for the interference volume). Gaps beyond search_mm read search_mm with
    no points. Solids are volumes on both kernels: anything with a point inside a solid (a part wholly inside
    another, a face, edge or point inside it) is 0 away from it. An operand that is one named edge or vertex reports
    its own name as its ref."""
    if a.shape is not None and b.shape is not None:
        got = _clearance_brep(a, b, search_mm)
    else:
        got = _clearance_mesh(a, b, search_mm)
    if got.point_a is not None and a.ref is not None and a.kind in ("edges", "points"):
        got.ref_a = a.ref
    if got.point_b is not None and b.ref is not None and b.kind in ("edges", "points"):
        got.ref_b = b.ref
    return got


def _inside_vertex(solid: Operand, other: Operand) -> np.ndarray | None:
    """A vertex of `other` (faces, edges or points) inside one of the solid's manifolds (winding number not 0), or
    None: such an operand touches the solid's volume (gap 0) without an interference volume of its own."""
    if solid.kind != "solid" or not solid.manifolds or other.kind == "solid":
        return None
    verts = other.prims.vertices()
    if not len(verts):
        return None
    pts = np.ascontiguousarray(np.asarray(verts, dtype=np.float64).reshape(-1, 3))
    for m in solid.manifolds:
        hit = np.flatnonzero(np.asarray(m.winding_number(pts)) != 0)
        if len(hit):
            return pts[int(hit[0])]
    return None


def _probe_points(shape: Any) -> list[np.ndarray]:
    """One point of every separate piece of a shape (each solid, shell, face, wire, edge or vertex at the top of its
    compound tree): a vertex of it, else a point inside its first face or on its first edge."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_COMPOUND, TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS, TopoDS_Iterator

    pieces: list[Any] = []
    stack = [shape]
    while stack:
        s = stack.pop()
        if s.ShapeType() == TopAbs_COMPOUND:
            it = TopoDS_Iterator(s)
            while it.More():
                stack.append(it.Value())  # the iterator composes the compound's location
                it.Next()
        else:
            pieces.append(s)
    out: list[np.ndarray] = []
    for piece in pieces:
        ex = TopExp_Explorer(piece, TopAbs_VERTEX)
        if ex.More():
            p = BRep_Tool.Pnt_s(TopoDS.Vertex(ex.Current()))
            out.append(np.array([p.X(), p.Y(), p.Z()]))
            continue
        fx = TopExp_Explorer(piece, TopAbs_FACE)
        if fx.More():
            face = TopoDS.Face(fx.Current())
            u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
            p = BRepAdaptor_Surface(face, True).Value(0.5 * (u0 + u1), 0.5 * (v0 + v1))
            out.append(np.array([p.X(), p.Y(), p.Z()]))
            continue
        ex = TopExp_Explorer(piece, TopAbs_EDGE)
        if ex.More():
            ad = BRepAdaptor_Curve(TopoDS.Edge(ex.Current()))
            p = ad.Value(0.5 * (ad.FirstParameter() + ad.LastParameter()))
            out.append(np.array([p.X(), p.Y(), p.Z()]))
    return out


def _brep_inside(solid_op: Operand, other: Operand, tol_mm: float) -> np.ndarray | None:
    """A point of `other` strictly inside one of the solids of `solid_op` (BRepClass3d_SolidClassifier), or None.
    Called when the boundaries do not touch: a piece of `other` then lies wholly inside or wholly outside each
    solid, so one point of each piece decides (BRepExtrema itself treats only TopoDS_Solid operands that way, not
    the compounds a whole model or several bodies are)."""
    if solid_op.kind != "solid" or solid_op.shape is None or other.shape is None:
        return None
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN, TopAbs_SOLID

    probes = _probe_points(other.shape)
    if not probes:
        return None
    for solid in shape_list(solid_op.shape, TopAbs_SOLID):
        clf = BRepClass3d_SolidClassifier(solid)
        for p in probes:
            clf.Perform(gp_Pnt(float(p[0]), float(p[1]), float(p[2])), float(tol_mm))
            if clf.State() == TopAbs_IN:
                return p
    return None


def _boundary(operand: Operand) -> Any:
    """The faces of a solid operand's shape as a compound (BRepExtrema then measures between the boundaries, with no
    inner-solid treatment); other operands as they are."""
    from OCP.TopAbs import TopAbs_FACE

    if operand.kind != "solid":
        return operand.shape
    faces = shape_list(operand.shape, TopAbs_FACE)
    return _compound(faces) if faces else operand.shape


def _solution_refs(dist: Any, a: Operand, b: Operand) -> tuple[np.ndarray, np.ndarray, str | None, str | None]:
    """(point on a, point on b, ref a, ref b) of a BRepExtrema result: of its solutions (all at the same distance)
    the first whose supports are faces on both sides, so both refs are face names when they can be."""
    from OCP.BRepExtrema import BRepExtrema_IsInFace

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
    return point_a, point_b, ref_a, ref_b


def _clearance_brep(a: Operand, b: Operand, search_mm: float) -> ClearanceResult:
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    from cad_for_ai.core.errors import CadError

    dist = BRepExtrema_DistShapeShape(a.shape, b.shape)
    if not dist.IsDone() or dist.NbSolution() == 0:
        raise CadError(
            "E_GEOM_OP_FAILED",
            "measure.clearance: BRepExtrema found no distance between the B-reps",
            "check the models (model.check), or measure their meshes",
        )
    value = float(dist.Value())
    point_a, point_b, ref_a, ref_b = _solution_refs(dist, a, b)
    if (ref_a is None and a.brep is not None) or (ref_b is None and b.brep is not None):
        # an inner solution (a part inside a solid) is supported by the solid itself: name the faces where the two
        # boundaries come closest instead
        shells = BRepExtrema_DistShapeShape(_boundary(a), _boundary(b))
        if shells.IsDone() and shells.NbSolution() > 0:
            _, _, ref_a, ref_b = _solution_refs(shells, a, b)
    touch = 1e-7 * (1.0 + float(search_mm))
    inside = None
    if value > touch:  # the boundaries are apart: is one wholly inside a solid of the other?
        inside = _brep_inside(a, b, touch)
        if inside is None:
            inside = _brep_inside(b, a, touch)
    vol = 0.0
    if a.kind == "solid" and b.kind == "solid" and (value <= touch or inside is not None):
        vol, cen = _brep_common_volume(a.shape, b.shape)
        if vol > 0 and cen is not None:
            point_a, point_b = cen, cen.copy()
    if inside is not None:
        value = 0.0
        if vol <= 0:
            point_a, point_b = inside, inside.copy()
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
    for solid, other, flip in ((a, b, False), (b, a, True)):
        inside = _inside_vertex(solid, other)
        if inside is not None:
            r_solid, r_other = _nearest_name(solid, inside), _nearest_name(other, inside)
            ref_a, ref_b = (r_other, r_solid) if flip else (r_solid, r_other)
            return ClearanceResult(0.0, 0.0, inside, inside.copy(), ref_a, ref_b, False)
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
