"""Segmentation of imported meshes (section 2.6): split by material, then region growing on the dihedral angle
(<= angle_deg) into faces named "<feature>.f<k>" ("import.f<k>").

Two triangles join one segment when they share an edge used by exactly these two triangles, carry the same
material, and their normals differ by at most angle_deg; segments are the connected groups of that relation (so a
32-gon cylinder wall, 11.25 deg between facets, is one face). Segments are numbered from 1 by area-weighted
centroid (x, then y, then z, rounded to 1e-6 mm), so the numbering does not depend on the triangle order.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.names import NameTable
from cad_for_ai.kernel.trace import note, relabelled

if TYPE_CHECKING:
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.model import Model
    from cad_for_ai.kernel.surface import SurfaceModel

__all__ = ["segment", "segment_labels"]


def segment_labels(
    verts: np.ndarray, tris: np.ndarray, materials: np.ndarray | None = None, *, angle_deg: float = 15.0
) -> np.ndarray:
    """Segment index per triangle (1-based, ordered by area-weighted centroid x, y, z)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    v = np.asarray(verts, dtype=np.float64)
    t = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
    m = len(t)
    if m == 0:
        return np.zeros(0, dtype=np.uint32)
    _, weld = np.unique(v, axis=0, return_inverse=True)
    tw = weld.reshape(-1)[t]
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    cr = np.cross(b - a, c - a)
    area2 = np.linalg.norm(cr, axis=1)
    normals = cr / np.where(area2 > 0, area2, 1.0)[:, None]
    mat = np.zeros(m, dtype=np.int64) if materials is None else np.asarray(materials, dtype=np.int64).reshape(-1)
    edges = np.sort(np.concatenate([tw[:, [0, 1]], tw[:, [1, 2]], tw[:, [2, 0]]]), axis=1)
    owner = np.tile(np.arange(m), 3)
    order = np.lexsort((edges[:, 1], edges[:, 0]))
    edges, owner = edges[order], owner[order]
    same_next = np.all(edges[1:] == edges[:-1], axis=1)
    # an edge used by exactly two triangles: equal to its next entry and not to the ones around it
    start = np.flatnonzero(same_next)
    prev_same = np.concatenate([[False], same_next])
    next2_same = np.concatenate([same_next[1:], [False]])
    pair = start[~prev_same[start] & ~next2_same[start]]
    t1, t2 = owner[pair], owner[pair + 1]
    cos_lim = np.cos(np.radians(float(angle_deg)))
    ok = (mat[t1] == mat[t2]) & (np.einsum("ij,ij->i", normals[t1], normals[t2]) >= cos_lim - 1e-12)
    ok &= (area2[t1] > 0) & (area2[t2] > 0)
    graph = coo_matrix((np.ones(int(ok.sum())), (t1[ok], t2[ok])), shape=(m, m))
    n_seg, raw = connected_components(graph, directed=False)
    area = 0.5 * area2
    cent = (a + b + c) / 3.0
    tot = np.bincount(raw, weights=area, minlength=n_seg)
    safe = np.where(tot > 0, tot, 1.0)
    cx = [np.bincount(raw, weights=area * cent[:, k], minlength=n_seg) / safe for k in range(3)]
    # zero-area segments fall back to the plain centroid
    for k in range(3):
        plain = np.bincount(raw, weights=cent[:, k], minlength=n_seg) / np.bincount(raw, minlength=n_seg)
        cx[k] = np.where(tot > 0, cx[k], plain)
    key = np.round(np.column_stack(cx), 6)
    rank = np.lexsort((np.arange(n_seg), key[:, 2], key[:, 1], key[:, 0]))
    number = np.empty(n_seg, dtype=np.uint32)
    number[rank] = np.arange(1, n_seg + 1, dtype=np.uint32)
    return number[raw]


def segment(model: MeshModel | SurfaceModel, *, angle_deg: float = 15.0, feature: str = "import") -> Model:
    """A copy of `model` whose triangles are labelled by segment (same kind as the input): split by material, then
    region growing on the dihedral angle; names "<feature>.f<k>", each label keeping its material."""
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import Name

    Name(feature, "f1")  # validates the feature id (E_REF_SYNTAX)
    if isinstance(model, MeshModel):
        verts, tris, labels = model.arrays()
    elif hasattr(model, "verts") and hasattr(model, "tris"):
        verts, tris, labels = model.verts, model.tris, model.labels
    else:
        raise CadError("E_KERNEL_MISMATCH", f"segment needs a mesh or surface, not {model.kind}", "convert it first")
    lab_u, lab_inv = np.unique(labels, return_inverse=True)
    mat_of = np.array([-1 if model.names.material(int(x)) is None else model.names.material(int(x)) for x in lab_u])
    tri_mat = mat_of[lab_inv.reshape(-1)] if len(labels) else np.zeros(0, dtype=np.int64)
    seg = segment_labels(verts, tris, tri_mat, angle_deg=angle_deg)
    names = NameTable()
    for k in np.unique(seg):
        idx = np.flatnonzero(seg == k)
        m = int(tri_mat[idx[0]]) if len(idx) else -1
        names.add(f"{feature}.f{int(k)}", [int(k)], material=None if m < 0 else m)
    if isinstance(model, MeshModel):
        return model.relabel(seg, names)
    out = model.evolve(labels=seg, names=names)
    note(out, (model, relabelled(labels, seg)))
    return out
