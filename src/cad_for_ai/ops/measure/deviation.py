"""measure.deviation: Hausdorff and signed deviation between two models, a scan and a model, or two outlines."""

from __future__ import annotations

import io
import math
from typing import TYPE_CHECKING, Annotated, Any, Literal

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import GeomIn, Range

if TYPE_CHECKING:
    import numpy as np

    from cad_for_ai.lib.measure import deviation as ld

register_error(
    "W_DEVIATION_UNSIGNED",
    exit=0,
    fix="give a a surface or normals (a mesh, B-rep or a scan with normals)",
    doc="both are point clouds and a has no normals: deviations are unsigned",
    critical=True,
    marker="unsigned",
)

_TESTS = "tests/ops/measure/test_deviation.py::"
_2D = ("sketch", "flat")


@op(
    "measure.deviation",
    version="1.0.0",
    returns={
        "hausdorff_mm": Metric(
            "mm", "largest distance either way; a cloud against a surface: from the cloud's points", priority=0
        ),
        "a_to_b_max_mm": Metric("mm", "largest distance from a (samples and vertices, points or outline) to b"),
        "b_to_a_max_mm": Metric("mm", "largest distance from b (samples and vertices, points or outline) to a"),
        "mean_mm": Metric(
            "mm", "area-weighted mean deviation of b from a (signed: + where b lies outside a)", priority=0
        ),
        "rms_mm": Metric("mm", "root mean square deviation of b from a"),
        "p95_mm": Metric("mm", "95th percentile of |deviation| of b from a"),
        "overlap_ratio": Metric("ratio", "area (2D) or volume (solids) of a and b / of a or b; null otherwise"),
        "worst": Metric("table", "largest deviations: n and top [at, deviation_mm, ref]", "map"),
        "transform": Metric("factor", "4x4 rigid transform applied to b before measuring (align)", "list", priority=2),
    },
    accepts=("brep", "mesh", "surface", "pointcloud", "sketch", "flat"),
    cost="slow",
    stability="stable",
    errors=("E_KERNEL_MISMATCH", "E_GEOM_EMPTY", "E_PARAM_RANGE"),
    keywords=("hausdorff", "scan", "compare", "difference", "tolerance", "inspection", "point cloud", "icp", "align"),
    validated_by=(
        _TESTS + "test_signed_map_file",
        _TESTS + "test_spheres_r10_r105",
        _TESTS + "test_concentric_spheres_signed",
        _TESTS + "test_sphere_vs_its_tessellation_within_sagitta",
        _TESTS + "test_scan_cloud_on_larger_sphere",
        _TESTS + "test_scan_cloud_on_larger_sphere_brep",
        _TESTS + "test_concentric_squares_2d",
        _TESTS + "test_icp_recovers_a_shift",
        _TESTS + "test_spike_vertex_counts_in_the_maxima",
        _TESTS + "test_bspline_spheres_project_exactly",
    ),
    examples=[
        Example(
            {"a": "fixture:box", "b": "fixture:box:x_mm=11", "samples": 4000},
            expect={"hausdorff_mm": (0.5, 1e-6), "b_to_a_max_mm": (0.5, 1e-6)},
            note="b is 0.5 mm wider on each x side of a 10 x 20 x 30 box",
        )
    ],
)
def deviation(
    ctx: Ctx,
    a: GeomIn,
    b: GeomIn,
    align: Literal["none", "pca", "icp"] = "none",
    samples: Annotated[int, Range(ge=10, le=2_000_000)] = 20000,
    signed: bool = True,
) -> Result:
    """Hausdorff and signed deviation of b from a: models, scans or 2D outlines.

    Args:
        a: the reference: solid, surface, point cloud, sketch or flat.
        b: the compared geometry (a scan may be a cloud).
        align: none, pca (principal axes) or icp (pca, then closest points): moves b.
        samples: area-weighted samples per surface (clouds use their points).
        signed: + where b lies outside a (along a's normal), - inside.

    Notes:
        Maxima also read vertices; each declares its own accuracy. A cloud is read at its points.
        2D: overlap_ratio = area(a and b) / area(a or b).
    """
    import numpy as np

    from cad_for_ai.lib.measure import deviation as ld

    ma, mb = ctx.load(a), ctx.load(b)
    if (ma.kind in _2D) != (mb.kind in _2D):
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"cannot compare a {ma.kind} with a {mb.kind}: both must be 2D (sketch, flat) or both 3D",
            "pass two outlines, or two solids, surfaces or point clouds",
            param="b",
        )
    if ma.kind in _2D:
        return _outlines(ctx, ma, mb, int(samples), align)
    ga, gb = _geom(ctx, ma), _geom(ctx, mb)
    ctx.progress(0.1, "sampling")
    try:
        got = ld.deviation_3d(ga, gb, samples=int(samples), align=align, signed=bool(signed))
    except ValueError as exc:
        raise CadError("E_GEOM_EMPTY", f"measure.deviation: {exc}", "pass models with surfaces or points") from exc
    if signed and not got.signed:
        ctx.warn("W_DEVIATION_UNSIGNED", "both are point clouds and a has no normals: deviations are unsigned")
    dev, w = got.dev, got.weight
    absd = np.abs(dev)
    a_to_b, b_to_a = got.a_to_b_max, got.b_to_a_max
    p95 = ld.weighted_quantile(absd, w, 0.95)
    # a cloud against a surface: the cloud's points are the data; the other way only measures their spacing
    side = (
        "b"
        if gb.kind == "cloud" and ga.kind == "surface"
        else ("a" if ga.kind == "cloud" and gb.kind == "surface" else "")
    )
    hausdorff = b_to_a if side == "b" else (a_to_b if side == "a" else max(a_to_b, b_to_a))
    data: dict[str, Any] = {
        "hausdorff_mm": hausdorff,
        "a_to_b_max_mm": a_to_b,
        "b_to_a_max_mm": b_to_a,
        "mean_mm": float(np.average(dev, weights=w)),
        "rms_mm": float(math.sqrt(np.average(dev * dev, weights=w))),
        "p95_mm": p95,
        "overlap_ratio": _overlap_3d(ga, gb, got.transform),
        "worst": _worst(got.points, dev, got.ref_labels, ga, p95),
        "transform": [[float(x) for x in row] for row in got.transform],
    }
    files = _signed_map(ctx, got.points, dev)
    sign_word = "signed " if got.signed else ""
    head = f"hausdorff {hausdorff:.3f} mm" + (" from the cloud" if side else "")
    summary = (
        f"{head}, {sign_word}mean {data['mean_mm']:.3f} mm, "
        f"rms {data['rms_mm']:.3f} mm, p95 {data['p95_mm']:.3f} mm ({len(dev)} {'points' if side else 'samples'})"
    )
    chord = max(ga.tess_tol_mm if ga.brep is not None else 0.0, gb.tess_tol_mm if gb.brep is not None else 0.0)
    exact = 1e-6 if got.inexact == 0 else max(chord, 1e-6)  # B-rep samples left on the tessellation: chord
    max_a, max_b = exact + got.a_cover, exact + got.b_cover
    accuracy = {
        "abs_mm": ld.sig2_up(exact),
        "a_to_b_max_mm": ld.sig2_up(max_a),
        "b_to_a_max_mm": ld.sig2_up(max_b),
        "hausdorff_mm": ld.sig2_up(max_b if side == "b" else (max_a if side == "a" else max(max_a, max_b))),
    }
    return Result(data=data, files=files, summary=summary[:160], method="sampled", accuracy=accuracy)


def _geom(ctx: Ctx, model: Any) -> ld.Geom:
    import numpy as np

    from cad_for_ai.lib.measure import deviation as ld

    kind = model.kind
    if kind == "pointcloud":
        if len(model.points) == 0:
            raise CadError("E_GEOM_EMPTY", "the point cloud is empty", "load a non-empty scan")
        return ld.Geom(kind="cloud", points=np.asarray(model.points), normals=model.normals)
    if kind == "mesh":
        v, t, lab = model.arrays()
        return ld.Geom(kind="surface", verts=v, tris=t, labels=lab, solid=model, names=model.names)
    if kind == "surface":
        return ld.Geom(
            kind="surface", verts=np.asarray(model.verts), tris=model.tris, labels=model.labels, names=model.names
        )
    if kind == "brep":
        from cad_for_ai.kernel import convert

        mesh = convert.to_mesh(
            model,
            tol_mm=float(ctx.settings.tess_tol_mm),
            angle_deg=float(ctx.settings.tess_angle_deg),
            max_tris=int(ctx.settings.max_tris),
            ctx=ctx,
        )
        tess = mesh.provenance.tess if mesh.provenance is not None else None
        tol = float(tess["tol_mm"]) if tess and "tol_mm" in tess else float(ctx.settings.tess_tol_mm)
        v, t, lab = mesh.arrays()
        return ld.Geom(
            kind="surface", verts=v, tris=t, labels=lab, solid=mesh, brep=model, names=mesh.names, tess_tol_mm=tol
        )
    raise CadError(
        "E_KERNEL_MISMATCH",
        f"measure.deviation compares solids, surfaces, point clouds and 2D outlines, not a {kind} model",
        "pass a mesh, B-rep, surface, point cloud, sketch or flat",
    )


def _overlap_3d(ga: ld.Geom, gb: ld.Geom, transform: np.ndarray) -> float | None:
    """Volume of a and b over volume of a or b when both are closed solids (b moved by the alignment)."""
    import numpy as np

    if ga.solid is None or gb.solid is None:
        return None
    import manifold3d

    ma = ga.solid.manifold
    mb = gb.solid.manifold
    if not np.allclose(transform, np.eye(4)):
        mb = mb.transform(np.ascontiguousarray(np.asarray(transform, dtype=np.float64)[:3, :]))
    inter = manifold3d.Manifold.batch_boolean([ma, mb], manifold3d.OpType.Intersect).volume()
    union = manifold3d.Manifold.batch_boolean([ma, mb], manifold3d.OpType.Add).volume()
    return float(inter / union) if union > 0 else None


def _worst(points: np.ndarray, dev: np.ndarray, labels: np.ndarray, ga: ld.Geom, p95: float) -> dict[str, Any]:
    """Clusters (2 mm) of b's samples whose |deviation| reaches max(p95, 1e-6 x size), largest first, top 5."""
    import numpy as np

    from cad_for_ai.lib.measure.thickness import cluster_cells

    absd = np.abs(dev)
    if not len(absd):
        return {"n": 0, "top": []}
    size = float(np.linalg.norm(points.max(axis=0) - points.min(axis=0))) or 1.0
    hot = np.flatnonzero(absd >= max(float(p95), 1e-6 * size))
    if not len(hot):
        return {"n": 0, "top": []}
    groups = cluster_cells(points[hot], 2.0)
    rows = []
    for g in np.unique(groups):
        idx = hot[groups == g]
        j = idx[np.lexsort((points[idx, 2], points[idx, 1], points[idx, 0], -absd[idx]))[0]]
        rows.append(
            {"at": [float(x) for x in points[j]], "deviation_mm": float(dev[j]), "ref": ga.name_of(int(labels[j]))}
        )
    rows.sort(key=lambda r: (-round(abs(r["deviation_mm"]), 9), r["at"]))
    return {"n": len(rows), "top": rows[:5]}


def _signed_map(ctx: Ctx, points: np.ndarray, dev: np.ndarray) -> dict[str, str]:
    """files.signed_map: b's sample points and their deviations (npz); none in a Ctx without a workspace."""
    import numpy as np

    buf = io.BytesIO()
    np.savez_compressed(buf, points_mm=np.asarray(points, dtype=np.float64), deviation_mm=np.asarray(dev))
    try:
        return {"signed_map": ctx.artifact("signed_map", buf.getvalue(), ext="npz")}
    except NotImplementedError:  # a detached Ctx (a direct function call) keeps no files
        return {}


# --- 2D ---------------------------------------------------------------------------------------------------------------


def _region(model: Any) -> Any:
    """The shapely region of a sketch (its profiles, arcs as polylines) or a flat (layer CUT, else every layer)."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    if model.kind == "sketch":
        polys = []
        for prof in model.profiles():
            poly = Polygon(prof.outer, [h for h in prof.holes])
            polys.append(poly if poly.is_valid else poly.buffer(0))
        return unary_union(polys) if polys else Polygon()
    layers = ["CUT"] if "CUT" in model.layers else sorted(model.layers)
    return unary_union([model.regions(layer) for layer in layers])


def _outlines(ctx: Ctx, ma: Any, mb: Any, samples: int, align: str) -> Result:
    import numpy as np

    from cad_for_ai.lib.measure import deviation as ld

    if align != "none":
        raise CadError(
            "E_PARAM_RANGE",
            "align applies to 3D geometry only",
            "drop align for outlines",
            param="align",
            retry={"align": "none"},
        )
    ra, rb = _region(ma), _region(mb)
    if ra.is_empty or rb.is_empty:
        raise CadError("E_GEOM_EMPTY", "an outline has no closed profile", "close the outlines", param="b")
    got = ld.outline_deviation(ra, rb, samples=samples)
    dev, w = got["b_signed"], got["b_weight"]
    absd = np.abs(dev)
    pts3 = np.column_stack([got["b_points"], np.zeros(len(got["b_points"]))])
    data: dict[str, Any] = {
        "hausdorff_mm": float(max(got["a_to_b"].max(), got["b_to_a"].max())),
        "a_to_b_max_mm": float(got["a_to_b"].max()),
        "b_to_a_max_mm": float(got["b_to_a"].max()),
        "mean_mm": float(np.average(dev, weights=w)),
        "rms_mm": float(math.sqrt(np.average(dev * dev, weights=w))),
        "p95_mm": ld.weighted_quantile(absd, w, 0.95),
        "overlap_ratio": float(got["overlap_ratio"]),
        "worst": _worst(pts3, dev, np.zeros(len(dev), dtype=np.uint32), ld.Geom(kind="cloud"), 0.0),
        "transform": [[float(i == j) for j in range(4)] for i in range(4)],
    }
    files = _signed_map(ctx, pts3, dev)
    summary = (
        f"outlines: hausdorff {data['hausdorff_mm']:.4f} mm, overlap {data['overlap_ratio']:.4f}, "
        f"signed mean {data['mean_mm']:.4f} mm"
    )
    return Result(data=data, files=files, summary=summary, method="sampled", accuracy={"abs_mm": 0.01})
