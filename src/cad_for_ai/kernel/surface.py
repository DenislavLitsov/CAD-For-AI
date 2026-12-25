"""Surface kernel (section 4.10.3; numpy only): any triangles, open, non-manifold, self-intersecting or duplicated,
with optional per-vertex or per-corner normals, UV and colour, a material table and scene nodes.

A `mesh` is accepted wherever a `surface` is (lossless); a surface becomes a mesh through mesh.repair, or
automatically when its triangles already form a valid closed manifold.

Attributes: attrs "normal" (3 columns), "uv" (2) and "color" (4; 3 columns get alpha 1) have n rows (per vertex)
or 3m rows (per triangle corner, corner k of triangle i at row 3 i + k); other keys are kept as extra channels.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Vec3
from cad_for_ai.kernel.model import Model, read_npz, register_model_kind, to_jsonable, write_npz
from cad_for_ai.kernel.trace import note

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import Material, MeshModel

__all__ = ["ATTR_CHANNELS", "SurfaceModel"]

# attrs key -> mesh property channel names (MeshModel.props)
ATTR_CHANNELS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {"uv": ("u", "v"), "color": ("r", "g", "b", "a"), "normal": ("nx", "ny", "nz")}
)
_ATTR_ORDER = ("uv", "color", "normal")


def _frozen(a: Any, dtype: Any, cols: int | None) -> np.ndarray:
    """A read-only C-contiguous array: cols > 0 -> (k, cols); 0 -> 1-D; None -> 2-D with the given columns."""
    arr = np.asarray(a, dtype=dtype)
    if cols is None:
        arr = arr.reshape(len(arr), -1) if arr.ndim > 1 else arr.reshape(-1, 1)
    else:
        arr = arr.reshape(-1, cols) if cols else arr.reshape(-1)
    if arr.flags.writeable or not arr.flags.c_contiguous:
        arr = np.array(arr, dtype=dtype, order="C", copy=True)
        arr.setflags(write=False)
    return arr


def _row_keys(rows: np.ndarray, n: int) -> np.ndarray:
    """One int64 key per row of vertex indices < n when they fit in 63 bits (a fast 1-D unique), else the rows."""
    k = rows.shape[1]
    if n > 0 and k * max(1, int(n - 1).bit_length()) <= 63:
        bits = max(1, int(n - 1).bit_length())
        key = np.zeros(len(rows), dtype=np.int64)
        for j in range(k):
            key = (key << bits) | rows[:, j].astype(np.int64)
        return key
    return rows


@dataclass(frozen=True, eq=False, kw_only=True)
class SurfaceModel(Model):
    """Arbitrary triangles with labels and optional attributes."""

    kind = "surface"
    verts: np.ndarray  # float64 (n, 3)
    tris: np.ndarray  # uint32 (m, 3)
    labels: np.ndarray | None = None  # uint32 (m,), 0 = unnamed (None: all 0)
    attrs: Mapping[str, np.ndarray] = field(
        default_factory=lambda: MappingProxyType({})
    )  # optional "normal" (n|3m, 3), "uv" (n|3m, 2),
    # "color" (n|3m, 4): per vertex (n rows) or per triangle corner (3m rows)
    materials: tuple[Material, ...] = ()  # material per label via NameTable.material
    nodes: tuple[Mapping[str, Any], ...] = ()  # scene nodes {"name", "matrix" 4x4, "tris": [start, end]}

    def __post_init__(self) -> None:
        super().__post_init__()
        verts = _frozen(self.verts, np.float64, 3)
        tris = _frozen(self.tris, np.uint32, 3)
        labels = np.zeros(len(tris), dtype=np.uint32) if self.labels is None else self.labels
        labels = _frozen(labels, np.uint32, 0)
        if len(labels) != len(tris):
            raise ValueError(f"{len(labels)} labels for {len(tris)} triangles")
        if len(tris) and int(tris.max()) >= len(verts):
            raise CadError("E_MODEL_INVALID", "triangle vertex index out of range", "check the source file")
        attrs = {}
        for key, value in self.attrs.items():
            a = _frozen(value, np.float64, None)
            if len(a) not in (len(verts), 3 * len(tris)):
                raise ValueError(f"attrs[{key!r}] has {len(a)} rows; use {len(verts)} (vertices) or {3 * len(tris)}")
            attrs[str(key)] = a
        object.__setattr__(self, "verts", verts)
        object.__setattr__(self, "tris", tris)
        object.__setattr__(self, "labels", labels)
        object.__setattr__(self, "attrs", MappingProxyType(attrs))
        object.__setattr__(self, "materials", tuple(self.materials))
        object.__setattr__(self, "nodes", tuple(MappingProxyType(dict(n)) for n in self.nodes))

    # --- topology ----------------------------------------------------------------------------------------------

    def _welded(self) -> np.ndarray:
        """Triangles over vertices welded by exact position."""
        if len(self.verts) == 0:
            return np.zeros((0, 3), dtype=np.int64)
        _, inv = np.unique(self.verts, axis=0, return_inverse=True)
        return inv.reshape(-1)[self.tris.astype(np.int64)]

    def stats(self) -> dict[str, int | bool]:
        """open_edges, nonmanifold_edges, duplicate_tris, degenerate_tris, components, watertight, oriented (plus
        tris and verts). Vertices are welded by exact position first; degenerate triangles (a repeated vertex or
        zero area) and duplicates of an earlier triangle (same three vertices) are counted and left out of the edge
        counts. watertight: no open, non-manifold or duplicate triangles; oriented: every shared edge is used once
        in each direction; components: groups of triangles connected through shared edges."""
        t = self._welded()
        m = len(t)
        out: dict[str, int | bool] = {"tris": m, "verts": len(self.verts)}
        if m == 0:
            out.update(
                open_edges=0,
                nonmanifold_edges=0,
                duplicate_tris=0,
                degenerate_tris=0,
                components=0,
                watertight=False,
                oriented=True,
            )
            return out
        v = self.verts
        e1 = v[self.tris[:, 1]] - v[self.tris[:, 0]]
        e2 = v[self.tris[:, 2]] - v[self.tris[:, 0]]
        e3 = v[self.tris[:, 2]] - v[self.tris[:, 1]]
        cr = np.cross(e1, e2)
        longest2 = np.maximum(
            np.maximum(np.einsum("ij,ij->i", e1, e1), np.einsum("ij,ij->i", e2, e2)), np.einsum("ij,ij->i", e3, e3)
        )
        repeated = (t[:, 0] == t[:, 1]) | (t[:, 1] == t[:, 2]) | (t[:, 0] == t[:, 2])
        # zero area: |e1 x e2| <= 1e-12 x (longest edge)^2, a scale-free collinearity test
        degenerate = repeated | (np.einsum("ij,ij->i", cr, cr) <= (1e-12 * longest2) ** 2)
        good = np.flatnonzero(~degenerate)
        _, first = np.unique(_row_keys(np.sort(t[good], axis=1), len(self.verts)), axis=0, return_index=True)
        keep = good[np.sort(first)]
        duplicates = len(good) - len(keep)
        tk = t[keep]
        directed = np.concatenate([tk[:, [0, 1]], tk[:, [1, 2]], tk[:, [2, 0]]])
        owner = np.tile(np.arange(len(tk)), 3)
        und = np.sort(directed, axis=1)
        uniq, inv, counts = np.unique(_row_keys(und, len(self.verts)), axis=0, return_inverse=True, return_counts=True)
        inv = inv.reshape(-1)
        forward = (directed[:, 0] < directed[:, 1]).astype(np.int64)
        fwd_count = np.bincount(inv, weights=forward, minlength=len(uniq))
        shared = counts == 2
        oriented = bool(np.all(fwd_count[shared] == 1))
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components

        order = np.argsort(inv, kind="stable")
        e_sorted, o_sorted = inv[order], owner[order]
        link = np.flatnonzero(e_sorted[1:] == e_sorted[:-1])
        n = len(tk)
        graph = coo_matrix((np.ones(len(link)), (o_sorted[link], o_sorted[link + 1])), shape=(n, n))
        components = int(connected_components(graph, directed=False)[0]) if n else 0
        open_edges = int((counts == 1).sum())
        nonmanifold = int((counts > 2).sum())
        out.update(
            open_edges=open_edges,
            nonmanifold_edges=nonmanifold,
            duplicate_tris=int(duplicates),
            degenerate_tris=int(degenerate.sum()),
            components=components,
            watertight=bool(open_edges == 0 and nonmanifold == 0 and duplicates == 0),
            oriented=oriented,
        )
        return out

    def area_mm2(self) -> float:
        """Total triangle area (duplicates included)."""
        v, t = self.verts, self.tris
        if len(t) == 0:
            return 0.0
        cr = np.cross(v[t[:, 1]] - v[t[:, 0]], v[t[:, 2]] - v[t[:, 0]])
        return float(0.5 * np.linalg.norm(cr, axis=1).sum())

    def props_layout(self) -> tuple[tuple[str, ...], np.ndarray | None, bool]:
        """(mesh property channel names, property columns, per_corner) of attrs, in the order uv, color, normal,
        then other keys sorted; colours with 3 columns get alpha 1."""
        keys = [k for k in _ATTR_ORDER if k in self.attrs] + sorted(k for k in self.attrs if k not in _ATTR_ORDER)
        if not keys:
            return (), None, False
        # n rows = per vertex (also when n == 3m, e.g. unwelded soups); otherwise 3m rows = per corner
        per_corner = any(len(self.attrs[k]) != len(self.verts) for k in keys)
        names: list[str] = []
        cols: list[np.ndarray] = []
        for key in keys:
            a = self.attrs[key]
            if per_corner and len(a) == len(self.verts):
                a = a[self.tris.reshape(-1).astype(np.int64)]
            if key == "color" and a.shape[1] == 3:
                a = np.hstack([a, np.ones((len(a), 1))])
            channel = ATTR_CHANNELS.get(key)
            if channel is not None and len(channel) == a.shape[1]:
                names.extend(channel)
            else:
                names.extend(key if a.shape[1] == 1 else f"{key}{i}" for i in range(a.shape[1]))
            cols.append(a)
        return tuple(names), np.hstack(cols), per_corner

    def to_mesh(self) -> MeshModel:
        """The MeshModel of these triangles; E_MODEL_INVALID unless they form a valid closed manifold (welded by
        position, consistently oriented, outward). Names, labels, materials, attributes, tags, intents, provenance
        and meta are kept."""
        from cad_for_ai.kernel import mesh as kmesh

        if len(self.tris) == 0:
            raise CadError("E_MODEL_INVALID", "the surface has no triangles", kmesh.INVALID_FIX)
        names, cols, per_corner = self.props_layout()
        if per_corner and cols is not None:
            vp = np.hstack([self.verts[self.tris.reshape(-1).astype(np.int64)], cols])
            tris = np.arange(3 * len(self.tris), dtype=np.uint64).reshape(-1, 3)
        else:
            vp = self.verts if cols is None else np.hstack([self.verts, cols])
            tris = self.tris
        m = kmesh._build(vp, tris, self.labels, weld=0.0, what="surface")
        if m.is_empty():
            raise CadError("E_MODEL_INVALID", "the surface encloses nothing", kmesh.INVALID_FIX)
        if m.volume() < 0:
            raise CadError("E_MODEL_INVALID", "the surface is inside out (negative volume)", kmesh.INVALID_FIX)
        present = {int(x) for x in np.unique(self.labels)} - {0}
        out = kmesh.MeshModel(
            manifold=m,
            props=names,
            materials=self.materials,
            names=self.names.subset(present),
            tags=self.tags,
            intents=self.intents,
            provenance=self.provenance,
            meta=self.meta,
        )
        note(out, (self, None))
        return out

    # --- storage -------------------------------------------------------------------------------------------------

    def version_hash(self) -> str:
        """sha256 over the canonical arrays + names + tags + intents + meta."""
        chunks: list[Any] = [self.verts, self.tris, self.labels]
        for key in sorted(self.attrs):
            chunks += [key, self.attrs[key]]
        extra = {"materials": [m.to_dict() for m in self.materials], "nodes": to_jsonable(self.nodes)}
        return self.hash_with(*chunks, extra)

    def bbox(self) -> tuple[Vec3, Vec3]:
        """(min corner, max corner) in mm."""
        if len(self.verts) == 0:
            raise CadError("E_GEOM_EMPTY", "the surface has no vertices", "load a non-empty file")
        lo, hi = self.verts.min(axis=0), self.verts.max(axis=0)
        return (float(lo[0]), float(lo[1]), float(lo[2])), (float(hi[0]), float(hi[1]), float(hi[2]))

    def save(self, stem: Path) -> list[Path]:
        """<stem>.npz + <stem>.meta.json, atomic."""
        stem = Path(stem)
        arrays = {"verts": self.verts, "tris": self.tris, "labels": self.labels}
        for key, value in self.attrs.items():
            arrays[f"attr_{key}"] = value
        npz = write_npz(stem.with_name(stem.name + ".npz"), arrays)
        meta = self.write_meta(
            stem,
            {
                "attrs": sorted(self.attrs),
                "materials": [m.to_dict() for m in self.materials],
                "nodes": to_jsonable(self.nodes),
            },
        )
        return [npz, meta]

    @classmethod
    def load(cls, stem: Path) -> SurfaceModel:
        """Read a surface written by save()."""
        from cad_for_ai.kernel.mesh import Material

        stem = Path(stem)
        rec = cls.read_meta(stem)
        arr = read_npz(stem.with_name(stem.name + ".npz"))
        return cls(
            verts=arr["verts"],
            tris=arr["tris"],
            labels=arr["labels"],
            attrs={k: arr[f"attr_{k}"] for k in rec.get("attrs") or ()},
            materials=tuple(Material.from_dict(d) for d in rec.get("materials") or ()),
            nodes=tuple(rec.get("nodes") or ()),
            **cls.base_fields(rec),
        )


def _surface_to_mesh(model: Model) -> Model:
    return model.to_mesh()  # type: ignore[attr-defined]


register_model_kind("surface", SurfaceModel, ext="npz", conversions={"mesh": _surface_to_mesh})
