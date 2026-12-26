"""Validity of any triangles (check.solid): open and non-manifold edges, duplicate and degenerate triangles,
orientation, bodies, self-intersections and slivers; B-rep topology through OCP.

- Statistics weld vertices by exact position. Degenerate triangles (a repeated vertex or zero area) are left out of
  the edge counts; duplicates (the vertex set of an earlier triangle) are counted and kept in the edge counts, so a
  duplicated face makes its edges non-manifold (used by more than two triangles). The bodies of a closed mesh are
  counted each on its own: two that share a face or an edge have nothing wrong with them.
- Bodies: kernel.bodies says which of them are inside out, there twice, overlap or lie in one another.
- Self-intersections: on closed meshes, the edges that pass through another triangle (each edge ray cast against the
  mesh's BVH); on other triangles, pairs that share no vertex and cross, found by sweep and prune on the triangles'
  boxes and an exact segment-triangle test. Coplanar contacts are not counted (duplicates are, separately).
- Slivers: regions thinner than sliver_mm (0.01 mm), e.g. the skin a nearly coplanar cut leaves: a ray from each
  triangle's centroid into the solid meets the opposite surface closer than sliver_mm; sliver triangles connected
  through edges are one sliver. Needles have no normal to follow and send no ray. Closed meshes only (an open surface
  has no thickness: slivers is null).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.lib.printcheck.cluster import Spot

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel

__all__ = ["SLIVER_MM", "brep_topology", "edge_crossings", "self_intersections", "slivers", "triangle_stats"]

SLIVER_MM = 0.01  # regions thinner than this are slivers
MAX_RAYS = 200_000  # thickness rays per model (larger meshes are sampled by triangle area)
_NEEDLE = 1e-3  # a triangle lower than this, in mm and x its longest side: rounding decides where it faces
_EPS = 1e-9


def _weld(verts: np.ndarray, tris: np.ndarray, shells: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """(vertices, triangles over them) with one vertex per position, per position and shell when these are given."""
    v = np.asarray(verts, dtype=np.float64).reshape(-1, 3)
    t = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
    if len(v) == 0:
        return v, t
    rows = v
    if shells is not None:
        of = np.zeros(len(v))
        of[t] = np.asarray(shells)[:, None]
        rows = np.column_stack([v, of])
    uniq, inv = np.unique(rows, axis=0, return_inverse=True)
    return uniq[:, :3], inv.reshape(-1)[t]


def _components(n: int, a: np.ndarray, b: np.ndarray) -> np.ndarray:
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    if n == 0:
        return np.zeros(0, dtype=np.int64)
    graph = coo_matrix((np.ones(len(a)), (a, b)), shape=(n, n))
    return np.asarray(connected_components(graph, directed=False)[1], dtype=np.int64)


def triangle_stats(verts: np.ndarray, tris: np.ndarray, shells: np.ndarray | None = None) -> dict[str, Any]:
    """Counts of a triangle set and the spots of its problems (edge midpoints, triangle centroids). Bodies are the
    groups of triangles connected through shared edges (which of them are cavities or face the wrong way is up to
    kernel.bodies). Watertight needs at least one triangle that is not degenerate. shells: the shell of each triangle of
    a mesh that the kernel took as closed: each is then looked at by itself, and has no open or flipped edges."""
    v, t = _weld(verts, tris, shells)
    m = len(t)
    out: dict[str, Any] = {
        "tris": m,
        "open_edges": 0,
        "nonmanifold_edges": 0,
        "duplicate_tris": 0,
        "degenerate_tris": 0,
        "flipped_edges": 0,
        "bodies": 0,
        "watertight": False,
        "oriented": True,
        "spots": {"open": [], "nonmanifold": [], "duplicate": [], "degenerate": [], "flipped": []},
        "good": np.zeros(0, dtype=np.int64),
    }
    if m == 0:
        return out
    p0, p1, p2 = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    cr = np.cross(p1 - p0, p2 - p0)
    longest2 = np.maximum(
        np.maximum(np.einsum("ij,ij->i", p1 - p0, p1 - p0), np.einsum("ij,ij->i", p2 - p0, p2 - p0)),
        np.einsum("ij,ij->i", p2 - p1, p2 - p1),
    )
    repeated = (t[:, 0] == t[:, 1]) | (t[:, 1] == t[:, 2]) | (t[:, 0] == t[:, 2])
    degenerate = repeated | (np.einsum("ij,ij->i", cr, cr) <= (1e-12 * longest2) ** 2)
    good = np.flatnonzero(~degenerate)
    centroids = (p0 + p1 + p2) / 3.0
    keys = np.sort(t[good], axis=1)
    _, first, inverse = np.unique(keys, axis=0, return_index=True, return_inverse=True)
    inverse = inverse.reshape(-1)
    is_dup = np.ones(len(good), dtype=bool)
    is_dup[first] = False
    dup_idx = good[is_dup]
    tg = t[good]
    directed = np.concatenate([tg[:, [0, 1]], tg[:, [1, 2]], tg[:, [2, 0]]])
    owner = np.tile(np.arange(len(tg)), 3)
    und = np.sort(directed, axis=1)
    uniq, e_inv, counts = np.unique(und, axis=0, return_inverse=True, return_counts=True)
    e_inv = e_inv.reshape(-1)
    forward = (directed[:, 0] < directed[:, 1]).astype(np.int64)
    fwd = np.bincount(e_inv, weights=forward, minlength=len(uniq))
    single = (counts == 1) & (shells is None)
    flipped = (counts == 2) & (fwd != 1) & (shells is None)
    mids = (v[uniq[:, 0]] + v[uniq[:, 1]]) / 2.0
    # bodies: unique non-degenerate triangles connected through shared edges
    order = np.argsort(e_inv, kind="stable")
    es, os_ = e_inv[order], owner[order]
    link = np.flatnonzero(es[1:] == es[:-1])
    comp = _components(len(tg), os_[link], os_[link + 1]) if len(tg) else np.zeros(0, dtype=np.int64)
    bodies = len(np.unique(comp[first])) if len(first) else 0
    out.update(
        open_edges=int(single.sum()),
        nonmanifold_edges=int((counts > 2).sum()),
        duplicate_tris=len(dup_idx),
        degenerate_tris=int(degenerate.sum()),
        flipped_edges=int(flipped.sum()),
        bodies=int(bodies),
        oriented=bool(not flipped.any()),
        good=good[first],
    )
    out["watertight"] = bool(
        len(first) > 0 and out["open_edges"] == 0 and out["nonmanifold_edges"] == 0 and out["duplicate_tris"] == 0
    )
    spots = out["spots"]
    spots["open"] = [Spot(*mids[i], 1.0) for i in np.flatnonzero(single)[:5000]]
    spots["nonmanifold"] = [Spot(*mids[i], 1.0, value=float(counts[i])) for i in np.flatnonzero(counts > 2)[:5000]]
    spots["flipped"] = [Spot(*mids[i], 1.0) for i in np.flatnonzero(flipped)[:5000]]
    spots["duplicate"] = [Spot(*centroids[i], 1.0) for i in dup_idx[:5000]]
    spots["degenerate"] = [Spot(*centroids[i], 1.0) for i in np.flatnonzero(degenerate)[:5000]]
    return out


def _segment_hits(s0: np.ndarray, s1: np.ndarray, a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    """Does segment s0-s1 cross triangle abc strictly inside both (Moller-Trumbore, vectorised)?"""
    d = s1 - s0
    e1, e2 = b - a, c - a
    pvec = np.cross(d, e2)
    det = np.einsum("ij,ij->i", e1, pvec)
    scale = np.maximum(np.linalg.norm(e1, axis=1) * np.linalg.norm(e2, axis=1) * np.linalg.norm(d, axis=1), 1e-300)
    ok = np.abs(det) > 1e-12 * scale
    inv = np.where(ok, 1.0 / np.where(ok, det, 1.0), 0.0)
    tvec = s0 - a
    u = np.einsum("ij,ij->i", tvec, pvec) * inv
    qvec = np.cross(tvec, e1)
    w = np.einsum("ij,ij->i", d, qvec) * inv
    tt = np.einsum("ij,ij->i", e2, qvec) * inv
    eps = 1e-9
    return ok & (u > eps) & (w > eps) & (u + w < 1 - eps) & (tt > eps) & (tt < 1 - eps)


def self_intersections(
    verts: np.ndarray, tris: np.ndarray, keep: np.ndarray | None = None, max_pairs: int = 5_000_000
) -> tuple[int, list[Spot], bool]:
    """(crossing triangle pairs, a spot per pair, complete): pairs sharing a vertex are adjacent, not crossing;
    `keep` limits the test to those triangle indices (unique, non-degenerate). complete is False when the candidate
    pairs passed max_pairs (then only the first max_pairs were tested)."""
    v, t = _weld(verts, tris)
    idx = np.arange(len(t)) if keep is None else np.asarray(keep, dtype=np.int64)
    if len(idx) < 2:
        return 0, [], True
    tt = t[idx]
    tri = v[tt]  # (n, 3, 3)
    lo = tri.min(axis=1)
    hi = tri.max(axis=1)
    size = float(np.max(hi - lo)) if len(lo) else 0.0
    pad = 1e-9 * max(size, 1.0)
    order = np.argsort(lo[:, 0], kind="stable")
    lo_s, hi_s, tri_s, t_s = lo[order], hi[order], tri[order], tt[order]
    end = np.searchsorted(lo_s[:, 0], hi_s[:, 0] + pad, side="right")
    counts = np.maximum(0, end - np.arange(len(order)) - 1)
    total = int(counts.sum())
    complete = total <= max_pairs
    found: list[tuple[int, int]] = []
    starts = np.arange(len(order))
    chunk = 2_000_000
    i0 = 0
    tested = 0
    while i0 < len(order) and tested < max_pairs:
        acc = np.cumsum(counts[i0:])
        i1 = i0 + int(np.searchsorted(acc, chunk, side="right")) + 1
        i1 = min(max(i1, i0 + 1), len(order))
        cnt = counts[i0:i1]
        if cnt.sum() == 0:
            i0 = i1
            continue
        ii = np.repeat(starts[i0:i1], cnt)
        offs = np.arange(int(cnt.sum())) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        jj = ii + 1 + offs
        tested += len(ii)
        sel = np.all(lo_s[jj] <= hi_s[ii] + pad, axis=1) & np.all(lo_s[ii] <= hi_s[jj] + pad, axis=1)
        ii, jj = ii[sel], jj[sel]
        shared = np.zeros(len(ii), dtype=bool)
        for x in range(3):
            for y in range(3):
                shared |= t_s[ii, x] == t_s[jj, y]
        ii, jj = ii[~shared], jj[~shared]
        if len(ii):
            hit = np.zeros(len(ii), dtype=bool)
            for k in range(3):
                a0, a1 = tri_s[ii, k], tri_s[ii, (k + 1) % 3]
                hit |= _segment_hits(a0, a1, tri_s[jj, 0], tri_s[jj, 1], tri_s[jj, 2])
                b0, b1 = tri_s[jj, k], tri_s[jj, (k + 1) % 3]
                hit |= _segment_hits(b0, b1, tri_s[ii, 0], tri_s[ii, 1], tri_s[ii, 2])
            found += list(zip(ii[hit].tolist(), jj[hit].tolist()))
        i0 = i1
    spots = []
    for i, j in found[:5000]:
        c = (tri_s[i].mean(axis=0) + tri_s[j].mean(axis=0)) / 2.0
        spots.append(Spot(float(c[0]), float(c[1]), float(c[2]), 1.0))
    return len(found), spots, complete


def edge_crossings(model: MeshModel) -> tuple[int, list[Spot]]:
    """Self-intersections of a closed mesh: every feature edge is ray cast against the mesh (manifold3d's BVH); a
    hit strictly between the edge's ends means the edge passes through another triangle. Interior edges of planar
    regions (fan spokes, quad diagonals) are skipped: whatever crosses a planar region crosses it with an edge of its
    own. Returns (crossing edges, spots)."""
    verts, tris, _ = model.arrays()
    t = tris.astype(np.int64)
    if len(t) == 0:
        return 0, []
    cr = np.cross(verts[t[:, 1]] - verts[t[:, 0]], verts[t[:, 2]] - verts[t[:, 0]])
    norm = np.linalg.norm(cr, axis=1)
    normals = cr / np.where(norm > 0, norm, 1.0)[:, None]
    und = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
    owner = np.tile(np.arange(len(t)), 3)
    edges, inv = np.unique(und, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    order = np.argsort(inv, kind="stable")
    first = np.full(len(edges), -1, dtype=np.int64)
    second = np.full(len(edges), -1, dtype=np.int64)
    pos = np.searchsorted(inv[order], np.arange(len(edges)))
    first = owner[order][pos]
    nxt = np.minimum(pos + 1, len(order) - 1)
    has_two = inv[order][nxt] == np.arange(len(edges))
    second = np.where(has_two, owner[order][nxt], -1)
    # interior edges of planar regions (fan spokes, quad diagonals) cannot be the only crossing: skip them
    flat = (second >= 0) & (np.einsum("ij,ij->i", normals[first], normals[np.maximum(second, 0)]) > 1.0 - 1e-12)
    edges = edges[~flat]
    a, b = verts[edges[:, 0]], verts[edges[:, 1]]
    lengths = np.linalg.norm(b - a, axis=1)
    lo, hi = model.bbox()
    tol = 1e-9 * max(1.0, math.dist(lo, hi))
    cast = model.manifold.ray_cast
    out: list[Spot] = []
    for i in range(len(edges)):
        length = float(lengths[i])
        if length <= 2 * tol:
            continue
        for h in cast(tuple(a[i]), tuple(b[i])):
            d = float(h.distance) * length
            if tol < d < length - tol:
                p = h.position
                out.append(Spot(float(p[0]), float(p[1]), float(p[2]), 1.0))
                break
    return len(out), out


def slivers(model: MeshModel, sliver_mm: float = SLIVER_MM, max_rays: int = MAX_RAYS) -> tuple[int, list[Spot], bool]:
    """(sliver regions, a spot per region (size = area in mm2, value = thinnest), complete): rays from triangle
    centroids into the solid; complete is False when the mesh was sampled (more than max_rays triangles)."""
    verts, tris, _ = model.arrays()
    t = tris.astype(np.int64)
    if len(t) == 0:
        return 0, [], True
    p0, p1, p2 = verts[t[:, 0]], verts[t[:, 1]], verts[t[:, 2]]
    cr = np.cross(p1 - p0, p2 - p0)
    area2 = np.linalg.norm(cr, axis=1)
    longest = np.sqrt(np.max([np.einsum("ij,ij->i", e, e) for e in (p1 - p0, p2 - p1, p0 - p2)], axis=0))
    valid = (area2 > 1e-14) & (area2 > _NEEDLE * longest * np.minimum(longest, 1.0))
    normal = np.zeros_like(cr)
    normal[valid] = cr[valid] / area2[valid, None]
    cent = (p0 + p1 + p2) / 3.0
    idx = np.flatnonzero(valid)
    complete = True
    if len(idx) > max_rays:
        complete = False
        order = np.argsort(-area2[idx], kind="stable")
        idx = np.sort(idx[order[:max_rays]])
    lo, hi = model.bbox()
    reach = max(10.0 * sliver_mm, 1e-3 * math.dist(lo, hi))
    start = cent[idx] - normal[idx] * 1e-7
    hits = model.ray_hits(start, -normal[idx], reach)
    thick = np.full(len(idx), np.inf)
    if len(hits.ray):
        far = hits.distance_mm > 1e-6
        if far.any():
            r, d = hits.ray[far], hits.distance_mm[far]
            np.minimum.at(thick, r, d)
    thin = thick < sliver_mm
    if not thin.any():
        return 0, [], complete
    bad = idx[thin]
    # connect sliver triangles through shared (welded) edges
    _, tw = _weld(verts, t)
    sub = tw[bad]
    directed = np.concatenate([sub[:, [0, 1]], sub[:, [1, 2]], sub[:, [2, 0]]])
    owner = np.tile(np.arange(len(sub)), 3)
    und = np.sort(directed, axis=1)
    _, e_inv = np.unique(und, axis=0, return_inverse=True)
    e_inv = e_inv.reshape(-1)
    order = np.argsort(e_inv, kind="stable")
    es, os_ = e_inv[order], owner[order]
    link = np.flatnonzero(es[1:] == es[:-1])
    comp = _components(len(sub), os_[link], os_[link + 1])
    spots = []
    th = thick[thin]
    ar = area2[bad] / 2.0
    for c in np.unique(comp):
        members = np.flatnonzero(comp == c)
        w = ar[members]
        at = (cent[bad[members]] * w[:, None]).sum(axis=0) / max(float(w.sum()), 1e-300)
        spots.append(Spot(float(at[0]), float(at[1]), float(at[2]), float(w.sum()), value=float(th[members].min())))
    spots.sort(key=lambda s: -s.size)
    return len(spots), spots, complete


def brep_topology(shape: Any) -> dict[str, int]:
    """B-rep counts through OCP: solids, shells, faces, free edges (one adjacent face; seams list their face twice
    and are not free; degenerate edges such as sphere poles are skipped) and non-manifold edges (more than two
    distinct adjacent faces)."""
    from OCP.BRep import BRep_Tool
    from OCP.collections import IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as DMap
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS

    def count(kind: Any) -> int:
        found = IndexedMap()
        TopExp.MapShapes_s(shape, kind, found)
        return int(found.Extent())

    emap = DMap()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, emap)
    free = nonmanifold = 0
    for i in range(1, emap.Extent() + 1):
        if BRep_Tool.Degenerated_s(TopoDS.Edge(emap.FindKey(i))):
            continue
        faces = list(emap.FindFromIndex(i))
        uniq = IndexedMap()
        for f in faces:
            uniq.Add(f)
        if uniq.Extent() == 1 and len(faces) == 1:
            free += 1
        elif uniq.Extent() > 2:
            nonmanifold += 1
    return {
        "solids": count(TopAbs_SOLID),
        "shells": count(TopAbs_SHELL),
        "faces": count(TopAbs_FACE),
        "open_edges": free,
        "nonmanifold_edges": nonmanifold,
    }
