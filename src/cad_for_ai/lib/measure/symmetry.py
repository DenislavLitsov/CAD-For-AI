"""Mirror planes and rotation axes of a solid (measure.symmetry).

A symmetry plane passes through the centroid and its normal is an eigenvector of the inertia tensor J (a reflection R
with R J R = J commutes with J); likewise every rotation axis. Candidates are therefore the principal axes; inside a
degenerate eigenspace (equal moments: prisms, cubes, spheres) the hull-face normals that lie in it, their pairwise
bisectors, and the intersections of planes already found. A candidate's score is the Hausdorff distance between
the surface and its image, read as the largest distance from a transformed test point (area-weighted samples and
the mesh vertices) to the surface (the image of a surface under an isometry is at the same Hausdorff distance both
ways). A rotation axis has order n when the turn by 2 pi / n scores within tolerance (the largest such n up to 64);
order 0 means any angle (a turn by 1 rad, irrational in turns, passes too).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from cad_for_ai.lib.measure.deviation import SurfaceIndex, surface_samples, tri_geometry

__all__ = ["Symmetry", "find_symmetry", "inertia_frame", "reflection", "rotation", "rows"]

MAX_ORDER = 64
MAX_AXES = 12  # rotation-axis candidates tested at most (in priority order)


def inertia_frame(verts: np.ndarray, tris: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(volume centroid, eigenvalues ascending, eigenvectors as columns) of the solid's inertia tensor about its
    centroid (polyhedral integrals over tetrahedra from the origin; unit density)."""
    v = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    vol = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
    total = float(vol.sum())
    if abs(total) < 1e-300:
        raise ValueError("the solid encloses no volume")
    cen = ((a + b + c) / 4.0 * vol[:, None]).sum(axis=0) / total
    a, b, c = a - cen, b - cen, c - cen
    # second moments of each tetrahedron (0, a, b, c): vol/20 (sum x_i x_j + (sum x_i)(sum x_j))
    s = a + b + c
    cov = np.zeros((3, 3))
    for i in range(3):
        for j in range(3):
            cov[i, j] = float(
                (vol * (a[:, i] * a[:, j] + b[:, i] * b[:, j] + c[:, i] * c[:, j] + s[:, i] * s[:, j])).sum() / 20.0
            )
    inertia = np.trace(cov) * np.eye(3) - cov
    vals, vecs = np.linalg.eigh(inertia)
    return cen, vals, vecs


def reflection(point: np.ndarray, normal: np.ndarray) -> np.ndarray:
    """The 4x4 mirror about the plane through `point` with unit `normal`."""
    n = np.asarray(normal, dtype=np.float64)
    n = n / np.linalg.norm(n)
    m = np.eye(4)
    m[:3, :3] -= 2.0 * np.outer(n, n)
    m[:3, 3] = 2.0 * float(np.dot(point, n)) * n
    return m


def rotation(point: np.ndarray, axis: np.ndarray, angle_rad: float) -> np.ndarray:
    """The 4x4 rotation by angle_rad about the axis through `point` (Rodrigues)."""
    k = np.asarray(axis, dtype=np.float64)
    k = k / np.linalg.norm(k)
    kx = np.array([[0.0, -k[2], k[1]], [k[2], 0.0, -k[0]], [-k[1], k[0], 0.0]])
    r = np.eye(3) + math.sin(angle_rad) * kx + (1.0 - math.cos(angle_rad)) * (kx @ kx)
    m = np.eye(4)
    m[:3, :3] = r
    m[:3, 3] = np.asarray(point, dtype=np.float64) - r @ np.asarray(point, dtype=np.float64)
    return m


def _canon(v: np.ndarray) -> np.ndarray:
    """A unit vector with its largest-magnitude component positive and tiny components zeroed."""
    u = np.asarray(v, dtype=np.float64)
    u = u / np.linalg.norm(u)
    u = np.where(np.abs(u) < 1e-12, 0.0, u)
    i = int(np.argmax(np.abs(u)))
    return -u if u[i] < 0 else u


def _dedupe(vectors: list[np.ndarray], cos_tol: float = 1.0 - 1e-9) -> list[np.ndarray]:
    out: list[np.ndarray] = []
    for v in vectors:
        if not np.isfinite(v).all() or float(np.linalg.norm(v)) < 1e-12:
            continue
        c = _canon(v)
        if all(abs(float(np.dot(c, o))) < cos_tol for o in out):
            out.append(c)
    return out


@dataclass(frozen=True)
class Symmetry:
    """Found planes (normal, offset along the normal, score) and axes (direction, point, order; 0 = any angle)."""

    planes: list[tuple[np.ndarray, float, float]]
    axes: list[tuple[np.ndarray, np.ndarray, int]]
    centroid: np.ndarray


class _Scorer:
    def __init__(self, index: SurfaceIndex, points: np.ndarray, threshold: float) -> None:
        self.index = index
        self.points = points
        # staged subsets: most wrong candidates fail on a few points
        self.stages = [points[:: max(1, len(points) // 32)], points[:: max(1, len(points) // 256)], points]
        self.threshold = threshold

    def score(self, m4: np.ndarray) -> float:
        """The largest distance from transformed test points to the surface (that of a failing subset when one
        fails)."""
        worst = 0.0
        for pts in self.stages:
            moved = pts @ m4[:3, :3].T + m4[:3, 3]
            d, _, _ = self.index.query(moved, upper=self.threshold * 4.0 + 1e-9)
            worst = float(np.max(d)) if len(d) else 0.0
            if worst > self.threshold:
                return worst
        return worst


def _hull_normals(verts: np.ndarray, limit: int = 40) -> list[np.ndarray]:
    """Outward normals of the convex hull's largest faces (coplanar triangles merged), largest area first."""
    import manifold3d

    hull = manifold3d.Manifold.hull_points(np.ascontiguousarray(verts, dtype=np.float64))
    mm = hull.to_mesh64()
    hv = np.asarray(mm.vert_properties, dtype=np.float64)[:, :3]
    ht = np.asarray(mm.tri_verts, dtype=np.int64)
    if not len(ht):
        return []
    normals, areas, _ = tri_geometry(hv, ht)
    key = np.round(normals, 6)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    summed = np.zeros(len(uniq))
    np.add.at(summed, inv.reshape(-1), areas)
    order = np.argsort(-summed, kind="stable")[:limit]
    return [uniq[i] / np.linalg.norm(uniq[i]) for i in order if np.linalg.norm(uniq[i]) > 0]


def _subspaces(vals: np.ndarray, vecs: np.ndarray, rel: float) -> list[np.ndarray]:
    """Eigenspaces of equal eigenvalues (within rel x the largest): arrays of basis columns."""
    groups: list[list[int]] = []
    scale = max(float(np.max(np.abs(vals))), 1e-300)
    for i in range(3):
        for g in groups:
            if abs(vals[i] - vals[g[0]]) <= rel * scale:
                g.append(i)
                break
        else:
            groups.append([i])
    return [vecs[:, g] for g in groups]


def find_symmetry(
    verts: np.ndarray,
    tris: np.ndarray,
    *,
    tol_mm: float,
    max_planes: int,
    samples: int = 3000,
    degenerate_rel: float = 1e-4,
) -> Symmetry:
    """Mirror planes (at most max_planes, best scores first) and rotation axes of a closed triangle mesh, each
    within tol_mm (Hausdorff distance between the surface and its image)."""
    v = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64)
    cen, vals, vecs = inertia_frame(v, t)
    smp = surface_samples(v, t, None, samples)
    step = max(1, len(v) // 4000)
    test = np.concatenate([smp.points, v[::step]])
    index = SurfaceIndex(v, t)
    scorer = _Scorer(index, test, float(tol_mm))
    spaces = _subspaces(vals, vecs, degenerate_rel)
    hull = _hull_normals(v)
    cands: list[np.ndarray] = []
    for basis in spaces:
        if basis.shape[1] == 1:
            cands.append(basis[:, 0])
            continue
        proj = [basis @ (basis.T @ n) for n in hull]
        proj = [p for p in proj if np.linalg.norm(p) > 0.5]  # normals (nearly) inside the eigenspace
        inside = _dedupe([p / np.linalg.norm(p) for p in proj])[:24]
        cands.extend(basis[:, k] for k in range(basis.shape[1]))
        cands.extend(inside)
        for i in range(len(inside)):
            for j in range(i + 1, len(inside)):
                cands.append(inside[i] + inside[j])
                cands.append(inside[i] - inside[j])
    # candidates in priority order (principal axes, hull normals by area, bisectors); stop at max_planes found
    planes: list[tuple[np.ndarray, float, float]] = []
    for n in _dedupe(cands):
        if len(planes) >= max(0, int(max_planes)):
            break
        s = scorer.score(reflection(cen, n))
        if s <= tol_mm:
            planes.append((n, float(np.dot(cen, n)), s))
    planes.sort(key=lambda r: (round(r[2], 9), tuple(-np.round(r[0], 9))))
    axis_cands = [vecs[:, k] for k in range(3)]
    for i in range(len(planes)):
        for j in range(i + 1, len(planes)):
            axis_cands.append(np.cross(planes[i][0], planes[j][0]))
    for basis in spaces:
        if basis.shape[1] > 1:
            axis_cands.extend(basis @ (basis.T @ n) for n in hull[:12])
    axes: list[tuple[np.ndarray, np.ndarray, int]] = []
    for k in [a for a in _dedupe(axis_cands) if _is_eigen(a, vals, vecs)][:MAX_AXES]:
        order = _order(scorer, cen, k, float(tol_mm))
        if order != 1:
            axes.append((k, cen.copy(), order))
    axes.sort(key=lambda r: (-(10**6 if r[2] == 0 else r[2]), tuple(-np.round(r[0], 9))))
    return Symmetry(planes=planes, axes=axes, centroid=cen)


def _is_eigen(k: np.ndarray, vals: np.ndarray, vecs: np.ndarray) -> bool:
    inertia = vecs @ np.diag(vals) @ vecs.T
    u = k / np.linalg.norm(k)
    resid = inertia @ u - float(u @ inertia @ u) * u
    return float(np.linalg.norm(resid)) <= 1e-3 * max(float(np.max(np.abs(vals))), 1e-300)


def _order(scorer: _Scorer, cen: np.ndarray, axis: np.ndarray, tol: float) -> int:
    """The rotation order about the axis: 0 for any angle, else the largest n <= MAX_ORDER whose turn 2 pi / n
    passes (1 when none)."""
    if scorer.score(rotation(cen, axis, 1.0)) <= tol and scorer.score(rotation(cen, axis, 0.1)) <= tol:
        return 0
    for n in range(MAX_ORDER, 1, -1):
        if scorer.score(rotation(cen, axis, 2.0 * math.pi / n)) <= tol:
            return n
    return 1


def rows(sym: Symmetry) -> tuple[list[list[Any]], list[list[Any]]]:
    """(plane rows [normal, offset_mm, score_mm], axis rows [axis, point_mm, order]) for the tables."""
    planes = [[[float(x) + 0.0 for x in n], float(off) + 0.0, float(s)] for n, off, s in sym.planes]
    axes = [[[float(x) + 0.0 for x in k], [float(x) + 0.0 for x in p], int(o)] for k, p, o in sym.axes]
    return planes, axes
