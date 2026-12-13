"""Topology (section 8.9 measure.topology, measure.summary, model.edges): connected components (a numpy
union-find, so no scipy import on the measure.summary path), the Euler characteristic and genus of triangle and B-rep
surfaces, open and non-manifold edges, shells and voids, face-type counts, boundary loops of a set of triangles
(perimeters of mesh faces) and the dihedral angle and convexity of named mesh edges.

Formulas: a triangle surface has chi = V - E + F; a B-rep has chi = V - E + 2F - L (Euler-Poincare with L wires,
seams counted once, degenerate edges left out); for orientable surfaces with S connected shells and B boundary loops
the total genus is g = (2 S - chi - B) / 2 (a torus 1, a plate with two through holes 2, a hollow sphere 0 with one
void). Voids are the closed shells beyond one per body.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping
from typing import Any

import numpy as np

__all__ = [
    "boundary_loops",
    "brep_topology",
    "components",
    "counts_summary",
    "edge_rows",
    "edge_table",
    "entity_rows",
    "face_rows",
    "face_type_counts",
    "fmt",
    "mesh_edge_props",
    "mesh_topology",
    "summary_of",
    "surface_topology",
    "tri_surface_topology",
    "units_assumed",
    "units_text",
    "warn_units",
]

_MAX_ROUNDS = 64


def components(n: int, pairs: np.ndarray) -> np.ndarray:
    """Connected-component labels 0..k-1 of n nodes joined by `pairs` (m, 2), numbered in the order of each
    component's smallest node. Hook-and-compress union-find in numpy (scipy only if it has not converged after 64
    rounds, which never happens on mesh graphs in practice)."""
    parent = np.arange(int(n), dtype=np.int64)
    e = np.asarray(pairs, dtype=np.int64).reshape(-1, 2)
    if len(e) and n:
        a, b = e[:, 0], e[:, 1]
        for _ in range(_MAX_ROUNDS):
            ra, rb = parent[a], parent[b]
            diff = ra != rb
            if not diff.any():
                break
            lo, hi = np.minimum(ra[diff], rb[diff]), np.maximum(ra[diff], rb[diff])
            np.minimum.at(parent, hi, lo)
            while True:  # pointer jumping: every node points at its root
                nxt = parent[parent]
                if np.array_equal(nxt, parent):
                    break
                parent = nxt
        else:  # pragma: no cover - a safety net for pathological graphs
            from scipy.sparse import coo_matrix
            from scipy.sparse.csgraph import connected_components

            graph = coo_matrix((np.ones(len(e)), (a, b)), shape=(n, n))
            parent = connected_components(graph, directed=False)[1].astype(np.int64)
    _, first, inv = np.unique(parent, return_index=True, return_inverse=True)
    order = np.argsort(np.argsort(first))  # number components by their smallest node
    return order[inv.reshape(-1)]


def edge_table(tris: np.ndarray, n_verts: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(unique undirected edges (k, 2) sorted, use count per edge (k,), edge index of each triangle side (3m,) in the
    order sides 01, 12, 20 of all triangles)."""
    t = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
    sides = np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]])
    lo, hi = np.minimum(sides[:, 0], sides[:, 1]), np.maximum(sides[:, 0], sides[:, 1])
    key = lo * max(int(n_verts), 1) + hi
    uniq, inv, counts = np.unique(key, return_inverse=True, return_counts=True)
    n = max(int(n_verts), 1)
    edges = np.column_stack([uniq // n, uniq % n])
    return edges, counts, inv.reshape(-1)


def _weld(verts: np.ndarray, tris: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    v = np.asarray(verts, dtype=float).reshape(-1, 3)
    t = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
    if len(v) == 0:
        return v, t
    uniq, inv = np.unique(v, axis=0, return_inverse=True)
    return uniq, inv.reshape(-1)[t]


def tri_surface_topology(verts: np.ndarray, tris: np.ndarray, *, weld: bool = True) -> dict[str, int]:
    """Counts of a triangle surface (vertices welded by exact position unless weld=False; degenerate triangles with
    a repeated vertex left out): vertices, edges, faces (triangles), euler, shells (triangle groups connected through
    shared edges), open_edges (used once), nonmanifold_edges (used three times or more), boundary_loops (connected
    groups of open edges) and genus = (2 shells - euler - boundary_loops) / 2 (orientable surfaces; never below 0)."""
    v, t = _weld(verts, tris) if weld else (np.asarray(verts), np.asarray(tris, dtype=np.int64).reshape(-1, 3))
    t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]
    out = {"vertices": 0, "edges": 0, "faces": 0, "euler": 0, "shells": 0, "open_edges": 0, "nonmanifold_edges": 0}
    out.update(boundary_loops=0, genus=0)
    if len(t) == 0:
        return out
    used = np.unique(t)
    edges, counts, inv = edge_table(t, len(v))
    m = len(t)
    # triangles sharing an edge are connected: pair consecutive owners of each manifold or non-manifold edge
    owner = np.tile(np.arange(m), 3)
    order = np.argsort(inv, kind="stable")
    e_sorted, o_sorted = inv[order], owner[order]
    link = np.flatnonzero(e_sorted[1:] == e_sorted[:-1])
    shells = int(components(m, np.column_stack([o_sorted[link], o_sorted[link + 1]])).max()) + 1
    open_mask = counts == 1
    open_edges = edges[open_mask]
    if len(open_edges):
        verts_open, local = np.unique(open_edges, return_inverse=True)
        loops = int(components(len(verts_open), local.reshape(-1, 2)).max()) + 1
    else:
        loops = 0
    euler = int(len(used) - len(edges) + m)
    genus = max(0, (2 * shells - euler - loops) // 2)
    out.update(
        vertices=len(used),
        edges=len(edges),
        faces=int(m),
        euler=euler,
        shells=shells,
        open_edges=int(open_mask.sum()),
        nonmanifold_edges=int((counts > 2).sum()),
        boundary_loops=loops,
        genus=int(genus),
    )
    return out


def mesh_topology(model: Any) -> dict[str, int]:
    """Topology of a MeshModel (a closed manifold): the triangle-surface counts plus bodies (volumetric components,
    MeshModel.body_manifolds) and voids (closed shells beyond one per body)."""
    verts, tris, _labels = model.arrays()
    out = tri_surface_topology(verts, tris, weld=False)
    bodies = len(model.body_manifolds())
    out["bodies"] = bodies
    out["voids"] = max(0, out["shells"] - bodies)
    return out


def surface_topology(model: Any) -> dict[str, int]:
    """Topology of a SurfaceModel (any triangles): the triangle-surface counts; bodies = shells; voids = closed
    shells whose signed volume is negative when the whole surface is watertight and oriented, else 0."""
    out = tri_surface_topology(model.verts, model.tris)
    out["bodies"] = out["shells"]
    out["voids"] = 0
    stats = model.stats()
    if stats.get("watertight") and stats.get("oriented") and out["shells"] > 1:
        v, t = _weld(model.verts, model.tris)
        m = len(t)
        _edges, _counts, inv = edge_table(t, len(v))
        owner = np.tile(np.arange(m), 3)
        order = np.argsort(inv, kind="stable")
        e_sorted, o_sorted = inv[order], owner[order]
        link = np.flatnonzero(e_sorted[1:] == e_sorted[:-1])
        labels = components(m, np.column_stack([o_sorted[link], o_sorted[link + 1]]))
        a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
        vol = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
        shell_vol = np.bincount(labels, weights=vol)
        voids = int((shell_vol < 0).sum())
        out["voids"] = voids
        out["bodies"] = out["shells"] - voids
    return out


def _imap(shape: Any, kind: Any) -> list[Any]:
    from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap
    from OCP.TopExp import TopExp

    m = IndexedMap()
    TopExp.MapShapes_s(shape, kind, m)
    return [m.FindKey(i) for i in range(1, m.Extent() + 1)]


def brep_topology(shape: Any) -> dict[str, int]:
    """Topology of a B-rep shape: bodies (solids, else shells), shells, faces, edges (non-degenerate; seams count
    once), vertices, wires, euler = V - E + 2F - L, open_edges (one adjacent face), nonmanifold_edges (three or more),
    boundary_loops (connected groups of open edges), genus = (2 shells - euler - boundary_loops) / 2 and voids
    (shells beyond one per solid)."""
    from OCP.BRep import BRep_Tool
    from OCP.collections import IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as DMap
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID, TopAbs_VERTEX, TopAbs_WIRE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS

    solids = _imap(shape, TopAbs_SOLID)
    shells = _imap(shape, TopAbs_SHELL)
    faces = _imap(shape, TopAbs_FACE)
    wires = _imap(shape, TopAbs_WIRE)
    vertices = _imap(shape, TopAbs_VERTEX)
    edges = [TopoDS.Edge(e) for e in _imap(shape, TopAbs_EDGE)]
    edges = [e for e in edges if not BRep_Tool.Degenerated_s(e)]
    ef = DMap()
    TopExp.MapShapesAndUniqueAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, ef)
    open_e: list[Any] = []
    nonmanifold = 0
    for e in edges:
        adjacent = ef.FindFromKey(e) if ef.Contains(e) else None
        n = adjacent.Size() if adjacent is not None else 0
        if n == 1:
            if not BRep_Tool.IsClosed_s(e, TopoDS.Face(adjacent.First())):  # a seam has its face on both sides
                open_e.append(e)
        elif n > 2:
            nonmanifold += 1
    loops = 0
    if open_e:
        from OCP.collections import IndexedMap_TopoDS_Shape_TopTools_ShapeMapHasher as IndexedMap

        vmap = IndexedMap()
        pairs = []
        for e in open_e:
            a, b = TopExp.FirstVertex_s(e), TopExp.LastVertex_s(e)
            ia = vmap.Add(a) - 1
            ib = vmap.Add(b) - 1
            pairs.append((ia, ib))
        loops = int(components(vmap.Extent(), np.array(pairs)).max()) + 1
    n_shells = len(shells) if shells else 0
    euler = len(vertices) - len(edges) + 2 * len(faces) - len(wires)
    genus = max(0, (2 * n_shells - euler - loops) // 2)
    bodies = len(solids) if solids else n_shells
    return {
        "bodies": bodies,
        "shells": n_shells,
        "faces": len(faces),
        "edges": len(edges),
        "vertices": len(vertices),
        "wires": len(wires),
        "euler": int(euler),
        "genus": int(genus),
        "voids": max(0, n_shells - len(solids)) if solids else 0,
        "open_edges": len(open_e),
        "nonmanifold_edges": nonmanifold,
        "boundary_loops": loops,
    }


def face_type_counts(model: Any, ids: Any = None) -> dict[str, int]:
    """Number of faces per type (plane cyl cone sphere torus bspline other) of a B-rep or a mesh (label groups typed
    by primitive fits), sorted by type name; `ids` limits the count to some faces."""
    if model.kind == "brep":
        all_ids = range(len(model.faces()))
    elif model.kind == "mesh":
        all_ids = sorted(model.label_groups())
    else:
        return {}
    wanted = all_ids if ids is None else [i for i in all_ids if i in set(ids)]
    counts: dict[str, int] = {}
    for i in wanted:
        t = model.face_props(int(i)).type
        counts[t] = counts.get(t, 0) + 1
    return dict(sorted(counts.items()))


def boundary_loops(tris: np.ndarray, n_verts: int) -> list[np.ndarray]:
    """The boundary of a set of triangles as closed loops of vertex indices (each loop repeats its first vertex at
    the end): edges used once, chained in a deterministic order (from the smallest vertex, smallest neighbour
    first)."""
    t = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
    if len(t) == 0:
        return []
    edges, counts, _inv = edge_table(t, n_verts)
    open_edges = edges[counts == 1]
    adj: dict[int, list[int]] = {}
    for a, b in open_edges.tolist():
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    for ns in adj.values():
        ns.sort()
    used: set[tuple[int, int]] = set()
    loops: list[np.ndarray] = []
    for start in sorted(adj):
        for first in adj[start]:
            if (min(start, first), max(start, first)) in used:
                continue
            path = [start, first]
            used.add((min(start, first), max(start, first)))
            cur = first
            while cur != start:
                nxt = None
                for w in adj[cur]:
                    key = (min(cur, w), max(cur, w))
                    if key not in used:
                        nxt = w
                        used.add(key)
                        break
                if nxt is None:
                    break
                path.append(nxt)
                cur = nxt
            loops.append(np.array(path, dtype=np.int64))
    return loops


def mesh_edge_props(model: Any) -> dict[str, tuple[float | None, bool | None]]:
    """Named mesh edge -> (dihedral_deg, convex): the angle between the outward normals of the two triangles across
    each segment of the edge (0 = smooth), length-weighted over the edge, and the convexity (True when every segment
    is convex, False when every one is concave, None when mixed or smooth below 0.01 deg). Exact for the polyhedron."""
    verts, tris, labels = model.arrays()
    t = np.asarray(tris, dtype=np.int64)
    names = {int(x): model.names.name(int(x)) for x in np.unique(labels)}
    edges, counts, inv = edge_table(t, len(verts))
    m = len(t)
    owner = np.tile(np.arange(m), 3)
    order = np.argsort(inv, kind="stable")
    e_sorted, o_sorted = inv[order], owner[order]
    first = np.flatnonzero((e_sorted[1:] == e_sorted[:-1]) & (counts[e_sorted[:-1]] == 2))
    ea, t1, t2 = e_sorted[first], o_sorted[first], o_sorted[first + 1]
    lab1 = np.array([names.get(int(x)) or "" for x in labels[t1]], dtype=object)
    lab2 = np.array([names.get(int(x)) or "" for x in labels[t2]], dtype=object)
    keep = (lab1 != "") & (lab2 != "") & (lab1 != lab2)
    ea, t1, t2 = ea[keep], t1[keep], t2[keep]
    if len(ea) == 0:
        return {}
    a, b, c = verts[t[:, 0]], verts[t[:, 1]], verts[t[:, 2]]
    cr = np.cross(b - a, c - a)
    nrm = cr / np.maximum(np.linalg.norm(cr, axis=1), 1e-300)[:, None]
    n1, n2 = nrm[t1], nrm[t2]
    dihedral = np.degrees(np.arccos(np.clip(np.einsum("ij,ij->i", n1, n2), -1.0, 1.0)))
    # convex when the far vertex of triangle 2 lies below the plane of triangle 1
    far = t[t2].sum(axis=1) - edges[ea, 0] - edges[ea, 1]  # the vertex of triangle 2 off the shared edge
    p0 = verts[edges[ea, 0]]
    side = np.einsum("ij,ij->i", n1, verts[far] - p0)
    seg_len = np.linalg.norm(verts[edges[ea, 1]] - verts[edges[ea, 0]], axis=1)
    key_of = {(int(x), int(y)): i for i, (x, y) in enumerate(edges[ea].tolist())}
    out: dict[str, tuple[float | None, bool | None]] = {}
    index = {tuple(p): i for i, p in enumerate(verts.tolist())}  # edge polylines are rows of these vertices
    for name, poly in model.edge_names().items():
        ids = [index.get(tuple(p)) for p in np.asarray(poly, dtype=float).tolist()]
        sel = []
        for u, w in itertools.pairwise(ids):
            if u is None or w is None:
                continue
            k = key_of.get((min(u, w), max(u, w)))
            if k is not None:
                sel.append(k)
        if not sel:
            out[name] = (None, None)
            continue
        sel_a = np.array(sel)
        weights = seg_len[sel_a]
        total = float(weights.sum())
        dih = float((dihedral[sel_a] * weights).sum() / total) if total > 0 else float(dihedral[sel_a].mean())
        sides = side[sel_a]
        smooth = dih < 0.01
        if smooth:
            convex = None
        elif np.all(sides < 0):
            convex = True
        elif np.all(sides > 0):
            convex = False
        else:
            convex = None
        out[name] = (dih if math.isfinite(dih) else None, convex)
    return out


def counts_summary(stats: Mapping[str, Any]) -> str:
    """A short text of topology counts for summaries ("1 body, genus 1")."""
    bodies = int(stats.get("bodies", 0))
    text = f"{bodies} bod{'y' if bodies == 1 else 'ies'}, genus {int(stats.get('genus', 0))}"
    voids = int(stats.get("voids", 0))
    if voids:
        text += f", {voids} void{'s' if voids != 1 else ''}"
    if stats.get("open_edges"):
        text += f", {int(stats['open_edges'])} open edges"
    return text


# --- the first look at a model (measure.summary) ---------------------------------------------------------------------


def units_text(model: Any) -> str:
    """The unit of every number ("mm"), with the source of the model's units when they were assumed or read from a
    file header ("mm (assumed)", "mm (step_header)")."""
    source = getattr(getattr(model, "provenance", None), "units_source", None) or model.meta.get("units_source")
    if source in (None, "", "native"):
        return "mm"
    return f"mm ({source})"


def units_assumed(model: Any) -> bool:
    """True when the model's units were assumed on import (W_UNITS_ASSUMED)."""
    meta = getattr(model, "meta", None) or {}
    source = getattr(getattr(model, "provenance", None), "units_source", None) or meta.get("units_source")
    return source == "assumed"


def warn_units(ctx: Any, *models: Any) -> None:
    """W_UNITS_ASSUMED (trust-critical, once per call) when a measured model, or a part of a measured assembly, had
    its units assumed on import (section 4.6: "mass 12.4 g (units assumed)"); nothing when the call already carries
    the warning (a file loaded in this call warns from its reader)."""
    if any(w.get("code") == "W_UNITS_ASSUMED" for w in getattr(ctx, "warnings", ())):
        return
    for m in models:
        if m is None:
            continue
        found = units_assumed(m)
        if not found and getattr(m, "kind", None) == "asm":
            found = any(units_assumed(m.part_model(name)) for name in sorted(m.parts))
        if found:
            ctx.warn("W_UNITS_ASSUMED", "the model's units were assumed (mm) when it was imported", units="mm")
            return


def _box(lo: Any, hi: Any) -> dict[str, Any]:
    lo_a, hi_a = np.asarray(lo, dtype=float), np.asarray(hi, dtype=float)
    return {"bbox_min_mm": lo_a.tolist(), "bbox_max_mm": hi_a.tolist(), "size_mm": (hi_a - lo_a).tolist()}


def summary_of(model: Any) -> tuple[dict[str, Any], str, dict[str, float]]:
    """(data, method, accuracy) of measure.summary for any model kind (keys of the op's metrics; keys that do not
    apply to a kind are left out)."""
    from cad_for_ai.lib.measure import massprops

    kind = model.kind
    data: dict[str, Any] = {"kind": kind, "units": units_text(model)}
    method, acc = "analytic", {"rel": 1e-12}
    if kind == "mesh":
        topo = mesh_topology(model)
        data.update(
            bodies=topo["bodies"],
            volume_mm3=model.volume_mm3(),
            area_mm2=model.area_mm2(),
            **_box(*model.bbox()),
            genus=topo["genus"],
            watertight=True,
            valid=True,
            faces=len(model.label_groups()),
            tris=model.tris(),
            points=topo["vertices"],
        )
        method, acc = massprops.accuracy_of(model)
    elif kind == "brep":
        from OCP.BRepCheck import BRepCheck_Analyzer

        from cad_for_ai.lib.measure.obb import model_aabb

        solid = model.solid()
        topo = brep_topology(solid)
        solids = massprops.brep_solids(solid)
        flipped = any(massprops.inside_out(s) for s in solids)  # faces pointing inwards: not a valid solid
        lo, hi, _exact = model_aabb(model)
        data.update(bodies=topo["bodies"])
        if solids and not flipped:
            data["volume_mm3"] = sum(massprops.brep_props(s).volume_mm3 for s in solids)
        data.update(
            area_mm2=massprops.brep_area([solid]),
            **_box(lo, hi),
            genus=topo["genus"],
            watertight=bool(solids) and topo["open_edges"] == 0 and topo["nonmanifold_edges"] == 0,
            valid=bool(BRepCheck_Analyzer(solid).IsValid()) and not flipped,
            faces=topo["faces"],
        )
        method, acc = "exact_brep", {"rel": 1e-9}
    elif kind == "surface":
        topo = surface_topology(model)
        stats = model.stats()
        watertight = bool(stats.get("watertight")) and bool(stats.get("oriented"))
        data["bodies"] = topo["bodies"]
        if watertight:
            data["volume_mm3"] = massprops.polyhedron_props(model.verts, model.tris).volume_mm3
        data.update(
            area_mm2=model.area_mm2(),
            **_box(*model.bbox()),
            genus=topo["genus"],
            watertight=bool(stats.get("watertight")),
            valid=watertight and int(stats.get("degenerate_tris", 0)) == 0,
            faces=len({int(x) for x in np.asarray(model.labels).tolist()}),
            tris=len(model.tris),
            points=len(model.verts),
        )
        method, acc = "exact_mesh", {"rel": 1e-9}
    elif kind == "pointcloud":
        data.update(**_box(*model.bbox()), points=len(model.points))
        method, acc = "sampled", {"rel": 1e-12}
    elif kind in ("sketch", "flat"):
        from cad_for_ai.kernel.sketch import arc_table, entity_loops, nest_loops
        from cad_for_ai.lib.measure.obb import model_aabb

        if kind == "sketch":
            ents = [e for e in model.entities if not e.get("construction")]
            status = str(model.solve.get("status", "")) if model.solve else ""
            valid = status not in ("over", "inconsistent")
        else:
            layer = "CUT" if "CUT" in model.layers else ("SECTION" if "SECTION" in model.layers else None)
            ents = list(model.layers[layer]) if layer is not None else []
            valid = True
        loops, _open = entity_loops(ents)
        profiles = nest_loops(loops, arc_table(ents))
        lo, hi, _exact = model_aabb(model)
        n_ent = len(model.entities) if kind == "sketch" else sum(len(v) for v in model.layers.values())
        data.update(
            bodies=len(profiles),
            area_mm2=float(sum(p.area_mm2 for p in profiles)),
            **_box(lo, hi),
            valid=valid,
            faces=n_ent,
        )
        method, acc = "analytic", {"rel": 1e-12}
    elif kind == "asm":
        from cad_for_ai.lib.measure.obb import model_aabb

        placed = model.pose({})
        lows, highs = [], []
        volume = area = 0.0
        valid = watertight = True
        faces = 0
        methods = []
        for name in sorted(model.parts):
            part = model.part_model(name)
            lo, hi, _exact = model_aabb(part, placed[name])
            lows.append(lo)
            highs.append(hi)
            sub, m, a = summary_of(part)
            methods.append((m, a))
            volume += float(sub.get("volume_mm3", 0.0))
            area += float(sub.get("area_mm2", 0.0))
            valid = valid and bool(sub.get("valid", True))
            watertight = watertight and bool(sub.get("watertight", True))
            faces += int(sub.get("faces", 0))
        data.update(bodies=len(model.parts), volume_mm3=volume, area_mm2=area)
        if lows:
            data.update(**_box(np.min(lows, axis=0), np.max(highs, axis=0)))
        data.update(watertight=watertight, valid=valid, faces=faces)
        method, acc = massprops._merge_methods(methods)
    elif kind == "toolpath":
        data.update(**_box(*model.bbox()), points=len(model.cols.get("x0_mm", ())))
        method, acc = "toolpath", {"abs_mm": 1e-3}
    else:
        lo, hi = model.bbox()
        data.update(**_box(lo, hi))
    return data, method, acc


def fmt(key: str, value: Any, accuracy: Mapping[str, float] | None = None) -> str:
    """A number, vector or text as the renderer rounds it for `key` (unit suffix and accuracy), for summaries."""
    from cad_for_ai.core.render import round_value
    from cad_for_ai.core.units import format_number

    v = round_value(key, value, accuracy=accuracy)
    if isinstance(v, bool) or v is None:
        return str(v).lower()
    if isinstance(v, (int, float)):
        return format_number(float(v)) if isinstance(v, float) else str(v)
    if isinstance(v, (list, tuple)):
        return "(" + ", ".join(fmt(key, x, accuracy) for x in v) + ")"
    return str(v)


# --- rows for model.faces and model.edges ----------------------------------------------------------------------------


def _v(x: Any) -> list[float] | None:
    return None if x is None else [float(c) + 0.0 for c in x]


def face_rows(model: Any, ids: Any, names: Any, prefix: str = "") -> list[list[Any]]:
    """Rows [ref, type, area_mm2, centroid_mm, dir, r_mm] of faces (B-rep faces, mesh or surface label groups):
    dir is a plane's outward normal or the axis of a cylinder, cone or torus; r_mm the radius of round faces."""
    from cad_for_ai.kernel.model import raw_ref

    rows = []
    for i, name in zip(ids, names):
        ref = prefix + (name or raw_ref(model, "face", int(i)))
        if model.kind == "surface":
            verts, tris, labels = np.asarray(model.verts), np.asarray(model.tris, dtype=np.int64), model.labels
            t = tris[np.asarray(labels) == int(i)]
            a, b, c = verts[t[:, 0]], verts[t[:, 1]], verts[t[:, 2]]
            areas = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
            total = float(areas.sum())
            cent = ((a + b + c) / 3.0 * areas[:, None]).sum(axis=0) / total if total > 0 else a.mean(axis=0)
            rows.append([ref, "other", total, _v(cent), None, None])
            continue
        p = model.face_props(int(i))
        direction = p.normal if p.type == "plane" else p.axis
        rows.append([ref, p.type, float(p.area_mm2), _v(p.centroid_mm), _v(direction), p.radius_mm])
    return rows


def edge_rows(model: Any, ids: Any, names: Any, prefix: str = "") -> list[list[Any]]:
    """Rows [ref, type, length_mm, r_mm, convex, dihedral_deg] of edges: B-rep edges from their exact properties
    (dihedral between the face normals at the midpoint); mesh edges (label-group boundaries) typed by line and
    circle fits, with the polygon-exact dihedral angle and convexity of the triangles along them."""
    from cad_for_ai.kernel.model import raw_ref

    rows: list[list[Any]] = []
    if model.kind == "brep":
        for i, name in zip(ids, names):
            p = model.edge_props(int(i))
            ref = prefix + (name or raw_ref(model, "edge", int(i)))
            rows.append([ref, p.type, float(p.length_mm), p.radius_mm, p.convex, p.dihedral_deg])
        return rows
    from cad_for_ai.lib.measure.distance import _circle_fit3, _line_fit

    polys = sorted(model.edge_names().items())
    dihedral = mesh_edge_props(model)
    for i, name in zip(ids, names):
        ename, poly = polys[int(i)]
        pts = np.asarray(poly, dtype=float)
        length = float(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum())
        closed = len(pts) > 3 and bool(np.allclose(pts[0], pts[-1]))
        kind, radius = "polyline", None
        if not closed and _line_fit(pts) is not None:
            kind = "line"
        elif len(pts) >= 4:
            fit = _circle_fit3(pts)
            if fit is not None:
                kind, radius = ("circle" if closed else "arc"), float(fit[2])
        dih, convex = dihedral.get(ename, (None, None))
        rows.append([prefix + (name or ename), kind, length, radius, convex, dih])
    return rows


def entity_rows(model: Any, ids: Any, names: Any) -> list[list[Any]]:
    """Rows [ref, type, area_mm2, centroid_mm, dir, r_mm] of sketch or flat entities: closed entities carry their
    area, lines their direction (model frame), arcs and circles their radius."""
    from cad_for_ai.lib.measure.distance import Item, _sketch_entities, plane_of

    o, x, y = plane_of(model)
    item = Item(model=model, kind="entity", ids=tuple(int(i) for i in ids), names=tuple(names))
    rows = []
    for ent, ref in _sketch_entities(item):
        t = str(ent.get("type"))
        area = centre = direction = radius = None
        if t == "line":
            p0, p1 = np.asarray(ent["p0"], float), np.asarray(ent["p1"], float)
            c2 = (p0 + p1) / 2
            d2 = p1 - p0
            n = float(np.linalg.norm(d2))
            direction = _v((d2[0] * x + d2[1] * y) / n) if n > 0 else None
        elif t in ("arc", "circle"):
            c2 = np.asarray(ent["c"], float)
            radius = float(ent["r"])
            if t == "circle":
                area = math.pi * radius * radius
        elif t in ("polyline", "spline"):
            pts = np.asarray(ent.get("pts", []), float).reshape(-1, 2)
            c2 = pts.mean(axis=0) if len(pts) else np.zeros(2)
            if ent.get("closed") and len(pts) >= 3:
                xs, ys = pts[:, 0], pts[:, 1]
                area = 0.5 * abs(float(np.dot(xs, np.roll(ys, -1)) - np.dot(np.roll(xs, -1), ys)))
        elif t == "point":
            c2 = np.asarray(ent["p"], float)
        else:
            c2 = np.asarray(ent.get("at", ent.get("p0", (0.0, 0.0))), float)
        centre = _v(o + c2[0] * x + c2[1] * y)
        rows.append([ref, t, area, centre, direction, radius])
    return rows
