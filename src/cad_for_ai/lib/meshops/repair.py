"""Repair of triangle surfaces into closed meshes (mesh.repair; section 8.5).

A surface that is closed already keeps its triangles, only step 5 remains to be done. One without area goes: the triangle
next to it takes over the corner between them. The steps on any other surface:
1. weld: vertices within weld_mm (default 1e-9 x the bounding-box diagonal) become one, by position quantised to
   weld_mm (Mesh64.merge welds what is left along open edges when the mesh is built);
2. drop degenerate triangles (a repeated vertex or zero area: faces_removed) and duplicates (the same three
   vertices in any order: duplicates_removed; the first one is kept);
3. orient consistently: on every connected piece the triangles are flipped so that each shared edge is used once in
   each direction (parities spread over the triangle graph by pointer jumping). The piece keeps the sense that most of
   its area has, whichever triangle comes first; `flipped` counts flipped triangles;
4. fill boundary loops: a loop's vertices are projected on their best-fit plane and ear-clipped
   (manifold3d.triangulate), or fanned from their centroid when the loop is far from planar (rms > 0.25 x its mean
   radius) or the projection folds; loops longer than max_hole_mm (bounding-box diagonal of the loop) stay open;
   filling triangles are named "<feature>.fill", carry the material of the loop's neighbours and take each corner's
   attributes (UV, colour) from an existing corner at the same vertex;
5. build the mesh and put its bodies right by the one rule of kernel.bodies, with W_BODIES_FAULTY: bodies that are
   inside out are turned round, those that overlap are united, copies and bodies in the material of others are dropped
   (one of another colour stays, and its place is cut out); cavities, bodies that touch and separate ones stay as they are;
6. when that fails (non-manifold edges, a piece that cannot be oriented, open loops) and voxel_fallback is on, remesh by
   voxels: inside = winding number > 0 along vertical rays (odd crossing count for pieces that could not be oriented),
   exact distances near the surface, marching cubes (lib.meshops.offset). The bodies face as the same rule says, taken
   from the closed core of the triangles (those with an edge used once peeled off again and again, so fins and flaps do
   not count). Triangles take the label of the nearest input triangle; UVs and colours are lost (W_ATTRIBUTES_LOST when
   they existed) and volume_delta_pct compares with the material in the closed core (None when there is none).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.bodies import Bodies, orient
from cad_for_ai.kernel.bodies import edge_table as _edge_table
from cad_for_ai.kernel.mesh import _build, _face_ids
from cad_for_ai.kernel.names import Name, NameTable

__all__ = ["RepairReport", "closed_core", "fill_loops", "orient", "repair", "weld_clean"]

_PLANAR_RMS = 0.25  # loops whose plane fit rms exceeds this x their mean radius are fanned


@dataclass
class RepairReport:
    """What repair() did."""

    holes_filled: int = 0
    holes_left: int = 0
    faces_removed: int = 0
    duplicates_removed: int = 0
    flipped: int = 0
    voxel: bool = False
    volume_delta_pct: float | None = 0.0
    reason: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


def weld_clean(
    verts: np.ndarray, tris: np.ndarray, weld_mm: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray, int, int]:
    """(welded vertices, triangles over them, kept triangle indices, degenerate count, duplicate count)."""
    v = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64)
    if weld_mm > 0:
        key = np.round(v / weld_mm).astype(np.int64)
        _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
        wv = v[first]
    else:
        wv, inv = np.unique(v, axis=0, return_inverse=True)
    wt = inv.reshape(-1)[t]
    repeated = (wt[:, 0] == wt[:, 1]) | (wt[:, 1] == wt[:, 2]) | (wt[:, 0] == wt[:, 2])
    cr = np.cross(wv[wt[:, 1]] - wv[wt[:, 0]], wv[wt[:, 2]] - wv[wt[:, 0]])
    e = [wv[wt[:, j]] - wv[wt[:, i]] for i, j in ((0, 1), (1, 2), (2, 0))]
    longest2 = np.max(np.stack([np.einsum("ij,ij->i", x, x) for x in e]), axis=0)
    flat = np.einsum("ij,ij->i", cr, cr) <= (1e-12 * longest2) ** 2
    bad = repeated | flat
    good = np.flatnonzero(~bad)
    _, first = np.unique(np.sort(wt[good], axis=1), axis=0, return_index=True)
    keep = good[np.sort(first)]
    return wv, wt[keep], keep, int(bad.sum()), int(len(good) - len(keep))


def _loops(t: np.ndarray) -> list[list[int]]:
    """Closed chains of boundary half-edges (each followed from its end vertex), in a deterministic order."""
    eid, _, _, counts = _edge_table(t)
    he = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    open_he = he[counts[eid] == 1]
    nxt: dict[int, list[int]] = {}
    for a, b in open_he.tolist():
        nxt.setdefault(int(a), []).append(int(b))
    for ends in nxt.values():
        ends.sort()
    loops = []
    for start in sorted(nxt):
        while nxt.get(start):
            loop = [start]
            cur = nxt[start].pop(0)
            guard = 0
            while cur != start and guard <= len(open_he):
                loop.append(cur)
                if not nxt.get(cur):
                    break
                cur = nxt[cur].pop(0)
                guard += 1
            if cur == start and len(loop) >= 3:
                loops.append(loop)
    return loops


def _triangulate_loop(pts: np.ndarray) -> tuple[np.ndarray, bool]:
    """(triangles over the loop's points (reversed direction, so they close the hole) or a fan using an extra
    point index len(pts) at the centroid, whether the fan was used)."""
    import manifold3d

    k = len(pts)
    rev = np.arange(k)[::-1]
    c = pts.mean(axis=0)
    _, s, vt = np.linalg.svd(pts - c)
    rms = float(s[-1]) / math.sqrt(k)
    radius = float(np.linalg.norm(pts - c, axis=1).mean()) or 1.0
    planar = rms <= _PLANAR_RMS * radius
    if planar:
        uv = (pts - c) @ vt[:2].T
        poly = uv[rev]
        area = 0.5 * float(np.dot(poly[:, 0], np.roll(poly[:, 1], -1)) - np.dot(np.roll(poly[:, 0], -1), poly[:, 1]))
        if area < 0:
            poly = poly * np.array([1.0, -1.0])
        tri = np.asarray(manifold3d.triangulate([np.ascontiguousarray(poly)]), dtype=np.int64)
        if len(tri) == k - 2:
            return rev[tri], False
    fan = [(int(rev[i]), int(rev[(i + 1) % k]), k) for i in range(k)]
    return np.array(fan, dtype=np.int64), True


def fill_loops(
    verts: np.ndarray, tris: np.ndarray, max_hole_mm: float | None
) -> tuple[np.ndarray, np.ndarray, int, int, list[list[int]]]:
    """(vertices (+ fan centres), triangles (+ fills), loops filled, loops left open, per new triangle the existing
    triangles across its three edges (-1 where an edge is not a loop edge))."""
    v = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64)
    loops = _loops(t)
    he = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    owner = np.tile(np.arange(len(t)), 3)
    by_edge = {(int(a), int(b)): int(o) for (a, b), o in zip(he.tolist(), owner.tolist())}
    new_v: list[np.ndarray] = []
    new_t: list[tuple[int, int, int]] = []
    neighbour: list[list[int]] = []
    filled = left = 0
    n0 = len(v)
    for loop in loops:
        pts = v[loop]
        if max_hole_mm is not None and float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0))) > max_hole_mm:
            left += 1
            continue
        tri, fan = _triangulate_loop(pts)
        ids = list(loop)
        if fan:
            ids.append(n0 + len(new_v))
            new_v.append(pts.mean(axis=0))
        for a, b, c in tri.tolist():
            va, vb, vc = ids[a], ids[b], ids[c]
            new_t.append((va, vb, vc))
            neighbour.append([by_edge.get((q, p), -1) for p, q in ((va, vb), (vb, vc), (vc, va))])
        filled += 1
    if new_v:
        v = np.vstack([v, np.array(new_v)])
    if new_t:
        t = np.vstack([t, np.array(new_t, dtype=np.int64)])
    return v, t, filled, left, neighbour


def closed_core(t: np.ndarray, rounds: int = 64) -> np.ndarray:
    """Mask of the triangles left after peeling, again and again (at most `rounds` times, so a large open sheet
    costs little), every triangle with an edge no other triangle uses: fins, flaps and other dangling sheets go; a
    closed shell, even one touching others along non-manifold edges, stays."""
    t = np.asarray(t, dtype=np.int64)
    keep = np.ones(len(t), dtype=bool)
    for _ in range(int(rounds)):
        if not keep.any():
            break
        idx = np.flatnonzero(keep)
        eid, _, owner, counts = _edge_table(t[idx])
        loose = np.unique(owner[counts[eid] == 1])
        if not len(loose):
            break
        keep[idx[loose]] = False
    return keep


def _signed_volumes(v: np.ndarray, t: np.ndarray, comp: np.ndarray, n: int) -> np.ndarray:
    """Signed volume per piece, the tetrahedra taken from the piece's own centre (mean triangle centroid): the
    enclosed volume for a closed piece and, for one that is not closed, at least independent of where it sits."""
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    cen = (a + b + c) / 3.0
    count = np.maximum(np.bincount(comp, minlength=n), 1)
    origin = np.stack([np.bincount(comp, weights=cen[:, j], minlength=n) for j in range(3)], axis=1) / count[:, None]
    o = origin[comp]
    vol = np.einsum("ij,ij->i", a - o, np.cross(b - o, c - o)) / 6.0
    return np.bincount(comp, weights=vol, minlength=n)


def _piece_volumes(
    v: np.ndarray, t: np.ndarray, comp: np.ndarray, n: int, core: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """(signed volume per piece from its closed core (dangling triangles peeled), or from all its triangles when
    nothing closed is left; mask of the pieces with a closed core)."""
    vols = _signed_volumes(v, t[core], comp[core], n)
    has_core = np.bincount(comp[core], minlength=n) > 0
    if not has_core.all():
        vols = np.where(has_core, vols, _signed_volumes(v, t, comp, n))
    return vols, has_core


def _components(t: np.ndarray) -> tuple[int, np.ndarray]:
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    m = len(t)
    eid, _, owner, _ = _edge_table(t)
    order = np.argsort(eid, kind="stable")
    es, os_ = eid[order], owner[order]
    link = np.flatnonzero(es[1:] == es[:-1])
    g = coo_matrix((np.ones(len(link)), (os_[link], os_[link + 1])), shape=(m, m))
    return connected_components(g, directed=False)


def _put_right(mesh: Any, rep: RepairReport, *, feature: str, source: str, ctx: Any) -> tuple[Any, RepairReport]:
    """A closed mesh with its bodies as kernel.bodies says (step 5)."""
    from cad_for_ai.kernel.bodies import judge_model, put_right, warn_faults

    found = judge_model(mesh, ctx=ctx)
    if found.empty:
        raise CadError(
            "E_GEOM_EMPTY",
            f"{feature}: the surface encloses nothing (open sheets, or faces that lie on each other)",
            "give it a thickness first, or repair it where it was made",
            param="model",
        )
    warn_faults(found, source, ctx=ctx)
    rep.flipped += 0 if found.turned is None else int(found.turned.sum())
    rep.duplicates_removed += sum(f.tris for f in found.faults if f.kind == "copy")
    return put_right(mesh, found, name=source, ctx=ctx).evolve(provenance=None), rep


def _facing(v: np.ndarray, t: np.ndarray, ctx: Any) -> tuple[np.ndarray, Bodies | None, float | None]:
    """How the closed bodies among triangles that are no closed manifold lie: (mask of the triangles to turn round, what
    kernel.bodies says about them, the volume of their material). A piece that the kernel does not take even without its
    dangling triangles faces outwards."""
    from cad_for_ai.kernel.bodies import judge_arrays

    turn = np.zeros(len(t), dtype=bool)
    n, comp = _components(t)
    core = closed_core(t)
    vols, has_core = _piece_volumes(v, t, comp, n, core)
    if not has_core.any():
        turn[(vols < 0)[comp]] = True
        return turn, None, None

    def judged(rows: np.ndarray) -> tuple[Bodies, np.ndarray] | None:
        try:
            return judge_arrays(v, t[rows], ctx=ctx)
        except CadError:
            return None

    rows = np.flatnonzero(core)
    got, odd = judged(rows), np.zeros(n, dtype=bool)
    if got is None:
        by_piece = rows[np.argsort(comp[rows], kind="stable")]
        for piece in np.split(by_piece, np.flatnonzero(np.diff(comp[by_piece])) + 1):
            odd[comp[piece[0]]] = judged(piece) is None
        rows = rows[~odd[comp[rows]]]
        got = judged(rows) if len(rows) else None
    volume = float(np.abs(vols[odd]).sum())
    if got is not None:
        volume += got[0].volume_mm3
        turn[rows[got[1]]] = True
    turn |= ((vols < 0) & (odd | ~has_core))[comp]
    return turn, None if got is None else got[0], volume


def _closed(surface: Any) -> Any:
    """The mesh of a surface whose triangles are closed as they stand, else None."""
    try:
        return surface.to_mesh(as_stored=True)
    except CadError:
        return None


def _without_flat(mesh: Any) -> tuple[Any, int]:
    """(a closed mesh without its triangles that have no area, how many went)."""

    def flat(m: Any) -> int:
        verts, tris, _ = m.arrays()
        a, b, c = (verts[tris[:, k]] for k in range(3))
        longest2 = np.max([np.einsum("ij,ij->i", e, e) for e in (b - a, c - b, a - c)], axis=0)
        cr = np.cross(b - a, c - a)
        return int((np.einsum("ij,ij->i", cr, cr) <= (1e-12 * longest2) ** 2).sum())

    n = flat(mesh)
    if not n:
        return mesh, 0
    old = mesh.manifold.to_mesh64()
    # as a face of its own no triangle is merged with the ones beside it, which would lose the texture between corners
    alone = _build(old.vert_properties, old.tri_verts, np.arange(1, len(old.tri_verts) + 1), *_merged(old))
    new = alone.remove_degenerates().to_mesh64()
    labels = _face_ids(old)[_face_ids(new).astype(np.int64) - 1]
    out = mesh._derived(_build(new.vert_properties, new.tri_verts, labels, *_merged(new)))
    return out, n - flat(out)


def _merged(mesh: Any) -> tuple[np.ndarray, np.ndarray]:
    start, end = (np.asarray(x, dtype=np.int64) for x in (mesh.merge_from_vert, mesh.merge_to_vert))
    return start, end


def repair(
    surface: Any,
    *,
    feature: str,
    max_hole_mm: float | None = None,
    voxel_fallback: bool = True,
    voxel_mm: float | None = None,
    weld_mm: float | None = None,
    ctx: Any = None,
) -> tuple[Any, RepairReport]:
    """(MeshModel, report) of a SurfaceModel (module docstring)."""
    from cad_for_ai.kernel.bodies import warn_faults
    from cad_for_ai.kernel.surface import SurfaceModel

    rep = RepairReport()
    source = str(surface.meta.get("source") or feature)
    verts = np.asarray(surface.verts, dtype=np.float64)
    tris = np.asarray(surface.tris, dtype=np.int64)
    labels = np.asarray(surface.labels, dtype=np.int64)
    if len(tris) == 0:
        raise CadError("E_GEOM_EMPTY", "the surface has no triangles", "load a non-empty file")
    if closed := _closed(surface):
        closed, rep.faces_removed = _without_flat(closed)
        return _put_right(closed, rep, feature=feature, source=source, ctx=ctx)
    diag = float(np.linalg.norm(verts.max(axis=0) - verts.min(axis=0))) or 1.0
    weld = float(weld_mm) if weld_mm is not None else 1e-9 * diag
    m0 = len(tris)
    corner = {}
    for key, value in surface.attrs.items():
        value = np.asarray(value)
        corner[key] = value[tris.reshape(-1)] if len(value) == len(verts) else value.reshape(m0 * 3, -1)
    wv, wt, keep, rep.faces_removed, rep.duplicates_removed = weld_clean(verts, tris, weld)
    labels = labels[keep]
    corner = {k: v.reshape(m0, 3, -1)[keep] for k, v in corner.items()}
    corners = wv[wt]
    area = np.linalg.norm(np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1)
    wt, flipped_mask, orientable = orient(wt, area)
    for k in corner:
        corner[k][flipped_mask] = corner[k][flipped_mask][:, ::-1]
    rep.flipped = int(flipped_mask.sum())
    fv, ft, rep.holes_filled, rep.holes_left, neighbour = fill_loops(wv, wt, max_hole_mm)
    names = surface.names.copy()
    n_new = len(ft) - len(wt)
    if n_new:
        fill_label = names.next_label()
        # material of the neighbour whose plane is closest to the filling (a missing triangle of a textured face
        # takes that face's material)
        new_t = ft[len(wt) :]
        fn = np.cross(fv[new_t[:, 1]] - fv[new_t[:, 0]], fv[new_t[:, 2]] - fv[new_t[:, 0]])
        fn /= np.maximum(np.linalg.norm(fn, axis=1), 1e-300)[:, None]
        votes: dict[int, float] = {}
        for k, nbs in enumerate(neighbour):
            for nb in nbs:
                if nb < 0:
                    continue
                nn = np.cross(fv[wt[nb, 1]] - fv[wt[nb, 0]], fv[wt[nb, 2]] - fv[wt[nb, 0]])
                nn /= max(float(np.linalg.norm(nn)), 1e-300)
                lab = int(labels[nb])
                votes[lab] = votes.get(lab, 0.0) + abs(float(fn[k] @ nn)) + 1e-9
        mat = names.material(max(sorted(votes), key=lambda x: votes[x])) if votes else None
        names.add(str(Name.parse(f"{feature}.fill")), [fill_label], material=mat)
        labels = np.concatenate([labels, np.full(n_new, fill_label, dtype=np.int64)])
        for k, value in corner.items():
            per_vertex = np.zeros((len(fv), value.shape[2]))
            seen = np.zeros(len(fv), dtype=bool)
            flat_ids = wt.reshape(-1)
            flat_vals = value.reshape(-1, value.shape[2])
            per_vertex[flat_ids[::-1]] = flat_vals[::-1]  # the first corner at each vertex wins
            seen[flat_ids] = True
            if len(fv) > len(wv):  # fan centres: the mean of the loop's corners
                for i in range(len(wv), len(fv)):
                    ring = ft[len(wt) :][np.any(ft[len(wt) :] == i, axis=1)]
                    others = np.unique(ring[ring != i])
                    per_vertex[i] = per_vertex[others].mean(axis=0) if len(others) else 0.0
            new_corner = per_vertex[ft[len(wt) :]]
            corner[k] = np.concatenate([value, new_corner], axis=0)
    attrs = {k: v.reshape(-1, v.shape[2]) for k, v in corner.items()}
    cleaned = SurfaceModel(
        verts=fv,
        tris=ft,
        labels=labels.astype(np.uint32),
        attrs=attrs,
        materials=surface.materials,
        names=names.subset({int(x) for x in np.unique(labels)} - {0}),
        tags=surface.tags,
        intents=surface.intents,
        meta=surface.meta,
    )
    try:
        if rep.holes_left:
            raise CadError(
                "E_MODEL_INVALID", f"{rep.holes_left} holes are larger than max_hole_mm", "raise max_hole_mm"
            )
        mesh = cleaned.to_mesh(as_stored=True)
    except CadError as exc:
        rep.reason = str(getattr(exc, "msg", exc))
        if not voxel_fallback or rep.holes_left:
            raise CadError(
                "E_GEOM_OP_FAILED",
                f"{feature}: the surface stays open or non-manifold after repair ({rep.reason})",
                "raise max_hole_mm" if rep.holes_left else "allow voxel_fallback=true",
                param="max_hole_mm" if rep.holes_left else "voxel_fallback",
                retry={"max_hole_mm": None} if rep.holes_left else {"voxel_fallback": True},
            ) from exc
        turn, found, rep.extra["input_volume_mm3"] = _facing(fv, ft, ctx)
        ft[turn] = ft[turn][:, ::-1]
        rep.flipped += int(turn.sum())
        if found is not None:
            warn_faults(found, source, ctx=ctx)
        return _voxel_remesh(cleaned, ft, fv, labels, orientable, rep, feature=feature, voxel_mm=voxel_mm, ctx=ctx)
    return _put_right(mesh, rep, feature=feature, source=source, ctx=ctx)


def _voxel_remesh(
    cleaned: Any,
    ft: np.ndarray,
    fv: np.ndarray,
    labels: np.ndarray,
    orientable: bool,
    rep: RepairReport,
    *,
    feature: str,
    voxel_mm: float | None,
    ctx: Any,
) -> tuple[Any, RepairReport]:
    from cad_for_ai.lib.meshops.offset import auto_voxel, field_from_triangles, marching_mesh

    lo, hi = fv.min(axis=0), fv.max(axis=0)
    v = float(voxel_mm) if voxel_mm else auto_voxel(lo, hi, cells=8.0e6)
    fld, dist = field_from_triangles(fv, ft, v, oriented=orientable, ctx=ctx)
    names = cleaned.names

    def label(cen: np.ndarray, nrm: np.ndarray) -> tuple[np.ndarray, NameTable]:
        _, tri, _ = dist.query(cen)
        out = labels[tri].astype(np.int64)
        table = names.copy()
        if (out == 0).any():
            new = table.next_label()
            table.add(str(Name.parse(f"{feature}.surface")), [new])
            out = np.where(out == 0, new, out)
        return out, table.subset({int(x) for x in np.unique(out)})

    mesh = marching_mesh(fld, 0.0, feature=feature, labeler=label, ctx=ctx, empty=("close the surface first", "model"))
    mesh = mesh.evolve(materials=cleaned.materials, tags=cleaned.tags, intents=cleaned.intents, meta=cleaned.meta)
    ref = rep.extra.get("input_volume_mm3")
    rep.voxel = True
    # undefined (None) when the input holds no closed piece with a positive volume
    rep.volume_delta_pct = (mesh.volume_mm3() - ref) / ref * 100.0 if ref is not None and ref > 0 else None
    rep.extra["voxel_mm"] = v
    if cleaned.attrs or cleaned.materials:
        from cad_for_ai.kernel import guards

        guards.warn(
            "W_ATTRIBUTES_LOST",
            f"{feature}: the voxel remesh dropped UVs and colours ({', '.join(sorted(cleaned.attrs)) or 'materials'})",
            ctx=ctx,
        )
    return mesh, rep
