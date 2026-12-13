"""Decimation with a measured Hausdorff distance, and the point-to-mesh distances it needs (mesh.decimate,
mesh.remesh, mesh.offset, mesh.hollow, sdf.lattice).

Distances. `MeshDistance` answers the distance from points to a triangle mesh: surface samples (a barycentric grid
per triangle, about one median edge apart) in a cKDTree give each point its k nearest samples; the exact
point-triangle distance (Ericson's closest-point regions) to their triangles and to those triangles' edge
neighbours is the answer. It is never below the true distance and exceeds it by at most the samples' covering
radius; it is exact whenever the nearest triangle is among the candidates. `exact=True` makes it exact always: a
triangle can only be nearer than the answer d when its bounding sphere (centroid, farthest vertex) comes within d of
the point, so every such triangle is evaluated (kd-trees of the centres, one per group of similar radii).

Samples for a Hausdorff distance are deterministic: every vertex (strided to at most half the budget) plus points
spread by area with a low-discrepancy (R2) sequence inside the triangles; the symmetric Hausdorff distance is the
larger of the two one-sided maxima over 20k samples per side.

Decimation. Closed meshes use Manifold.simplify(tol) (labels and property channels kept); when the measured
Hausdorff exceeds tol the tolerance is lowered (x 0.7, at most 8 times). target_tris bisects the tolerance (at most
12 steps, geometric) for the smallest tolerance whose result has <= target_tris triangles. Open surfaces use
`collapse_surface`: batched half-edge collapses ranked by quadric error (Garland-Heckbert plane quadrics plus
constraint planes along open boundaries and label boundaries), each pass collapsing edges whose endpoints are not
neighbours of another collapsing edge's endpoints, rejecting collapses that break the link condition or flip a
triangle; boundary and label corners never move, so open edges and label regions keep their shape.
"""

from __future__ import annotations

import itertools
import math
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError

__all__ = [
    "MeshDistance",
    "closest_points",
    "collapse_surface",
    "decimate_surface",
    "edge_neighbours",
    "grid_points",
    "hausdorff",
    "point_triangle_distance",
    "sample_surface",
    "simplify_to_count",
    "simplify_to_tol",
    "surface_to_tol",
]

HAUSDORFF_SAMPLES = 20_000
MAX_TREE_SAMPLES = 3_000_000
BRUTE_TRIS = 32  # meshes with at most this many triangles: every point tries every triangle (exact, and cheaper)
BOUNDARY_WEIGHT = 10.0  # constraint planes of open and label boundaries count this many face planes
_R2 = (0.7548776662466927, 0.5698402909980532)  # 1/phi2, 1/phi2^2 (plastic number): R2 low-discrepancy sequence


# --- geometry ------------------------------------------------------------------------------------------------------


def closest_points(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """The closest point on each triangle (a, b, c) to p (row-wise, all (n, 3)); Ericson, Real-Time Collision
    Detection 5.1.5, vectorised."""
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
        safe = np.where(denom != 0, denom, 1.0)
        v = vb / safe
        w = vc / safe
        out = a + ab * v[:, None] + ac * w[:, None]
        t_ab = d1 / np.where(d1 - d3 != 0, d1 - d3, 1.0)
        t_ac = d2 / np.where(d2 - d6 != 0, d2 - d6, 1.0)
        den_bc = (d4 - d3) + (d5 - d6)
        t_bc = (d4 - d3) / np.where(den_bc != 0, den_bc, 1.0)
    m_bc = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)
    m_ac = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
    m_ab = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
    out = np.where(m_bc[:, None], b + (c - b) * t_bc[:, None], out)
    out = np.where(m_ac[:, None], a + ac * t_ac[:, None], out)
    out = np.where(m_ab[:, None], a + ab * t_ab[:, None], out)
    out = np.where(((d6 >= 0) & (d5 <= d6))[:, None], c, out)
    out = np.where(((d3 >= 0) & (d4 <= d3))[:, None], b, out)
    out = np.where(((d1 <= 0) & (d2 <= 0))[:, None], a, out)
    return out


def point_triangle_distance(p: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Distance from each point to its triangle (row-wise)."""
    return np.linalg.norm(closest_points(p, a, b, c) - p, axis=1)


def edge_neighbours(tris: np.ndarray) -> np.ndarray:
    """(m, 3): the triangle across edge k (corner k -> k + 1) of each triangle, or the triangle itself on open or
    non-manifold edges."""
    t = np.asarray(tris, dtype=np.int64)
    m = len(t)
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    owner = np.tile(np.arange(m), 3)
    slot = np.repeat(np.arange(3), m)
    key = np.sort(e, axis=1)
    order = np.lexsort((key[:, 1], key[:, 0]))
    ks = key[order]
    same = np.flatnonzero(np.all(ks[1:] == ks[:-1], axis=1))
    out = np.tile(np.arange(m)[:, None], (1, 3))
    i, j = order[same], order[same + 1]
    out[owner[i], slot[i]] = owner[j]
    out[owner[j], slot[j]] = owner[i]
    return out


def _grid_samples(a: np.ndarray, b: np.ndarray, c: np.ndarray, n: int) -> np.ndarray:
    """n^2 points per triangle: the centroids of its n x n sub-triangles (shape (k, n^2, 3))."""
    ii, jj = np.meshgrid(np.arange(n), np.arange(n), indexing="ij")
    up = (ii + jj) <= n - 1
    down = (ii + jj) <= n - 2
    u = np.concatenate([(ii[up] + 1 / 3) / n, (ii[down] + 2 / 3) / n])
    v = np.concatenate([(jj[up] + 1 / 3) / n, (jj[down] + 2 / 3) / n])
    w = 1.0 - u - v
    return w[None, :, None] * a[:, None, :] + u[None, :, None] * b[:, None, :] + v[None, :, None] * c[:, None, :]


class MeshDistance:
    """Distances from points to a triangle mesh (module docstring). `spacing` defaults to the median longest edge
    over per_edge: 2 (about 4 samples per typical triangle) answers points near the surface exactly and fast; 1 (one
    sample per typical triangle) keeps the kd-tree fast for points far from the surface (offset bands)."""

    def __init__(
        self, verts: np.ndarray, tris: np.ndarray, spacing: float | None = None, *, per_edge: float = 2.0
    ) -> None:
        from scipy.spatial import cKDTree

        self.verts = np.ascontiguousarray(np.asarray(verts, dtype=np.float64))
        self.tris = np.ascontiguousarray(np.asarray(tris, dtype=np.int64))
        if len(self.tris) == 0:
            raise CadError("E_GEOM_EMPTY", "the mesh has no triangles", "pass a non-empty mesh")
        a, b, c = (self.verts[self.tris[:, k]] for k in range(3))
        longest = np.maximum(
            np.maximum(np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1)), np.linalg.norm(a - c, axis=1)
        )
        h = float(spacing) if spacing else (float(np.median(longest)) / per_edge or 1.0)
        n_sub = np.maximum(1, np.ceil(longest / h - 1e-9)).astype(np.int64)
        total = int((n_sub**2).sum())
        if total > MAX_TREE_SAMPLES:
            n_sub = np.maximum(1, np.floor(n_sub * math.sqrt(MAX_TREE_SAMPLES / total))).astype(np.int64)
        pts, owner = [], []
        for n in np.unique(n_sub):
            idx = np.flatnonzero(n_sub == n)
            g = _grid_samples(a[idx], b[idx], c[idx], int(n))
            pts.append(g.reshape(-1, 3))
            owner.append(np.repeat(idx, g.shape[1]))
        self.samples = np.concatenate(pts)
        self.owner = np.concatenate(owner)
        # covering radius: the farthest vertex of a sub-triangle from its centroid (the triangle's own, over n)
        cen = (a + b + c) / 3.0
        far = np.maximum(
            np.maximum(np.linalg.norm(a - cen, axis=1), np.linalg.norm(b - cen, axis=1)),
            np.linalg.norm(c - cen, axis=1),
        )
        self.cover_mm = float((far / n_sub).max())
        self.tree = cKDTree(self.samples)
        self.adj = edge_neighbours(self.tris)
        self._centres = cen
        self._radii = far
        nrm = np.cross(b - a, c - a)
        self._normals = nrm / np.maximum(np.linalg.norm(nrm, axis=1), 1e-300)[:, None]
        self._groups: list[tuple[Any, np.ndarray, float]] | None = None
        self._slack = 1e-9 * (1.0 + float(np.linalg.norm(self.verts.max(axis=0) - self.verts.min(axis=0))))

    def _bounding_groups(self) -> list[tuple[Any, np.ndarray, float]]:
        """The triangles' bounding spheres (centroid, farthest vertex) in groups whose radii differ by at most a
        factor of 2: (kd-tree of the centres, triangle ids, largest radius) per group; built on first use."""
        if self._groups is None:
            from scipy.spatial import cKDTree

            rad = self._radii
            floor = max(float(rad.max()) * 2.0**-24, 1e-300)
            cls = np.floor(np.log2(np.maximum(rad, floor) / floor)).astype(np.int64)
            groups = []
            for k in np.unique(cls):
                ids = np.flatnonzero(cls == k)
                groups.append((cKDTree(self._centres[ids]), ids, float(rad[ids].max())))
            self._groups = groups
        return self._groups

    def _settle(self, q: np.ndarray, d: np.ndarray, t: np.ndarray, c: np.ndarray, pairs: int = 2_000_000) -> None:
        """Make upper bounds exact, in place: a triangle can be nearer than d only if its bounding sphere reaches
        within d of the point, so every such triangle (found per radius group by a ball query on the centres) is
        evaluated; the nearest triangle is always among them."""
        for tree, ids, rad in self._bounding_groups():
            r = d + rad + self._slack
            counts = np.asarray(tree.query_ball_point(q, r, return_length=True)).reshape(-1)
            todo = np.flatnonzero(counts > 0)
            cum = np.cumsum(counts[todo])
            s = 0
            while s < len(todo):  # batches of about `pairs` (point, triangle) pairs
                base = int(cum[s - 1]) if s else 0
                e = max(s + 1, int(np.searchsorted(cum, base + pairs, side="right")))
                rows = todo[s:e]
                s = e
                lists = tree.query_ball_point(q[rows], r[rows], return_sorted=False)
                lens = np.fromiter(map(len, lists), dtype=np.int64, count=len(rows))
                flat = np.fromiter(itertools.chain.from_iterable(lists), dtype=np.int64, count=int(lens.sum()))
                cand = ids[flat]
                rr = np.repeat(np.arange(len(rows)), lens)
                pts = q[rows[rr]]
                # cheap lower bounds first: the triangle's own bounding sphere and its plane
                rel = pts - self._centres[cand]
                low = np.maximum(
                    np.sqrt(np.einsum("ij,ij->i", rel, rel)) - self._radii[cand],
                    np.abs(np.einsum("ij,ij->i", rel, self._normals[cand])),
                )
                ok = low <= d[rows[rr]] + self._slack
                cand, rr, pts = cand[ok], rr[ok], pts[ok]
                if not len(cand):
                    continue
                lens = np.bincount(rr, minlength=len(rows))
                keep = lens > 0
                rows, lens = rows[keep], lens[keep]
                rr = np.cumsum(keep)[rr] - 1  # renumber the rows that kept candidates (rr stays sorted)
                tt = self.tris[cand]
                cp = closest_points(pts, self.verts[tt[:, 0]], self.verts[tt[:, 1]], self.verts[tt[:, 2]])
                dd = np.linalg.norm(cp - pts, axis=1)
                mins = np.minimum.reduceat(dd, np.r_[0, np.cumsum(lens)[:-1]])
                hit = np.flatnonzero(dd == mins[rr])
                _, at = np.unique(rr[hit], return_index=True)
                first = hit[at]  # the first candidate at the row's minimum (rows are contiguous in rr)
                who = rows[rr[first]]
                better = dd[first] < d[who]
                upd = who[better]
                d[upd] = dd[first][better]
                t[upd] = cand[first][better]
                c[upd] = cp[first][better]

    def _brute(self, q: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Exact (distance, triangle, closest point) by trying every triangle, one triangle at a time."""
        d = np.full(len(q), np.inf)
        t = np.zeros(len(q), dtype=np.int64)
        c = np.zeros((len(q), 3))
        for j, (ia, ib, ic) in enumerate(self.tris):
            cp = closest_points(
                q,
                *(np.broadcast_to(self.verts[i], q.shape) for i in (ia, ib, ic)),  # one triangle for every point
            )
            dj = np.linalg.norm(cp - q, axis=1)
            better = dj < d
            d[better], t[better], c[better] = dj[better], j, cp[better]
        return d, t, c

    def _candidates(self, q: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """(distance, triangle, closest point, k-th sample distance) from the triangles of the k nearest samples
        and the edge neighbours of the first four."""
        kd, idx = self.tree.query(q, k=k)
        idx = np.asarray(idx).reshape(len(q), k)
        kd = np.asarray(kd).reshape(len(q), k)
        own = self.owner[idx]
        cand = np.concatenate([own, self.adj[own[:, :4]].reshape(len(q), -1)], axis=1)
        m = cand.shape[1]
        qq = np.repeat(q, m, axis=0)
        t = self.tris[cand.reshape(-1)]
        cp = closest_points(qq, self.verts[t[:, 0]], self.verts[t[:, 1]], self.verts[t[:, 2]])
        d = np.linalg.norm(cp - qq, axis=1).reshape(len(q), m)
        best = np.argmin(d, axis=1)
        rows = np.arange(len(q))
        return d[rows, best], cand[rows, best], cp.reshape(len(q), m, 3)[rows, best], kd[:, -1]

    def query(
        self,
        points: np.ndarray,
        k: int = 4,
        *,
        exact: bool = False,
        chunk: int = 50_000,
        tick: Any = None,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(distance, nearest triangle, closest point) per point: the triangles of the k nearest samples and the
        edge neighbours of the first four are the candidates (within the covering radius of the true distance).
        exact=True starts from the nearest sample's triangle and its neighbours and then evaluates every triangle
        whose bounding sphere comes within that answer of the point (`_settle`), so the answer is the exact
        distance. Meshes of at most BRUTE_TRIS triangles are answered exactly by trying them all. tick(fraction
        done) is called after every chunk (a progress report and cancellation point for long queries)."""
        p = np.asarray(points, dtype=np.float64).reshape(-1, 3)
        dist = np.empty(len(p))
        tri = np.empty(len(p), dtype=np.int64)
        near = np.empty((len(p), 3))
        n_s = len(self.samples)
        k = max(1, min(1 if exact else int(k), n_s))
        brute = len(self.tris) <= BRUTE_TRIS
        for s in range(0, len(p), chunk):
            q = p[s : s + chunk]
            if brute:
                d, t, c = self._brute(q)
            else:
                d, t, c, _ = self._candidates(q, k)
                if exact and k < n_s:
                    self._settle(q, d, t, c)
            dist[s : s + chunk], tri[s : s + chunk], near[s : s + chunk] = d, t, c
            if tick is not None:
                tick(min(1.0, (s + chunk) / len(p)))
        return dist, tri, near


def grid_points(verts: np.ndarray, tris: np.ndarray, spacing: float) -> np.ndarray:
    """Points on every triangle at most about `spacing` apart (sub-triangle centroids; no tree)."""
    v = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    longest = np.maximum(
        np.maximum(np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1)), np.linalg.norm(a - c, axis=1)
    )
    n_sub = np.maximum(1, np.ceil(longest / float(spacing) - 1e-9)).astype(np.int64)
    out = [v[np.unique(t)]]
    for n in np.unique(n_sub):
        idx = np.flatnonzero(n_sub == n)
        for s in range(0, len(idx), max(1, 2_000_000 // int(n * n))):
            part = idx[s : s + max(1, 2_000_000 // int(n * n))]
            out.append(_grid_samples(a[part], b[part], c[part], int(n)).reshape(-1, 3))
    return np.concatenate(out)


def sample_surface(verts: np.ndarray, tris: np.ndarray, count: int = HAUSDORFF_SAMPLES) -> np.ndarray:
    """Deterministic surface samples: the vertices (strided to at most count / 2) and points spread by area with the
    R2 sequence inside the triangles, count in all."""
    v = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64)
    used = np.unique(t)
    vk = v[used]
    if len(vk) > count // 2:
        vk = vk[np.linspace(0, len(vk) - 1, count // 2).astype(np.int64)]
    rest = max(0, count - len(vk))
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
    total = float(area.sum())
    if rest == 0 or total <= 0:
        return vk
    cum = np.cumsum(area)
    pos = (np.arange(rest) + 0.5) / rest * total
    ti = np.minimum(np.searchsorted(cum, pos), len(t) - 1)
    k = np.arange(rest, dtype=np.float64)
    r1 = (0.5 + k * _R2[0]) % 1.0
    r2 = (0.5 + k * _R2[1]) % 1.0
    flip = r1 + r2 > 1.0
    r1 = np.where(flip, 1.0 - r1, r1)
    r2 = np.where(flip, 1.0 - r2, r2)
    pts = a[ti] + (b[ti] - a[ti]) * r1[:, None] + (c[ti] - a[ti]) * r2[:, None]
    return np.vstack([vk, pts])


def hausdorff(
    va: np.ndarray, ta: np.ndarray, vb: np.ndarray, tb: np.ndarray, samples: int = HAUSDORFF_SAMPLES
) -> tuple[float, float, float]:
    """(symmetric Hausdorff distance, max distance from A's samples to B, from B's samples to A)."""
    da = MeshDistance(vb, tb).query(sample_surface(va, ta, samples), exact=True)[0]
    db = MeshDistance(va, ta).query(sample_surface(vb, tb, samples), exact=True)[0]
    ab = float(da.max(initial=0.0))
    ba = float(db.max(initial=0.0))
    return max(ab, ba), ab, ba


# --- closed meshes: Manifold.simplify --------------------------------------------------------------------------------


def _measure(model: Any, other: Any, samples: int) -> float:
    va, ta, _ = model.arrays()
    vb, tb, _ = other.arrays()
    return hausdorff(va, ta, vb, tb, samples)[0]


def simplify_to_tol(model: Any, tol_mm: float, *, samples: int = HAUSDORFF_SAMPLES) -> tuple[Any, float, int]:
    """(simplified model, measured Hausdorff, simplify calls): Manifold.simplify(t) with t = tol_mm, lowered x 0.7
    (at most 8 times) while the measured Hausdorff exceeds tol_mm."""
    t = float(tol_mm)
    best = None
    for calls in range(1, 10):
        out = model.simplify(t)
        h = _measure(model, out, samples)
        if h <= tol_mm or calls == 9:
            return out, h, calls
        best = (out, h, calls)
        t *= 0.7
    return best  # type: ignore[return-value]  # pragma: no cover


def _try_simplify(model: Any, tol: float) -> Any | None:
    """model.simplify(tol), or None when the result collapses to nothing."""
    try:
        return model.simplify(tol)
    except CadError as exc:
        if exc.code == "E_GEOM_EMPTY":
            return None
        raise


def simplify_to_count(model: Any, target: int, *, max_steps: int = 12) -> tuple[Any, int, float]:
    """(model with <= target triangles, bisection steps, tolerance used). The bracket starts at 1 % of the
    bounding-box diagonal and moves by factors of 4 (at most 8 tries, not counted as steps) until one tolerance keeps
    more and one at most target triangles; then at most max_steps geometric bisection steps narrow it to the
    smallest tolerance found that reaches the target. E_GEOM_OP_FAILED when no tolerance reaches it without
    collapsing the model."""
    if model.tris() <= target:
        return model, 0, 0.0
    lo_c, hi_c = (np.asarray(c, dtype=np.float64) for c in model.bbox())
    diag = float(np.linalg.norm(hi_c - lo_c)) or 1.0
    lo, hi, best = diag * 1e-9, diag * 0.01, None
    fewest = model.tris()
    for _ in range(8):
        out = _try_simplify(model, hi)
        if out is None:  # too coarse: the model vanished
            hi /= 4.0
            continue
        fewest = min(fewest, out.tris())
        if out.tris() <= target:
            best = out
            break
        lo, hi = hi, hi * 4.0
    if best is None:
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"simplify keeps at least {fewest} triangles before the model collapses; target_tris {target} is too low",
            f"use target_tris >= {fewest}",
            param="target_tris",
            retry={"target_tris": int(fewest)},
        )
    steps = 0
    while steps < max_steps and hi / lo > 1.02:
        mid = math.sqrt(lo * hi)
        out = _try_simplify(model, mid)
        steps += 1
        if out is not None and out.tris() <= target:
            hi, best = mid, out
        else:
            lo = mid
    return best, steps, hi


# --- open surfaces: batched half-edge collapse -------------------------------------------------------------------------


def _plane_quadrics(v: np.ndarray, t: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(per-triangle 4x4 plane quadrics, unit normals)."""
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    n = np.cross(b - a, c - a)
    ln = np.linalg.norm(n, axis=1)
    n = n / np.where(ln > 0, ln, 1.0)[:, None]
    p = np.column_stack([n, -np.einsum("ij,ij->i", n, a)])
    return p[:, :, None] * p[:, None, :], n


def _edges(t: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(unique undirected edges (e, 2), use count per edge, owner triangles of the first two uses (e, 2))."""
    m = len(t)
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    owner = np.tile(np.arange(m), 3)
    key = np.sort(e, axis=1)
    uniq, inv, counts = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    inv = inv.reshape(-1)
    first = np.full(len(uniq), -1, dtype=np.int64)
    second = np.full(len(uniq), -1, dtype=np.int64)
    order = np.argsort(inv, kind="stable")
    inv_s, own_s = inv[order], owner[order]
    starts = np.r_[0, np.flatnonzero(np.diff(inv_s)) + 1]
    first[inv_s[starts]] = own_s[starts]
    has2 = starts + 1 < len(inv_s)
    nxt = np.minimum(starts + 1, len(inv_s) - 1)
    ok = has2 & (inv_s[nxt] == inv_s[starts])
    second[inv_s[starts[ok]]] = own_s[nxt[ok]]
    return uniq, counts, np.column_stack([first, second])


def collapse_surface(
    verts: np.ndarray,
    tris: np.ndarray,
    labels: np.ndarray | None = None,
    *,
    tol_mm: float | None = None,
    target: int | None = None,
    max_passes: int = 400,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Decimate triangles (welded by index; open, labelled) by batched half-edge collapses (module docstring).

    Stops when no edge has a quadric error <= tol_mm^2 (tol mode) or when the count reaches target (target mode).
    Returns (kept vertex indices into verts, new triangles indexing those kept vertices, surviving triangle indices
    into tris); vertex positions never change (half-edge collapse), so per-vertex attributes follow the kept
    vertices and per-corner attributes the surviving triangles. Each pass collapses at least one edge or freezes at
    least one vertex, so the loop ends."""
    from scipy.sparse import coo_matrix

    v = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64).copy()
    lab = np.zeros(len(t), dtype=np.int64) if labels is None else np.asarray(labels, dtype=np.int64)
    alive = np.arange(len(t))
    nv = len(v)
    kq, _ = _plane_quadrics(v, t)
    q = np.zeros((nv, 4, 4))
    for k in range(3):
        np.add.at(q, t[:, k], kq)
    limit = math.inf if tol_mm is None else float(tol_mm) ** 2
    size = float(np.linalg.norm(v.max(axis=0) - v.min(axis=0))) or 1.0
    frozen = np.zeros(nv, dtype=bool)  # vertices that may not be removed (a collapse of theirs flipped a triangle)
    big = np.iinfo(np.int64).max
    for _ in range(max_passes):
        cur = t[alive]
        if target is not None and len(cur) <= target:
            break
        edges, counts, owners = _edges(cur)
        a_idx, b_idx = edges[:, 0], edges[:, 1]
        open_e = counts == 1
        lab_cur = lab[alive]
        lab_e = (counts == 2) & (lab_cur[owners[:, 0]] != lab_cur[np.maximum(owners[:, 1], 0)])
        feature = open_e | lab_e
        fcount = np.zeros(nv, dtype=np.int64)
        np.add.at(fcount, a_idx[feature], 1)
        np.add.at(fcount, b_idx[feature], 1)
        locked = frozen.copy()
        locked[a_idx[counts > 2]] = True  # non-manifold edges stay
        locked[b_idx[counts > 2]] = True
        constrained = fcount > 0
        corner = constrained & (fcount != 2)
        qc = q
        fe = np.flatnonzero(feature)
        if len(fe):  # constraint planes through feature edges, perpendicular to their face
            ta = cur[owners[fe, 0]]
            fn = np.cross(v[ta[:, 1]] - v[ta[:, 0]], v[ta[:, 2]] - v[ta[:, 0]])
            fn /= np.maximum(np.linalg.norm(fn, axis=1), 1e-300)[:, None]
            cn = np.cross(v[b_idx[fe]] - v[a_idx[fe]], fn)
            cn /= np.maximum(np.linalg.norm(cn, axis=1), 1e-300)[:, None]
            plane = np.column_stack([cn, -np.einsum("ij,ij->i", cn, v[a_idx[fe]])])
            kc = BOUNDARY_WEIGHT * plane[:, :, None] * plane[:, None, :]
            qc = q.copy()
            np.add.at(qc, a_idx[fe], kc)
            np.add.at(qc, b_idx[fe], kc)
        qe = qc[a_idx] + qc[b_idx]
        ha = np.column_stack([v[a_idx], np.ones(len(a_idx))])
        hb = np.column_stack([v[b_idx], np.ones(len(b_idx))])
        cost_keep_a = np.einsum("ij,ijk,ik->i", ha, qe, ha)  # b removed, a stays
        cost_keep_b = np.einsum("ij,ijk,ik->i", hb, qe, hb)
        # a vertex may be removed when it is free, or when it lies inside a feature line and the edge follows it
        move_b = ~locked[b_idx] & (~constrained[b_idx] | (feature & ~corner[b_idx]))
        move_a = ~locked[a_idx] & (~constrained[a_idx] | (feature & ~corner[a_idx]))
        cost_keep_a = np.where(move_b, cost_keep_a, np.inf)
        cost_keep_b = np.where(move_a, cost_keep_b, np.inf)
        keep_a = cost_keep_a <= cost_keep_b
        cost = np.where(keep_a, cost_keep_a, cost_keep_b)
        adj = coo_matrix((np.ones(2 * len(edges)), (np.r_[a_idx, b_idx], np.r_[b_idx, a_idx])), shape=(nv, nv))
        adj = adj.tocsr()
        common = np.asarray((adj @ adj)[a_idx, b_idx]).reshape(-1)
        cost = np.where(common == np.where(open_e, 1, 2), cost, np.inf)  # link condition
        cost = np.where(np.maximum(cost, 0.0) <= limit, cost, np.inf)
        ok = np.isfinite(cost)
        if not ok.any():
            break
        # follow the greedy order loosely: only the cheapest third of the candidates may collapse in one pass
        ok &= cost <= np.quantile(cost[ok], 1.0 / 3.0)
        idx = np.flatnonzero(ok)
        order = idx[np.lexsort((idx, cost[idx]))]
        rank = np.full(len(edges), big, dtype=np.int64)
        rank[order] = np.arange(len(order))
        m_v = np.full(nv, big, dtype=np.int64)
        np.minimum.at(m_v, a_idx[ok], rank[ok])
        np.minimum.at(m_v, b_idx[ok], rank[ok])
        mm = m_v.copy()
        np.minimum.at(mm, a_idx, m_v[b_idx])
        np.minimum.at(mm, b_idx, m_v[a_idx])
        sel_idx = np.flatnonzero(ok & (rank == np.minimum(mm[a_idx], mm[b_idx])))
        if target is not None:
            sel_idx = sel_idx[np.argsort(rank[sel_idx])]
            removed = np.where(open_e[sel_idx], 1, 2)
            sel_idx = sel_idx[: int(np.searchsorted(np.cumsum(removed), len(cur) - target)) + 1]
        gone = np.where(keep_a[sel_idx], b_idx[sel_idx], a_idx[sel_idx])
        stay = np.where(keep_a[sel_idx], a_idx[sel_idx], b_idx[sel_idx])
        remap = np.arange(nv)
        remap[gone] = stay
        new = remap[cur]
        degenerate = (new[:, 0] == new[:, 1]) | (new[:, 1] == new[:, 2]) | (new[:, 0] == new[:, 2])
        before_n = np.cross(v[cur[:, 1]] - v[cur[:, 0]], v[cur[:, 2]] - v[cur[:, 0]])
        after_n = np.cross(v[new[:, 1]] - v[new[:, 0]], v[new[:, 2]] - v[new[:, 0]])
        lb = np.linalg.norm(before_n, axis=1)
        la = np.linalg.norm(after_n, axis=1)
        cosang = np.einsum("ij,ij->i", before_n, after_n) / np.maximum(lb * la, 1e-300)
        changed = np.any(new != cur, axis=1) & ~degenerate
        flips = changed & ((cosang < 0.2) | (la <= 1e-12 * size * size))
        if flips.any():
            bad = np.isin(gone, cur[flips])
            frozen[gone[bad]] = True
            gone, stay = gone[~bad], stay[~bad]
            if len(gone) == 0:
                continue
            remap = np.arange(nv)
            remap[gone] = stay
            new = remap[cur]
            degenerate = (new[:, 0] == new[:, 1]) | (new[:, 1] == new[:, 2]) | (new[:, 0] == new[:, 2])
        q[stay] += q[gone]
        t[alive] = new
        alive = alive[~degenerate]
    final = t[alive]
    kept = np.unique(final)
    index = np.full(nv, -1, dtype=np.int64)
    index[kept] = np.arange(len(kept))
    return kept, index[final], alive


def surface_to_tol(surf: Any, tol_mm: float, *, samples: int = HAUSDORFF_SAMPLES) -> tuple[Any, float, int, bool]:
    """(decimated surface, measured Hausdorff, passes, scene nodes dropped): decimate_surface at t = tol_mm, lowered
    x 0.7 (at most 8 times) while the measured Hausdorff exceeds tol_mm (the quadric error bounds the distance to
    the old faces' planes, not to the faces)."""
    t = float(tol_mm)
    for passes in range(1, 10):
        out, dropped = decimate_surface(surf, t, None)
        h = hausdorff(surf.verts, surf.tris, out.verts, out.tris, samples)[0]
        if h <= tol_mm or passes == 9:
            break
        t *= 0.7
    return out, h, passes, dropped


def decimate_surface(surf: Any, tol_mm: float | None, target: int | None) -> tuple[Any, bool]:
    """(decimated SurfaceModel, scene nodes dropped): vertices welded by position, collapse_surface, attributes kept
    (per vertex when the surface had no seams, else per triangle corner); scene nodes, whose triangle ranges no
    longer hold, are dropped (the caller warns W_ATTRIBUTES_LOST)."""
    verts = np.asarray(surf.verts)
    tris = np.asarray(surf.tris, dtype=np.int64)
    labels = np.asarray(surf.labels)
    uniq, inv = np.unique(verts, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    welded = inv[tris]
    seams = len(uniq) != len(verts)
    attrs = {k: np.asarray(v) for k, v in surf.attrs.items()}
    m = len(tris)
    corner: dict[str, np.ndarray] = {}
    for key, value in attrs.items():
        per_vertex = len(value) == len(verts) and not (len(value) == 3 * m and seams)
        corner[key] = value[tris.reshape(-1)] if per_vertex else value
    kept, new_tris, alive = collapse_surface(uniq, welded, labels, tol_mm=tol_mm, target=target)
    out_attrs: dict[str, np.ndarray] = {}
    for key, value in corner.items():
        rows = value.reshape(m, 3, -1)[alive].reshape(3 * len(alive), -1)
        if not seams and len(attrs[key]) == len(verts):
            pv = np.zeros((len(uniq), value.shape[1]))
            pv[welded.reshape(-1)] = value
            out_attrs[key] = pv[kept]
        else:
            out_attrs[key] = rows
    dropped = bool(surf.nodes)
    out = surf.evolve(verts=uniq[kept], tris=new_tris, labels=labels[alive], attrs=out_attrs, nodes=(), provenance=None)
    return out, dropped
