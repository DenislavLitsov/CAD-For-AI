"""Isotropic remeshing with pinned features and a separate quad-capable export.

All edits operate on closed triangle connectivity. Preserve labels and sharp
ridges, reject link-condition failures and inverted faces, and measure against
the original tessellation after the final conversion to MeshModel.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.meshops import decimate, smooth

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx

_FIX = "choose a smaller edge_mm to resolve the narrowest features or use mesh.remesh to subdivide only"


def _normals(v: np.ndarray, t: np.ndarray) -> np.ndarray:
    return np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])


def _dot(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    return np.einsum("ij,ij->i", a, b)


def _topology(v: np.ndarray, t: np.ndarray, lab: np.ndarray) -> tuple[np.ndarray, ...]:
    edges, counts, owners = decimate._edges(t)
    if np.any(counts != 2):
        raise CadError("E_GEOM_OP_FAILED", "each edge must have two incident triangles", _FIX)
    n = _normals(v, t)
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-300)[:, None]
    left, right = owners.T
    cosine = _dot(n[left], n[right])
    fixed = (cosine < math.cos(math.radians(35))) | (lab[left] != lab[right])
    pinned = np.zeros(len(v), bool)
    pinned[edges[fixed]] = True
    return edges, owners, pinned, fixed, cosine


def _collapse(v: np.ndarray, t: np.ndarray, lab: np.ndarray, target: float) -> tuple[np.ndarray, ...]:
    """Collapse short edges in disjoint one-rings, preserving the link of each vertex."""
    edges, _, pinned, _, _ = _topology(v, t, lab)
    lens = np.linalg.norm(v[edges[:, 0]] - v[edges[:, 1]], axis=1)
    candidates = np.flatnonzero((lens < 0.74 * target) & ~pinned[edges].all(axis=1))
    if len(candidates) == 0:
        return v, t, lab
    # Sparse adjacency keeps memory proportional to the edge count.
    from scipy.sparse import csr_matrix

    u, w = edges.T
    adj = csr_matrix((np.ones(2 * len(u), np.int8), (np.r_[u, w], np.r_[w, u])), shape=(len(v), len(v)))
    locked = np.zeros(len(v), bool)
    mapping = np.arange(len(v))
    for k in candidates[np.argsort(np.round(lens[candidates] / target, 11), kind="stable")]:
        i, j = edges[k]
        if locked[i] or locked[j]:
            continue
        if pinned[j]:
            i, j = j, i
        a = adj.indices[adj.indptr[i] : adj.indptr[i + 1]]
        b = adj.indices[adj.indptr[j] : adj.indptr[j + 1]]
        if len(a) <= 3 or len(b) <= 3 or len(set(a).intersection(b)) != 2:
            continue
        if np.max(np.linalg.norm(v[b] - v[i], axis=1)) > 1.65 * target:
            continue
        mapping[j] = i
        locked[a] = True
        locked[b] = True
    if np.all(mapping == np.arange(len(v))):
        return v, t, lab
    new = mapping[t]
    alive = np.all(new != np.roll(new, 1, axis=1), axis=1)
    before, after = _normals(v, t), _normals(v, new)
    invalid = alive & (_dot(before, after) <= 0.25 * _dot(before, before))
    if invalid.any():
        cancel = t[invalid].ravel()
        mapping[cancel] = cancel
        new = mapping[t]
        alive = np.all(new != np.roll(new, 1, axis=1), axis=1)
    kept, renumber = np.unique(new[alive], return_inverse=True)
    return v[kept], renumber.reshape(-1, 3), lab[alive]


def _diamonds(t: np.ndarray, edges: np.ndarray, owners: np.ndarray) -> tuple[np.ndarray, ...]:
    """Orient the adjacent faces as (a,b,c) and (b,a,d) along their common diagonal."""
    a, b = edges.T
    left, right = owners.T
    c = t[left].sum(axis=1) - a - b
    d = t[right].sum(axis=1) - a - b
    ccw = np.any((t[left] == a[:, None]) & (np.roll(t[left], -1, axis=1) == b[:, None]), axis=1)
    return np.where(ccw, a, b), np.where(ccw, b, a), c, d


def _flip(v: np.ndarray, t: np.ndarray, lab: np.ndarray) -> None:
    """Shorten interior diagonals on locally convex patches without adding a duplicate edge."""
    edges, owners, _, fixed, _ = _topology(v, t, lab)
    a, b, c, d = _diamonds(t, edges, owners)
    current = np.linalg.norm(v[b] - v[a], axis=1)
    alt = np.linalg.norm(v[c] - v[d], axis=1)
    new_edge = np.minimum(c, d) * len(v) + np.maximum(c, d)
    present = edges[:, 0] * len(v) + edges[:, 1]
    normal = _normals(v, t)
    fi, fj = owners.T
    axis = normal[fi] + normal[fj]
    f = np.cross(v[d] - v[c], v[b] - v[c])
    g = np.cross(v[c] - v[d], v[a] - v[d])
    norm = _dot(axis, axis)
    legal = (
        ~fixed
        & (alt < 0.975 * current)
        & (_dot(f, axis) > 0.1 * norm)
        & (_dot(g, axis) > 0.1 * norm)
        & ~np.isin(new_edge, present)
    )
    taken = np.zeros(len(t), bool)
    added = set()
    for k in np.flatnonzero(legal):
        i, j = owners[k]
        if taken[i] or taken[j] or new_edge[k] in added:
            continue
        taken[i] = taken[j] = True
        added.add(new_edge[k])
        t[i] = c[k], d[k], b[k]
        t[j] = d[k], c[k], a[k]


def _relax(v: np.ndarray, t: np.ndarray, lab: np.ndarray, source: decimate.MeshDistance) -> np.ndarray:
    """Under-relax the one-ring centroid, then restore surface position and orientation."""
    edges, _, pinned, _, _ = _topology(v, t, lab)
    if pinned.all():
        return v
    row, col = edges.T
    summed = np.zeros_like(v)
    np.add.at(summed, row, v[col])
    np.add.at(summed, col, v[row])
    mean = summed / np.bincount(edges.ravel(), minlength=len(v))[:, None]
    proposed = v.copy()
    proposed[~pinned] = source.query((v * 0.4 + mean * 0.6)[~pinned], exact=True)[2]
    n = _normals(v, t)
    for _ in range(4):
        other = _normals(proposed, t)
        changed = _dot(n, other) < 0.2 * _dot(n, n)
        if not changed.any():
            return proposed
        proposed[t[changed]] = v[t[changed]]
    return v


def _ordered(mesh: MeshModel) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Normalize native traversal order before resolving ties in the mesh edits.

    Use rounded keys only to order geometrically identical inputs.
    """
    v, t, labels = mesh.arrays()
    scale = np.ptp(v, axis=0).max()
    keys = np.round((v - v.min(axis=0)) / max(scale, 1e-300), 11)
    order = np.lexsort((v[:, 2], v[:, 1], v[:, 0], keys[:, 2], keys[:, 1], keys[:, 0]))
    remap = np.empty(len(order), dtype=np.int64)
    remap[order] = np.arange(len(order))
    tri = remap[t]
    tri = np.take_along_axis(tri, (tri.argmin(axis=1)[:, None] + np.arange(3)) % 3, axis=1)
    sequence = np.lexsort((tri[:, 2], tri[:, 1], tri[:, 0]))
    return v[order], tri[sequence], labels[sequence]


def _working_points(vertices: np.ndarray, edge: float) -> np.ndarray:
    """Resolve equidistant projections consistently for scans from different math libraries."""
    scale = float(np.ptp(vertices, axis=0).max())
    digits = min(15, max(0, 12 - math.floor(math.log10(scale))))
    snapped = np.round(vertices, digits)
    if np.max(np.abs(snapped - vertices)) > 1e-10 * edge or len(np.unique(snapped, axis=0)) != len(vertices):
        return vertices
    return snapped


def _obj(mesh: MeshModel, pair: bool) -> tuple[bytes, int]:
    """Pair near-rectangular, convex quads only. Keep the original diagonal for triangulating readers."""
    v, t, lab = _ordered(mesh)
    paired = np.zeros(len(t), bool)
    faces: list[tuple[int, ...]] = []
    if pair:
        edges, owners, _, fixed, cosine = _topology(v, t, lab)
        a, b, c, d = _diamonds(t, edges, owners)
        loops = np.column_stack([a, d, b, c])
        vectors = v[np.roll(loops, -1, axis=1)] - v[loops]
        lengths = np.linalg.norm(vectors, axis=2)
        directions = vectors / np.maximum(lengths[:, :, None], 1e-300)
        next_dir = np.roll(directions, -1, axis=1)
        normal = _normals(v, t)[owners[:, 0]]
        convex = np.all(np.einsum("ijk,ik->ij", np.cross(directions, next_dir), normal) > 0, axis=1)
        skew = np.max(np.abs(np.sum(directions * next_dir, axis=2)), axis=1)
        ratio = lengths.max(axis=1) / np.maximum(lengths.min(axis=1), 1e-300)
        ok = ~fixed & convex & (cosine > 0.94) & (skew < 0.8) & (ratio < 3.0)
        score = skew + 0.15 * (ratio - 1) + 2 * (1 - cosine)
        ids = np.flatnonzero(ok)
        for k in ids[np.argsort(np.round(score[ids], 11), kind="stable")]:
            i, j = owners[k]
            if not (paired[i] or paired[j]):
                paired[i] = paired[j] = True
                faces.append(tuple(loops[k]))
    quads = len(faces)
    faces.extend(map(tuple, t[~paired]))
    lines = ["# CAD_For_AI mesh, units mm"]
    lines.extend(f"v {x:.17g} {y:.17g} {z:.17g}" for x, y, z in v)
    lines.extend("f " + " ".join(str(i + 1) for i in face) for face in faces)
    return ("\n".join(lines) + "\n").encode("ascii"), quads


def rebuild(ctx: Ctx, source: MeshModel, edge: float, quads: bool) -> tuple[MeshModel, dict[str, Any], bytes, float]:
    limit = min(ctx.settings.max_tris, 150_000)
    if edge < math.sqrt(source.area_mm2() / limit):
        raise CadError(
            "E_TOO_LARGE", f"target would exceed the {limit} triangle budget", "increase edge_mm", param="edge_mm"
        )
    refined, _ = smooth.refine_to_edge(source, 1.42 * edge, limit=limit, check_cancel=ctx.check_cancel)
    a, b, _ = _ordered(source)
    distance = decimate.MeshDistance(_working_points(a, edge), b)
    points, t, labels = _ordered(refined)
    v = _working_points(points, edge)
    if v is not points:
        # Leave feature lines and corners at their exact input coordinates.
        pinned = _topology(points, t, labels)[2]
        v[pinned] = points[pinned]
    for iteration in range(20):
        ctx.check_cancel()
        count = len(t)
        v, t, labels = _collapse(v, t, labels, edge)
        _flip(v, t, labels)
        v = _relax(v, t, labels, distance)
        if iteration >= 4 and len(t) >= 0.97 * count:
            break
    out = MeshModel.from_arrays(v, t, labels, source.names, feature=ctx.feature).evolve(materials=source.materials)
    x, y, _ = out.arrays()
    if (
        source.bodies() != out.bodies()
        or 2 * len(a) - len(b) != 2 * len(x) - len(y)
        or set(source.names.names()) != set(out.names.names())
    ):
        raise CadError("E_GEOM_OP_FAILED", "remeshing changed body count, Euler characteristic or labels", _FIX)
    ctx.check_cancel()
    dev = decimate.hausdorff(a, b, x, y)[0]
    obj, nquads = _obj(out, quads)
    stats = {"tris": out.tris(), "quads": nquads, "max_dev_mm": dev, "area_mm2": out.area_mm2()}
    return out, stats, obj, math.sqrt(source.area_mm2() / decimate.HAUSDORFF_SAMPLES)
