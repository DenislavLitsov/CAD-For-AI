"""Mesh kernel (section 4.10.3): labelled watertight manifold3d meshes, float64 (Mesh64) in memory.

Every triangle carries a uint32 label in face_id (0 = unnamed) mapped to names by the model's NameTable; labels
survive booleans, transforms, decompose, simplify, refine, warp_batch and mirror. split_by_plane / trim_by_plane cut
faces (label 0) are relabelled "<feature>.cut"; hull and minkowski_sum drop labels (relabelled "<feature>.surface"
with W_NAMES_RESET); colliding label ids of a second operand are remapped before a boolean; as_original() is never
called (it clears face_id). kernel.trace is told which label became which. UV and colour ride as extra vertex
properties (num_prop > 3). manifold3d is imported at module level (it costs < 0.01 s after numpy).

Property channels: `props` names the extra vertex properties after xyz, in groups: ("u", "v") texture coordinates,
("r", "g", "b", "a") colour, ("nx", "ny", "nz") normals; other names are kept as single channels. Surfaces carry
the same data as `attrs` "uv", "color", "normal" (per vertex or per triangle corner).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Vec3
from cad_for_ai.kernel import fitting, guards
from cad_for_ai.kernel.model import FaceProps, Model, read_npz, register_model_kind, write_npz
from cad_for_ai.kernel.names import Name, NameTable, edge_name, piece_base, sort_names
from cad_for_ai.kernel.trace import note, note_move, relabelled, rows

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.kernel.surface import SurfaceModel

__all__ = ["FACET_DEG", "FIT_TOL_MM", "PROP_GROUPS", "Material", "MeshModel", "RayHits", "number_pieces"]

# Property channel groups (names of the extra vertex properties) and their surface attribute keys.
PROP_GROUPS: dict[str, tuple[str, ...]] = {
    "uv": ("u", "v"),
    "color": ("r", "g", "b", "a"),
    "normal": ("nx", "ny", "nz"),
}
# Mesh face types come from primitive fits with fit_rms_mm <= 2 x tess_tol_mm (default tess_tol_mm 0.01).
FIT_TOL_MM = 0.02
# ... and from facets that follow the fitted surface: each facet's normal within this angle of the surface normal at
# each of its corners (a regular n-gon prism has n / 2 x this; a 12-gon is a cylinder, an 8-gon is not).
FACET_DEG = 20.0
_WORD_RE = re.compile(r"[a-z][a-z0-9_]*")
_AXIS_EPS = 1e-9
INVALID_FIX = "read it as a surface and run mesh.repair (io.read does this automatically)"


@dataclass(frozen=True)
class RayHits:
    """Ray-cast results, one row per hit: ray index, distance in mm, hit point, surface normal and label."""

    ray: np.ndarray
    distance_mm: np.ndarray
    at_mm: np.ndarray
    normal: np.ndarray
    label: np.ndarray


@dataclass(frozen=True)
class Material:
    """A surface material (assets): base colour RGBA, optional texture (object-store hash), PBR factors."""

    name: str
    base_color: tuple[float, float, float, float] = (0.8, 0.8, 0.8, 1.0)
    texture: str | None = None  # object-store hash of the image file
    metallic: float = 0.0
    roughness: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe form."""
        return {
            "name": self.name,
            "base_color": [float(c) for c in self.base_color],
            "texture": self.texture,
            "metallic": float(self.metallic),
            "roughness": float(self.roughness),
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Material:
        """Inverse of to_dict."""
        c = d.get("base_color") or (0.8, 0.8, 0.8, 1.0)
        return cls(
            name=str(d["name"]),
            base_color=(float(c[0]), float(c[1]), float(c[2]), float(c[3]) if len(c) > 3 else 1.0),
            texture=d.get("texture"),
            metallic=float(d.get("metallic", 0.0)),
            roughness=float(d.get("roughness", 1.0)),
        )


# --- Mesh64 helpers -------------------------------------------------------------------------------------------------


def _u64(a: Any) -> np.ndarray:
    return np.ascontiguousarray(np.asarray(a, dtype=np.uint64).reshape(-1))


def _build(
    vert_properties: np.ndarray,
    tri_verts: np.ndarray,
    face_id: np.ndarray | None,
    merge_from: np.ndarray | None = None,
    merge_to: np.ndarray | None = None,
    *,
    weld: float | None = None,
    what: str = "mesh",
) -> manifold3d.Manifold:
    """A Manifold from property vertices, triangles and labels; not an oriented closed 2-manifold -> E_MODEL_INVALID.
    weld: joins the corners along open edges that are this close (0: at the same place). Bodies that share corners then stay
    bodies of their own (kernel.weld)."""
    vp = np.ascontiguousarray(np.asarray(vert_properties, dtype=np.float64))
    tv = np.ascontiguousarray(np.asarray(tri_verts, dtype=np.uint64).reshape(-1, 3))
    kw: dict[str, Any] = {"vert_properties": vp, "tri_verts": tv}
    if face_id is not None:
        kw["face_id"] = _u64(face_id)
    if merge_from is not None and merge_to is not None and len(merge_from):
        kw["merge_from_vert"] = _u64(merge_from)
        kw["merge_to_vert"] = _u64(merge_to)
    try:
        mesh = manifold3d.Mesh64(**kw)
        if weld is not None:
            mesh = mesh.merge(float(weld))
            if _shares_edges(mesh):
                from cad_for_ai.kernel.weld import apart

                mesh = apart(mesh) or mesh
        m = manifold3d.Manifold(mesh)
    except manifold3d.ManifoldError as exc:
        raise CadError("E_MODEL_INVALID", f"the {what} is not a valid closed manifold ({exc})", INVALID_FIX) from exc
    st = m.status()
    if st != manifold3d.Error.NoError:
        raise CadError("E_MODEL_INVALID", f"the {what} is not valid ({getattr(st, 'name', st)})", INVALID_FIX)
    return m


def _shares_edges(mesh: Any) -> bool:
    """Whether more than two triangles of a Mesh64 use an edge: one of its directions is there twice then."""
    corners = _canonical_merge(mesh)[np.asarray(mesh.tri_verts, dtype=np.int64)]
    sides = np.sort(corners.reshape(-1) * len(mesh.vert_properties) + np.roll(corners, -1, axis=1).reshape(-1))
    return bool((sides[1:] == sides[:-1]).any())


def _rebuild(m: manifold3d.Manifold, face_id: np.ndarray) -> manifold3d.Manifold:
    """The same manifold with new per-triangle labels (in to_mesh64 triangle order)."""
    mm = m.to_mesh64()
    return _build(mm.vert_properties, mm.tri_verts, face_id, mm.merge_from_vert, mm.merge_to_vert)


def _face_ids(mm: Any) -> np.ndarray:
    fid = np.asarray(mm.face_id)
    n = len(mm.tri_verts)
    if len(fid) != n:
        return np.zeros(n, dtype=np.uint32)
    return fid.astype(np.uint32)


def _map_labels(labels: np.ndarray, mapping: dict[int, int]) -> np.ndarray:
    if not mapping or len(labels) == 0:
        return labels.astype(np.uint32)
    u, inv = np.unique(labels, return_inverse=True)
    mapped = np.array([mapping.get(int(x), int(x)) for x in u], dtype=np.uint32)
    return mapped[inv.reshape(-1)]


def _canonical_merge(mm: Any) -> np.ndarray:
    """Merge vector map (property vertex -> canonical vertex), chains resolved."""
    n = len(mm.vert_properties)
    remap = np.arange(n, dtype=np.int64)
    mf = np.asarray(mm.merge_from_vert, dtype=np.int64)
    mt = np.asarray(mm.merge_to_vert, dtype=np.int64)
    if len(mf):
        remap[mf] = mt
        for _ in range(4):
            nxt = remap[remap]
            if np.array_equal(nxt, remap):
                break
            remap = nxt
    return remap


def _min_rotation(t: np.ndarray) -> np.ndarray:
    """Each triangle (row of vertex ids) turned to its lexicographically smallest cyclic rotation (orientation kept)."""
    best = np.array(t, dtype=np.int64, copy=True)
    for cand in (t[:, [1, 2, 0]], t[:, [2, 0, 1]]):
        smaller = (cand[:, 0] < best[:, 0]) | (
            (cand[:, 0] == best[:, 0])
            & ((cand[:, 1] < best[:, 1]) | ((cand[:, 1] == best[:, 1]) & (cand[:, 2] < best[:, 2])))
        )
        best[smaller] = cand[smaller]
    return best


def _stored_form(mm: Any) -> dict[str, np.ndarray]:
    """The arrays save() writes, independent of manifold3d's internal vertex and triangle order (which a rebuild, a
    load or another process changes, e.g. after a rotation): property vertices sorted by (x, y, z, properties)
    (stable, so only coincident vertices with equal properties keep their incoming order), triangles re-indexed, each
    turned to start at its smallest vertex and sorted, with their labels; merge vectors map every vertex of a merged
    group to the group's smallest index."""
    props = np.asarray(mm.vert_properties, dtype=np.float64)
    props = (props if props.ndim == 2 else props.reshape(-1, 3)) + 0.0  # -0.0 -> 0.0
    tris = np.asarray(mm.tri_verts, dtype=np.int64).reshape(-1, 3)
    labels = _face_ids(mm)
    n = len(props)
    order = np.lexsort(props.T[::-1]) if n else np.zeros(0, dtype=np.int64)
    rank = np.empty(n, dtype=np.int64)
    rank[order] = np.arange(n)
    stored_tris = _min_rotation(rank[tris])
    t_order = np.lexsort((stored_tris[:, 2], stored_tris[:, 1], stored_tris[:, 0]))
    root = _canonical_merge(mm)
    smallest = np.full(n, n, dtype=np.int64)
    np.minimum.at(smallest, root, rank)
    target = smallest[root[order]]  # per stored vertex: the smallest stored index of its merged group
    merged = np.flatnonzero(target != np.arange(n))
    return {
        "verts": np.ascontiguousarray(props[order]),
        "tris": np.ascontiguousarray(stored_tris[t_order].astype(np.uint32)),
        "labels": np.ascontiguousarray(labels[t_order]),
        "merge_from": merged.astype(np.uint32),
        "merge_to": target[merged].astype(np.uint32),
    }


def _hashed_form(stored: dict[str, np.ndarray]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """What version_hash() hashes: the stored form with coincident equal property vertices collapsed into one, so it
    depends only on the triangles' corner coordinates, properties and labels, never on the order or on how
    coincident vertices are shared (the stored vertices are sorted, so equal rows are neighbours)."""
    verts = stored["verts"]
    first = np.ones(len(verts), dtype=bool)
    if len(verts) > 1:
        first[1:] = np.any(verts[1:] != verts[:-1], axis=1)
    uid = np.cumsum(first) - 1
    soup = _min_rotation(uid[stored["tris"].astype(np.int64)])
    labels = stored["labels"]
    order = np.lexsort((labels, soup[:, 2], soup[:, 1], soup[:, 0]))
    return np.ascontiguousarray(verts[first]), np.ascontiguousarray(soup[order].astype(np.uint32)), labels[order]


def _check_word(value: str, what: str) -> str:
    if not isinstance(value, str) or not _WORD_RE.fullmatch(value):
        raise CadError(
            "E_PARAM_TYPE",
            f"{what} {value!r} must match [a-z][a-z0-9_]*",
            f"use a lowercase {what} such as 'box1'",
            param=what,
        )
    return value


def _tri_geometry(verts: np.ndarray, tris: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(unit normals, areas, centroids) per triangle."""
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    cr = np.cross(b - a, c - a)
    norm = np.linalg.norm(cr, axis=1)
    safe = np.where(norm > 0, norm, 1.0)
    return cr / safe[:, None], 0.5 * norm, (a + b + c) / 3.0


def number_pieces(
    names: NameTable, bases: Collection[str], mesh: Any, operands: Sequence[Collection[int]] = ()
) -> NameTable:
    """The names of the faces of `mesh` (a Mesh64) that got one base name from several operands: base~1, base~2, ...
    by area-weighted centroid (x, then y, then z, rounded to 1e-6 mm; section 2.6), the bare name for a single one.
    When what is left are all the faces of that name of one operand (`operands`: the labels of each), they keep the
    names they had there."""
    labels = _face_ids(mesh)
    held: dict[str, list[int]] = {}
    present = {int(x) for x in np.unique(labels)}
    for label, name in names.items():
        held.setdefault(piece_base(name), []).append(label)
    left = {base: [i for i in held.get(base, ()) if i in present] for base in bases}
    renumber = {
        base: ids
        for base, ids in left.items()
        if ids and not any(set(ids) == own.intersection(held[base]) for own in map(set, operands))
    }
    if not renumber:
        return names
    use = np.isin(labels, [i for ids in renumber.values() for i in ids])
    tris = np.asarray(mesh.tri_verts, dtype=np.int64)[use]
    _, area, cen = _tri_geometry(np.asarray(mesh.vert_properties, dtype=np.float64)[:, :3], tris)
    ids, inv = np.unique(labels[use], return_inverse=True)
    inv = inv.reshape(-1)
    weight = np.where(np.bincount(inv, weights=area)[inv] > 0, area, 1.0)  # a face without area: its triangles
    total = np.bincount(inv, weights=weight)
    centroids = np.column_stack([np.bincount(inv, weights=weight * cen[:, k]) / total for k in range(3)])
    at = {int(i): tuple(round(float(c), 6) + 0.0 for c in p) for i, p in zip(ids, centroids)}
    out = names.copy()
    for base, found in renumber.items():
        found.sort(key=lambda i: (at[i], i))
        for k, label in enumerate(found, start=1):
            out.add(base if len(found) == 1 else f"{base}~{k}", [label])
    return out


def _left(became: dict[int, int], names: NameTable) -> np.ndarray:
    """The rows of a kernel.trace step: old label -> new label of the faces that are left (named in `names`)."""
    left = {i for i, _ in names.items()}
    return rows((old, new) for old, new in became.items() if old and new in left)


def _merge_materials(
    mats: list[Material], names: NameTable, other_mats: Sequence[Material], other_names: NameTable
) -> NameTable:
    """Append the other operand's materials (deduplicated) and return its name table with remapped indices."""
    out = other_names.copy()
    for label, idx in other_names.materials().items():
        if idx >= len(other_mats):
            continue
        mat = other_mats[idx]
        if mat in mats:
            new = mats.index(mat)
        else:
            mats.append(mat)
            new = len(mats) - 1
        out.set_material([label], new)
    return out


def _group_props(props: Sequence[str]) -> list[tuple[str, list[int]]]:
    """Split property channel names into (attr key, column indices) groups."""
    out: list[tuple[str, list[int]]] = []
    i = 0
    props = list(props)
    while i < len(props):
        for key, group in PROP_GROUPS.items():
            if tuple(props[i : i + len(group)]) == group:
                out.append((key, list(range(i, i + len(group)))))
                i += len(group)
                break
        else:
            out.append((props[i], [i]))
            i += 1
    return out


# --- the model -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, eq=False, kw_only=True)
class MeshModel(Model):
    """A labelled watertight manifold3d.Manifold with optional UV/colour channels and a material per label."""

    kind = "mesh"
    manifold: manifold3d.Manifold  # every triangle's face_id is a label id of self.names (0 = unnamed)
    props: tuple[str, ...] = ()  # names of extra vertex property channels after xyz: ("u","v") or ("r","g","b","a")
    materials: tuple[Material, ...] = ()  # indexed by NameTable.material(label)
    _cache: dict[str, Any] = field(default_factory=dict, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        super().__post_init__()
        if not isinstance(self.manifold, manifold3d.Manifold):
            raise TypeError(f"MeshModel.manifold must be a manifold3d.Manifold, not {type(self.manifold).__name__}")
        object.__setattr__(self, "props", tuple(str(p) for p in self.props))
        object.__setattr__(self, "materials", tuple(self.materials))
        n_prop = self.manifold.num_prop()
        if not self.props and n_prop:
            object.__setattr__(self, "props", tuple(f"p{i}" for i in range(n_prop)))
        elif len(self.props) != n_prop:
            raise ValueError(f"props names {len(self.props)} channels, the manifold has {n_prop}")
        object.__setattr__(self, "_cache", {})

    # --- construction ------------------------------------------------------------------------------------------

    @classmethod
    def from_manifold(
        cls,
        m: manifold3d.Manifold,
        *,
        feature: str,
        role: str = "surface",
        names: NameTable | None = None,
        roles_by_normal: bool = False,
        props: Sequence[str] = (),
    ) -> MeshModel:
        """Wrap a Manifold: stamps unlabelled triangles "<feature>.<role>" (labels 0 or unknown to `names`);
        roles_by_normal -> top/bottom (normals +z/-z), side[+x] side[-x] side[+y] side[-y] when every other
        triangle is axis-aligned (boxes), else `role` for the rest (cylinder walls, spheres); validated by
        kernel.guards (status and emptiness)."""
        _check_word(feature, "feature")
        _check_word(role, "role")
        if not isinstance(m, manifold3d.Manifold):
            raise TypeError("from_manifold needs a manifold3d.Manifold")
        m = guards.checked(m, op=f"{feature}: mesh", sliver_mm3=0.0)
        table = names.copy() if names is not None else NameTable()
        mm = m.to_mesh64()
        labels = _face_ids(mm)
        unknown = [int(x) for x in np.unique(labels) if x == 0 or table.name(int(x)) is None]
        stamp = np.isin(labels, unknown)
        if stamp.any():
            text_roles = np.full(len(labels), f"{feature}.{role}", dtype=object)
            if roles_by_normal:
                remap = _canonical_merge(mm)
                verts = np.asarray(mm.vert_properties, dtype=np.float64)[:, :3]
                tris = remap[np.asarray(mm.tri_verts, dtype=np.int64)]
                normals, _, _ = _tri_geometry(verts, tris)
                text_roles[stamp] = _roles_by_normal(normals[stamp], feature, role)
            new_labels = labels.copy()
            for text in sort_names(set(text_roles[stamp].tolist())):
                same = [i for i in table.ids(text) if table.name(i) == text]
                label = same[0] if same else table.next_label()
                table.add(text, [label])
                new_labels[stamp & (text_roles == text)] = label
            m = _build(mm.vert_properties, mm.tri_verts, new_labels, mm.merge_from_vert, mm.merge_to_vert)
            labels = new_labels
        present = {int(x) for x in np.unique(labels)} - {0}
        return cls(manifold=m, names=table.subset(present), props=tuple(props))

    @classmethod
    def from_arrays(
        cls,
        verts: np.ndarray,
        tris: np.ndarray,
        labels: np.ndarray | None = None,
        names: NameTable | None = None,
        *,
        feature: str = "import",
        weld_mm: float | None = None,
        props: np.ndarray | None = None,
        prop_names: Sequence[str] = (),
    ) -> MeshModel:
        """Build from float64 arrays; Mesh64(...).merge() welds (vertices within weld_mm, or the kernel's baseline
        tolerance, along open edges). Not a valid closed manifold -> E_MODEL_INVALID (fix: read it as a surface and
        run mesh.repair; readers do this automatically). Labels unknown to `names` are named "<feature>.f<label>"."""
        _check_word(feature, "feature")
        v = np.asarray(verts, dtype=np.float64).reshape(-1, 3)
        t = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
        if len(t) == 0:
            raise CadError("E_GEOM_EMPTY", "the mesh has no triangles", "pass at least four triangles")
        if t.min() < 0 or t.max() >= len(v):
            raise CadError("E_MODEL_INVALID", "triangle vertex index out of range", INVALID_FIX)
        if not np.isfinite(v).all():
            raise CadError("E_MODEL_INVALID", "non-finite vertex coordinates", INVALID_FIX)
        lab = np.zeros(len(t), dtype=np.uint32) if labels is None else np.asarray(labels).astype(np.uint32)
        if len(lab) != len(t):
            raise ValueError(f"{len(lab)} labels for {len(t)} triangles")
        vp = v
        pnames: tuple[str, ...] = ()
        if props is not None:
            pa = np.asarray(props, dtype=np.float64).reshape(len(v), -1)
            if pa.shape[1]:
                vp = np.hstack([v, pa])
                pnames = tuple(prop_names) if prop_names else tuple(f"p{i}" for i in range(pa.shape[1]))
                if len(pnames) != pa.shape[1]:
                    raise ValueError(f"{len(pnames)} prop_names for {pa.shape[1]} property columns")
        table = names.copy() if names is not None else NameTable()
        for x in np.unique(lab):
            if x and table.name(int(x)) is None:
                table.add(f"{feature}.f{int(x)}", [int(x)])
        m = _build(vp, t, lab, weld=0.0 if weld_mm is None else float(weld_mm))
        if m.is_empty():
            raise CadError("E_GEOM_EMPTY", "the mesh is empty after welding", INVALID_FIX)
        if m.volume() < 0:
            raise CadError("E_MODEL_INVALID", "the mesh is inside out (negative volume)", INVALID_FIX)
        present = {int(x) for x in np.unique(lab)} - {0}
        return cls(manifold=m, names=table.subset(present), props=pnames)

    def evolve(self, **changes: Any) -> MeshModel:
        """A copy sharing the geometry (and its cached arrays when the manifold is unchanged)."""
        out = super().evolve(**changes)
        if "manifold" not in changes:
            keep = ("mesh64", "arrays", "label_groups", "canonical", "bodies")
            keep += () if "names" in changes else ("edge_names",)
            for key in keep:
                if key in self._cache:
                    out._cache[key] = self._cache[key]  # type: ignore[attr-defined]
        return out  # type: ignore[return-value]

    # --- arrays ----------------------------------------------------------------------------------------------------

    def _mesh64(self) -> Any:
        mm = self._cache.get("mesh64")
        if mm is None:
            mm = self.manifold.to_mesh64()
            self._cache["mesh64"] = mm
        return mm

    def arrays(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(verts float64 (n,3), tris uint32 (m,3), labels uint32 (m,)): vertices welded by position (property
        seams merged), unused vertices dropped."""
        got = self._cache.get("arrays")
        if got is None:
            mm = self._mesh64()
            remap = _canonical_merge(mm)
            t = remap[np.asarray(mm.tri_verts, dtype=np.int64)]
            used = np.unique(t)
            inv = np.full(len(remap), -1, dtype=np.int64)
            inv[used] = np.arange(len(used))
            verts = np.ascontiguousarray(np.asarray(mm.vert_properties, dtype=np.float64)[used, :3])
            tris = np.ascontiguousarray(inv[t].astype(np.uint32))
            got = (verts, tris, _face_ids(mm))
            for a in got:
                a.setflags(write=False)
            self._cache["arrays"] = got
        return got

    def prop_arrays(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(property vertices float64 (n, 3 + len(props)), tris uint32 (m,3), labels uint32 (m,)): unwelded at
        property seams (what writers with UVs and colours need)."""
        mm = self._mesh64()
        return (
            np.asarray(mm.vert_properties, dtype=np.float64),
            np.asarray(mm.tri_verts, dtype=np.uint32),
            _face_ids(mm),
        )

    def volume_mm3(self) -> float:
        """Enclosed volume."""
        return float(self.manifold.volume())

    def area_mm2(self) -> float:
        """Surface area."""
        return float(self.manifold.surface_area())

    def bodies(self) -> int:
        """Number of disconnected bodies."""
        return len(self.body_manifolds())

    def genus(self) -> int:
        """Topological genus."""
        return int(self.manifold.genus())

    def tris(self) -> int:
        """Number of triangles."""
        return int(self.manifold.num_tri())

    # --- derived models --------------------------------------------------------------------------------------------

    def _derived(
        self, m: manifold3d.Manifold, names: NameTable | None = None, *, mesh: Any = None, **changes: Any
    ) -> MeshModel:
        """A result of a geometry op: same props, materials, tags, intents and meta unless changed, names pruned to
        the labels present, no provenance (the runtime records how the new version was made). mesh: m.to_mesh64()
        when the caller has it."""
        table = self.names if names is None else names
        labels = _face_ids(m.to_mesh64() if mesh is None else mesh)
        present = {int(x) for x in np.unique(labels)} - {0}
        out = MeshModel(
            manifold=m,
            names=table.subset(present),
            props=changes.pop("props", self.props),
            materials=changes.pop("materials", self.materials),
            tags=changes.pop("tags", self.tags),
            intents=changes.pop("intents", self.intents),
            provenance=changes.pop("provenance", None),
            meta=changes.pop("meta", self.meta),
        )
        note(out, (self, rows((i, i) for i in present)))
        return out

    def relabel(self, labels: np.ndarray, names: NameTable) -> MeshModel:
        """A copy whose triangles (in arrays() order) carry `labels` named by `names` (segmentation, sidecars)."""
        lab = np.asarray(labels).astype(np.uint32).reshape(-1)
        if len(lab) != self.tris():
            raise ValueError(f"{len(lab)} labels for {self.tris()} triangles")
        missing = sorted({int(x) for x in np.unique(lab)} - {0} - {i for i, _ in names.items()})
        if missing:
            raise ValueError(f"labels {missing[:5]} have no name")
        m = _rebuild(self.manifold, lab)
        present = {int(x) for x in np.unique(lab)} - {0}
        out = self.evolve(manifold=m, names=names.subset(present), provenance=None)
        note(out, (self, relabelled(self.arrays()[2], lab)))
        return out

    def boolean(
        self,
        others: MeshModel | Sequence[MeshModel],
        op: Literal["union", "cut", "intersect"],
        *,
        feature: str,
        expect_bodies: int | None = None,
        ctx: Ctx | None = None,
    ) -> MeshModel:
        """Boolean with labels merged (colliding ids remapped) and guards applied (kernel.guards.checked). A name
        present in two operands names different faces (two primitive1.top), so each operand keeps its own label:
        when faces of both survive, they become pieces name~1, name~2, ... by position (number_pieces; 2.6: the bare
        name selects every piece), else a single survivor has the bare name. cut subtracts every other operand from
        this one. The result has this model's props (channels missing in an operand are zero) and no tags, intents or
        meta (kernel.carry restores them)."""
        _check_word(feature, "feature")
        ops = {
            "union": manifold3d.OpType.Add,
            "cut": manifold3d.OpType.Subtract,
            "intersect": manifold3d.OpType.Intersect,
        }
        if op not in ops:
            raise CadError(
                "E_PARAM_RANGE",
                f"unknown boolean op {op!r}",
                "use union, cut or intersect",
                param="op",
                allowed=list(ops),
            )
        rest = [others] if isinstance(others, MeshModel) else list(others)
        if not rest:
            raise CadError("E_PARAM_MISSING", "a boolean needs a second operand", "pass at least one other model")
        names = self.names.copy()
        names.turn = None  # the result is numbered as it stands
        collided: set[str] = set()  # base names that several operands hold (numbered as pieces in the result)
        mats = list(self.materials)
        props = self.props
        own = self.arrays()[2]
        became = [(self, {int(x): int(x) for x in np.unique(own)})]  # each operand's labels in the result
        stray = {int(x): 0 for x in np.unique(own) if x and names.name(int(x)) is None}
        manifolds = [_rebuild(self.manifold, _map_labels(own, stray)) if stray else self.manifold]
        for other in rest:
            if not isinstance(other, MeshModel):
                raise TypeError("boolean operands must be MeshModels")
            if other.props and props and other.props != props:
                raise CadError(
                    "E_MODEL_INVALID",
                    f"property channels differ: {list(props)} and {list(other.props)}",
                    "drop the attributes of one operand (mesh.repair) or give both the same channels",
                )
            props = props or other.props
            onames = _merge_materials(mats, names, other.materials, other.names)
            olabels = other.arrays()[2]
            mapping: dict[int, int] = {}
            for x in np.unique(olabels):
                if x and onames.name(int(x)) is None:
                    mapping[int(x)] = 0  # a label without a name stays unnamed
            held = {piece_base(text) for _, text in names.items()}
            for label, text in onames.items():
                mat = onames.material(label)
                if piece_base(text) in held:
                    collided.add(piece_base(text))  # another operand has faces of this name: kept apart
                new = label if names.name(label) is None else names.next_label()
                names.add(text, [new], material=mat)
                if new != label:
                    mapping[label] = new
            became.append((other, {int(x): mapping.get(int(x), int(x)) for x in np.unique(olabels)}))
            om = other.manifold
            if mapping:
                om = _rebuild(om, _map_labels(olabels, mapping))
            manifolds.append(om)
        try:
            result = manifold3d.Manifold.batch_boolean(manifolds, ops[op])
        except manifold3d.ManifoldError as exc:
            raise CadError("E_GEOM_OP_FAILED", f"{feature}: boolean {op} failed ({exc})", "check the operands") from exc
        result = guards.checked(result, op=f"{feature}: boolean {op}", expect_bodies=expect_bodies, ctx=ctx)
        n_prop = result.num_prop()
        props = tuple(props[:n_prop]) + tuple(f"p{i}" for i in range(len(props), n_prop))
        mesh = result.to_mesh64()
        if collided:
            names = number_pieces(names, collided, mesh, [faces.values() for _, faces in became])
        out = self._derived(result, names, mesh=mesh, props=props, materials=tuple(mats), tags={}, intents=(), meta={})
        note(out, *((operand, _left(faces, out.names)) for operand, faces in became))
        return out

    def transform(self, m4: np.ndarray) -> MeshModel:
        """Apply a 4x4 affine transform (a mirror flips the triangles so the result stays outward); labels, props,
        tags, intents and meta kept; no provenance (a new version)."""
        a = np.asarray(m4, dtype=np.float64)
        if a.shape == (4, 4):
            a = a[:3, :]
        if a.shape != (3, 4) or not np.isfinite(a).all():
            raise CadError("E_PARAM_TYPE", "the transform must be a finite 4x4 (or 3x4) matrix", "pass a 4x4 matrix")
        if abs(np.linalg.det(a[:, :3])) <= 1e-12 * float(np.linalg.norm(a[:, :3])) ** 3:
            raise CadError("E_GEOM_OP_FAILED", "the transform is singular", "use a non-zero scale")
        m = self.manifold.transform(np.ascontiguousarray(a))
        out = self.evolve(manifold=m, names=self.names.turned(a[:, :3].tolist()), provenance=None)
        note_move(out, self, np.vstack([a, [0.0, 0.0, 0.0, 1.0]]))
        return out  # type: ignore[return-value]

    def translate(self, offset_mm: Vec3) -> MeshModel:
        """Move by an offset; labels, tags, intents and meta kept; no provenance (a new version)."""
        moved = self.manifold.translate(tuple(float(c) for c in offset_mm))
        out = self.evolve(manifold=moved, provenance=None)
        m4 = np.eye(4)
        m4[:3, 3] = offset_mm
        note_move(out, self, m4)
        return out  # type: ignore[return-value]

    def body_manifolds(self) -> list[manifold3d.Manifold]:
        """The bodies (connected components) in the model's one body order: by bbox min corner (x, then y, then z),
        then max corner, then volume. Body ids everywhere (kernel.select bodies, voxelize regions, decompose) index
        this order."""
        got = self._cache.get("bodies")
        if got is None:
            parts = self.manifold.decompose()
            parts.sort(key=lambda p: (*(round(c, 6) + 0.0 for c in p.bounding_box()), round(p.volume(), 6) + 0.0))
            got = parts
            self._cache["bodies"] = got
        return list(got)

    def decompose(self) -> list[MeshModel]:
        """The bodies as separate models (names pruned per body), in the order of body_manifolds() (bbox min corner,
        x, then y, then z)."""
        return [self._derived(p) for p in self.body_manifolds()]

    def simplify(self, tol_mm: float) -> MeshModel:
        """Manifold.simplify(tol_mm): labels and property channels kept."""
        return self._derived(guards.checked(self.manifold.simplify(float(tol_mm)), op="simplify", sliver_mm3=0.0))

    def refine(self, n: int, *, linear: bool = False) -> MeshModel:
        """Split every edge into n pieces (Manifold.refine): labels and property channels kept."""
        base = self.manifold
        if linear:
            mm = self._mesh64()
            if len(mm.halfedge_tangent):
                # Refining a smooth manifold normally moves the new vertices to
                # a curved interpolant. Refining a supplied tessellation must not.
                base = _build(mm.vert_properties, mm.tri_verts, _face_ids(mm), mm.merge_from_vert, mm.merge_to_vert)
        return self._derived(base.refine(int(n)))

    def refine_to_length(self, edge_mm: float) -> MeshModel:
        """Refine until no edge is longer than edge_mm (Manifold.refine_to_length)."""
        return self._derived(self.manifold.refine_to_length(float(edge_mm)))

    def warp(self, fn: Callable[[np.ndarray], np.ndarray]) -> MeshModel:
        """Move every vertex: fn maps an (n, 3) float64 array of positions to new positions (Manifold.warp_batch);
        labels kept; the result is validated."""

        def batch(p: np.ndarray) -> np.ndarray:
            return np.ascontiguousarray(np.asarray(fn(np.asarray(p, dtype=np.float64)), dtype=np.float64))

        m = self.manifold.warp_batch(batch)
        return self._derived(guards.checked(m, op="warp", sliver_mm3=0.0))

    def split_plane(self, normal: Vec3, offset_mm: float, *, feature: str) -> tuple[MeshModel, MeshModel]:
        """(above, below) the plane normal . x = offset_mm (above = on the normal's side); cut faces named
        "<feature>.cut" (a piece ~k of it when the model has such a face already). A side with nothing on it raises
        E_GEOM_EMPTY. Tags and intents are not copied (carry finds them per side); meta is kept."""
        _check_word(feature, "feature")
        n = np.asarray(normal, dtype=np.float64)
        if n.shape != (3,) or not np.isfinite(n).all() or np.linalg.norm(n) == 0:
            raise CadError("E_PARAM_TYPE", "the plane normal must be a non-zero finite vector", "pass [nx, ny, nz]")
        n = n / np.linalg.norm(n)
        base = self.manifold
        names = self.names.copy()
        names.turn = None  # the sides are numbered as they stand
        labels = _face_ids(self._mesh64())
        temp = 0
        if (labels == 0).any():  # keep old unnamed triangles apart from the new cut faces
            temp = names.next_label() + 1
            base = _rebuild(base, np.where(labels == 0, temp, labels).astype(np.uint32))
        above, below = base.split_by_plane(tuple(float(c) for c in n), float(offset_mm))
        cut_text = f"{feature}.cut"
        again = bool(names.ids(cut_text))
        cut_label = names.next_label()
        names.add(cut_text, [cut_label])
        own = {int(x): int(x) for x in np.unique(labels)}
        out = []
        for side, part in (("above", above), ("below", below)):
            if part.is_empty():
                raise CadError(
                    "E_GEOM_EMPTY",
                    f"{feature}: nothing lies {side} the plane",
                    "move the plane (offset_mm) so that it cuts the model",
                )
            lab = _face_ids(part.to_mesh64())
            lab = np.where(lab == 0, cut_label, lab)
            if temp:
                lab = np.where(lab == temp, 0, lab)
            part = guards.checked(_rebuild(part, lab.astype(np.uint32)), op=f"{feature}: split {side}")
            mesh = part.to_mesh64()
            table = number_pieces(names, [cut_text], mesh, [own]) if again else names
            half = self._derived(part, table, mesh=mesh, tags={}, intents=())
            note(half, (self, _left(own, half.names)))
            out.append(half)
        return out[0], out[1]

    def hull(
        self,
        others: Sequence[MeshModel] = (),
        *,
        feature: str,
        points_mm: np.ndarray | None = None,
        ctx: Ctx | None = None,
    ) -> MeshModel:
        """Convex hull of this model, `others` and extra points (any number of them: manifold3d's hull of fewer than
        four points, or of coplanar points, is empty, so the points join the models' vertices in one hull_points);
        labels are dropped by the kernel, so the result is named "<feature>.surface" and W_NAMES_RESET is warned."""
        _check_word(feature, "feature")
        parts = [self.manifold, *(o.manifold for o in others)]
        if points_mm is not None and len(points_mm):
            extra = np.asarray(points_mm, dtype=np.float64).reshape(-1, 3)
            clouds = [np.asarray(m.to_mesh().vert_properties, dtype=np.float64)[:, :3] for m in parts]
            cloud = np.ascontiguousarray(np.vstack([*clouds, extra]))
            result = manifold3d.Manifold.hull_points(cloud)
        else:
            result = manifold3d.Manifold.batch_hull(parts)
        return self._reset(result, feature, "hull", ctx)

    def minkowski(self, other: MeshModel, *, feature: str, ctx: Ctx | None = None) -> MeshModel:
        """Minkowski sum: labels are dropped by the kernel, so the result is named "<feature>.surface" and
        W_NAMES_RESET is warned."""
        _check_word(feature, "feature")
        first, second = self.body_manifolds(), other.body_manifolds()
        count = len(first) * len(second)
        if count <= 1 or any(body.volume() <= 0 for body in (*first, *second)):
            # Keep oriented voids in a single solid. Convexifying the shells
            # separately would fill enclosed cavities.
            result = self.manifold.minkowski_sum(other.manifold)
        else:
            # A sum distributes over a union. Each positive component can use
            # its own convex path. Merge in a balanced tree so working sets
            # have logarithmically many intermediate results.
            levels: list[manifold3d.Manifold | None] = []
            done = 0
            for a in first:
                for b in second:
                    if ctx is not None:
                        if done % max(1, count // 50) == 0:
                            ctx.progress(done / count, f"body pairs {done}/{count}")
                        else:
                            ctx.check_cancel()
                    part = a.minkowski_sum(b)
                    level = 0
                    while level < len(levels) and (earlier := levels[level]) is not None:
                        part = earlier + part
                        levels[level] = None
                        level += 1
                    # Force evaluation before retaining a combined result.
                    part.num_tri()
                    if level == len(levels):
                        levels.append(part)
                    else:
                        levels[level] = part
                    done += 1
            result = manifold3d.Manifold.batch_boolean([p for p in levels if p is not None], manifold3d.OpType.Add)
        if ctx is not None:
            ctx.check_cancel()
        return self._reset(result, feature, "minkowski", ctx)

    def _reset(self, m: manifold3d.Manifold, feature: str, what: str, ctx: Ctx | None) -> MeshModel:
        m = guards.checked(m, op=f"{feature}: {what}", ctx=ctx)
        out = MeshModel.from_manifold(m, feature=feature, role="surface")
        if len(self.names):
            guards.warn(
                "W_NAMES_RESET",
                f"{feature}: {what} drops entity names; the result is {feature}.surface",
                ctx=ctx,
                feature=feature,
            )
        return out

    # --- queries ---------------------------------------------------------------------------------------------------

    def section(self, z_mm: float) -> manifold3d.CrossSection:
        """The exact planar section at z (Manifold.slice)."""
        return self.manifold.slice(float(z_mm))

    def ray_hits(self, origins: np.ndarray, dirs: np.ndarray, max_mm: float) -> RayHits:
        """Loops Manifold.ray_cast (about 7 us per ray); RayHit.distance is a 0..1 segment fraction -> mm here only.
        Directions are normalised; one row per hit, in ray order, then by distance."""
        o = np.asarray(origins, dtype=np.float64).reshape(-1, 3)
        d = np.asarray(dirs, dtype=np.float64).reshape(-1, 3)
        if len(d) == 1 and len(o) > 1:
            d = np.repeat(d, len(o), axis=0)
        if len(o) != len(d):
            raise ValueError(f"{len(o)} origins for {len(d)} directions")
        norms = np.linalg.norm(d, axis=1)
        if (norms == 0).any():
            raise CadError("E_PARAM_RANGE", "ray directions must be non-zero", "pass unit vectors")
        d = d / norms[:, None]
        max_mm = float(max_mm)
        rows: list[tuple[int, float, Any, Any, int]] = []
        cast = self.manifold.ray_cast
        for i in range(len(o)):
            start = o[i]
            end = start + d[i] * max_mm
            for h in cast(tuple(start), tuple(end)):
                rows.append((i, h.distance * max_mm, h.position, h.normal, h.face_id))
        if not rows:
            z3 = np.zeros((0, 3))
            return RayHits(np.zeros(0, dtype=np.int64), np.zeros(0), z3, z3.copy(), np.zeros(0, dtype=np.uint32))
        return RayHits(
            ray=np.array([r[0] for r in rows], dtype=np.int64),
            distance_mm=np.array([r[1] for r in rows], dtype=np.float64),
            at_mm=np.array([r[2] for r in rows], dtype=np.float64).reshape(-1, 3),
            normal=np.array([r[3] for r in rows], dtype=np.float64).reshape(-1, 3),
            label=np.array([r[4] for r in rows], dtype=np.uint32),
        )

    def min_gap(self, other: MeshModel, search_mm: float) -> float:
        """Exact minimum distance to `other` (Manifold.min_gap), or search_mm when farther apart."""
        return float(self.manifold.min_gap(other.manifold, float(search_mm)))

    def winding(self, points: np.ndarray) -> np.ndarray:
        """Winding numbers of points; 0 = outside."""
        p = np.ascontiguousarray(np.asarray(points, dtype=np.float64).reshape(-1, 3))
        if len(p) == 0:
            return np.zeros(0, dtype=np.int64)
        return np.asarray(self.manifold.winding_number(p), dtype=np.int64)

    def label_groups(self) -> dict[int, np.ndarray]:
        """label -> triangle indices (in arrays() order)."""
        got = self._cache.get("label_groups")
        if got is None:
            _, _, labels = self.arrays()
            order = np.argsort(labels, kind="stable")
            cuts = np.flatnonzero(np.diff(labels[order])) + 1
            got = {int(labels[g[0]]): g for g in np.split(order, cuts) if len(g)}
            for g in got.values():
                g.setflags(write=False)
            self._cache["label_groups"] = got
        return dict(got)

    def face_props(self, label: int, *, tol_mm: float = FIT_TOL_MM) -> FaceProps:
        """Properties of a label group, its type from a primitive fit (kernel/fitting.py), tried in the order plane,
        cyl, cone, sphere: the first whose rms over the group's vertices is <= tol_mm (2 x tess_tol_mm) and whose
        facets follow it (every facet's normal within FACET_DEG of the fitted surface normal at each of its corners,
        all facets on one side), else other. Checking the facets keeps a cone, whose two rims lie on a sphere, from
        reading as a sphere, a one-label box (its corners lie on a cylinder) from reading as a cylinder and a
        tetrahedron from reading as a sphere. Area and centroid are those of the faceted surface; plane normals point
        outward; convex: True = boss, False = hole; cones report the radius at the centroid's height and the half
        angle; spheres report their centre as axis_point_mm; fit_rms_mm is the accepted fit's rms."""
        groups = self.label_groups()
        label = int(label)
        if label not in groups:
            raise CadError(
                "E_REF_NOT_FOUND",
                f"no triangles carry label {label}",
                "list the faces with model.faces",
            )
        verts, tris, _ = self.arrays()
        t = tris[groups[label]].astype(np.int64)
        normals, areas, cents = _tri_geometry(verts, t)
        area = float(areas.sum())
        centroid = (cents * areas[:, None]).sum(axis=0) / area if area > 0 else cents.mean(axis=0)
        fields = _fit_face(verts, t, normals, areas, centroid, float(tol_mm))
        return FaceProps(
            id=label,
            name=self.names.name(label),
            area_mm2=area,
            centroid_mm=_v3(centroid),
            **fields,
        )

    def edge_names(self) -> dict[str, np.ndarray]:
        """Edge name "a^b" -> boundary polyline (k, 3) between the label groups named a and b (2.6); a pair sharing
        several separate boundaries gets "a^b~~1", "a^b~~2", ... by edge_centre (NameTable.place).
        Closed boundaries repeat their first point at the end; unnamed triangles (label 0) bound no named edge."""
        got = self._cache.get("edge_names")
        if got is not None:
            return dict(got)
        verts, tris, labels = self.arrays()
        # name index per triangle: 0 = unnamed, labels sharing a name share an index
        ulab, inv = np.unique(labels, return_inverse=True)
        texts = [self.names.name(int(x)) for x in ulab]
        distinct = sort_names({t for t in texts if t})
        index = {t: k + 1 for k, t in enumerate(distinct)}
        name_of = np.array([index.get(t, 0) if t else 0 for t in texts], dtype=np.int64)[inv.reshape(-1)]
        e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]).astype(np.int64)
        owner = np.tile(np.arange(len(tris)), 3)
        key = np.sort(e, axis=1)
        order = np.lexsort((key[:, 1], key[:, 0]))
        key, owner = key[order], owner[order]
        first = np.flatnonzero(np.all(key[1:] == key[:-1], axis=1))
        na, nb = name_of[owner[first]], name_of[owner[first + 1]]
        keep = (na != 0) & (nb != 0) & (na != nb)
        first, lo, hi = first[keep], np.minimum(na, nb)[keep], np.maximum(na, nb)[keep]
        pairs: dict[str, list[tuple[int, int]]] = {}
        for a, b, i in zip(lo.tolist(), hi.tolist(), first.tolist()):
            text = edge_name([distinct[a - 1], distinct[b - 1]])
            pairs.setdefault(text, []).append((int(key[i, 0]), int(key[i, 1])))
        out: dict[str, np.ndarray] = {}
        for base in sort_names(pairs):
            chains = _chains(pairs[base])
            polys = [verts[c] for c in chains]
            if len(polys) == 1:
                out[base] = polys[0]
                continue
            mids = [edge_centre(p) for p in polys]
            ranked = sorted(range(len(polys)), key=lambda j: self.names.place(mids[j]))
            for k, j in enumerate(ranked, start=1):
                out[f"{base}~~{k}"] = polys[j]
        self._cache["edge_names"] = out
        return dict(out)

    def to_surface(self) -> SurfaceModel:
        """The same triangles as a SurfaceModel (lossless): welded vertices, labels, names, materials, tags,
        intents, provenance and meta; property channels become attrs per vertex, or per triangle corner where
        a vertex carries several values (UV seams)."""
        from cad_for_ai.kernel.surface import SurfaceModel

        verts, tris, labels = self.arrays()
        attrs: dict[str, np.ndarray] = {}
        if self.props:
            vp, ptris, _ = self.prop_arrays()
            corner = vp[ptris.reshape(-1).astype(np.int64), 3:]
            welded = tris.reshape(-1).astype(np.int64)
            per_vertex = np.zeros((len(verts), corner.shape[1]))
            per_vertex[welded] = corner
            uniform = bool(np.array_equal(per_vertex[welded], corner))
            for key, cols in _group_props(self.props):
                attrs[key] = np.ascontiguousarray((per_vertex if uniform else corner)[:, cols])
        out = SurfaceModel(
            verts=np.array(verts),
            tris=np.array(tris),
            labels=np.array(labels),
            attrs=attrs,
            materials=self.materials,
            names=self.names.copy(),
            tags=self.tags,
            intents=self.intents,
            provenance=self.provenance,
            meta=self.meta,
        )
        note(out, (self, None))
        return out

    # --- storage ---------------------------------------------------------------------------------------------------

    def _canonical(self) -> dict[str, np.ndarray]:
        """The stored arrays, independent of manifold3d's internal order (see _stored_form)."""
        got = self._cache.get("canonical")
        if got is None:
            got = _stored_form(self._mesh64())
            self._cache["canonical"] = got
        return got  # type: ignore[no-any-return]

    def version_hash(self) -> str:
        """sha256 over the canonical geometry (corner coordinates, property channels and labels of the triangles,
        whatever manifold3d's internal order) + names + tags + intents + meta: a rotated mesh keeps its hash through
        save/load and in another process."""
        got = self._cache.get("hash")
        if got is None:
            verts, tris, labels = _hashed_form(self._canonical())
            extra = {"props": list(self.props), "materials": [m.to_dict() for m in self.materials]}
            got = self.hash_with(verts, tris, labels, extra)
            self._cache["hash"] = got
        return got

    def bbox(self) -> tuple[Vec3, Vec3]:
        """(min corner, max corner) in mm."""
        b = self.manifold.bounding_box()
        return (float(b[0]), float(b[1]), float(b[2])), (float(b[3]), float(b[4]), float(b[5]))

    def save(self, stem: Path) -> list[Path]:
        """<stem>.npz (float64 verts and properties, uint32 tris and labels, merge vectors; in canonical order, so a
        saved, loaded and saved again mesh writes the same bytes) + <stem>.meta.json, atomic."""
        stem = Path(stem)
        npz = write_npz(stem.with_name(stem.name + ".npz"), self._canonical())
        meta = self.write_meta(stem, {"props": list(self.props), "materials": [m.to_dict() for m in self.materials]})
        return [npz, meta]

    @classmethod
    def load(cls, stem: Path) -> MeshModel:
        """Read a mesh written by save()."""
        stem = Path(stem)
        rec = cls.read_meta(stem)
        arr = read_npz(stem.with_name(stem.name + ".npz"))
        m = _build(arr["verts"], arr["tris"], arr["labels"], arr["merge_from"], arr["merge_to"], what="stored mesh")
        return cls(
            manifold=m,
            props=tuple(rec.get("props") or ()),
            materials=tuple(Material.from_dict(d) for d in rec.get("materials") or ()),
            **cls.base_fields(rec),
        )


def _v3(v: Any) -> Vec3:
    return (float(v[0]) + 0.0, float(v[1]) + 0.0, float(v[2]) + 0.0)


def _clean3(v: Any, eps: float = 1e-12) -> Vec3:
    """A 3-vector with components below eps written as 0 (fit noise such as 2e-26 on an exact axis)."""
    a, b, c = (0.0 if abs(float(x)) < eps else float(x) + 0.0 for x in v)
    return (a, b, c)


SurfaceNormal = Callable[[np.ndarray], tuple[np.ndarray, np.ndarray]]


def _facet_sign(normals: np.ndarray, check: np.ndarray, corners: Sequence[np.ndarray], fn: SurfaceNormal) -> int:
    """+1 when every checked facet's normal lies within FACET_DEG of the fitted surface normal fn(p) at each of its
    corners, -1 when every one lies within it of the opposite normal (a hole), 0 otherwise. fn returns (unit normals,
    valid mask) for points; invalid points (a cone's apex) are skipped."""
    cos_min = math.cos(math.radians(FACET_DEG))
    signs: set[float] = set()
    for pts in corners:
        sn, ok = fn(pts)
        use = check & ok
        if not use.any():
            continue
        c = np.einsum("ij,ij->i", normals[use], sn[use])
        if (np.abs(c) < cos_min).any():
            return 0
        signs.update(np.unique(np.sign(c)).tolist())
    return int(signs.pop()) if len(signs) == 1 else 0


def _constant_normal(normal: np.ndarray) -> SurfaceNormal:
    def fn(p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        return np.broadcast_to(normal, p.shape), np.ones(len(p), dtype=bool)

    return fn


def _radial_from_axis(point: np.ndarray, axis: np.ndarray, scale: float) -> SurfaceNormal:
    def fn(p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        rel = p - point
        rad = rel - np.outer(rel @ axis, axis)
        norm = np.linalg.norm(rad, axis=1)
        ok = norm > 1e-6 * scale
        return rad / np.where(ok, norm, 1.0)[:, None], ok

    return fn


def _cone_normals(apex: np.ndarray, opening: np.ndarray, half_deg: float, scale: float) -> SurfaceNormal:
    """Outward normals of the cone (apex, opening direction, half angle): radial cos(t) - opening sin(t)."""
    radial = _radial_from_axis(apex, opening, scale)
    t = math.radians(half_deg)

    def fn(p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        rn, ok = radial(p)
        return rn * math.cos(t) - opening[None, :] * math.sin(t), ok

    return fn


def _radial_from_point(centre: np.ndarray) -> SurfaceNormal:
    def fn(p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        v = p - centre
        norm = np.linalg.norm(v, axis=1)
        ok = norm > 0
        return v / np.where(ok, norm, 1.0)[:, None], ok

    return fn


def _normal_screens(normals: np.ndarray) -> tuple[bool, bool]:
    """(a cylinder is possible, a cone is possible), cheap necessary conditions read from the facet normals alone, so
    the iterative fits never run on spheres and freeform faces: a facet normal within FACET_DEG (t) of a cylinder's
    normal has an axial component of at most 2 sin(t / 2), so the normals' tips lie that close to a plane through
    the origin; for a cone (axial component sin(half angle)) to some plane."""
    if len(normals) < 3:
        return False, False
    bound = 2.0 * math.sin(math.radians(FACET_DEG) / 2.0) * math.sqrt(len(normals))  # rms -> norm of the residuals
    try:
        through_origin = float(np.linalg.svd(normals, compute_uv=False)[-1])
        any_plane = float(np.linalg.svd(normals - normals.mean(axis=0), compute_uv=False)[-1])
    except np.linalg.LinAlgError:
        return True, True
    return through_origin <= bound, any_plane <= bound


def _fit_face(
    verts: np.ndarray, t: np.ndarray, normals: np.ndarray, areas: np.ndarray, centroid: np.ndarray, tol: float
) -> dict[str, Any]:
    """The FaceProps fit fields of one label group (see MeshModel.face_props)."""
    out: dict[str, Any] = {
        "type": "other",
        "normal": None,
        "axis": None,
        "axis_point_mm": None,
        "radius_mm": None,
        "half_angle_deg": None,
        "convex": None,
        "fit_rms_mm": None,
    }
    pts = verts[np.unique(t)]
    total = float(areas.sum())
    check = areas > 1e-12 * total  # facets whose normals mean something (not numerically degenerate)
    corners = [verts[t[:, j]] for j in range(3)]
    axial, conical = _normal_screens(normals[check])
    if len(pts) >= 3:
        try:
            _, n, rms = fitting.fit_plane(pts)
        except (ValueError, np.linalg.LinAlgError):
            rms = math.inf
        if rms <= tol:
            nv = np.asarray(n)
            if nv @ (normals * areas[:, None]).sum(axis=0) < 0:
                nv = -nv
            if _facet_sign(normals, check, corners, _constant_normal(nv)) > 0:
                out.update(type="plane", normal=_clean3(nv), fit_rms_mm=rms)
                return out
    if len(pts) >= 5 and axial:
        try:
            ap, ax, r, rms = fitting.fit_cylinder(pts, normals)
        except (ValueError, np.linalg.LinAlgError):
            rms = math.inf
        if rms <= tol and r > 0:
            apv, axv = np.asarray(ap), np.asarray(ax)
            sign = _facet_sign(normals, check, corners, _radial_from_axis(apv, axv, r))
            if sign:
                foot = apv + ((centroid - apv) @ axv) * axv
                out.update(
                    type="cyl",
                    axis=_clean3(axv),
                    axis_point_mm=_clean3(foot),
                    radius_mm=float(r),
                    convex=sign > 0,
                    fit_rms_mm=rms,
                )
                return out
    if len(pts) >= 6 and conical:
        try:
            apex, opening, half, rms = fitting.fit_cone(pts, normals)
        except (ValueError, np.linalg.LinAlgError):
            rms = math.inf
        if rms <= tol and 0.0 < half < 90.0:
            av, ov = np.asarray(apex), np.asarray(opening)
            height = float((centroid - av) @ ov)  # of the centroid above the apex, along the axis
            radius = height * math.tan(math.radians(half))
            if radius > 0:
                sign = _facet_sign(normals, check, corners, _cone_normals(av, ov, half, radius))
                if sign:
                    out.update(
                        type="cone",
                        axis=_clean3(fitting.sign_normalised(ov)),
                        axis_point_mm=_clean3(av + height * ov),
                        radius_mm=radius,
                        half_angle_deg=half,
                        convex=sign > 0,
                        fit_rms_mm=rms,
                    )
                    return out
    if len(pts) >= 4:
        try:
            c, r, rms = fitting.fit_sphere(pts)
        except (ValueError, np.linalg.LinAlgError):
            rms = math.inf
        if rms <= tol and r > 0:
            cv = np.asarray(c)
            sign = _facet_sign(normals, check, corners, _radial_from_point(cv))
            if sign:
                out.update(
                    type="sphere", axis_point_mm=_clean3(cv), radius_mm=float(r), convex=sign > 0, fit_rms_mm=rms
                )
    return out


def _roles_by_normal(normals: np.ndarray, feature: str, role: str) -> np.ndarray:
    """top/bottom for +z/-z normals; side[+x] ... for axis-aligned others when all others are axis-aligned."""
    out = np.full(len(normals), f"{feature}.{role}", dtype=object)
    top = normals[:, 2] >= 1 - _AXIS_EPS
    bottom = normals[:, 2] <= -1 + _AXIS_EPS
    out[top] = f"{feature}.top"
    out[bottom] = f"{feature}.bottom"
    rest = ~(top | bottom)
    if rest.any():
        r = normals[rest]
        aligned = (np.abs(r[:, 0]) >= 1 - _AXIS_EPS) | (np.abs(r[:, 1]) >= 1 - _AXIS_EPS)
        if aligned.all():
            sides = np.where(
                np.abs(r[:, 0]) >= 1 - _AXIS_EPS,
                np.where(r[:, 0] > 0, "+x", "-x"),
                np.where(r[:, 1] > 0, "+y", "-y"),
            )
            out[rest] = np.array([f"{feature}.side[{s}]" for s in sides], dtype=object)
    for text in set(out.tolist()):
        Name.parse(text)
    return out


def _chains(segments: list[tuple[int, int]]) -> list[np.ndarray]:
    """Order undirected segments into polylines (closed loops repeat their first vertex), deterministic."""
    adj: dict[int, list[int]] = {}
    for a, b in segments:
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)
    for ns in adj.values():
        ns.sort()
    used: set[tuple[int, int]] = set()
    chains: list[np.ndarray] = []

    def walk(start: int) -> list[int]:
        path = [start]
        cur = start
        while True:
            nxt = None
            for w in adj[cur]:
                e = (min(cur, w), max(cur, w))
                if e not in used:
                    nxt = w
                    used.add(e)
                    break
            if nxt is None:
                return path
            path.append(nxt)
            cur = nxt

    ends = sorted(v for v, ns in adj.items() if len(ns) % 2 == 1)
    for v in ends:
        if any((min(v, w), max(v, w)) not in used for w in adj[v]):
            chains.append(np.array(walk(v), dtype=np.int64))
    for v in sorted(adj):
        if any((min(v, w), max(v, w)) not in used for w in adj[v]):
            chains.append(np.array(walk(v), dtype=np.int64))
    return chains


def edge_centre(p: np.ndarray) -> np.ndarray:
    """The place of an edge: the point half way along it, or the centre of a closed one. Where a closed one starts is up to
    the order of the vertices, which is another one when the model is read again."""
    if len(p) == 1:
        return p[0]
    seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
    total = seg.sum()
    if total == 0:
        return p[0]
    if len(p) > 2 and (p[0] == p[-1]).all():
        return (p[:-1] + p[1:]).T @ seg / (2 * total)  # type: ignore[no-any-return]
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    half = total / 2
    i = int(np.searchsorted(cum, half, side="right") - 1)
    i = min(i, len(seg) - 1)
    f = (half - cum[i]) / seg[i] if seg[i] > 0 else 0.0
    return p[i] + f * (p[i + 1] - p[i])


def _mesh_to_surface(model: Model) -> Model:
    return model.to_surface()  # type: ignore[attr-defined]


register_model_kind("mesh", MeshModel, ext="npz", conversions={"surface": _mesh_to_surface})
