"""Signed-distance grids and marching cubes for mesh.offset, mesh.hollow, the voxel fallback of mesh.repair and
sdf.lattice.

Grid. A closed mesh is voxelised by kernel.voxel (a voxel is inside when its centre lies inside the exact slice at
its height); triangles that do not form a valid manifold (repair's fallback) by vertical rays instead: every
triangle is rasterised onto the voxel columns and each crossing adds the winding change -sign(n_z) (oriented input:
inside = winding > 0, so overlapping shells unite) or 1 (unoriented: inside = odd count).

Signed distance. `sdf_mm()` of the occupancy (scipy EDT, error below one voxel) is the first estimate everywhere;
voxel centres within 3 voxels of the requested level get the exact distance to the triangles (lib.meshops.decimate
MeshDistance), signed by the occupancy. Every grid edge that crosses the level then has
exact values at both ends, so marching cubes (skimage, Lewiner) places the surface within the linear-interpolation
error of the exact distance field: far below a voxel on smooth surfaces, up to half a voxel along sharp edges and
corners of inward offsets (marching cubes cuts them).

Meshes. Marching-cubes triangles are welded (Mesh64.merge), oriented outward, validated by kernel.guards and
simplified with Manifold.simplify(voxel / 10); each triangle is labelled by the face nearest to its centroid
(offset faces keep their source face's name when their normal agrees within 20 deg, others are <feature>.round).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import manifold3d
import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel import guards
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.names import Name, NameTable
from cad_for_ai.lib.meshops.decimate import MeshDistance

__all__ = [
    "BAND_VOXELS",
    "MAX_CELLS",
    "Field",
    "auto_voxel",
    "field_from_mesh",
    "field_from_triangles",
    "hollow",
    "marching_mesh",
    "offset",
    "ticker",
]

BAND_VOXELS = 3.0  # exact distances within this many voxels of the level
MAX_CELLS = 120_000_000  # E_TOO_LARGE beyond (memory: a few float32 / bool arrays of this size)
NORMAL_DEG = 20.0  # an offset triangle keeps its source face's name when the normals agree within this


@dataclass
class Field:
    """A sampled field: values at voxel centres origin + (i + 0.5) voxel, negative inside."""

    origin: np.ndarray
    voxel: float
    values: np.ndarray  # float32 or float64 (nx, ny, nz)
    occ: np.ndarray  # bool (nx, ny, nz), inside

    def centers(self, idx: np.ndarray) -> np.ndarray:
        """Coordinates of voxel centres given (k, 3) integer indices."""
        return self.origin + (np.asarray(idx, dtype=np.float64) + 0.5) * self.voxel


def auto_voxel(lo: Any, hi: Any, reach_mm: float = 0.0, cells: float = 2.0e6) -> float:
    """A voxel size giving about `cells` cells over the box grown by reach_mm (at least 1e-3 x the diagonal)."""
    ext = np.asarray(hi, dtype=np.float64) - np.asarray(lo, dtype=np.float64) + 2.0 * abs(reach_mm)
    vol = float(np.prod(np.maximum(ext, 1e-9)))
    v = (vol / cells) ** (1.0 / 3.0)
    return max(v, 1e-3 * float(np.linalg.norm(ext)))


def _check_size(shape: tuple[int, ...], voxel: float) -> None:
    n = int(np.prod(np.asarray(shape, dtype=np.float64)))
    if n > MAX_CELLS:
        larger = float(f"{voxel * (n / MAX_CELLS) ** (1 / 3) * 1.05:.3g}")
        raise CadError(
            "E_TOO_LARGE",
            f"{n} voxels at {voxel:g} mm exceed {MAX_CELLS}",
            f"use a larger voxel_mm (about {larger:g})",
            param="voxel_mm",
            retry={"voxel_mm": larger},
        )


def ticker(ctx: Any, start: float, end: float, note: str) -> Callable[[float], None] | None:
    """A callback mapping 0..1 onto start..end of ctx.progress (a cancellation point: E_CANCELLED, E_TIMEOUT), or
    None without a ctx."""
    if ctx is None or not hasattr(ctx, "progress"):
        return None

    def tick(frac: float) -> None:
        ctx.progress(start + (end - start) * min(max(float(frac), 0.0), 1.0), note)

    return tick


def _exact_band(
    fld: Field,
    verts: np.ndarray,
    tris: np.ndarray,
    levels: tuple[float, ...],
    dist: MeshDistance | None = None,
    tick: Callable[[float], None] | None = None,
) -> MeshDistance:
    """Replace the field near each level by the exact signed distance to the triangles."""
    v = fld.voxel
    band = np.zeros(fld.values.shape, dtype=bool)
    for level in levels:
        band |= np.abs(fld.values - level) <= BAND_VOXELS * v
    idx = np.argwhere(band)
    dist = dist or MeshDistance(verts, tris, per_edge=1.0)
    if len(idx):
        d, _, _ = dist.query(fld.centers(idx), exact=True, tick=tick)
        inside = fld.occ[idx[:, 0], idx[:, 1], idx[:, 2]]
        fld.values[idx[:, 0], idx[:, 1], idx[:, 2]] = np.where(inside, -d, d)
    return dist


def field_from_mesh(
    model: MeshModel,
    voxel_mm: float,
    *,
    levels: tuple[float, ...] = (0.0,),
    pad_mm: float = 0.0,
    ctx: Any = None,
) -> tuple[Field, MeshDistance]:
    """The signed distance field of a closed mesh (kernel.voxel occupancy, exact near `levels`); the grid reaches
    pad_mm + 3 voxels beyond the bounding box. With a ctx, progress is reported (and cancellation checked) while
    the exact distances are computed."""
    from cad_for_ai.kernel.voxel import voxelize

    v = float(voxel_mm)
    lo, hi = (np.asarray(c) for c in model.bbox())
    pad = math.ceil(max(0.0, pad_mm) / v) + 3
    shape = tuple(int(k) for k in np.maximum(1, np.ceil((hi - lo) / v - 1e-9)).astype(np.int64) + 2 * pad)
    _check_size(shape, v)
    grid = voxelize(model, v, pad=pad)
    sdf = grid.sdf_mm()
    finite = np.isfinite(sdf)
    big = float(np.abs(sdf[finite]).max(initial=v)) + v if finite.any() else 1e9
    sdf = np.where(finite, sdf, np.where(grid.occ, -big, big))
    fld = Field(np.asarray(grid.origin_mm, dtype=np.float64), v, sdf.astype(np.float64), grid.occ)
    verts, tris, _ = model.arrays()
    dist = _exact_band(fld, verts, tris.astype(np.int64), levels, tick=ticker(ctx, 0.15, 0.65, "exact distances"))
    return fld, dist


def _ray_occupancy(
    verts: np.ndarray, tris: np.ndarray, origin: np.ndarray, voxel: float, shape: tuple[int, int, int], oriented: bool
) -> np.ndarray:
    """Inside voxels by vertical rays through the voxel centres (module docstring)."""
    nx, ny, nz = shape
    a, b, c = verts[tris[:, 0]], verts[tris[:, 1]], verts[tris[:, 2]]
    nrm_z = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    # ray positions nudged off the grid lines so no ray runs exactly through a triangle edge or vertex
    jitter = np.array([0.0731, 0.0393]) * voxel * 1e-3
    x0 = origin[0] + 0.5 * voxel + jitter[0]
    y0 = origin[1] + 0.5 * voxel + jitter[1]
    lo = np.minimum(np.minimum(a, b), c)
    hi = np.maximum(np.maximum(a, b), c)
    i0 = np.clip(np.ceil((lo[:, 0] - x0) / voxel), 0, nx).astype(np.int64)
    i1 = np.clip(np.floor((hi[:, 0] - x0) / voxel), -1, nx - 1).astype(np.int64)
    j0 = np.clip(np.ceil((lo[:, 1] - y0) / voxel), 0, ny).astype(np.int64)
    j1 = np.clip(np.floor((hi[:, 1] - y0) / voxel), -1, ny - 1).astype(np.int64)
    cnx = np.maximum(0, i1 - i0 + 1)
    cny = np.maximum(0, j1 - j0 + 1)
    counts = cnx * cny
    keep = (counts > 0) & (np.abs(nrm_z) > 0)
    delta = np.zeros((nx, ny, nz + 1), dtype=np.int32)
    tid_all = np.flatnonzero(keep)
    step = 2_000_000
    starts = np.cumsum(counts[tid_all]) - counts[tid_all]
    total = int(counts[tid_all].sum())
    for s in range(0, total, step):
        sel = np.flatnonzero((starts + counts[tid_all] > s) & (starts < s + step))
        tids = tid_all[sel]
        cnt = counts[tids]
        rep = np.repeat(np.arange(len(tids)), cnt)
        local = np.arange(int(cnt.sum())) - np.repeat(np.cumsum(cnt) - cnt, cnt)
        t = tids[rep]
        ii = i0[t] + local % cnx[t]
        jj = j0[t] + local // cnx[t]
        px = x0 + ii * voxel
        py = y0 + jj * voxel
        ax, ay, bx, by, cx, cy = a[t, 0], a[t, 1], b[t, 0], b[t, 1], c[t, 0], c[t, 1]
        w0 = (bx - px) * (cy - py) - (by - py) * (cx - px)
        w1 = (cx - px) * (ay - py) - (cy - py) * (ax - px)
        w2 = (ax - px) * (by - py) - (ay - py) * (bx - px)
        inside = ((w0 >= 0) & (w1 >= 0) & (w2 >= 0)) | ((w0 <= 0) & (w1 <= 0) & (w2 <= 0))
        if not inside.any():
            continue
        t, ii, jj = t[inside], ii[inside], jj[inside]
        w0, w1, w2 = w0[inside], w1[inside], w2[inside]
        tot = w0 + w1 + w2
        z = (w0 * a[t, 2] + w1 * b[t, 2] + w2 * c[t, 2]) / tot
        k = np.clip(np.ceil((z - origin[2]) / voxel - 0.5), 0, nz).astype(np.int64)
        w = (-np.sign(nrm_z[t])).astype(np.int32) if oriented else np.ones(len(t), dtype=np.int32)
        np.add.at(delta, (ii, jj, k), w)
    wind = np.cumsum(delta[:, :, :nz], axis=2)
    return wind > 0 if oriented else (wind % 2) == 1


def field_from_triangles(
    verts: np.ndarray, tris: np.ndarray, voxel_mm: float, *, oriented: bool, pad: int = 3, ctx: Any = None
) -> tuple[Field, MeshDistance]:
    """The signed distance field of any closed triangle set (ray winding or parity occupancy, exact near 0)."""
    from scipy.ndimage import distance_transform_edt

    v = float(voxel_mm)
    vv = np.asarray(verts, dtype=np.float64)
    tt = np.asarray(tris, dtype=np.int64)
    lo, hi = vv.min(axis=0), vv.max(axis=0)
    shape = tuple(int(k) for k in np.maximum(1, np.ceil((hi - lo) / v - 1e-9)).astype(np.int64) + 2 * pad)
    _check_size(shape, v)
    origin = lo - pad * v
    occ = _ray_occupancy(vv, tt, origin, v, shape, oriented)  # type: ignore[arg-type]
    if not occ.any():
        raise CadError("E_GEOM_EMPTY", "the triangles enclose no voxel", "use a smaller voxel or close the surface")
    sdf = np.where(occ, -(distance_transform_edt(occ) - 0.5), distance_transform_edt(~occ) - 0.5) * v
    fld = Field(origin, v, sdf.astype(np.float64), occ)
    dist = _exact_band(fld, vv, tt, (0.0,), tick=ticker(ctx, 0.3, 0.65, "exact distances"))
    return fld, dist


def marching_mesh(
    fld: Field,
    level: float,
    *,
    feature: str,
    labeler: Callable[[np.ndarray, np.ndarray], tuple[np.ndarray, NameTable]] | None = None,
    simplify: bool = True,
    what: str = "surface",
    ctx: Any = None,
    empty: tuple[str, str | None] = ("use a smaller offset", "distance_mm"),
) -> MeshModel:
    """The closed mesh of {values <= level} by marching cubes (module docstring). labeler(centroids, normals) ->
    (labels, names) names the triangles; without it every triangle is "<feature>.<what>". empty = (fix, param) of
    the E_GEOM_EMPTY raised when nothing lies inside the level (the caller knows which parameter to change)."""
    from skimage.measure import marching_cubes

    v = fld.voxel
    vals = fld.values
    if not (vals < level).any():
        raise CadError(
            "E_GEOM_EMPTY", f"{feature}: nothing lies inside the level {level:g} mm", empty[0], param=empty[1]
        )
    if not (vals > level).any():
        raise CadError("E_GEOM_EMPTY", f"{feature}: the level {level:g} mm fills the grid", "check the input")
    if ctx is not None:
        ctx.progress(0.7, "marching cubes")
    padded = np.pad(vals, 1, mode="constant", constant_values=float(max(vals.max(), level) + v))
    lev = float(level) + 1e-7 * v  # never exactly on a sample value (degenerate triangles)
    verts, faces, _, _ = marching_cubes(padded, level=lev, spacing=(v, v, v), allow_degenerate=False)
    verts = verts - v + fld.origin + 0.5 * v
    faces = np.asarray(faces, dtype=np.int64)
    m = _closed(verts, faces, feature)
    if m.volume() < 0:
        m = _closed(verts, faces[:, ::-1], feature)
    try:
        m = guards.checked(m, op=f"{feature}: marching cubes", ctx=ctx)
    except CadError as exc:
        if exc.code != "E_GEOM_EMPTY":
            raise
        raise CadError("E_GEOM_EMPTY", str(exc.msg), empty[0], param=empty[1]) from exc
    if simplify:
        m = guards.checked(m.simplify(v / 10.0), op=f"{feature}: simplify", sliver_mm3=0.0)
    base = MeshModel.from_manifold(m, feature=feature, role=what)
    if labeler is None:
        return base
    pv, pt, _ = base.arrays()
    tri = pv[pt.astype(np.int64)]
    cen = tri.mean(axis=1)
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    nrm /= np.maximum(np.linalg.norm(nrm, axis=1), 1e-300)[:, None]
    labels, names = labeler(cen, nrm)
    return base.relabel(labels.astype(np.uint32), names)


def _closed(verts: np.ndarray, faces: np.ndarray, feature: str) -> manifold3d.Manifold:
    try:
        mesh = manifold3d.Mesh64(
            vert_properties=np.ascontiguousarray(verts, dtype=np.float64),
            tri_verts=np.ascontiguousarray(faces, dtype=np.uint64),
        )
        mesh = mesh.merge(1e-9 * max(1.0, float(np.abs(verts).max())))
        m = manifold3d.Manifold(mesh)
    except manifold3d.ManifoldError as exc:
        raise CadError(
            "E_GEOM_OP_FAILED", f"{feature}: the marching-cubes surface is not closed ({exc})", "change voxel_mm"
        ) from exc
    if m.status() != manifold3d.Error.NoError:
        raise CadError(
            "E_GEOM_OP_FAILED",
            f"{feature}: the marching-cubes surface is not a valid manifold ({m.status().name})",
            "change voxel_mm slightly",
        )
    return m


def nearest_labeler(
    model: MeshModel, dist: MeshDistance, *, feature: str, new_role: str, keep_deg: float | None = NORMAL_DEG
) -> Callable[[np.ndarray, np.ndarray], tuple[np.ndarray, NameTable]]:
    """Name triangles after the source face nearest to their centroid; with keep_deg, only when their normal is
    within keep_deg of that face's normal, else "<feature>.<new_role>"."""
    sv, st, slab = model.arrays()
    sn = np.cross(sv[st[:, 1]] - sv[st[:, 0]], sv[st[:, 2]] - sv[st[:, 0]]).astype(np.float64)
    sn /= np.maximum(np.linalg.norm(sn, axis=1), 1e-300)[:, None]

    def label(cen: np.ndarray, nrm: np.ndarray) -> tuple[np.ndarray, NameTable]:
        _, tri, _ = dist.query(cen)
        names = model.names.copy()
        new_label = names.next_label()
        out = slab[tri].astype(np.int64)
        if keep_deg is not None:
            agree = np.einsum("ij,ij->i", sn[tri], nrm) >= math.cos(math.radians(keep_deg))
            out = np.where(agree, out, new_label)
        out = np.where(out == 0, new_label, out)
        if (out == new_label).any():
            names.add(str(Name.parse(f"{feature}.{new_role}")), [new_label])
        present = {int(x) for x in np.unique(out)}
        return out, names.subset(present)

    return label


def _distance_to_surface(fld: Field, verts: np.ndarray, tris: np.ndarray) -> np.ndarray:
    """Approximate distance from every voxel centre to triangles: the EDT to the voxels the triangles pass through
    (marked by points half a voxel apart; error below about one voxel)."""
    from scipy.ndimage import distance_transform_edt

    from cad_for_ai.lib.meshops.decimate import grid_points

    pts = grid_points(verts, tris, 0.5 * fld.voxel)
    idx = np.floor((pts - fld.origin) / fld.voxel).astype(np.int64)
    ok = np.all((idx >= 0) & (idx < np.asarray(fld.values.shape)), axis=1)
    marks = np.zeros(fld.values.shape, dtype=bool)
    marks[idx[ok, 0], idx[ok, 1], idx[ok, 2]] = True
    if not marks.any():
        return np.full(fld.values.shape, np.inf)
    return distance_transform_edt(~marks) * fld.voxel


def offset(model: MeshModel, distance_mm: float, voxel_mm: float, *, feature: str, ctx: Any = None) -> MeshModel:
    """The solid offset by distance_mm (outward > 0, inward < 0) from the exact-band signed distance field."""
    d = float(distance_mm)
    fld, dist = field_from_mesh(model, voxel_mm, levels=(d,), pad_mm=max(d, 0.0), ctx=ctx)
    if d == 0.0:
        return model
    lab = nearest_labeler(model, dist, feature=feature, new_role="round")
    empty = ("use a smaller inward distance_mm (or a finer voxel_mm for thin parts)", "distance_mm")
    return marching_mesh(fld, d, feature=feature, labeler=lab, ctx=ctx, empty=empty)


def hollow(
    model: MeshModel,
    wall_mm: float,
    voxel_mm: float,
    *,
    feature: str,
    open_labels: tuple[int, ...] = (),
    ctx: Any = None,
) -> tuple[MeshModel, MeshModel]:
    """(hollowed model, cavity solid): the cavity is {distance to the kept faces >= wall_mm} inside the model (with
    open faces, the distance ignores them and the cavity reaches 3 voxels beyond them, so the cut opens them); the
    result is the exact boolean model - cavity, whose cavity faces are "<feature>.inner"."""
    w = float(wall_mm)
    v = float(voxel_mm)
    fld, _ = field_from_mesh(model, v, levels=(-w,), pad_mm=0.0, ctx=ctx)
    if open_labels:
        verts, tris, labels = model.arrays()
        opened = np.isin(labels, np.asarray(open_labels, dtype=np.uint32))
        if opened.all():
            raise CadError("E_PARAM_RANGE", "every face is open", "keep at least one face closed", param="open_faces")
        kept_tris = tris[~opened].astype(np.int64)
        keep_dist = MeshDistance(verts, kept_tris, per_edge=1.0)
        approx_keep = _distance_to_surface(fld, verts, kept_tris)
        near_open = _distance_to_surface(fld, verts, tris[opened].astype(np.int64)) <= BAND_VOXELS * v
        region = fld.occ | near_open
        # cavity field: wall - distance to the kept faces (<= 0 in the cavity), inside the model or near open faces
        cav = np.where(region, w - approx_keep, 1e9)
        idx = np.argwhere(region & (np.abs(cav) <= BAND_VOXELS * v))
        if len(idx):
            d_keep, _, _ = keep_dist.query(fld.centers(idx), exact=True, tick=ticker(ctx, 0.65, 0.7, "open faces"))
            cav[idx[:, 0], idx[:, 1], idx[:, 2]] = w - d_keep
        fld = Field(fld.origin, v, cav, fld.occ)
        level = 0.0
    else:
        level = -w
    # the cavity is an intermediate solid: specks marching cubes leaves in it are dropped without a user warning
    # (W_SLIVERS_REMOVED would claim the model lost geometry); the guard on the final boolean still applies
    with guards.collect_warnings():
        empty = ("use a thinner wall_mm (or a finer voxel_mm): no point lies that far from the faces", "wall_mm")
        cavity = marching_mesh(fld, level, feature=feature, what="inner", empty=empty)
    out = model.boolean(cavity, "cut", feature=feature, ctx=ctx)
    return out, cavity
