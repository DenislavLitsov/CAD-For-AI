"""Local wall and gap thickness (measure.thickness): per-sample values by three methods, statistics and thin spots.

- ray: from each area-weighted surface sample a ray along the inward normal (material) or the outward normal (gap);
  the thickness is the distance to the point where the ray leaves the material (material) or meets it again (gap).
  B-rep samples sit on the exact faces with exact normals; rays are cast on the tessellation (Manifold.ray_cast).
- sphere: the largest sphere inscribed in the material (or in the empty space inside the bounding box) that touches
  the sample, found by the shrinking-ball iteration (Ma et al. 2012) with exact closest points on the tessellation;
  the thickness is its diameter. The iteration starts from half the ray thickness (an upper bound) and stops when the
  ball is empty to within tol_mm.
- layer: exact sections (Manifold.slice) at layer mid-heights; along each section's boundary the largest inscribed
  disk of the section (material) or of the bounding rectangle minus the section (gap) that touches the boundary,
  i.e. the per-layer morphological opening evaluated at the boundary: the in-plane wall width.

A sphere or disk measures a wall only when its limiting contact lies roughly opposite the sample (at least
MIN_OBJECT_ANGLE_DEG around from it). One stopped by an adjacent face instead (near a convex edge, or by the next
facet of a tessellated curve, which pinches the ball of every sample off the facet's midline) measures the edge,
not the wall: such a sample takes its ray value (the full ray thickness along its normal; for layers the in-plane
ray), so every sample has a value, round walls keep their samples and blocky solids are measured at all.

Gap samples whose ray leaves the bounding box, or whose sphere or disk reaches the bounding box before meeting the
model again, have no opposite wall and are not gaps (dropped from the statistics).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.lib.measure.deviation import BrepTopo, SegmentIndex, SurfaceIndex, weighted_quantile

if TYPE_CHECKING:
    import manifold3d

    from cad_for_ai.kernel.names import NameTable

__all__ = [
    "Spot",
    "ThicknessStats",
    "body_mask",
    "cluster_cells",
    "components",
    "layer_samples",
    "layer_thickness",
    "ray_thickness",
    "shrinking_balls",
    "sphere_thickness",
    "summarize",
]


# --- ray -------------------------------------------------------------------------------------------------------------


def ray_thickness(
    manifold: manifold3d.Manifold,
    points: np.ndarray,
    normals: np.ndarray,
    *,
    of: str = "material",
    standoff_mm: float = 1e-6,
    reach_mm: float | None = None,
) -> np.ndarray:
    """Per-sample thickness along the normal (nan where the ray finds no wall).

    material: a ray from standoff_mm outside the sample along -normal; the thickness is the distance from the sample
    to the first hit where the ray leaves the solid (hit normal along the ray). gap: a ray from standoff_mm inside
    along +normal; the gap is the distance to the first hit where it enters the solid again (nan when it escapes)."""
    p = np.asarray(points, dtype=np.float64)
    n = np.asarray(normals, dtype=np.float64)
    if reach_mm is None:
        b = manifold.bounding_box()
        reach_mm = 2.0 * math.dist(b[:3], b[3:]) + 1.0
    reach = float(reach_mm)
    s = float(standoff_mm)
    out = np.full(len(p), np.nan)
    cast = manifold.ray_cast
    sign = -1.0 if of == "material" else 1.0
    want_exit = of == "material"
    for i in range(len(p)):
        d = n[i] * sign
        start = p[i] - d * s
        end = start + d * reach
        hits = cast((float(start[0]), float(start[1]), float(start[2])), (float(end[0]), float(end[1]), float(end[2])))
        if not hits:
            continue
        rows = sorted((h.distance, h.normal) for h in hits)
        for frac, hn in rows:
            t = frac * reach - s
            if t <= 0.5 * s and not want_exit:
                continue  # the sample's own facet
            dot = hn[0] * d[0] + hn[1] * d[1] + hn[2] * d[2]
            if want_exit and dot > 0:
                out[i] = max(t, 0.0)
                break
            if not want_exit and dot < 0:
                out[i] = max(t, 0.0)
                break
    return out


# --- sphere ----------------------------------------------------------------------------------------------------------


def _box_distance(c: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
    """Distance from points to the nearest face of the box (negative outside)."""
    return np.minimum((c - lo).min(axis=1), (hi - c).min(axis=1))


# A ball touching the sample p and limited by a contact q counts as a wall only when q lies roughly opposite p: the
# angle p-centre-q (the medial "object angle") is at least this. Balls limited by a face that meets p's face at a
# convex edge (90 deg) or by the next facet of a tessellated curve (a few deg) mark edges, not walls (their samples
# take the ray value, see the module notes).
MIN_OBJECT_ANGLE_DEG = 120.0


def shrinking_balls(
    query: Any,
    points: np.ndarray,
    inward: np.ndarray,
    start_radius: np.ndarray,
    *,
    cap: float,
    tol_mm: float,
    floor_mm: float = 1e-9,
    max_iter: int = 60,
    min_angle_deg: float = MIN_OBJECT_ANGLE_DEG,
    bounded: bool = False,
) -> tuple[np.ndarray, np.ndarray]:
    """(diameter, object angle in deg) of the largest ball tangent at each sample (2D or 3D), nan where undefined.

    The ball tangent at p (centre p + r m) shrinks to the ball through p and a boundary point q inside it,
    r = |p - q|^2 / (2 m.(q - p)), until no boundary point lies closer to its centre than r - t, t = min(tol_mm,
    r / 100) but at least floor_mm, so small balls converge to a true tangency (Ma et al. 2012; any q inside the
    ball keeps r at least the largest empty radius, so the nearest one is not needed). start_radius bounds r from
    above (half the ray width, whose far end is the first contact); non-finite values start at `cap` without a
    contact. The diameter is nan when the limiting contact makes an object angle below min_angle_deg (an edge, not
    a wall). `query(centres)` returns (distance, closest point, index); with bounded=True it is called as
    `query(centres, radii)` and may return any boundary point closer than the radius (inf when there is none)."""
    p = np.asarray(points, dtype=np.float64)
    m = np.asarray(inward, dtype=np.float64)
    r0 = np.asarray(start_radius, dtype=np.float64)
    has_start = np.isfinite(r0) & (r0 > 0)
    r = np.where(has_start, r0, float(cap))
    contact = np.where(has_start[:, None], p + 2.0 * r[:, None] * m, np.nan)
    diameter = np.full(len(p), np.nan)
    active = np.arange(len(p))
    tol = float(tol_mm)
    floor = float(floor_mm)
    for _ in range(int(max_iter)):
        if not len(active):
            break
        c = p[active] + m[active] * r[active, None]
        t_act = np.maximum(np.minimum(tol, 0.01 * r[active]), floor)
        d, q, _ = query(c, r[active] - t_act) if bounded else query(c)
        done = d >= r[active] - t_act
        diameter[active[done]] = 2.0 * r[active[done]]
        nxt = active[~done]
        if len(nxt):
            v = q[~done] - p[nxt]
            den = 2.0 * np.einsum("ij,ij->i", v, m[nxt])
            num = np.einsum("ij,ij->i", v, v)
            with np.errstate(divide="ignore", invalid="ignore"):
                new_r = np.where(den > 0, num / den, 0.0)
            contact[nxt] = q[~done]
            # no progress: the nearest point is (numerically) the sample itself; end at the smaller ball
            stuck = ~(new_r < r[nxt] - 0.25 * t_act[~done])
            diameter[nxt[stuck]] = 2.0 * np.clip(new_r[stuck], 0.0, r[nxt[stuck]])
            r[nxt[~stuck]] = new_r[~stuck]
            nxt = nxt[~stuck]
        active = nxt
    if len(active):
        diameter[active] = 2.0 * r[active]
    radius = 0.5 * diameter
    centre = p + m * radius[:, None]
    u = p - centre
    w = contact - centre
    with np.errstate(divide="ignore", invalid="ignore"):
        cosang = np.einsum("ij,ij->i", u, w) / (np.linalg.norm(u, axis=1) * np.linalg.norm(w, axis=1))
    angle = np.degrees(np.arccos(np.clip(cosang, -1.0, 1.0)))
    angle = np.where(np.isfinite(angle), angle, 0.0)
    # balls of a few floor tolerances are not resolved (their contact is no tangency): edges
    diameter = np.where((angle >= float(min_angle_deg)) & (diameter > 400.0 * floor), diameter, np.nan)
    return diameter, angle


def sphere_thickness(
    index: SurfaceIndex,
    points: np.ndarray,
    normals: np.ndarray,
    start_radius: np.ndarray,
    *,
    of: str = "material",
    tol_mm: float = 1e-3,
    box: tuple[np.ndarray, np.ndarray] | None = None,
    fallback: np.ndarray | None = None,
    max_iter: int = 60,
) -> np.ndarray:
    """Per-sample diameter of the largest sphere inscribed in the material (of="material", growing along -normal)
    or in the empty space (of="gap", along +normal) that touches the sample. Edge samples (the sphere is stopped by
    an adjacent face, see shrinking_balls) take `fallback` (the ray thickness; nan without one); gap spheres that
    reach outside `box` before meeting the model again have no opposite wall (nan)."""
    p = np.asarray(points, dtype=np.float64)
    m = np.asarray(normals, dtype=np.float64) * (-1.0 if of == "material" else 1.0)
    r0 = np.asarray(start_radius, dtype=np.float64)
    if box is not None:
        lo, hi = (np.asarray(x, dtype=np.float64) for x in box)
        cap = 0.5 * float(np.linalg.norm(hi - lo))
    else:
        lo = hi = None
        cap = float(np.nanmax(r0[np.isfinite(r0)])) if np.isfinite(r0).any() else 1.0
    floor = max(1e-9, 1e-8 * cap)

    def within(centres: np.ndarray, radius: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        return index.query(centres, upper=np.maximum(radius, 0.0), early=radius)

    out, _ = shrinking_balls(
        within, p, m, np.minimum(r0, cap), cap=cap, tol_mm=tol_mm, floor_mm=floor, max_iter=max_iter, bounded=True
    )
    edge = ~np.isfinite(out)
    if of == "gap" and lo is not None and hi is not None:
        radius = 0.5 * out
        centre = p + m * radius[:, None]
        out = np.where(_box_distance(centre, lo, hi) >= radius - tol_mm, out, np.nan)
    if fallback is not None:
        out = np.where(edge, np.asarray(fallback, dtype=np.float64), out)
    return out


# --- layer -----------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class LayerSamples:
    """Boundary samples of the layer sections: 3D points, in-plane outward normals, weights (mm2) and widths."""

    points: np.ndarray
    normals: np.ndarray
    weight: np.ndarray
    values: np.ndarray


def _loops(cs: Any) -> list[np.ndarray]:
    return [np.asarray(poly, dtype=np.float64) for poly in cs.to_polygons() if len(poly) >= 3]


def layer_thickness(
    manifold: manifold3d.Manifold,
    z_levels: np.ndarray,
    layer_mm: float,
    spacing_mm: float,
    *,
    of: str = "material",
    tol_mm: float = 1e-3,
) -> LayerSamples:
    """In-plane widths along the boundary of exact sections at z_levels (each standing for layer_mm of height):
    the largest disk inside the section (material) or inside the bounding rectangle minus the section (gap) that
    touches the boundary sample; samples about spacing_mm apart, weight = boundary length x layer_mm."""
    b = manifold.bounding_box()
    lo2, hi2 = np.array([b[0], b[1]]), np.array([b[3], b[4]])
    pts_all, nrm_all, w_all, val_all = [], [], [], []
    for z in np.asarray(z_levels, dtype=np.float64):
        loops = _loops(manifold.slice(float(z)))
        if not loops:
            continue
        segs_a = np.concatenate([lp for lp in loops])
        segs_b = np.concatenate([np.roll(lp, -1, axis=0) for lp in loops])
        index = SegmentIndex(segs_a, segs_b)
        length = np.linalg.norm(segs_b - segs_a, axis=1)
        k = np.maximum(1, np.ceil(length / spacing_mm)).astype(np.int64)
        rep = np.repeat(np.arange(len(segs_a)), k)
        frac = (np.concatenate([np.arange(c) for c in k]) + 0.5) / k[rep]
        pa, pb = segs_a[rep], segs_b[rep]
        pts = pa + (pb - pa) * frac[:, None]
        tangent = (pb - pa) / np.where(length[rep] > 0, length[rep], 1.0)[:, None]
        # CrossSection polygons: outer loops counter-clockwise, holes clockwise, so material lies on the left
        outward = np.column_stack([tangent[:, 1], -tangent[:, 0]])
        weight = (length[rep] / k[rep]) * float(layer_mm)
        start = _ray2d(index, pts, outward, of=of, lo=lo2, hi=hi2)
        widths = _disk_widths(index, pts, outward, start, of=of, tol_mm=tol_mm, lo=lo2, hi=hi2)
        pts_all.append(np.column_stack([pts, np.full(len(pts), z)]))
        nrm_all.append(np.column_stack([outward, np.zeros(len(pts))]))
        w_all.append(weight)
        val_all.append(widths)
    if not pts_all:
        z3 = np.zeros((0, 3))
        return LayerSamples(z3, z3.copy(), np.zeros(0), np.zeros(0))
    return LayerSamples(
        np.concatenate(pts_all), np.concatenate(nrm_all), np.concatenate(w_all), np.concatenate(val_all)
    )


def _ray2d(
    index: SegmentIndex, pts: np.ndarray, outward: np.ndarray, *, of: str, lo: np.ndarray, hi: np.ndarray
) -> np.ndarray:
    """Half the in-plane ray width (an upper bound of the inscribed disk radius); inf where nothing is hit."""
    d = -outward if of == "material" else outward
    a, b = index.a, index.b
    out = np.full(len(pts), np.inf)
    for s0 in range(0, len(pts), 2048):
        p = pts[s0 : s0 + 2048]
        dd = d[s0 : s0 + 2048]
        # ray p + t dd against every segment a + u (b - a): solve with 2D cross products
        e = b - a
        w = a[None, :, :] - p[:, None, :]
        den = dd[:, None, 0] * e[None, :, 1] - dd[:, None, 1] * e[None, :, 0]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (w[:, :, 0] * e[None, :, 1] - w[:, :, 1] * e[None, :, 0]) / den
            u = (w[:, :, 0] * dd[:, None, 1] - w[:, :, 1] * dd[:, None, 0]) / den
        ok = (np.abs(den) > 1e-15) & (u >= 0) & (u <= 1) & (t > 1e-9)
        t = np.where(ok, t, np.inf)
        out[s0 : s0 + 2048] = t.min(axis=1) / 2.0
    return out


def _disk_widths(
    index: SegmentIndex,
    pts: np.ndarray,
    outward: np.ndarray,
    start: np.ndarray,
    *,
    of: str,
    tol_mm: float,
    lo: np.ndarray,
    hi: np.ndarray,
    max_iter: int = 40,
) -> np.ndarray:
    """In-plane disk diameters (see shrinking_balls); edge samples take the in-plane ray width (2 x start); gap disks
    reaching outside the rectangle are open (nan)."""
    m = -outward if of == "material" else outward
    cap = 0.5 * float(np.linalg.norm(hi - lo))
    floor = max(1e-9, 1e-8 * cap)
    out, _ = shrinking_balls(
        index.query, pts, m, np.minimum(start, cap), cap=cap, tol_mm=tol_mm, floor_mm=floor, max_iter=max_iter
    )
    edge = ~np.isfinite(out)
    if of == "gap":
        radius = 0.5 * out
        centre = pts + m * radius[:, None]
        inside = np.minimum((centre - lo).min(axis=1), (hi - centre).min(axis=1)) >= radius - tol_mm
        out = np.where(inside, out, np.nan)
    return np.where(edge, np.where(np.isfinite(start), 2.0 * start, np.nan), out)


def layer_samples(
    mesh: Any,
    of: str,
    layer_mm: float,
    n: int,
    mask: np.ndarray | None,
    *,
    progress: Any = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """(values, weights, points, labels) of the layer method on a mesh: sections every layer_mm (at mid-layer
    heights) with boundary samples about area / n / layer apart; labels from the nearest triangle; `mask` (bool
    per triangle) keeps the samples whose nearest triangle lies in the region."""
    verts, tris, labels = mesh.arrays()
    lo, hi = mesh.bbox()
    height = hi[2] - lo[2]
    count = max(1, math.ceil(height / layer_mm - 1e-9))
    step = height / count
    z_levels = lo[2] + (np.arange(count) + 0.5) * step
    spacing = max(mesh.area_mm2() / max(n, 1) / step, 1e-3)
    if progress is not None:
        progress(0.2, f"{count} layers")
    got = layer_thickness(mesh.manifold, z_levels, step, spacing, of=of)
    if len(got.values) == 0:
        z3 = np.zeros((0, 3))
        return np.zeros(0), np.zeros(0), z3, np.zeros(0, dtype=np.uint32)
    index = SurfaceIndex(verts, tris, labels)
    _, _, src = index.query(got.points)
    sample_labels = index.labels_of(src)
    keep = np.ones(len(got.values), dtype=bool)
    if mask is not None:
        keep = mask[np.maximum(src, 0)] & (src >= 0)
    return got.values[keep], got.weight[keep], got.points[keep], sample_labels[keep]


# --- regions ---------------------------------------------------------------------------------------------------------


def body_mask(mesh: Any, brep: Any, ids: tuple[int, ...], labels: np.ndarray) -> np.ndarray:
    """Triangles of the selected bodies: B-rep solids map to their faces' labels (face id + 1); mesh bodies by
    connectivity, each connected component matched to the kernel's body order by its bounding box."""
    if brep is not None:
        wanted = {i + 1 for i in BrepTopo(brep).solid_faces(ids)}
        return np.isin(labels.astype(np.int64), sorted(wanted))
    verts, tris, _ = mesh.arrays()
    comp = components(tris, len(verts))
    bodies = mesh.body_manifolds()
    lo_c = np.full((comp.max() + 1, 3), np.inf)
    t = np.asarray(tris, dtype=np.int64)
    for k in range(3):
        np.minimum.at(lo_c, comp, verts[t[:, k]])
    keep = np.zeros(len(t), dtype=bool)
    for i in ids:
        if not 0 <= i < len(bodies):
            continue
        b = bodies[i].bounding_box()
        d = np.linalg.norm(lo_c - np.asarray(b[:3]), axis=1)
        keep |= comp == int(np.argmin(d))
    return keep


def components(tris: np.ndarray, n_verts: int) -> np.ndarray:
    """Connected component of every triangle (shared vertices)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    t = np.asarray(tris, dtype=np.int64)
    rows = np.concatenate([t[:, 0], t[:, 1], t[:, 2]])
    cols = np.concatenate([t[:, 1], t[:, 2], t[:, 0]])
    g = coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(n_verts, n_verts))
    _, lab = connected_components(g, directed=False)
    return lab[t[:, 0]]


# --- statistics and spots --------------------------------------------------------------------------------------------


def cluster_cells(points: np.ndarray, radius_mm: float) -> np.ndarray:
    """Cluster labels of points: grid cells of radius_mm, cells touching (26-neighbourhood) joined (union-find on
    the occupied cells, so dense samples cost O(n))."""
    p = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    if len(p) == 0:
        return np.zeros(0, dtype=np.int64)
    cell = np.floor((p - p.min(axis=0)) / float(radius_mm)).astype(np.int64)
    uniq, inv = np.unique(cell, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    lookup = {tuple(c): i for i, c in enumerate(uniq.tolist())}
    parent = list(range(len(uniq)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    offsets = [(dx, dy, dz) for dx in (-1, 0, 1) for dy in (-1, 0, 1) for dz in (-1, 0, 1) if (dx, dy, dz) > (0, 0, 0)]
    for i, (x, y, z) in enumerate(uniq.tolist()):
        for dx, dy, dz in offsets:
            j = lookup.get((x + dx, y + dy, z + dz))
            if j is not None:
                ri, rj = find(i), find(j)
                if ri != rj:
                    parent[max(ri, rj)] = min(ri, rj)
    roots = np.array([find(i) for i in range(len(uniq))], dtype=np.int64)
    return roots[inv]


@dataclass(frozen=True)
class Spot:
    """One thin place: the thinnest sample's position and value, the area of the cluster, and the face there."""

    at: tuple[float, float, float]
    thickness_mm: float
    area_mm2: float
    label: int

    def to_dict(self, names: NameTable | None) -> dict[str, Any]:
        ref = names.name(self.label) if names is not None and self.label else None
        out: dict[str, Any] = {"at": list(self.at), "thickness_mm": self.thickness_mm, "area_mm2": self.area_mm2}
        out["ref"] = ref
        return out


@dataclass(frozen=True)
class ThicknessStats:
    """Area-weighted statistics of per-sample thickness values."""

    n: int
    min_mm: float | None
    p05_mm: float | None
    median_mm: float | None
    max_mm: float | None
    thin_area_mm2: float
    spots: list[Spot]
    spots_total: int
    at_min: tuple[float, float, float] | None
    label_min: int


def summarize(
    values: np.ndarray,
    weights: np.ndarray,
    points: np.ndarray,
    labels: np.ndarray,
    *,
    limit_mm: float,
    top_k: int,
    merge_mm: float = 2.0,
) -> ThicknessStats:
    """min / p05 / median / max (area-weighted), the area below limit_mm and its clusters (thinnest first)."""
    v = np.asarray(values, dtype=np.float64)
    ok = np.isfinite(v)
    v, w = v[ok], np.asarray(weights, dtype=np.float64)[ok]
    pts, lab = np.asarray(points, dtype=np.float64)[ok], np.asarray(labels)[ok]
    if len(v) == 0:
        return ThicknessStats(0, None, None, None, None, 0.0, [], 0, None, 0)
    i_min = int(np.argmin(v))
    thin = v < float(limit_mm)
    spots: list[Spot] = []
    total = 0
    if thin.any():
        tp, tv, tw, tl = pts[thin], v[thin], w[thin], lab[thin]
        groups = cluster_cells(tp, merge_mm)
        for g in np.unique(groups):
            idx = np.flatnonzero(groups == g)
            j = idx[np.lexsort((tp[idx, 2], tp[idx, 1], tp[idx, 0], tv[idx]))[0]]
            spots.append(
                Spot(
                    at=(float(tp[j, 0]), float(tp[j, 1]), float(tp[j, 2])),
                    thickness_mm=float(tv[j]),
                    area_mm2=float(tw[idx].sum()),
                    label=int(tl[j]),
                )
            )
        spots.sort(key=lambda s: (round(s.thickness_mm, 9), -s.area_mm2, s.at))
        total = len(spots)
    return ThicknessStats(
        n=len(v),
        min_mm=float(v[i_min]),
        p05_mm=weighted_quantile(v, w, 0.05),
        median_mm=weighted_quantile(v, w, 0.5),
        max_mm=float(v.max()),
        thin_area_mm2=float(w[thin].sum()),
        spots=spots[: max(0, int(top_k))],
        spots_total=total,
        at_min=(float(pts[i_min, 0]), float(pts[i_min, 1]), float(pts[i_min, 2])),
        label_min=int(lab[i_min]),
    )
