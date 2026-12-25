"""Loads and fixtures on the voxel mesh (section 8.14 "Loads and fixtures").

Entity refs map to the exposed voxel faces (quads) through the model's face labels: every quad takes the label of the
nearest surface sample that faces its way (a sample whose normal is within 60 deg of the quad's normal wins over a
nearer one within 78 deg, so the voxels along an edge belong to the face they lie on; a face at a right angle never
claims a quad), within 1.5 voxels of the surface (plus the bead width in printed mode). Quads with no such sample
among their 12 nearest look at 96, and the few left (risers of a stair-stepped face seen edge-on) take the most
common label of the labelled quads sharing a node with them. Faces select their quads; bodies the quads of the
voxels whose centres lie in the chosen bodies; points and vertices the nearest surface node; edges the surface nodes
within 0.75 voxel of the edge (points, vertices and edges are singular supports and loads: the results flag them).

A force is spread evenly over the selected quads (a uniform traction; each quad corner takes a quarter of its share),
or over the selected nodes of a point, vertex or edge. A pressure p acts on every quad as -p v^2 n (positive p pushes
into the surface). Fixtures hold the chosen DOFs ("xyz" by default; {"at": ref, "dofs": "z"} for a roller or a
symmetry plane) of every node of the selected quads.
"""

from __future__ import annotations

import difflib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import pairwise
from typing import Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.fe.grid import FeMesh, Quads

__all__ = [
    "Fixture",
    "Load",
    "SurfaceIndex",
    "Target",
    "apply_fixtures",
    "apply_loads",
    "clamp_nodes",
    "from_intents",
    "label_quads",
    "parse_fixtures",
    "parse_loads",
    "resolve_target",
    "surface_index",
]

_MAX_SAMPLES = 3_000_000
_AXES = {"x": 0, "y": 1, "z": 2}
_LOAD_KEYS = ("at", "force_n", "pressure_mpa")
_FIXTURE_KEYS = ("at", "dofs")


@dataclass(frozen=True)
class Fixture:
    """A support: entity ref and held DOFs ("xyz", "z", ...)."""

    at: str
    dofs: str = "xyz"


@dataclass(frozen=True)
class Load:
    """A load: entity ref and a total force vector (N) or a pressure (MPa)."""

    at: str
    force_n: tuple[float, float, float] | None = None
    pressure_mpa: float | None = None


@dataclass
class SurfaceIndex:
    """Surface samples of the model (points, labels, unit normals, the triangle each lies on) and their KD-tree."""

    points: np.ndarray
    labels: np.ndarray
    normals: np.ndarray
    facets: np.ndarray
    tree: Any = field(repr=False)


def surface_index(mesh: Any, spacing_mm: float) -> SurfaceIndex:
    """Points on every triangle on a barycentric grid about spacing_mm apart, with labels and normals."""
    from scipy.spatial import cKDTree

    verts, tris, labels = mesh.arrays()
    verts = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64)
    labels = np.asarray(labels, dtype=np.int64)
    a, b, c = verts[t[:, 0]], verts[t[:, 1]], verts[t[:, 2]]
    cross = np.cross(b - a, c - a)
    norm = np.linalg.norm(cross, axis=1)
    good = norm > 0
    facets = np.flatnonzero(good)
    a, b, c, cross, norm, labels = a[good], b[good], c[good], cross[good], norm[good], labels[good]
    normals = cross / norm[:, None]
    longest = np.maximum(
        np.maximum(np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1)), np.linalg.norm(a - c, axis=1)
    )
    n_sub = np.maximum(1, np.ceil(longest / spacing_mm)).astype(np.int64)
    total = int(((n_sub + 1) * (n_sub + 2) // 2).sum())
    if total > _MAX_SAMPLES:
        n_sub = np.maximum(1, np.floor(n_sub * np.sqrt(_MAX_SAMPLES / total))).astype(np.int64)
    pts, labs, nrm, own = [], [], [], []
    for n in np.unique(n_sub):
        idx = np.flatnonzero(n_sub == n)
        i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing="ij")
        m = (i + j) <= n
        u = i[m] / n
        w = j[m] / n
        bary = np.column_stack([1 - u - w, u, w])
        p = (
            bary[None, :, 0, None] * a[idx, None]
            + bary[None, :, 1, None] * b[idx, None]
            + bary[None, :, 2, None] * c[idx, None]
        )
        pts.append(p.reshape(-1, 3))
        labs.append(np.repeat(labels[idx], len(bary)))
        nrm.append(np.repeat(normals[idx], len(bary), axis=0))
        own.append(np.repeat(facets[idx], len(bary)))
    points, labels, normals, facets = (np.concatenate(parts) for parts in (pts, labs, nrm, own))
    return SurfaceIndex(points=points, labels=labels, normals=normals, facets=facets, tree=cKDTree(points))


def label_quads(
    quads: Quads, index: SurfaceIndex, d_max_mm: float, k: int = 12, *, on_surface: bool = True
) -> np.ndarray:
    """The face label of every quad (-1: no surface within d_max_mm): the nearest sample whose normal is within
    60 deg of the quad normal, else the nearest one within 78 deg (normal dot >= 0.2: risers of a stair-stepped
    curved face); a face at a right angle never claims a quad (the inner wall of a hollow below a top face).

    on_surface (model voxels: every exposed face lies on the model surface): quads whose k nearest samples all face
    away look at 96 (thin plates: the samples of the large faces crowd out the wall's), and quads still without a
    label take the most common label of the labelled quads sharing a node. Printed voxels have faces inside the
    part (gaps between beads) that belong to no model face, so they get the first look only."""
    n_q = len(quads.elem)
    out = np.full(n_q, -1, dtype=np.int64)
    if n_q == 0:
        return out
    todo = np.arange(n_q)
    for kk in (k, 96) if on_surface else (k,):
        kk = min(kk, len(index.points))
        dist, idx = index.tree.query(quads.center[todo], k=kk, distance_upper_bound=float(d_max_mm))
        dist = np.asarray(dist).reshape(len(todo), kk)
        idx = np.asarray(idx).reshape(len(todo), kk)
        found = np.isfinite(dist)
        safe = np.where(found, idx, 0)
        dots = np.einsum("qkj,qj->qk", index.normals[safe], quads.normal[todo])
        for threshold in (0.2, 0.5):  # the stricter tier overwrites where it finds a sample
            ok = found & (dots >= threshold)
            has = ok.any(axis=1)
            first = np.argmax(ok, axis=1)  # neighbours come sorted by distance
            chosen = idx[np.arange(len(todo)), first]
            out[todo[has]] = index.labels[chosen[has]]
        todo = todo[(out[todo] < 0) & found.any(axis=1)]
        if len(todo) == 0:
            break
    if on_surface and len(todo):
        out[todo] = _neighbour_labels(quads.nodes, out, todo)
    return out


def _neighbour_labels(qnodes: np.ndarray, labels: np.ndarray, todo: np.ndarray) -> np.ndarray:
    """The most common label of the labelled quads sharing a node with each quad of `todo` (-1 when none)."""
    good = np.flatnonzero(labels >= 0)
    if len(good) == 0:
        return np.full(len(todo), -1, dtype=np.int64)
    # (node, label) pairs of the labelled quads, then the votes of each todo quad's 4 nodes
    pairs_node = qnodes[good].reshape(-1)
    pairs_lab = np.repeat(labels[good], 4)
    order = np.argsort(pairs_node, kind="stable")
    pairs_node, pairs_lab = pairs_node[order], pairs_lab[order]
    out = np.full(len(todo), -1, dtype=np.int64)
    for n, q in enumerate(todo):
        votes = []
        for node in qnodes[q]:
            a, b = np.searchsorted(pairs_node, [node, node + 1])
            votes.append(pairs_lab[a:b])
        got = np.concatenate(votes) if votes else np.zeros(0, dtype=np.int64)
        if len(got):
            vals, counts = np.unique(got, return_counts=True)
            out[n] = int(vals[np.argmax(counts)])
    return out


def _vec3(value: Any, unit: str, what: str) -> tuple[float, float, float]:
    from cad_for_ai.core.units import convert

    label = {"n": "N", "mpa": "MPa"}.get(unit, unit)
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise CadError(
            "E_PARAM_TYPE",
            f"{what} must be a list of 3 numbers [x, y, z] in {label}",
            f"pass e.g. [0, 0, -10] ({label})",
            param="loads",
        )
    return tuple(float(convert(v, unit)[0]) for v in value)  # type: ignore[return-value]


def _unknown_keys(
    what: str, i: int, item: Mapping[str, Any], allowed: tuple[str, ...], items: Sequence[Any], param: str
) -> None:
    """E_PARAM_TYPE naming the unknown keys of item i, with did_you_mean (and a retry patch renaming the key when
    one close match exists)."""
    extra = sorted(str(k) for k in set(item) - set(allowed))
    if not extra:
        return
    close = difflib.get_close_matches(extra[0], allowed, n=1, cutoff=0.6)
    retry = None
    if len(extra) == 1 and close and close[0] not in item:
        fixed = [dict(x) if isinstance(x, Mapping) else x for x in items]
        fixed[i] = {(close[0] if k == extra[0] else k): v for k, v in item.items()}
        retry = {param: fixed}
    raise CadError(
        "E_PARAM_TYPE",
        f"{what}[{i}] has unknown keys {extra}",
        f"use only the keys {', '.join(allowed)}",
        param=param,
        allowed=list(allowed),
        did_you_mean=close,
        retry=retry,
    )


def parse_loads(loads: Sequence[Any]) -> list[Load]:
    """Load dicts {"at": ref, "force_n": [x, y, z]} or {"at": ref, "pressure_mpa": p} (quantity strings convert).

    A "case" key is refused: one call solves one load case (load intents carry cases; see from_intents)."""
    from cad_for_ai.core.units import convert

    items = list(loads or ())
    out: list[Load] = []
    for i, item in enumerate(items):
        if not isinstance(item, Mapping) or not isinstance(item.get("at"), str) or not item.get("at"):
            raise CadError(
                "E_PARAM_TYPE",
                f"loads[{i}] must be an object with 'at' (an entity ref) and 'force_n' or 'pressure_mpa'",
                'pass {"at": "plate.side[e]", "force_n": [0, 0, -10]}',
                param="loads",
            )
        if "case" in item:
            raise CadError(
                "E_PARAM_TYPE",
                f"loads[{i}] has a 'case': one call solves one load case (explicit loads all act together)",
                "call fe.voxel_static once per load case, or give the cases to load intents (model.intent)",
                param="loads",
                allowed=list(_LOAD_KEYS),
            )
        _unknown_keys("loads", i, item, _LOAD_KEYS, items, "loads")
        has_f = item.get("force_n") is not None
        has_p = item.get("pressure_mpa") is not None
        if has_f == has_p:
            raise CadError(
                "E_PARAM_TYPE",
                f"loads[{i}] needs exactly one of force_n and pressure_mpa",
                "pass force_n [x, y, z] (N) or pressure_mpa (MPa)",
                param="loads",
            )
        if has_f:
            out.append(Load(at=str(item["at"]), force_n=_vec3(item["force_n"], "n", f"loads[{i}].force_n")))
        else:
            p = float(convert(item["pressure_mpa"], "mpa")[0])
            out.append(Load(at=str(item["at"]), pressure_mpa=p))
    return out


def _dofs(value: Any, what: str) -> str:
    text = str(value).strip().lower() if isinstance(value, str) else ""
    if not text or any(ch not in _AXES for ch in text) or len(set(text)) != len(text):
        raise CadError(
            "E_PARAM_TYPE",
            f"{what} {value!r}: use one to three of the letters x, y, z (e.g. 'z' for a roller on a bottom face)",
            'pass {"at": "<face>", "dofs": "z"}, or a plain ref string to hold x, y and z',
            param="fixtures",
            allowed=["x", "y", "z", "xy", "xz", "yz", "xyz"],
        )
    return "".join(sorted(text))


def parse_fixtures(fixtures: Sequence[Any]) -> list[Fixture]:
    """Fixture refs (x, y and z held) or {"at": ref, "dofs": "z"} objects holding only the named DOFs (a roller or
    a symmetry plane holds the DOF normal to its face)."""
    items = list(fixtures or ())
    out: list[Fixture] = []
    for i, item in enumerate(items):
        if isinstance(item, Mapping):
            _unknown_keys("fixtures", i, item, _FIXTURE_KEYS, items, "fixtures")
            at = item.get("at")
            if not isinstance(at, str) or not at.strip():
                raise CadError(
                    "E_PARAM_TYPE",
                    f"fixtures[{i}] needs 'at' (an entity ref)",
                    'pass {"at": "plate.bottom", "dofs": "z"}',
                    param="fixtures",
                )
            out.append(Fixture(at=at.strip(), dofs=_dofs(item.get("dofs", "xyz"), f"fixtures[{i}].dofs")))
            continue
        if not isinstance(item, str) or not item.strip():
            raise CadError(
                "E_PARAM_TYPE",
                f"fixtures[{i}] must be an entity ref string or an object {{at, dofs}}",
                'pass e.g. "plate.side[w]" or {"at": "plate.bottom", "dofs": "z"}',
                param="fixtures",
            )
        out.append(Fixture(at=item.strip()))
    return out


def from_intents(model: Any, ctx: Any = None) -> tuple[list[Fixture], list[Load], list[str], str]:
    """Fixture and load intents of a model: (fixtures, loads, cases, case solved). One load case is solved: the
    case-less one, else the first by name; case-less fixtures hold in every case. `ctx` knows the earlier names of the
    model (Ctx.targets)."""

    def targets(intent: Any) -> tuple[str, ...]:
        return intent.selectors if ctx is None else ctx.targets(intent, model)  # type: ignore[no-any-return]

    intents = tuple(getattr(model, "intents", ()) or ())
    fix_i = [i for i in intents if i.kind == "fixture"]
    load_i = [i for i in intents if i.kind == "load"]
    cases = sorted({str(i.params.get("case") or "") for i in load_i})
    case = cases[0] if cases else ""
    fixtures: list[Fixture] = []
    for it in fix_i:
        c = str(it.params.get("case") or "")
        if c not in ("", case):
            continue
        dofs = _dofs(str(it.params.get("dofs") or "xyz"), f"fixture intent {it.id} dofs")
        for t in targets(it):
            fixtures.append(Fixture(at=t, dofs=dofs))
    loads: list[Load] = []
    for it in load_i:
        if str(it.params.get("case") or "") != case:
            continue
        at = "+".join(targets(it))
        if it.params.get("force_n") is not None:
            loads.append(Load(at=at, force_n=_vec3(list(it.params["force_n"]), "n", f"intent {it.id} force_n")))
        elif it.params.get("pressure_mpa") is not None:
            loads.append(Load(at=at, pressure_mpa=float(it.params["pressure_mpa"])))
    return fixtures, loads, cases, case


@dataclass
class Target:
    """What an entity ref selects on the voxel mesh: quads (faces, bodies) or nodes (points, vertices, edges; these
    are singular: `concentrated` is True)."""

    quads: np.ndarray  # quad indices
    nodes: np.ndarray  # node ids
    ref: str
    concentrated: bool = False
    snap_mm: float | None = None  # largest distance from a requested point or vertex to its surface node


def _nearest_nodes(xyz: np.ndarray, pts: np.ndarray) -> tuple[np.ndarray, float]:
    """Find closest surface nodes without a dense vertex by surface distance matrix.

    Surface node IDs are sorted. For equally near nodes, keep the first one
    as in the direct, single-point search (also relevant at layer boundaries).
    """
    if len(pts) == 1:
        distance = np.linalg.norm(xyz - pts[0], axis=1)
        i = int(np.argmin(distance))
        return np.array([i]), float(distance[i])
    from scipy.spatial import cKDTree

    tree = cKDTree(xyz)
    distance, indices = tree.query(pts, k=2)
    nearest = indices[:, 0].copy()
    for i in np.flatnonzero(distance[:, 0] == distance[:, 1]):
        radius = np.nextafter(distance[i, 0], np.inf)
        ties = np.sort(tree.query_ball_point(pts[i], radius))
        if len(ties):
            nearest[i] = ties[np.argmin(np.linalg.norm(xyz[ties] - pts[i], axis=1))]
    return nearest, float(distance[:, 0].max())


def resolve_target(
    ref: str,
    selection: Any,
    fem: FeMesh,
    quads: Quads,
    quad_labels: np.ndarray,
    surface_nodes: np.ndarray,
    mesh: Any,
    *,
    body_vox: np.ndarray | None = None,
    param: str = "loads",
) -> Target:
    """Quads or nodes a Selection covers on the voxel mesh; E_REF_NOT_FOUND when none (the voxels missed it).

    A body selection takes the quads of the voxels whose centres lie in the chosen bodies (`body_vox`, from
    grid.body_voxels), never those of another body nearby."""
    kind = getattr(selection, "kind", None)
    v = fem.grid.voxel_mm
    q = np.zeros(0, dtype=np.int64)
    nodes = np.zeros(0, dtype=np.int64)
    concentrated = False
    snap = None
    if kind == "face":
        q = np.flatnonzero(np.isin(quad_labels, np.asarray(selection.ids, dtype=np.int64)))
    elif kind in ("body", "part"):
        ids = [int(i) for i in selection.ids] if kind == "body" else []
        if kind == "part" or body_vox is None:
            q = np.arange(len(quads.elem))
        else:
            ijk = fem.elem_ijk[quads.elem]
            owner = body_vox[ijk[:, 0], ijk[:, 1], ijk[:, 2]]
            q = np.flatnonzero(np.isin(owner, np.asarray(ids, dtype=np.int64)))
    elif kind in ("point", "vertex"):
        concentrated = True
        if kind == "point":
            pts = np.asarray([selection.geometry["at_mm"]], dtype=np.float64)
        else:
            pts = _vertex_points(selection, mesh)
        if len(surface_nodes) and len(pts):
            xyz = fem.node_xyz[surface_nodes]
            indices, snap = _nearest_nodes(xyz, pts)
            nodes = surface_nodes[np.unique(indices)]
    elif kind == "edge":
        concentrated = True
        polys = mesh.edge_names()
        names = [n for n in selection.names if n in polys]
        if names and len(surface_nodes):
            xyz = fem.node_xyz[surface_nodes]
            near = np.zeros(len(surface_nodes), dtype=bool)
            for name in names:
                near |= _dist_to_polyline(xyz, np.asarray(polys[name], dtype=np.float64)) <= 0.75 * v
            nodes = surface_nodes[near]
    else:
        raise CadError(
            "E_PARAM_TYPE",
            f"{ref!r} selects {kind} entities; loads and fixtures take faces, bodies, edges, vertices or points",
            "select faces, e.g. 'faces(min=x)'",
            param=param,
        )
    if len(q) == 0 and len(nodes) == 0:
        raise CadError(
            "E_REF_NOT_FOUND",
            f"{ref!r} covers no voxel face at voxel_mm {v:g}",
            "use a finer voxel_mm or select a larger face",
            param="voxel_mm",
        )
    if len(q):
        nodes = np.unique(quads.nodes[q].reshape(-1))
    return Target(quads=q, nodes=nodes, ref=ref, concentrated=concentrated, snap_mm=snap)


def _vertex_points(selection: Any, mesh: Any) -> np.ndarray:
    from cad_for_ai.kernel.select import entity_at

    pts = []
    for i in selection.ids:
        at = entity_at(mesh, "vertex", int(i))
        if at is None:
            verts, _, _ = mesh.arrays()
            at = verts[int(i)]
        pts.append(np.asarray(at, dtype=np.float64))
    return np.asarray(pts).reshape(-1, 3)


def _dist_to_polyline(p: np.ndarray, poly: np.ndarray) -> np.ndarray:
    out = np.full(len(p), np.inf)
    for a, b in pairwise(poly):
        ab = b - a
        ll = float(ab @ ab)
        t = np.clip(((p - a) @ ab) / ll, 0.0, 1.0) if ll > 0 else np.zeros(len(p))
        d = np.linalg.norm(p - (a + t[:, None] * ab), axis=1)
        out = np.minimum(out, d)
    return out


def apply_fixtures(fem: FeMesh, targets: Sequence[tuple[Target, str]]) -> np.ndarray:
    """Bool mask over the DOFs held by the fixtures (target, dofs)."""
    fixed = np.zeros(fem.dofs, dtype=bool)
    for target, dofs in targets:
        for ch in dofs:
            if ch not in _AXES:
                raise CadError(
                    "E_PARAM_TYPE", f"fixture dofs {dofs!r}: use letters of 'xyz'", "pass dofs='xyz'", param="fixtures"
                )
            fixed[3 * target.nodes + _AXES[ch]] = True
    return fixed


def clamp_nodes(quads: Quads, targets: Sequence[tuple[Target, str]], n_nodes: int) -> np.ndarray:
    """Nodes where a fixture is singular: the rim of the quads that hold a DOF tangential to themselves (a clamp;
    rollers and symmetry planes holding only the normal DOF are smooth) - the clamp's nodes that also belong to a
    quad outside it - and every node of a point, vertex or edge fixture."""
    clamp_q = np.zeros(len(quads.elem), dtype=bool)
    out = np.zeros(n_nodes, dtype=bool)
    axis = quads.direction // 2
    for target, dofs in targets:
        if target.concentrated or not len(target.quads):
            out[target.nodes] = True
            continue
        held = np.zeros(3, dtype=bool)
        held[[_AXES[ch] for ch in dofs if ch in _AXES]] = True
        tangential = held[None, :].repeat(len(target.quads), axis=0)
        tangential[np.arange(len(target.quads)), axis[target.quads]] = False
        clamp_q[target.quads[tangential.any(axis=1)]] = True
    if clamp_q.any():
        in_clamp = np.zeros(n_nodes, dtype=bool)
        in_clamp[quads.nodes[clamp_q].reshape(-1)] = True
        outside = np.zeros(n_nodes, dtype=bool)
        outside[quads.nodes[~clamp_q].reshape(-1)] = True
        out |= in_clamp & outside
    return out


def apply_loads(fem: FeMesh, quads: Quads, targets: Sequence[tuple[Target, Load]]) -> np.ndarray:
    """The load vector (N per DOF) of the loads."""
    f = np.zeros(fem.dofs)
    for target, load in targets:
        f += load_vector(fem, quads, target, load)
    return f


def load_vector(fem: FeMesh, quads: Quads, target: Target, load: Load) -> np.ndarray:
    """The load vector (N per DOF) of one load on its target."""
    f = np.zeros(fem.dofs)
    v = fem.grid.voxel_mm
    if load.force_n is not None:
        force = np.asarray(load.force_n, dtype=np.float64)
        if len(target.quads):
            share = force / (4.0 * len(target.quads))
            nodes = quads.nodes[target.quads].reshape(-1)
            for i in range(3):
                np.add.at(f, 3 * nodes + i, share[i])
        else:
            share = force / len(target.nodes)
            for i in range(3):
                np.add.at(f, 3 * target.nodes + i, share[i])
        return f
    if not len(target.quads):
        raise CadError(
            "E_PARAM_TYPE",
            f"pressure on {target.ref!r} needs faces, not points or edges",
            "select faces for pressure_mpa",
            param="loads",
        )
    p = float(load.pressure_mpa or 0.0)
    qf = -p * v * v * quads.normal[target.quads] / 4.0  # (n_q, 3) per corner
    nodes = quads.nodes[target.quads]
    for c in range(4):
        for i in range(3):
            np.add.at(f, 3 * nodes[:, c] + i, qf[:, i])
    return f


ResolveFn = Callable[[str], Any]
