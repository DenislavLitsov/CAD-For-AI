"""measure.thickness: local wall (or gap) thickness by inward rays, inscribed spheres or per-layer widths."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING, Annotated, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import EntitySel, PosLength, Range, SolidIn

if TYPE_CHECKING:
    import numpy as np

    from cad_for_ai.lib.measure.deviation import Samples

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
    keywords=(
        "wall",
        "thin",
        "thinnest",
        "gap",
        "slot",
        "minimum wall",
        "thin walls for printing",
        "inscribed sphere",
        "width",
        "wall thickness map",
        "sample points CSV",
    ),
    validated_by=(
        _TESTS + "test_shelled_box_ray_is_two",
        _TESTS + "test_tube_brep_ray_is_two_within_chord",
        _TESTS + "test_tube_brep_sphere_within_half_voxel",
        _TESTS + "test_hollow_sphere_is_ro_minus_ri",
        _TESTS + "test_two_plates_gap_is_one_and_a_half",
        _TESTS + "test_layer_method_reads_in_plane_width",
        _TESTS + "test_region_limits_the_samples",
        _TESTS + "test_spots_name_the_thin_face",
        _TESTS + "test_thin_rod_thin_area_by_every_method",
        _TESTS + "test_sphere_and_layer_on_blocky_solids",
    ),
    examples=[
        Example(
            {"model": "fixture:tube", "limit_mm": 2.5, "samples": 4000},
            expect={"min_mm": (1.998096443, 1e-6)},
            note="the mesh tube 20/16 has 72-gon walls: 2 cos(pi/72) = 1.998096 mm by inward rays",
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
    sample_file: bool = False,
) -> Result:
    """Local wall or gap thickness and the thinnest places.

    Args:
        model: the solid.
        of: material (walls) or gap (empty space in the box).
        method: ray (normal), sphere (inscribed ball; edges by ray) or layer (in-plane).
        limit_mm: thinner is thin (thin_area_mm2, spots).
        region: faces or bodies to sample; default all.
        voxel_mm: sphere step or layer spacing; default limit_mm / 4.
        samples: surface samples.
        top_k: thin spots listed.
        sample_file: save finite samples with coordinates, thickness and area weights to files.samples (CSV).
    """
    import numpy as np

    from cad_for_ai.lib.measure import thickness as lt
    from cad_for_ai.lib.measure.deviation import SurfaceIndex, sig2_up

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
        values, weights, points, sample_labels = lt.layer_samples(
            mesh, of, voxel, int(samples), tri_mask, progress=ctx.progress
        )
        if len(values) == 0 and tri_mask is None:
            raise CadError("E_GEOM_EMPTY", "the model has no sections", "check the model", param="model")
    else:
        # rays start on the exact B-rep faces (exact normals); spheres touch the tessellation they are tested on
        smp = _samples(mesh, brep if method == "ray" else None, verts, tris, labels, int(samples), tri_mask)
        if of == "gap":
            outward_open = _on_box_face(smp, lo, hi, standoff)
            smp = smp.subset(~outward_open)
        if len(smp) == 0:
            if of == "gap":  # every sample lies on the bounding box: nothing faces empty space inside it
                raise _empty(of, method, region is not None)
            raise CadError(
                "E_GEOM_EMPTY",
                "no surface samples to measure",
                "widen the region or raise samples",
                param="region" if region is not None else "model",
            )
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
                fallback=ray,
            )
        weights, points, sample_labels = smp.weight, smp.points, smp.labels
    ctx.progress(0.9, "statistics")
    stats = lt.summarize(values, weights, points, sample_labels, limit_mm=float(limit_mm), top_k=int(top_k))
    if stats.n == 0:
        raise _empty(of, method, region is not None)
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
    spots_word = "spot" if stats.spots_total == 1 else "spots"
    summary = (
        f"min {noun} {stats.min_mm:.3f} mm{' at ' + where if where else ''}, median {stats.median_mm:.3f} mm; "
        f"{stats.spots_total} {spots_word} below {float(limit_mm):g} mm ({method}, {stats.n} samples)"
    )
    accuracy: dict[str, float] = {"abs_mm": sig2_up(max(chord, 1e-3))}
    if method == "sphere":
        accuracy = {"abs_mm": sig2_up(max(chord, voxel / 2.0)), "voxel_mm": voxel}
    elif method == "layer":
        accuracy["voxel_mm"] = voxel
    files = {}
    raw = {}
    if sample_file:
        # Use precisely the samples used by summarize, excluding rays with no opposing hit.
        finite = np.isfinite(values)
        rows = np.column_stack((points[finite], values[finite], weights[finite], sample_labels[finite]))
        output = io.BytesIO()
        np.savetxt(
            output, rows, fmt="%.17g", delimiter=",", comments="", header="x_mm,y_mm,z_mm,thickness_mm,area_mm2,label"
        )
        files["samples"] = ctx.artifact("samples", output.getvalue(), ext="csv")
        raw["samples"] = rows
    return Result(data=data, summary=summary[:160], method="sampled", accuracy=accuracy, files=files, raw=raw)


def _empty(of: str, method: str, restricted: bool) -> CadError:
    """The error when no sample got a value, worded per case."""
    if of == "gap":
        return CadError(
            "E_GEOM_EMPTY",
            "measure.thickness: no sample has an opposite wall inside the bounding box (no gap)",
            "measure of=material, or a model whose gaps lie inside its bounding box",
            param="of",
        )
    if restricted:
        return CadError(
            "E_GEOM_EMPTY",
            f"measure.thickness: no sample of the region got a {method} value",
            "widen the region, or measure the whole model",
            param="region",
        )
    what = (
        "no section sample has an in-plane width"
        if method == "layer"
        else "no ray from the surface crosses the material"
    )
    return CadError(
        "E_GEOM_EMPTY",
        f"measure.thickness: {what} (an open or inside-out mesh?)",
        "check the model with mesh.check, or repair it with mesh.repair",
        param="model",
    )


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
    import numpy as np

    from cad_for_ai.lib.measure import thickness as lt

    if region is None:
        return None
    sel = ctx.entities(region, loaded)
    if sel.kind == "face":
        wanted = np.asarray(sel.ids, dtype=np.int64) + (1 if brep is not None else 0)
        return np.isin(labels.astype(np.int64), wanted)
    if sel.kind == "body":
        return lt.body_mask(mesh, brep, sel.ids, labels)
    raise CadError(
        "E_PARAM_TYPE",
        f"region selects {sel.kind}s; measure.thickness needs faces or bodies",
        "select faces, e.g. faces(z>10), or bodies",
        param="region",
    )


def _samples(
    mesh: Any, brep: Any, verts: np.ndarray, tris: np.ndarray, labels: np.ndarray, n: int, mask: np.ndarray | None
) -> Samples:
    from cad_for_ai.lib.measure.deviation import Samples, project_to_brep, surface_samples

    smp = surface_samples(verts, tris, labels, n, mask=mask)
    if brep is not None and len(smp):
        pts, nrm, _ = project_to_brep(brep, smp.points, smp.normals, smp.labels)
        smp = Samples(pts, nrm, smp.tri, smp.labels, smp.weight)
    return smp


def _on_box_face(smp: Samples, lo: np.ndarray, hi: np.ndarray, tol: float) -> np.ndarray:
    """Samples on a bounding-box face whose normal points out of the box: no empty space in front of them."""
    import numpy as np

    out = np.zeros(len(smp), dtype=bool)
    for axis in range(3):
        out |= (smp.points[:, axis] <= lo[axis] + tol) & (smp.normals[:, axis] < -0.5)
        out |= (smp.points[:, axis] >= hi[axis] - tol) & (smp.normals[:, axis] > 0.5)
    return out
