"""Rigid point-to-surface registration with principal-axis candidates and trimmed ICP."""

from __future__ import annotations

import io
import itertools
import math
from typing import Any

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Result
from cad_for_ai.lib.measure import deviation as geometry


def _initial(mesh, cloud, trees, trim, tol):
    # Integrate the first two moments of a uniform distribution over each
    # triangle analytically. Sampling vertices would bias dense features.
    vertices, tris, _ = mesh.arrays()
    pts = vertices[tris]
    a, b, c = pts.transpose(1, 0, 2)
    areas = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    weights = areas / areas.sum()
    center = np.sum(pts.mean(axis=1) * weights[:, None], axis=0)
    q = pts - center
    sums = q.sum(axis=1)
    covariance = ((sums.T * weights) @ sums + np.einsum("i,ijk,ijl->kl", weights, q, q)) / 12
    _, target = np.linalg.eigh(covariance)
    target = target[:, ::-1]
    centroid = cloud.mean(axis=0)
    _, _, axes = np.linalg.svd(cloud - centroid, full_matrices=False)
    subset = cloud[:: max(1, math.ceil(len(cloud) / 800))]
    take = max(3, math.ceil(len(subset) * (1 - trim)))
    candidates = []
    # Uneven sampling can change the order of axes. Test all proper signed
    # permutations and record ambiguous alternatives for symmetric parts.
    for order in itertools.permutations(range(3)):
        for s, t in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
            mat = target[:, list(order)]
            r = mat @ np.diag([s, t, s * t * np.sign(np.linalg.det(mat @ axes))]) @ axes
            trial = np.eye(4)
            trial[:3, :3] = r
            trial[:3, 3] = center - r @ centroid
            dist = trees.query(geometry.apply_transform(trial, subset))[0]
            val = float(np.mean(np.sort(dist)[:take] ** 2)) ** 0.5
            candidates.append((val, trial))
    best = min(v for v, _ in candidates)
    tied = [m for v, m in candidates if v <= best + max(1e-8, tol)]
    return max(tied, key=lambda m: float(np.trace(m[:3, :3]))), len(tied)


def register(ctx: Ctx, cloud: Any, ref: Any, init: str, iterations: int, tol: float, trim: float) -> Result:
    if not 1 <= iterations <= 200 or not 0 <= trim < 0.5:
        raise CadError(
            "E_PARAM_RANGE", "invalid ICP budget or trim", "use 1 to 200 iterations and trim_ratio in [0,0.5)"
        )
    source = ctx.load(cloud, "pointcloud")
    solid = ctx.load(ref)
    if solid.kind not in ("mesh", "brep"):
        raise CadError("E_KERNEL_MISMATCH", "the reference must be solid", "use a closed mesh or B-rep", param="model")
    target = ctx.load(solid, "mesh")
    points = source.points
    n = len(points)
    if n > 2_000_000:
        raise CadError("E_TOO_LARGE", "more than two million scan points", "downsample the scan")
    if n < 3 or not np.isfinite(points).all() or np.linalg.matrix_rank(points - points.mean(axis=0)) < 2:
        raise CadError(
            "E_MODEL_INVALID",
            "not enough independent scan locations",
            "use at least three finite, noncollinear points",
            param="cloud",
        )
    samples = points[np.linspace(0, n - 1, min(n, 10000), dtype=int)]
    take = max(3, math.ceil(len(samples) * (1 - trim)))
    vertices, tris, labels = target.arrays()
    index = geometry.SurfaceIndex(vertices, tris, labels)
    ctx.progress(0.02, "initializing rigid alignment")
    matrix, choices = _initial(target, samples, index, trim, tol) if init == "pca" else (np.eye(4), 1)
    steps = []
    converged = False
    for i in range(iterations):
        ctx.progress(0.1 + 0.8 * i / iterations, f"ICP iteration {i + 1}")
        moved = geometry.apply_transform(matrix, samples)
        distances, nearest, _ = index.query(moved)
        ids = np.argsort(distances, kind="stable")[:take]
        if np.linalg.matrix_rank(nearest[ids] - nearest[ids].mean(axis=0)) < 2:
            raise CadError(
                "E_GEOM_OP_FAILED", "correspondences collapsed on a point or line", "use init=pca or improve overlap"
            )
        step = geometry.kabsch(moved[ids], nearest[ids])
        delta = float(np.linalg.norm(geometry.apply_transform(step, moved) - moved, axis=1).max())
        rms = float(np.mean(distances[ids] ** 2)) ** 0.5
        steps.append([i + 1, rms, delta])
        matrix = step @ matrix
        if delta <= tol:
            converged = True
            break
    if not np.allclose(matrix[:3, :3].T @ matrix[:3, :3], np.eye(3), atol=1e-8) or np.linalg.det(matrix[:3, :3]) <= 0:
        raise CadError(
            "E_GEOM_OP_FAILED", "registration did not preserve the rigid frame", "check model and scan scales"
        )
    output = source.transform(matrix)
    residuals = np.empty(n)
    for start in range(0, n, 30000):
        ctx.check_cancel()
        residuals[start : start + 30000] = index.query(output.points[start : start + 30000])[0]
    all_rms = float(np.mean(residuals**2)) ** 0.5
    trimmed = np.sort(residuals)[: max(3, math.ceil(n * (1 - trim)))]
    if not converged:
        ctx.warn("W_ESTIMATE", "ICP iteration limit reached. Inspect residuals and try a better initial placement.")
    if choices > 1:
        ctx.warn(
            "W_ESTIMATE",
            "Several principal-axis poses fit equally well. The smallest rotation was selected. Check orientation against a datum.",
        )
    buffer = io.BytesIO()
    np.savez_compressed(buffer, points_mm=output.points, distance_mm=residuals, transform=matrix)
    data = {
        "rms_mm": all_rms,
        "transform": matrix.tolist(),
        "points": n,
        "p95_mm": float(np.percentile(residuals, 95)),
        "max_mm": float(residuals.max()),
        "inlier_rms_mm": float(np.mean(trimmed**2)) ** 0.5,
        "converged": converged,
        "iterations": len(steps),
        "initial_choices": choices,
        "fit_points": take,
        "history": {"cols": ["iteration", "before_rms_mm", "max_step_mm"], "rows": steps},
    }
    return Result(
        models={"out": output},
        data=data,
        files={"residuals": ctx.artifact("residuals", buffer.getvalue(), "npz")},
        method="sampled",
        accuracy={"abs_mm": max(tol, float(ctx.settings.tess_tol_mm) if solid.kind == "brep" else 1e-8)},
        summary=f"{n} points, RMS {all_rms:.6f} mm, {len(steps)} iterations",
        verdict="warn" if choices > 1 or not converged else "pass",
    )
