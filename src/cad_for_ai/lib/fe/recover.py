"""Results of the voxel FE (section 8.14 "Results"): stresses, utilisation, hotspots, accuracy and equilibrium.

- Element stresses at the centroid and the 8 corners (the condensed incompatible modes recovered); nodal stresses
  average the corner values of the elements around a node (exact for the linear stress of pure bending).
- Voxel corners on a stair-stepped surface are singular: the largest nodal stress grows as the voxels shrink (on
  the Kt benchmarks +20 % at 16 voxels per radius, +26 % on a pressurised tube). Peaks are therefore read from
  surface patches: on every face (quad label) the nodal tensors of its surface nodes are averaged over the face's
  nodes within rho of each node, rho = avg_radius_vox voxels and at least a tenth of the face's radius of curvature
  (at most 3 voxels), so the patch keeps a fixed share of a curved feature as the voxels shrink. A node on several
  faces takes the largest radius of its faces and the face average with the largest stress. Interior nodes average
  the nodes within avg_radius_vox voxels. Measured over 4..16 voxels per radius (hole, edge notch, Lame tube) this
  converges: -21..-4 % at 4..6 voxels per radius, -9..+6 % at >= 8 (inside the bands below). The sensitivity of
  the peak is the same patch at 1.5 x rho.
- utilisation = max(von Mises / yield, interlayer tension / (bond_strength_ratio x uts)); the interlayer term
  counts where layers meet (printed mode: voxels next to a layer interface; model mode: every voxel, z being the
  build direction) and only for materials with FDM data.
- Accuracy of the peak stress (stress_rel) from the resolution at the hotspot: voxels per radius of the curved
  labelled face there (planes: unbounded) through the band table measured by the Kt benchmarks. Singular places get
  the widest band whatever the voxel: clamped supports, point, vertex and edge loads or supports, sharp concave
  edges (sharp_concave) and the edges of partly bonded print layers; their stress grows without bound as the
  voxels shrink.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from cad_for_ai.lib.fe.elements import HexOps
from cad_for_ai.lib.fe.grid import FeMesh

__all__ = [
    "BANDS",
    "SINGULAR_BAND",
    "Hotspot",
    "ball_average",
    "ball_offsets",
    "band_for",
    "element_dofs",
    "element_stresses",
    "face_memberships",
    "group_hotspots",
    "hotspots",
    "local_radius",
    "nodal_stresses",
    "patch_stresses",
    "sharp_concave",
    "stiffness",
    "von_mises",
]

# (minimum voxels per feature radius, relative accuracy of the peak stress): the Kt benchmarks of section 8.14
# (plate with a central hole, semicircular edge notch) stay within these bands; below 4 voxels W_LOW_RESOLUTION
BANDS: tuple[tuple[float, float], ...] = ((8.0, 0.15), (4.0, 0.25), (0.0, 0.5))
SINGULAR_BAND = 0.5  # singular places (supports, concentrated loads, sharp concave edges, bond edges)
LOW_RESOLUTION_VOX = 4.0
BAND_SLACK = 0.98  # a radius measured within 2 % of a band edge counts for it (estimates scatter by about 1e-4)
PATCH_MAX_VOX = 3.0  # the largest patch radius in voxels (the share of a curved face is then fine already)
PATCH_FACE_SHARE = 0.1  # the patch radius is at least this share of the face's radius of curvature


def element_dofs(conn: np.ndarray) -> np.ndarray:
    """(n_el, 24) global DOF indices of the elements."""
    conn = np.asarray(conn, dtype=np.int64)
    return (3 * conn[:, :, None] + np.arange(3)[None, None, :]).reshape(len(conn), 24)


def element_stresses(fem: FeMesh, ops: Sequence[HexOps], u: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(centroid stresses (n_el, 6), corner stresses (n_el, 8, 6)) in MPa."""
    h = fem.grid.voxel_mm
    ue = np.asarray(u, dtype=np.float64)[element_dofs(fem.conn)]
    cen = np.zeros((fem.n_el, 6))
    cor = np.zeros((fem.n_el, 8, 6))
    for m, op in enumerate(ops):
        sel = np.flatnonzero(fem.elem_mat == m)
        if len(sel) == 0:
            continue
        s0 = op.d @ op.strain_centroid / h  # 6 x 24
        sc = np.einsum("ij,cjk->cik", op.d, op.strain_corners) / h  # 8 x 6 x 24
        cen[sel] = ue[sel] @ s0.T
        cor[sel] = np.einsum("ek,cik->eci", ue[sel], sc)
    return cen, cor


def nodal_stresses(fem: FeMesh, corner: np.ndarray) -> np.ndarray:
    """(n_nodes, 6): the corner stresses averaged over the elements around each node."""
    idx = fem.conn.reshape(-1)
    cnt = np.bincount(idx, minlength=fem.n_nodes).astype(np.float64)
    out = np.zeros((fem.n_nodes, 6))
    flat = corner.reshape(-1, 6)
    for i in range(6):
        out[:, i] = np.bincount(idx, weights=flat[:, i], minlength=fem.n_nodes)
    return out / np.maximum(cnt, 1.0)[:, None]


def von_mises(s: np.ndarray) -> np.ndarray:
    """Von Mises stress of Voigt stress rows (xx, yy, zz, yz, xz, xy)."""
    s = np.asarray(s, dtype=np.float64)
    xx, yy, zz, yz, xz, xy = (s[..., i] for i in range(6))
    return np.sqrt(0.5 * ((xx - yy) ** 2 + (yy - zz) ** 2 + (zz - xx) ** 2) + 3.0 * (yz**2 + xz**2 + xy**2))


def face_memberships(quads: Any, labels: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(node, label) pairs of the surface nodes: every node of a labelled quad belongs to the quad's face."""
    lab = np.asarray(labels, dtype=np.int64)
    keep = lab >= 0
    nodes = np.asarray(quads.nodes)[keep].reshape(-1)
    labs = np.repeat(lab[keep], 4)
    if len(nodes) == 0:
        return np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64)
    pairs = np.unique(np.column_stack([nodes, labs]), axis=0)
    return pairs[:, 0], pairs[:, 1]


def _pair_average(
    xyz: np.ndarray, members: np.ndarray, field: np.ndarray, rho: np.ndarray, group: np.ndarray | None = None
) -> np.ndarray:
    """field (n, k) averaged, for each member node, over the members within its rho (same group when given)."""
    from scipy.spatial import cKDTree

    pts = xyz[members]
    tree = cKDTree(pts)
    pairs = tree.sparse_distance_matrix(tree, float(rho.max()) * (1 + 1e-9) + 1e-12, output_type="ndarray")
    i, j, d = pairs["i"], pairs["j"], pairs["v"]
    ok = d <= rho[i] * (1 + 1e-9) + 1e-12
    if group is not None:
        ok &= group[members[i]] == group[members[j]]
    i, j = i[ok], j[ok]
    cnt = np.bincount(i, minlength=len(members)).astype(np.float64)
    vals = field[members]
    out = np.zeros((len(members), vals.shape[1]))
    for c in range(vals.shape[1]):
        out[:, c] = np.bincount(i, weights=vals[j, c], minlength=len(members))
    return out / np.maximum(cnt, 1.0)[:, None]


def patch_stresses(
    fem: FeMesh,
    quads: Any,
    labels: np.ndarray,
    nod: np.ndarray,
    rho_vox: float,
    face_rho_mm: dict[int, float] | None = None,
    *,
    scale: float = 1.0,
    nodes: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """(stress tensor per node (n_nodes, 6), largest averaged sigma_zz per node) from surface patches (see the module
    docstring): rho = scale x max(rho_vox voxels, face_rho_mm of the node's faces), at most PATCH_MAX_VOX voxels x
    scale; interior nodes average the interior nodes of their body within scale x rho_vox voxels. `nodes` (a bool
    mask) limits the work to those nodes (the others keep their nodal values)."""
    v = float(fem.grid.voxel_mm)
    n = fem.n_nodes
    nod = np.asarray(nod, dtype=np.float64)
    out = nod.copy()
    szz = nod[:, 2].copy()
    base = max(float(rho_vox), 1e-6) * v
    cap = max(PATCH_MAX_VOX * v, base)
    node_comp = np.zeros(n, dtype=np.int64)
    node_comp[fem.conn.reshape(-1)] = np.repeat(fem.comp, 8)
    m_node, m_lab = face_memberships(quads, labels)
    if nodes is not None:
        keep = np.asarray(nodes, dtype=bool)[m_node]
        m_node, m_lab = m_node[keep], m_lab[keep]
    surface = np.zeros(n, dtype=bool)
    surface[m_node] = True
    work = np.ones(n, dtype=bool) if nodes is None else np.asarray(nodes, dtype=bool)
    interior = np.flatnonzero(~surface & work)
    if len(interior):
        avg = _pair_average(fem.node_xyz, interior, nod, np.full(len(interior), scale * base), node_comp)
        out[interior] = avg
        szz[interior] = avg[:, 2]
    if len(m_node) == 0:
        return out, szz
    rho_lab = {int(lab): min(cap, max(base, float((face_rho_mm or {}).get(int(lab), 0.0)))) for lab in np.unique(m_lab)}
    rho_node = np.zeros(n)
    np.maximum.at(rho_node, m_node, np.array([rho_lab[int(lab)] for lab in m_lab]))
    best_vm = np.full(n, -1.0)
    best_zz = np.full(n, -np.inf)
    order = np.argsort(m_lab, kind="stable")
    cuts = np.flatnonzero(np.diff(m_lab[order])) + 1
    for grp in np.split(order, cuts):
        members = m_node[grp]
        avg = _pair_average(fem.node_xyz, members, nod, scale * rho_node[members], node_comp)
        vm = von_mises(avg)
        better = vm > best_vm[members]
        out[members[better]] = avg[better]
        best_vm[members[better]] = vm[better]
        best_zz[members] = np.maximum(best_zz[members], avg[:, 2])
    szz[surface] = best_zz[surface]
    return out, szz


def sharp_concave(index: Any, at_mm: np.ndarray, reach_mm: float, pair_mm: float, *, angle_deg: float = 30.0) -> bool:
    """True when the model surface within reach_mm of a point has a sharp concave (re-entrant) edge: two samples at
    most pair_mm apart whose normals differ by more than angle_deg, each lying in front of the other's tangent plane
    (a convex edge puts them behind). A curved face bends by pair_mm / radius between such samples, so only radii
    under about 2 pair_mm count as sharp (those are under-resolved by the bands anyway)."""
    from scipy.spatial import cKDTree

    idx = np.asarray(index.tree.query_ball_point(np.asarray(at_mm, dtype=np.float64), float(reach_mm)), dtype=np.int64)
    if len(idx) < 2:
        return False
    p, nrm = index.points[idx], index.normals[idx]
    pairs = cKDTree(p).query_pairs(float(pair_mm), output_type="ndarray")
    if len(pairs) == 0:
        return False
    a, b = pairs[:, 0], pairs[:, 1]
    sharp = np.einsum("ij,ij->i", nrm[a], nrm[b]) < float(np.cos(np.radians(angle_deg)))
    if not sharp.any():
        return False
    a, b = a[sharp], b[sharp]
    dp = p[b] - p[a]
    tol = 0.05 * float(pair_mm)
    front_b = np.einsum("ij,ij->i", dp, nrm[a]) > tol  # b in front of a's tangent plane
    front_a = np.einsum("ij,ij->i", -dp, nrm[b]) > tol
    return bool((front_a & front_b).any())


def ball_offsets(radius_vox: float) -> np.ndarray:
    """Integer voxel offsets within a ball of radius_vox voxels (centre to centre)."""
    r = max(0.0, float(radius_vox))
    k = int(np.floor(r + 1e-9))
    rng = np.arange(-k, k + 1)
    o = np.array(np.meshgrid(rng, rng, rng, indexing="ij")).reshape(3, -1).T
    return o[(o**2).sum(axis=1) <= r * r + 1e-9]


def ball_average(fem: FeMesh, field: np.ndarray, radius_vox: float, elems: np.ndarray | None = None) -> np.ndarray:
    """field (n_el, k) averaged over the solid voxels of the same body whose centres lie within radius_vox voxels
    of each element centre (of `elems`, default all)."""
    field = np.asarray(field, dtype=np.float64)
    flat = field.reshape(len(field), -1)
    sel = np.arange(fem.n_el) if elems is None else np.asarray(elems, dtype=np.int64)
    ijk = fem.elem_ijk[sel]
    shape = np.asarray(fem.vox_el.shape)
    acc = np.zeros((len(sel), flat.shape[1]))
    cnt = np.zeros(len(sel))
    comp = fem.comp[sel]
    for o in ball_offsets(radius_vox):
        nb = ijk + o
        ok = np.all((nb >= 0) & (nb < shape), axis=1)
        e = np.full(len(sel), -1, dtype=np.int64)
        e[ok] = fem.vox_el[nb[ok, 0], nb[ok, 1], nb[ok, 2]]
        good = e >= 0
        good[good] &= fem.comp[e[good]] == comp[good]
        acc[good] += flat[e[good]]
        cnt[good] += 1.0
    out = acc / np.maximum(cnt, 1.0)[:, None]
    return out.reshape((len(sel),) + field.shape[1:])


def band_for(vox_per_radius: float) -> float:
    """Relative accuracy of a peak stress at this many voxels per feature radius (BANDS)."""
    for minimum, rel in BANDS:
        if vox_per_radius >= minimum * BAND_SLACK:
            return rel
    return BANDS[-1][1]


@dataclass(frozen=True)
class Hotspot:
    """A local maximum of the nodal utilisation: node, position, utilisation, governing stress and its limit."""

    node: int
    at_mm: tuple[float, float, float]
    utilisation: float
    stress_mpa: float
    limit_mpa: float
    interlayer: bool


def hotspots(
    node_xyz: np.ndarray,
    util: np.ndarray,
    stress: np.ndarray,
    limit: np.ndarray,
    interlayer: np.ndarray,
    *,
    spacing_mm: float,
    k: int = 12,
    min_ratio: float = 0.25,
) -> list[Hotspot]:
    """Up to k local maxima of the nodal utilisation (no node within spacing_mm is higher), at least spacing_mm
    apart and at least min_ratio x the largest, highest first."""
    from scipy.spatial import cKDTree

    if len(util) == 0:
        return []
    order = np.argsort(-util, kind="stable")
    top = float(util[order[0]])
    tree = cKDTree(node_xyz)
    picked: list[int] = []
    for n in order[:20000]:
        if len(picked) >= k or util[n] < min_ratio * top:
            break
        if picked and np.min(np.linalg.norm(node_xyz[picked] - node_xyz[n], axis=1)) < spacing_mm:
            continue
        nb = tree.query_ball_point(node_xyz[n], spacing_mm)
        if len(nb) and float(util[nb].max()) > float(util[n]) * (1.0 + 1e-9):
            continue
        picked.append(int(n))
    return [
        Hotspot(
            node=n,
            at_mm=(float(node_xyz[n, 0]), float(node_xyz[n, 1]), float(node_xyz[n, 2])),
            utilisation=float(util[n]),
            stress_mpa=float(stress[n]),
            limit_mpa=float(limit[n]),
            interlayer=bool(interlayer[n]),
        )
        for n in picked
    ]


def group_hotspots(spots: Sequence[Hotspot], rel: float = 0.02) -> list[list[Hotspot]]:
    """Hotspots of equal utilisation (within rel, e.g. the symmetric corners of a support) grouped, highest first."""
    groups: list[list[Hotspot]] = []
    for sp in spots:
        for g in groups:
            if abs(g[0].utilisation - sp.utilisation) <= rel * g[0].utilisation and g[0].interlayer == sp.interlayer:
                g.append(sp)
                break
        else:
            groups.append([sp])
    return groups


def stiffness(f: np.ndarray, u: np.ndarray) -> float | None:
    """|F|^2 / (f . u): the load over the load-weighted displacement along it (None without a net force)."""
    f3 = np.asarray(f, dtype=np.float64).reshape(-1, 3)
    total = f3.sum(axis=0)
    mag = float(np.linalg.norm(total))
    work = float(np.dot(np.asarray(f, dtype=np.float64), np.asarray(u, dtype=np.float64)))
    if mag <= 1e-12 * max(1.0, float(np.abs(f3).sum())) or work <= 0.0:
        return None
    return mag * mag / work


def local_radius(index: Any, at_mm: np.ndarray, label: int, rho_mm: float) -> float | None:
    """Radius of curvature of face `label` near a point from its surface samples within rho_mm: the shape operator
    S (dn = S dp) fitted by least squares to the samples' normals and positions about their means; 1 / the largest
    |principal curvature|. None on a flat patch or with too few samples."""
    idx = np.asarray(index.tree.query_ball_point(np.asarray(at_mm, dtype=np.float64), float(rho_mm)), dtype=np.int64)
    if len(idx) == 0:
        return None
    idx = idx[np.asarray(index.labels)[idx] == int(label)]
    if len(idx) < 6:
        return None
    dp = index.points[idx] - index.points[idx].mean(axis=0)
    dn = index.normals[idx] - index.normals[idx].mean(axis=0)
    st, *_ = np.linalg.lstsq(dp, dn, rcond=1e-6)
    sym = 0.5 * (st + st.T)
    kappa = float(np.max(np.abs(np.linalg.eigvalsh(sym))))
    if kappa <= 1e-3 / rho_mm:
        return None
    return 1.0 / kappa
