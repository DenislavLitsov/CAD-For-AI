"""Mesh smoothing (mesh.smooth): Taubin's lambda/mu filter on the welded vertex graph, and manifold3d's normal-based
smooth refinement; edge-length refinement for mesh.remesh.

Taubin (1995): each iteration moves every free vertex by lambda L(v) and then by mu L(v), with L(v) the mean of
its neighbours minus v (uniform umbrella weights), lambda = 0.5 and mu = -0.53, so a surface is smoothed without
the shrinking of plain Laplacian smoothing. Vertices of kept faces are pinned. The positions are applied with
MeshModel.warp, so labels, property channels and materials stay.
"""

from __future__ import annotations

import math
from collections.abc import Callable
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
    """Per-triangle uniform subdivision estimate, independent of the actual adaptive subdivision."""
    v, t, _ = model.arrays()
    t = t.astype(np.int64)
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    longest = np.maximum(
        np.maximum(np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1)), np.linalg.norm(a - c, axis=1)
    )
    return int((np.maximum(1.0, np.ceil(longest / float(edge_mm) - 1e-9)) ** 2).sum())


def _edge_info(verts: np.ndarray, tris: np.ndarray, target: float) -> tuple[np.ndarray, float]:
    """A bit per directed triangle edge, computed in bounded batches."""
    flags = np.zeros(len(tris), dtype=np.uint8)
    longest = 0.0
    for start in range(0, len(tris), 65536):
        batch = tris[start : start + 65536]
        for j in range(3):
            delta = verts[batch[:, j], :3] - verts[batch[:, (j + 1) % 3], :3]
            lengths = np.linalg.norm(delta, axis=1)
            longest = max(longest, float(lengths.max(initial=0.0)))
            flags[start : start + len(batch)] |= (lengths > target).astype(np.uint8) << j
    return flags, longest


def _retry(longest: float, count: int, limit: int) -> CadError:
    if count > limit:
        return CadError(
            "E_TOO_LARGE",
            f"the source already has {count} triangles, more than the effective triangle limit {limit}",
            "use mesh.decimate first or inspect a smaller source",
            param="model",
        )
    edge = _safe_edge(longest, count, limit)
    return CadError(
        "E_TOO_LARGE",
        f"refinement would exceed the effective triangle limit {limit}",
        f"try edge_mm >= {edge:g} for a subdivision within the triangle limit",
        param="edge_mm",
        retry={"edge_mm": edge},
    )


def _safe_edge(longest: float, count: int, limit: int) -> float:
    # Dividing every source edge into n equal pieces costs exactly n² triangles per source triangle.
    n = math.isqrt(limit // count)
    edge = longest / n
    step = 10.0 ** (math.floor(math.log10(edge)) - 2)
    rounded = float(f"{math.ceil(edge / step) * step:.3g}")
    return max(rounded, edge)


def smallest_edge(model: Any, limit: int) -> float:
    """A conservative retry length for uniform subdivision, rounded upwards."""
    longest = _longest(model)
    if model.tris() > limit:
        raise _retry(longest, model.tris(), limit)
    return _safe_edge(longest, model.tris(), limit)


def _strips(
    vertices: np.ndarray, faces: np.ndarray, labels: np.ndarray, flags: np.ndarray, n: int, count: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Split pairs of long sides into equal intervals and join corresponding points across the face."""
    ids = np.flatnonzero(flags)
    first = np.array([0, 0, 0, 1, 0, 0, 2, 0])[flags[ids]]
    a, b, c = (faces[ids, (first + i) % 3] for i in range(3))
    stride = len(vertices)
    # Each edge receives a unique run of n-1 interior points, in ascending vertex order.
    left = np.stack((a, a), axis=1)
    right = np.stack((b, c), axis=1)
    key = np.minimum(left, right).astype(np.int64) * stride + np.maximum(left, right)
    ordered, inverse = np.unique(key, return_inverse=True)
    starts = stride + inverse.reshape(-1, 2) * (n - 1)
    directions = np.where(left < right, 1, -1)
    starts += np.where(directions < 0, n - 2, 0)
    v = np.empty((stride + len(ordered) * (n - 1), vertices.shape[1]), dtype=np.float64)
    v[:stride] = vertices
    for start in range(0, len(v) - stride, 65536):
        indices = np.arange(start, min(start + 65536, len(v) - stride))
        p, q = np.divmod(ordered[indices // (n - 1)], stride)
        weight = (indices % (n - 1) + 1)[:, None]
        # Integer weights produce bit-identical coordinates on opposite sides of a UV seam.
        v[stride + start : stride + start + len(p)] = (vertices[p] * (n - weight) + vertices[q] * weight) / n
    new = np.empty((count, 3), dtype=faces.dtype)
    tags = np.empty(count, dtype=labels.dtype)
    fixed = np.flatnonzero(flags == 0)
    new[: len(fixed)] = faces[fixed]
    tags[: len(fixed)] = labels[fixed]
    # One tip triangle and n-1 triangulated quadrilaterals per selected face.
    for start in range(0, len(ids) * n, 65536):
        row, step = np.divmod(np.arange(start, min(len(ids) * n, start + 65536)), n)
        along = starts[row] + step[:, None] * directions[row]
        u = np.where(step == n - 1, b[row], along[:, 0])
        w = np.where(step == n - 1, c[row], along[:, 1])
        prev_u = np.where(step == 0, a[row], along[:, 0] - directions[row, 0])
        prev_w = np.where(step == 0, a[row], along[:, 1] - directions[row, 1])
        across = np.linalg.norm(v[prev_u, :3] - v[w, :3], axis=1) <= np.linalg.norm(v[prev_w, :3] - v[u, :3], axis=1)
        pos = len(fixed) + row * (2 * n - 1) + 2 * step
        new[pos, 0] = np.where(across, prev_u, prev_w)
        new[pos, 1] = u
        new[pos, 2] = w
        tags[pos] = labels[ids[row]]
        rest = step > 0
        before = pos[rest] - 1
        new[before, 0] = prev_u[rest]
        new[before, 1] = np.where(across, w, u)[rest]
        new[before, 2] = prev_w[rest]
        tags[before] = tags[pos[rest]]
    return v, new, tags


def _split(
    vertices: np.ndarray,
    faces: np.ndarray,
    labels: np.ndarray,
    flags: np.ndarray,
    count: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Bisect all marked edges, splitting incident faces consistently on both sides of each seam."""
    marked = (flags[:, None] & np.array([1, 2, 4], dtype=np.uint8)) != 0
    rows, cols = np.nonzero(marked)
    a, b = faces[rows, cols], faces[rows, (cols + 1) % 3]
    stride = len(vertices)
    key = np.minimum(a, b).astype(np.int64) * stride + np.maximum(a, b)
    distinct, inverse = np.unique(key, return_inverse=True)
    mid = np.zeros_like(faces)
    mid[rows, cols] = inverse.reshape(-1) + stride
    del marked, rows, cols, a, b, key, inverse
    # Property vertices are deliberately distinct across UV and colour seams.
    # Their position averages still coincide exactly and get welded by the kernel.
    v = np.empty((stride + len(distinct), vertices.shape[1]), dtype=np.float64)
    v[:stride] = vertices
    for start in range(0, len(distinct), 65536):
        i, j = np.divmod(distinct[start : start + 65536], stride)
        v[stride + start : stride + start + len(i)] = (vertices[i] + vertices[j]) * 0.5
    new = np.empty((count, 3), dtype=faces.dtype)
    tags = np.empty(count, dtype=labels.dtype)
    cursor = 0

    def emit(source: np.ndarray, i: np.ndarray, j: np.ndarray, k: np.ndarray) -> None:
        nonlocal cursor
        dst = slice(cursor, cursor + len(source))
        new[dst, 0], new[dst, 1], new[dst, 2] = i, j, k
        tags[dst] = labels[source]
        cursor += len(source)

    for code in range(8):
        selected = np.flatnonzero(flags == code)
        # Cycle the parent to place a single split on AB or a double split on AB and CA.
        first = (0, 0, 1, 1, 2, 0, 2, 0)[code]
        second, third = (first + 1) % 3, (first + 2) % 3
        for start in range(0, len(selected), 65536):
            ids = selected[start : start + 65536]
            a, b, c = (faces[ids, i] for i in (first, second, third))
            u, w = mid[ids, first], mid[ids, third]
            if code == 0:
                emit(ids, a, b, c)
            elif code in (1, 2, 4):
                emit(ids, a, u, c)
                emit(ids, u, b, c)
            elif code == 7:
                t = mid[ids, second]
                emit(ids, a, u, w)
                emit(ids, b, t, u)
                emit(ids, c, w, t)
                emit(ids, u, t, w)
            else:
                emit(ids, a, u, w)
                # The shorter diagonal of the remaining quadrilateral limits
                # aspect ratio deterioration on a long, narrow parent.
                use_uc = np.linalg.norm(v[u, :3] - v[c, :3], axis=1) <= np.linalg.norm(v[b, :3] - v[w, :3], axis=1)
                emit(ids, u, b, np.where(use_uc, c, w))
                emit(ids, np.where(use_uc, u, b), c, w)
    assert cursor == count
    return v, new, tags


def refine_to_edge(
    model: Any,
    edge_mm: float,
    tries: int = 32,
    *,
    limit: int = 5_000_000,
    check_cancel: Callable[[], None] | None = None,
) -> tuple[Any, float]:
    """Partition the input triangles without moving the surface. Enforce the budget before every split."""
    from cad_for_ai.kernel.mesh import MeshModel

    target = float(edge_mm)
    verts, tris, labels = model.prop_arrays()
    flags, longest = _edge_info(verts, tris, target)
    total = len(tris)
    if total > limit:
        raise _retry(longest, total, limit)
    if not flags.any():
        return model, longest
    # An equilateral triangle maximises area for a given maximum edge.
    # Reject impossible jobs before building any subdivision, including tiny
    # target values whose squared reciprocals would overflow.
    area = model.area_mm2()
    if target < math.sqrt(4 * area / (math.sqrt(3) * limit)):
        raise _retry(longest, total, limit)
    divisions = math.ceil(longest / target)
    uniform = total * divisions**2

    def regular():
        if check_cancel:
            check_cancel()
        result = model.refine(divisions, linear=True)
        measured = _longest(result)
        if result.tris() > limit:
            raise _retry(longest, total, limit)
        if measured > target * (1 + 1e-9):
            raise CadError(
                "E_GEOM_OP_FAILED",
                "The requested edge length could not be resolved.",
                "Choose a larger edge_mm.",
                param="edge_mm",
            )
        return result, measured

    # Uniform subdivision avoids iterative passes on regular faces. Mixed scales
    # and skinny triangles benefit from refining only edges over the target.
    if uniform <= limit and uniform <= max(4 * total, 6 * area / target**2):
        return regular()
    added = np.array([0, 1, 1, 2, 1, 2, 2, 3], dtype=np.uint8)
    current = longest
    # Long extruded walls have two long edges and a short base. Pairing the long
    # edges avoids repeated bisection of the diagonals it would otherwise introduce.
    if divisions > 4:
        long_edges, _ = _edge_info(verts, tris, 0.75 * longest)
        active = added[long_edges]
        count = total + 2 * (divisions - 1) * int(np.count_nonzero(active))
        if count <= limit and np.all((active == 0) | (active == 2)):
            if check_cancel:
                check_cancel()
            verts, tris, labels = _strips(verts, tris, labels, long_edges, divisions, count)
            flags, current = _edge_info(verts, tris, target)
    for _ in range(tries):
        if check_cancel:
            check_cancel()
        if current > target * (1 + 1e-9):
            count = len(tris) + int(added[flags].sum())
            if count > limit:
                if uniform <= limit:
                    return regular()
                raise _retry(longest, total, limit)
            verts, tris, labels = _split(verts, tris, labels, flags, count)
            flags, current = _edge_info(verts, tris, target)
        if current <= target * (1 + 1e-9):
            out = MeshModel.from_arrays(
                verts[:, :3],
                tris,
                labels,
                model.names,
                props=verts[:, 3:] if model.props else None,
                prop_names=model.props,
            )
            out = out.evolve(materials=model.materials, tags=model.tags, intents=model.intents, meta=model.meta)
            measured = _longest(out)
            if out.tris() <= limit and measured <= target * (1 + 1e-9):
                return out, measured
            break
    raise CadError(
        "E_GEOM_OP_FAILED",
        "The requested edge length could not be resolved.",
        "Choose a larger edge_mm.",
        param="edge_mm",
    )


def _longest(model: Any) -> float:
    vertices, triangles, _ = model.prop_arrays()
    return _edge_info(vertices, triangles, math.inf)[1]
