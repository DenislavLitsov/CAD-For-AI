"""measure.thickness: local wall (or gap) thickness by inward rays, inscribed spheres or per-layer widths."""

from __future__ import annotations

import math
from typing import Annotated, Any, Literal

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import EntitySel, PosLength, Range, SolidIn
from cad_for_ai.lib.measure import thickness as lt
from cad_for_ai.lib.measure.deviation import Samples, SurfaceIndex, project_to_brep, surface_samples

_TESTS = "tests/ops/measure/test_thickness.py::"


@op(
    "measure.thickness",
    version="1.0.0",
    returns={
        "min_mm": Metric("mm", "thinnest sampled wall (or gap)", priority=0),
        "p05_mm": Metric("mm", "5th percentile, area-weighted"),
        "median_mm": Metric("mm", "median, area-weighted", priority=0),
        "max_mm": Metric("mm", "thickest sampled wall (or gap)"),
        "thin_area_mm2": Metric("mm2", "surface area whose thickness is below limit_mm", priority=0),
        "spots": Metric("table", "thin places below limit_mm: n and top [at, thickness_mm, area_mm2, ref]", "map"),
    },
    accepts=("mesh", "brep"),
    cost="slow",
    stability="stable",
    errors=("E_REF_NOT_FOUND", "E_PARAM_TYPE", "E_PARAM_RANGE", "E_GEOM_EMPTY", "E_KERNEL_MISMATCH"),
    keywords=("wall", "thin", "thinnest", "gap", "slot", "minimum wall", "inscribed sphere", "width"),
    validated_by=(
        _TESTS + "test_tube_brep_ray_is_two_within_chord",
        _TESTS + "test_tube_brep_sphere_within_half_voxel",
        _TESTS + "test_hollow_sphere_is_ro_minus_ri",
        _TESTS + "test_shelled_box_ray_is_two",
        _TESTS + "test_two_plates_gap_is_one_and_a_half",
        _TESTS + "test_layer_method_reads_in_plane_width",
        _TESTS + "test_region_limits_the_samples",
        _TESTS + "test_spots_name_the_thin_face",
    ),
    examples=[
        Example(
            {"model": "fixture:tube", "limit_mm": 2.5, "samples": 4000},
            expect={"min_mm": (2.0, 0.01)},
            note="a 64-gon-free tube 20/16: walls 2 mm by inward rays",
        )
    ],
)
def thickness(
    ctx: Ctx,
    model: SolidIn,
    of: Literal["material", "gap"] = "material",
    method: Literal["ray", "sphere", "layer"] = "ray",
    limit_mm: PosLength = 0.8,
    region: EntitySel | None = None,
    voxel_mm: PosLength | None = None,
    samples: Annotated[int, Range(ge=10, le=2_000_000)] = 20000,
    top_k: Annotated[int, Range(ge=0, le=100)] = 5,
) -> Result:
    """Measure local wall (or gap) thickness and list the thinnest places.

    Args:
        model: the solid (a B-rep is sampled on its exact faces and ray-cast on its tessellation).
        of: material (walls) or gap (the empty space inside the bounding box: slots, resin and powder gaps).
        method: ray (along the normal), sphere (largest inscribed sphere) or layer (in-plane width per layer).
        limit_mm: walls (or gaps) thinner than this are thin: thin_area_mm2 and spots.
        region: faces or bodies to measure on, e.g. "faces(z>10)" or a tag; default the whole surface.
        voxel_mm: sphere: resolution of the inscribed-sphere search; layer: layer spacing; default limit_mm / 4.
        samples: surface samples (area-weighted, deterministic).
        top_k: thin spots listed (worst first).

    Notes:
        Values are exact per sample on the (tessellated) surface; the minimum is over the samples, so features
        smaller than the sample spacing can be missed (raise samples). Gap samples without an opposite wall (the
        ray, sphere or disk leaves the bounding box first) are not gaps. Accuracy: ray and layer the chord
        tolerance of a tessellated B-rep; sphere max(chord tolerance, voxel_mm / 2).
    """
    loaded = ctx.load(model)
    mesh, brep, chord = _as_mesh(ctx, loaded)
    verts, tris, labels = mesh.arrays()
    tri_mask = _region_mask(ctx, region, loaded, mesh, brep, labels)
    voxel = float(voxel_mm) if voxel_mm is not None else float(limit_mm) / 4.0
    lo, hi = (np.asarray(c, dtype=np.float64) for c in mesh.bbox())
    size = float(np.linalg.norm(hi - lo)) or 1.0
    standoff = max(1e-7 * size, 1e-9)
    ctx.progress(0.05, "sampling")
    if method == "layer":
        values, weights, points, sample_labels = _layer(
            ctx, mesh, of, voxel, int(samples), tri_mask, labels, verts, tris, region is not None
        )
    else:
        # rays start on the exact B-rep faces (exact normals); spheres touch the tessellation they are tested on
        smp = _samples(mesh, brep if method == "ray" else None, verts, tris, labels, int(samples), tri_mask)
        if of == "gap":
            outward_open = _on_box_face(smp, lo, hi, standoff)
            smp = smp.subset(~outward_open)
        if len(smp) == 0:
            raise CadError("E_GEOM_EMPTY", "no surface samples to measure", "widen the region or raise samples")
        ctx.progress(0.2, f"{len(smp)} rays")
        lift = standoff + (2.0 * chord if method == "ray" else 0.0)
        ray = lt.ray_thickness(mesh.manifold, smp.points, smp.normals, of=of, standoff_mm=lift)
        if method == "ray":
            values = ray
        else:
            ctx.progress(0.5, "inscribed spheres")
            finite = ray[np.isfinite(ray)]
            depth = float(np.median(finite)) if len(finite) else size / 20.0
            index = SurfaceIndex(verts, tris, labels, max_edge=max(min(depth, size / 20.0), size / 400.0))
            tol = max(min(voxel / 10.0, 1e-3), 1e-7 * size)
            values = lt.sphere_thickness(
                index,
                smp.points,
                smp.normals,
                ray / 2.0,
                of=of,
                tol_mm=tol,
                box=(lo, hi) if of == "gap" else None,
            )
        weights, points, sample_labels = smp.weight, smp.points, smp.labels
    ctx.progress(0.9, "statistics")
    stats = lt.summarize(values, weights, points, sample_labels, limit_mm=float(limit_mm), top_k=int(top_k))
    if stats.n == 0:
        what = "no sample has an opposite wall inside the bounding box" if of == "gap" else "no ray left the solid"
        raise CadError("E_GEOM_EMPTY", f"measure.thickness: {what}", "check the model and the region", param="of")
    spots = [s.to_dict(mesh.names) for s in stats.spots]
    data: dict[str, Any] = {
        "min_mm": stats.min_mm,
        "p05_mm": stats.p05_mm,
        "median_mm": stats.median_mm,
        "max_mm": stats.max_mm,
        "thin_area_mm2": stats.thin_area_mm2,
        "spots": {"n": stats.spots_total, "top": spots},
    }
    where = mesh.names.name(stats.label_min) if stats.label_min else None
    noun = "gap" if of == "gap" else "wall"
    summary = (
        f"min {noun} {stats.min_mm:.3f} mm{' at ' + where if where else ''}, median {stats.median_mm:.3f} mm; "
        f"{stats.spots_total} spots below {float(limit_mm):g} mm ({method}, {stats.n} samples)"
    )
    accuracy: dict[str, float] = {"abs_mm": max(chord, 1e-3)}
    if method == "sphere":
        accuracy = {"abs_mm": max(chord, voxel / 2.0), "voxel_mm": voxel}
    elif method == "layer":
        accuracy["voxel_mm"] = voxel
    return Result(data=data, summary=summary[:160], method="sampled", accuracy=accuracy)


def _as_mesh(ctx: Ctx, loaded: Any) -> tuple[Any, Any, float]:
    """(mesh, B-rep or None, chord tolerance): B-reps are tessellated at settings.tess_tol_mm (2.4) and their samples
    later moved onto the exact faces; meshes are used as they are (chord 0)."""
    kind = getattr(loaded, "kind", None)
    if kind == "mesh":
        return loaded, None, 0.0
    if kind == "brep":
        from cad_for_ai.kernel import convert

        mesh = convert.to_mesh(
            loaded,
            tol_mm=float(ctx.settings.tess_tol_mm),
            angle_deg=float(ctx.settings.tess_angle_deg),
            max_tris=int(ctx.settings.max_tris),
            ctx=ctx,
        )
        tess = mesh.provenance.tess if mesh.provenance is not None else None
        chord = float(tess["tol_mm"]) if tess and "tol_mm" in tess else float(ctx.settings.tess_tol_mm)
        return mesh, loaded, chord
    raise CadError(
        "E_KERNEL_MISMATCH",
        f"measure.thickness measures solids (mesh or brep), not a {kind} model",
        "pass a solid; repair a surface with mesh.repair first",
        param="model",
    )


def _region_mask(
    ctx: Ctx, region: str | None, loaded: Any, mesh: Any, brep: Any, labels: np.ndarray
) -> np.ndarray | None:
    """Triangles of the region (faces or bodies), or None for the whole surface."""
    if region is None:
        return None
    sel = ctx.entities(region, loaded)
    if sel.kind == "face":
        wanted = np.asarray(sel.ids, dtype=np.int64) + (1 if brep is not None else 0)
        return np.isin(labels.astype(np.int64), wanted)
    if sel.kind == "body":
        return _body_mask(mesh, brep, sel.ids, labels)
    raise CadError(
        "E_PARAM_TYPE",
        f"region selects {sel.kind}s; measure.thickness needs faces or bodies",
        "select faces, e.g. faces(z>10), or bodies",
        param="region",
    )


def _body_mask(mesh: Any, brep: Any, ids: tuple[int, ...], labels: np.ndarray) -> np.ndarray:
    """Triangles of the selected bodies: B-rep solids map to their faces' labels; mesh bodies by connectivity."""
    if brep is not None:
        from OCP.TopAbs import TopAbs_FACE, TopAbs_SOLID
        from OCP.TopExp import TopExp_Explorer

        from cad_for_ai.kernel.brep import _imap

        smap = _imap(brep.solid(), TopAbs_SOLID)
        topo = brep._topo()
        wanted = set()
        for i in ids:
            if not 0 <= i < smap.Extent():
                continue
            ex = TopExp_Explorer(smap.FindKey(i + 1), TopAbs_FACE)
            while ex.More():
                fid = topo.face_id(ex.Current())
                if fid >= 0:
                    wanted.add(fid + 1)
                ex.Next()
        return np.isin(labels.astype(np.int64), sorted(wanted))
    verts, tris, _ = mesh.arrays()
    comp = _components(tris, len(verts))
    bodies = mesh.body_manifolds()
    # match each connected component to a body by its bounding box (the kernel's one body order)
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


def _components(tris: np.ndarray, n_verts: int) -> np.ndarray:
    """Connected component of every triangle (shared vertices)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    t = np.asarray(tris, dtype=np.int64)
    rows = np.concatenate([t[:, 0], t[:, 1], t[:, 2]])
    cols = np.concatenate([t[:, 1], t[:, 2], t[:, 0]])
    g = coo_matrix((np.ones(len(rows)), (rows, cols)), shape=(n_verts, n_verts))
    _, lab = connected_components(g, directed=False)
    return lab[t[:, 0]]


def _samples(
    mesh: Any, brep: Any, verts: np.ndarray, tris: np.ndarray, labels: np.ndarray, n: int, mask: np.ndarray | None
) -> Samples:
    smp = surface_samples(verts, tris, labels, n, mask=mask)
    if brep is not None and len(smp):
        pts, nrm, _ = project_to_brep(brep, smp.points, smp.normals, smp.labels)
        smp = Samples(pts, nrm, smp.tri, smp.labels, smp.weight)
    return smp


def _on_box_face(smp: Samples, lo: np.ndarray, hi: np.ndarray, tol: float) -> np.ndarray:
    """Samples on a bounding-box face whose normal points out of the box: no empty space in front of them."""
    out = np.zeros(len(smp), dtype=bool)
    for axis in range(3):
        out |= (smp.points[:, axis] <= lo[axis] + tol) & (smp.normals[:, axis] < -0.5)
        out |= (smp.points[:, axis] >= hi[axis] - tol) & (smp.normals[:, axis] > 0.5)
    return out


def _layer(
    ctx: Ctx,
    mesh: Any,
    of: str,
    layer_mm: float,
    n: int,
    mask: np.ndarray | None,
    labels: np.ndarray,
    verts: np.ndarray,
    tris: np.ndarray,
    restricted: bool,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Layer widths on sections every layer_mm (at mid-layer heights) with their nearest-face labels."""
    lo, hi = mesh.bbox()
    height = hi[2] - lo[2]
    count = max(1, math.ceil(height / layer_mm - 1e-9))
    step = height / count
    z_levels = lo[2] + (np.arange(count) + 0.5) * step
    spacing = max(mesh.area_mm2() / max(n, 1) / step, 1e-3)
    ctx.progress(0.2, f"{count} layers")
    got = lt.layer_thickness(mesh.manifold, z_levels, step, spacing, of=of)
    if len(got.values) == 0:
        raise CadError("E_GEOM_EMPTY", "the model has no sections", "check the model", param="model")
    index = SurfaceIndex(verts, tris, labels)
    _, _, src = index.query(got.points)
    sample_labels = index.labels_of(src)
    keep = np.ones(len(got.values), dtype=bool)
    if restricted and mask is not None:
        keep = mask[np.maximum(src, 0)] & (src >= 0)
    return got.values[keep], got.weight[keep], got.points[keep], sample_labels[keep]
