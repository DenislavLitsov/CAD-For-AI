"""measure.curvature: principal, mean and Gaussian curvature of faces, and the tightest convex and concave radii."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Annotated, Any

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Example, Metric, op
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import EntitySel, Point3, Range

if TYPE_CHECKING:
    import numpy as np

    from cad_for_ai.lib.measure import curvature as lc

_TESTS = "tests/ops/measure/test_curvature.py::"


@op(
    "measure.curvature",
    version="1.0.0",
    returns={
        "k1_per_mm": Metric(
            "per_mm", "larger principal curvature (median over the target, or per at_mm point)", priority=0
        ),
        "k2_per_mm": Metric("per_mm", "smaller principal curvature", priority=0),
        "mean_per_mm": Metric("per_mm", "mean curvature (k1 + k2) / 2"),
        "gauss_per_mm2": Metric("per_mm2", "Gaussian curvature k1 k2"),
        "min_convex_radius_mm": Metric(
            "mm", "tightest convex radius 1 / max k1 (null when nothing is convex)", priority=0
        ),
        "min_concave_radius_mm": Metric(
            "mm", "tightest concave radius 1 / max -k2 (null when nothing is concave)", priority=0
        ),
        "spots": Metric("table", "most curved places: n and top [at, k1_per_mm, k2_per_mm, radius_mm, ref]", "map"),
    },
    accepts=("mesh", "brep"),
    cost="fast",
    stability="stable",
    errors=("E_REF_NOT_FOUND", "E_PARAM_TYPE", "E_KERNEL_MISMATCH", "E_GEOM_EMPTY"),
    findings=(),
    keywords=("radius", "fillet radius", "sharp", "rounding", "principal curvature", "mean", "gaussian"),
    validated_by=(
        _TESTS + "test_sphere_mesh",
        _TESTS + "test_sphere_brep",
        _TESTS + "test_cylinder_wall_mesh",
        _TESTS + "test_cylinder_wall_brep",
        _TESTS + "test_hole_is_concave",
        _TESTS + "test_at_points",
        _TESTS + "test_bracket_fillets_and_hole",
        _TESTS + "test_freeform_mesh_estimate",
        _TESTS + "test_torus_brep_medians_and_inner_equator",
    ),
    examples=[
        Example(
            {"target": "fixture:sphere"},
            expect={"k1_per_mm": (0.1, 1e-6), "k2_per_mm": (0.1, 1e-6), "gauss_per_mm2": (0.01, 1e-6)},
            note="a sphere r 10: both principal curvatures 1/10",
        )
    ],
)
def curvature(
    ctx: Ctx,
    target: EntitySel,
    at_mm: list[Point3] | None = None,
    top_k: Annotated[int, Range(ge=0, le=100)] = 5,
) -> Result:
    """Principal, mean and Gaussian curvature of faces; the tightest convex and concave radii.

    Args:
        target: a model (all faces) or faces, e.g. "part::faces(type=cyl)".
        at_mm: points to read (each takes the nearest point of the target).
        top_k: most curved places listed in spots.

    Notes:
        + convex (boss), - concave (hole); k1 >= k2; without at_mm area-weighted medians. B-rep analytic faces
        exact; mesh faces fitting a primitive exact, others discrete (mean = sum / 2, W_ESTIMATE).
    """
    import numpy as np

    from cad_for_ai.lib.measure import curvature as lc
    from cad_for_ai.lib.measure.deviation import sig2_up, weighted_quantile

    sel = ctx.entities(target)
    model, face_ids, frame, prefix = _faces_of(ctx, sel)
    median_abs = gauss_abs = 0.0
    if model.kind == "brep":
        smp = lc.brep_curvature(model, face_ids, _tessellation(ctx, model))
        name_of = model.names.name
    else:
        smp = lc.mesh_curvature(model, face_ids)
        name_of = model.names.name
    if len(smp) == 0:
        raise CadError("E_GEOM_EMPTY", "no curvature samples on the target", "select faces with area", param="target")
    if not smp.exact:
        ctx.warn("W_ESTIMATE", "measure.curvature: discrete mesh curvature on faces that fit no primitive")
    pts = smp.points if frame is None else smp.points @ frame[:3, :3].T + frame[:3, 3]
    size = float(np.linalg.norm(pts.max(axis=0) - pts.min(axis=0))) or 1.0
    eps = 1e-9 + 1e-6 / size
    data: dict[str, Any] = {}
    if at_mm:
        q = np.asarray([list(p) for p in at_mm], dtype=np.float64)
        local = q if frame is None else (q - frame[:3, 3]) @ frame[:3, :3]
        if model.kind == "brep":
            k1, k2, _, _ = lc.brep_curvature_at(model, face_ids, local)
        else:
            idx = lc.nearest_samples(smp, local)
            k1, k2 = smp.k1[idx], smp.k2[idx]
        data.update(
            k1_per_mm=[_num(x) for x in k1],
            k2_per_mm=[_num(x) for x in k2],
            mean_per_mm=[_num(x) for x in (k1 + k2) / 2.0],
            gauss_per_mm2=[_num(x) for x in k1 * k2],
        )
    elif smp.tri_k1 is not None and smp.tri_k2 is not None and smp.tri_area is not None:
        # B-rep: area-weighted medians of the curvatures interpolated linearly on the faces' (sub)triangles from
        # exact corner values; the interpolation misses a triangle's exact centroid value by at most median_abs
        t1, t2, ta = smp.tri_k1, smp.tri_k2, smp.tri_area
        miss = smp.tri_miss if smp.tri_miss is not None else np.zeros(len(t1))
        scale = np.abs(t1).max(axis=1) + np.abs(t2).max(axis=1)
        series = {
            "k1_per_mm": (t1, miss, eps),
            "k2_per_mm": (t2, miss, eps),
            "mean_per_mm": ((t1 + t2) / 2.0, miss, eps),
            "gauss_per_mm2": (t1 * t2, miss * scale, eps * eps),
        }
        for key, (corner, tri_miss, floor) in series.items():
            value, bound = _median(corner, tri_miss, ta)
            data[key] = _clean(value, floor)
            if key == "gauss_per_mm2":
                gauss_abs = bound
            else:
                median_abs = max(median_abs, bound)
    else:
        w = smp.weight
        data.update(
            k1_per_mm=_clean(weighted_quantile(smp.k1, w, 0.5), eps),
            k2_per_mm=_clean(weighted_quantile(smp.k2, w, 0.5), eps),
            mean_per_mm=_clean(weighted_quantile((smp.k1 + smp.k2) / 2.0, w, 0.5), eps),
            gauss_per_mm2=_clean(weighted_quantile(smp.k1 * smp.k2, w, 0.5), eps * eps),
        )
    convex = smp.k1 > eps
    concave = smp.k2 < -eps
    data["min_convex_radius_mm"] = _radius(float(smp.k1[convex].max())) if convex.any() else None
    data["min_concave_radius_mm"] = _radius(float((-smp.k2[concave]).max())) if concave.any() else None
    data["spots"] = _spots(smp, pts, name_of, prefix, int(top_k), eps)
    summary = _summary(data)
    if model.kind == "brep":
        method = "exact_brep" if smp.exact else "sampled"
        accuracy: dict[str, float] = {"rel": 1e-6}  # values at points and the extremes: closed form
        spread = max(smp.abs_per_mm, median_abs)  # medians: interpolation; UV-sampled faces: between samples
        if spread > 1e-12:
            accuracy["abs_per_mm"] = sig2_up(spread)
        if gauss_abs > 1e-15:
            accuracy["abs_per_mm2"] = sig2_up(gauss_abs)
    else:
        method = "exact_mesh" if smp.exact else "estimate"
        accuracy = {"rel": 1e-6} if smp.exact else {"rel": 0.05}
    return Result(data=data, summary=summary, method=method, accuracy=accuracy)


def _median(corner: np.ndarray, miss: np.ndarray, area: np.ndarray) -> tuple[float, float]:
    """(the area-weighted median of a quantity interpolated linearly on (sub)triangles, how far it may be off). Only
    triangles whose value range (widened by their interpolation miss) holds the median move it: each shifts the area
    below the median by about area x miss / range, against a density of area / range, so the median moves by at
    most their density-weighted miss, doubled here for safety."""
    import numpy as np

    from cad_for_ai.lib.measure import curvature as lc

    value = lc.linear_quantile(0.5, corner, area)
    lo, hi = corner.min(axis=1) - miss, corner.max(axis=1) + miss
    near = (lo <= value) & (value <= hi)
    if not near.any():
        return value, 0.0
    density = area[near] / np.maximum(hi[near] - lo[near], 1e-300)
    return value, 2.0 * float((density * miss[near]).sum() / max(float(density.sum()), 1e-300))


def _radius(k: float) -> float:
    """1 / k, 0 for an infinite curvature (a cone's apex)."""
    return 0.0 if not math.isfinite(k) else float(1.0 / k)


def _tessellation(ctx: Ctx, model: Any) -> Any:
    """The B-rep's triangles (labels = face ids + 1): the curvatures are exact at every node, so facets of up to 5 deg
    (and 1e-4 x the size) suffice; no finer than the settings' tolerance asks."""
    from cad_for_ai.kernel import convert

    (x0, y0, z0), (x1, y1, z1) = model.bbox()
    size = math.dist((x0, y0, z0), (x1, y1, z1))
    return convert.to_mesh(
        model,
        tol_mm=max(float(ctx.settings.tess_tol_mm), 1e-4 * size),
        angle_deg=max(float(ctx.settings.tess_angle_deg), 5.0),
        max_tris=int(ctx.settings.max_tris),
        ctx=ctx,
    )


def _num(x: float) -> float | None:
    import numpy as np

    return float(x) if np.isfinite(x) else None


def _clean(x: float, eps: float) -> float:
    return 0.0 if abs(x) < eps else float(x)


def _faces_of(ctx: Ctx, sel: Any) -> tuple[Any, list[int], np.ndarray | None, str]:
    """(model, face ids or mesh labels, placement frame or None, part prefix) of a selection."""
    import numpy as np

    from cad_for_ai.lib.measure import curvature as lc

    if sel.kind == "part":
        asm = sel.model
        names = sorted(asm.parts)
        if len(sel.ids) != 1:
            raise CadError("E_PARAM_TYPE", "select one part", "write asm::<part>/all", param="target")
        name = names[sel.ids[0]]
        model = asm.part_model(name)
        frame = np.asarray(sel.frame if sel.frame is not None else asm.pose({})[name], dtype=np.float64)
        return model, lc.model_faces(model), frame, f"{name}/"
    model = sel.model
    if model is None or model.kind not in ("mesh", "brep"):
        kind = None if model is None else model.kind
        raise CadError(
            "E_KERNEL_MISMATCH",
            f"measure.curvature reads faces of meshes and B-reps, not a {kind} selection",
            "pass a solid model or its faces",
            param="target",
        )
    frame = None if sel.frame is None else np.asarray(sel.frame, dtype=np.float64)
    prefix = f"{sel.qual}/" if sel.qual else ""
    if sel.kind == "body":
        return model, lc.model_faces(model), frame, prefix
    if sel.kind == "face":
        return model, [int(i) for i in sel.ids], frame, prefix
    raise CadError(
        "E_PARAM_TYPE",
        f"target selects {sel.kind}s; curvature is a property of faces",
        "select faces, e.g. faces(type=cyl), or a whole model",
        param="target",
    )


def _spots(
    smp: lc.CurvatureSamples, pts: np.ndarray, name_of: Any, prefix: str, top_k: int, eps: float
) -> dict[str, Any]:
    """Clusters of the most curved samples (at least half the largest |k|), tightest radius first."""
    import numpy as np

    from cad_for_ai.lib.measure.thickness import cluster_cells

    kmax = np.maximum(np.abs(smp.k1), np.abs(smp.k2))
    if not len(kmax) or float(kmax.max()) <= eps:
        return {"n": 0, "top": []}
    hot = np.flatnonzero(kmax >= 0.5 * float(kmax.max()))
    groups = cluster_cells(pts[hot], 2.0)
    rows = []
    for g in np.unique(groups):
        idx = hot[groups == g]
        j = idx[np.lexsort((pts[idx, 2], pts[idx, 1], pts[idx, 0], -kmax[idx]))[0]]
        name = name_of(int(smp.labels[j]))
        rows.append(
            {
                "at": [float(x) for x in pts[j]],
                "k1_per_mm": float(smp.k1[j]),
                "k2_per_mm": float(smp.k2[j]),
                "radius_mm": float(1.0 / kmax[j]),
                "ref": None if name is None else prefix + name,
            }
        )
    rows.sort(key=lambda r: (round(r["radius_mm"], 9), r["at"]))
    return {"n": len(rows), "top": rows[: max(0, top_k)]}


def _summary(data: dict[str, Any]) -> str:
    k1, k2 = data["k1_per_mm"], data["k2_per_mm"]
    if isinstance(k1, list):
        first = [f"{v:.4g}" if v is not None else "null" for v in (k1[0], k2[0])]
        head = f"{len(k1)} point{'s' if len(k1) != 1 else ''}: k1 {first[0]}, k2 {first[1]} 1/mm at the first"
    else:
        head = f"k1 {k1:.4g}, k2 {k2:.4g} 1/mm (median)"
    cx, cc = data["min_convex_radius_mm"], data["min_concave_radius_mm"]
    tail = f"; min convex r {cx:.3f} mm" if cx is not None else "; nothing convex"
    tail += f", min concave r {cc:.3f} mm" if cc is not None else ", nothing concave"
    return (head + tail)[:160]
