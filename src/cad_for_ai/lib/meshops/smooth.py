"""Mesh smoothing (mesh.smooth): Taubin's lambda/mu filter on the welded vertex graph, and manifold3d's normal-based
smooth refinement; edge-length refinement for mesh.remesh.

Taubin (1995): each iteration moves every free vertex by lambda L(v) and then by mu L(v), with L(v) the mean of
its neighbours minus v (uniform umbrella weights), lambda = 0.5 and mu = -0.53, so a surface is smoothed without
the shrinking of plain Laplacian smoothing. Vertices of kept faces are pinned. The positions are applied with
MeshModel.warp, so labels, property channels and materials stay.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError

__all__ = [
    "LAMBDA",
    "MU",
    "refine_estimate",
    "refine_to_edge",
    "smallest_edge",
    "smooth_normals",
    "taubin",
    "taubin_positions",
]

LAMBDA = 0.5
MU = -0.53


def taubin_positions(
    verts: np.ndarray, tris: np.ndarray, iterations: int, pinned: np.ndarray | None = None
) -> np.ndarray:
    """New vertex positions after `iterations` Taubin passes (each a lambda and a mu step)."""
    from scipy.sparse import coo_matrix, diags

    v = np.asarray(verts, dtype=np.float64).copy()
    t = np.asarray(tris, dtype=np.int64)
    n = len(v)
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    e = np.unique(np.sort(e, axis=1), axis=0)
    adj = coo_matrix((np.ones(2 * len(e)), (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), shape=(n, n)).tocsr()
    deg = np.asarray(adj.sum(axis=1)).reshape(-1)
    avg = diags(1.0 / np.maximum(deg, 1.0)) @ adj
    free = np.ones(n, dtype=bool) if pinned is None else ~np.asarray(pinned, dtype=bool)
    free &= deg > 0
    for _ in range(int(iterations)):
        for factor in (LAMBDA, MU):
            lap = avg @ v - v
            v[free] += factor * lap[free]
    return v


def _position_map(model: Any, new_welded: np.ndarray) -> Any:
    """fn(p) for MeshModel.warp: property vertices take the new position of the welded vertex they coincide with."""
    welded, _, _ = model.arrays()

    def fn(p: np.ndarray) -> np.ndarray:
        both = np.vstack([welded, p])
        _, inv = np.unique(both, axis=0, return_inverse=True)
        inv = inv.reshape(-1)
        first = np.full(inv.max() + 1, -1, dtype=np.int64)
        first[inv[: len(welded)][::-1]] = np.arange(len(welded))[::-1]
        idx = first[inv[len(welded) :]]
        out = np.asarray(p, dtype=np.float64).copy()
        ok = idx >= 0
        out[ok] = new_welded[idx[ok]]
        return out

    return fn


def taubin(model: Any, iterations: int, pinned_labels: tuple[int, ...] = ()) -> tuple[Any, float]:
    """(smoothed MeshModel, largest vertex move in mm)."""
    verts, tris, labels = model.arrays()
    pinned = np.zeros(len(verts), dtype=bool)
    if pinned_labels:
        sel = np.isin(labels, np.asarray(pinned_labels, dtype=np.uint32))
        pinned[np.unique(tris[sel])] = True
    new = taubin_positions(verts, tris, iterations, pinned)
    move = float(np.linalg.norm(new - verts, axis=1).max(initial=0.0))
    return model.warp(_position_map(model, new)), move


def smooth_normals(model: Any, sharp_deg: float, tol_mm: float) -> tuple[Any, float]:
    """(model refined into the smooth surface its vertex normals define (manifold3d calculate_normals,
    smooth_by_normals, refine_to_tolerance; edges sharper than sharp_deg stay sharp), largest distance of a new
    vertex from the old surface (exact point-to-triangle distances): the original vertices stay put, so the move
    is that of the new surface between them)."""
    import manifold3d

    from cad_for_ai.kernel import guards
    from cad_for_ai.kernel.mesh import MeshModel

    m = model.manifold
    n_prop = m.num_prop()
    try:
        with_n = m.calculate_normals(float(sharp_deg))
        smooth = with_n.smooth_by_normals().refine_to_tolerance(float(tol_mm))
    except (manifold3d.ManifoldError, TypeError) as exc:
        raise CadError("E_GEOM_OP_FAILED", f"normal smoothing failed ({exc})", "use method=taubin") from exc
    smooth = guards.checked(smooth, op="smooth normals", sliver_mm3=0.0)
    if smooth.num_prop() > n_prop:  # drop the normal channels added above (keep the model's own channels)
        mesh = smooth.to_mesh64()
        vp = np.asarray(mesh.vert_properties)[:, : 3 + n_prop]
        smooth = manifold3d.Manifold(
            manifold3d.Mesh64(
                vert_properties=np.ascontiguousarray(vp),
                tri_verts=np.asarray(mesh.tri_verts),
                merge_from_vert=np.asarray(mesh.merge_from_vert),
                merge_to_vert=np.asarray(mesh.merge_to_vert),
                face_id=np.asarray(mesh.face_id),
            )
        )
    out = MeshModel.from_manifold(smooth, feature="smooth", names=model.names, props=model.props)
    out = out.evolve(materials=model.materials, tags=model.tags, intents=model.intents, meta=model.meta)
    from cad_for_ai.lib.meshops.decimate import MeshDistance

    old_v, old_t, _ = model.arrays()
    new_v, _, _ = out.arrays()
    move = MeshDistance(old_v, old_t.astype(np.int64)).query(new_v, exact=True)[0]
    return out, float(move.max(initial=0.0))


def refine_estimate(model: Any, edge_mm: float) -> int:
    """About how many triangles refining to edge_mm makes: each triangle splits into ceil(longest edge / edge_mm)^2
    (refine_to_length splits every edge into that many pieces)."""
    v, t, _ = model.arrays()
    t = t.astype(np.int64)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    longest = np.maximum(
        np.maximum(np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1)), np.linalg.norm(a - c, axis=1)
    )
    return int((np.maximum(1.0, np.ceil(longest / float(edge_mm) - 1e-9)) ** 2).sum())


def smallest_edge(model: Any, limit: int) -> float:
    """The smallest edge_mm (3 significant digits, rounded up) whose refine_estimate stays within `limit`."""
    v, t, _ = model.arrays()
    t = t.astype(np.int64)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    longest = np.maximum(
        np.maximum(np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1)), np.linalg.norm(a - c, axis=1)
    )
    e = max(float(np.sqrt((longest**2).sum() / max(1, int(limit)))), 1e-12)
    for _ in range(60):
        step = 10.0 ** (math.floor(math.log10(e)) - 2)
        e = math.ceil(e / step) * step
        if refine_estimate(model, e) <= limit:
            return float(f"{e:.3g}")
        e *= 1.05
    return float(f"{e:.3g}")


def refine_to_edge(model: Any, edge_mm: float, tries: int = 8) -> tuple[Any, float]:
    """(model whose edges are all <= edge_mm, longest edge): Manifold.refine_to_length at a shrinking length until
    every edge, triangle diagonals included, is short enough."""
    target = float(edge_mm)
    length = target
    out, longest = model, _longest(model)
    for _ in range(tries):
        if longest <= target:
            break
        out = model.refine_to_length(length)
        longest = _longest(out)
        length *= 0.95 * target / max(longest, 1e-12)
    if longest > target * (1 + 1e-9):
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"refinement stopped at edges of {longest:.4g} mm",
            "use a larger edge_mm",
            param="edge_mm",
        )
    return out, longest


def _longest(model: Any) -> float:
    v, t, _ = model.arrays()
    t = t.astype(np.int64)
    e = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    return float(np.linalg.norm(v[e[:, 0]] - v[e[:, 1]], axis=1).max(initial=0.0))
