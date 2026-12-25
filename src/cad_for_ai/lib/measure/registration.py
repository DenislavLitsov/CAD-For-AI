"""Rigid point-to-surface registration with principal-axis candidates and trimmed ICP."""

from __future__ import annotations

import io
import itertools
import math
from typing import Any, NamedTuple

import numpy as np

from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Check, Result, expected_verdict
from cad_for_ai.core.units import format_number
from cad_for_ai.lib.measure import deviation as geometry

# Shares of the part's size. A scan 3 % too large, the mirror image, another part and most wrong poses keep an rms
# distance over 0.5 %. When only a small detail differs, the rms stays low, but a few points lie far off for the part
# and for the scanner: noise reaches 8 times the median distance in two million points.
_RMS_SHARE = 0.004
_MAX_SHARE, _MAX_NOISE = 0.005, 12
_OFF_SHARE, _OFF_NOISE = 0.001, 8  # smaller distances count when the points would lie on the model another way round
_SPAN_SHARE = 0.15  # a scan that spans less of the part is in another unit, or a patch that fixes no pose
_UNITS = {"inches": 1 / 25.4, "centimetres": 0.1, "metres": 0.001}
_DISTANCES = ("rms_mm", "p95_mm", "max_mm", "inlier_rms_mm", "before_rms_mm", "max_step_mm")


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


def _reach(points: np.ndarray, center: np.ndarray) -> float:
    return 2 * float(np.linalg.norm(points - center, axis=1).max())


def _to_go(moves: list[float], size: float) -> float:
    """How far points would still move if the search went on. Its steps shrink by a steady factor, so this is many
    times the last step. Five steps against the five before them even out the jitter of a noisy scan."""
    half = len(moves[-10:]) // 2
    if not half or moves[-1] < 1e-9:
        return moves[-1]
    now, before = sum(moves[-half:]), sum(moves[-2 * half : -half])
    return min(size, now * now / (before - now)) if now < before else size


class _Way(NamedTuple):
    """Another way round, about `centre`, in which clearly fewer points lie more than `limit` from the model."""

    matrix: np.ndarray
    centre: np.ndarray
    limit: float
    before: int
    after: int
    tried: int

    @property
    def certain(self) -> bool:
        """Nearly all points are explained, and they are enough. When the scan lies right and only has no hole where the
        model has one, a turn also moves the points there onto a face. About as many others then come to lie over the
        hole. The chance that n points hide that is exp(-n) for each way tried, and it has to stay below 1 %."""
        return self.after <= self.before // 16 and self.before >= math.log(100 * self.tried)


def _turns(axes: np.ndarray, extent: np.ndarray) -> np.ndarray:
    """The turns and reflections (3 x 3) that keep the box of a part in place, the turns first. For a round or square
    part these are all turns by the pitch of up to twelve holes, spokes or corners."""
    from scipy.spatial.transform import Rotation

    signs = list(itertools.product((1, -1), repeat=3))
    round_about = [i for i in range(3) if np.isclose(extent[i - 1], extent[i - 2], rtol=0.01)]
    if len(round_about) == 1:
        (axis,) = round_about
        # Seven, nine or eleven holes repeat by half their pitch when the part is turned over.
        angles = sorted({round(math.tau * k / n, 9) for n in (*range(1, 13), 14, 18, 22) for k in range(n)})
        about = Rotation.from_rotvec(np.outer(angles, np.eye(3)[axis])).as_matrix()
        # One of the two directions across the axis is enough: the other reflection is half a turn away.
        local = [turn @ np.diag(sign) for sign in signs if sign[axis - 1] == 1 for turn in about]
    else:
        orders = [list(o) for o in itertools.permutations(range(3)) if np.allclose(extent[list(o)], extent, rtol=0.01)]
        local = [np.diag(sign) @ np.eye(3)[order] for order in orders for sign in signs]
    turns = axes.T @ np.array(local) @ axes
    return turns[np.argsort(-np.linalg.det(turns).round(), kind="stable")]


def _other_way(
    points: np.ndarray, distances: np.ndarray, index: Any, vertices: np.ndarray, size: float, surface: float
) -> _Way | None:
    """The turn or reflection that brings most points onto the model without taking others off it, or None.

    A thin or nearly symmetric part also lies on itself the other way round, except for the few points at the detail
    that tells its sides apart. On a large sheet no limit on the distances finds these. But the other places are
    known, because they follow from the symmetry of the model's box. In the right one the points that were off lie on
    the model, and hardly any other point leaves it. Stray points, a warp or a lump stay off in every place."""
    from cad_for_ai.lib.measure.obb import obb_points

    limit = max(_OFF_SHARE * size, _OFF_NOISE * float(np.median(distances)), 3 * surface)
    # The gap between the two limits keeps noise from counting as a change.
    off, on = np.flatnonzero(distances > limit), np.flatnonzero(distances <= limit / 2)
    if not 0 < len(off) <= len(points) / 4:
        return None
    centre, axes, extent = obb_points(vertices)
    low, high = vertices.min(axis=0), vertices.max(axis=0)
    if np.prod(high - low) < 1.01 * np.prod(extent):  # the smallest box of a round part is turned by half a facet
        centre, axes, extent = (low + high) / 2, np.eye(3), high - low
    turns = _turns(axes, extent)

    def after(turns: np.ndarray, rows: np.ndarray, most: int) -> np.ndarray:
        some = points[rows[:: math.ceil(len(rows) / most)]] - centre
        moved = (some @ turns.transpose(0, 2, 1) + centre).reshape(-1, 3)
        return index.query(moved, upper=2 * limit)[0].reshape(len(turns), -1)

    there = after(turns, off, 200)
    solved = len(off) * np.mean(there <= limit / 2, axis=1)
    # A few points show most wrong turns. But a sample can miss a small hole, so in the end all of them count.
    samples = [most for most in (2000, 20_000, 200_000) if most < len(on)] + [len(on)]
    best, gain, left = 0, 0.0, 0.0
    # Reflections come last: a flat sheet that is turned over also fits as its mirror image.
    for i in np.argsort(-solved, kind="stable")[:8]:
        if solved[i] <= gain:
            break
        for most in samples:
            lost = len(on) * float(np.mean(after(turns[i : i + 1], on, most) > limit))
            if solved[i] <= 3 * lost:
                break
        else:
            if solved[i] - lost > gain:
                best, gain, left = i, solved[i] - lost, lost
    if not gain:
        return None
    matrix = np.eye(4)
    matrix[:3, :3], matrix[:3, 3] = turns[best], centre - turns[best] @ centre
    left += len(off) * float(np.mean(there[best] > limit))
    return _Way(matrix, centre, limit, len(off), round(left), len(turns))


def _numbers(values: Any, digits: int) -> str:
    return ", ".join(format_number(round(float(v), digits) + 0.0) for v in values)


def _way_back(way: _Way, n: int) -> str:
    from scipy.spatial.transform import Rotation

    fits = f"fits better: {way.after} instead of {way.before} of {n} points are more than {way.limit:.2g} mm off."
    turn = way.matrix[:3, :3]
    if np.linalg.det(turn) < 0:
        return f"The mirror image of the scan {fits} Check for a mirrored part and for swapped axes in the scan."
    vector = Rotation.from_matrix(turn).as_rotvec(degrees=True)
    angle = float(np.linalg.norm(vector))
    axis = vector / angle
    if angle > 179.9:  # both directions of the axis give the same turn
        axis = axis * np.sign(axis[np.argmax(np.abs(axis))])
    return (
        f"Turned by {angle:.4g} deg the scan {fits} Turn the aligned scan with model.transform (axis=[{_numbers(axis, 5)}], "
        f"angle_deg={angle:.4g}, about_mm=[{_numbers(way.centre, 4)}]) and register it again with init=none."
    )


def _doubt(
    points: np.ndarray,
    distances: np.ndarray,
    kept: np.ndarray,
    way: _Way | None,
    ratio: float,
    size: float,
    surface: float,
) -> str | None:
    """Why the scan may not belong to this part in this place, or None. `kept` are the points of the fit, the closest
    first."""
    if ratio < _SPAN_SHARE:
        unit = next((f" It would fit in {name}." for name, k in _UNITS.items() if abs(ratio / k - 1) < 0.15), "")
        return (
            f"The scan spans {ratio * size:.3g} mm and the part {size:.3g} mm.{unit} Check the unit. "
            "A patch this small does not fix the pose."
        )
    if way and way.certain:
        return _way_back(way, len(points))
    fit = distances[kept]
    rms = float(np.mean(fit**2)) ** 0.5
    if rms > _RMS_SHARE * size:
        return (
            f"Points stay {rms:.3g} mm (rms) and up to {fit[-1]:.3g} mm from a part of {size:.3g} mm. Check the unit, a "
            "mirrored or different part, a part turned the wrong way, and stray points."
        )
    if way:
        limit = way.limit
    else:
        points, distances = points[kept], fit
        limit = max(_MAX_SHARE * size, _MAX_NOISE * float(np.median(fit)), 3 * surface)
    far = int(np.sum(distances > limit))
    if not far:
        return None
    worst = int(np.argmax(distances))
    return (
        f"{far} of {len(points)} points are more than {limit:.2g} mm off, the farthest {distances[worst]:.3g} mm at "
        f"({_numbers(points[worst], 2)}), while the others fit. Compare the part there. It can be another version, "
        "turned the wrong way or mirrored, or these are stray points, which trim_ratio leaves out of the fit."
    )


def register(
    ctx: Ctx, cloud: Any, ref: Any, init: str, iterations: int, tol: float, trim: float, max_rms: float | None = None
) -> Result:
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
        # One small step can be a pause before the points turn on, so it takes two.
        if delta <= tol and (delta < 1e-9 or (i and steps[-2][2] <= tol)):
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
    kept = np.argsort(residuals, kind="stable")[: max(3, math.ceil(n * (1 - trim)))]
    trimmed = residuals[kept]
    inlier_rms = float(np.mean(trimmed**2)) ** 0.5
    _, areas, centroids = geometry.tri_geometry(vertices, tris)
    size = _reach(vertices, np.average(centroids, axis=0, weights=areas))
    ratio = _reach(output.points[kept], output.points[kept].mean(axis=0)) / size
    # Distances to a tessellated B-rep are off by its chords.
    surface = float(ctx.settings.tess_tol_mm) if solid.kind == "brep" else 0.0
    # All points count for this: a fit without the farthest ones also leaves out those that show the wrong side.
    way = _other_way(output.points, residuals, index, vertices, size, surface) if ratio >= _SPAN_SHARE else None
    doubt = _doubt(output.points, residuals, kept, way, ratio, size, surface)
    if doubt:
        ctx.warn("W_SCAN_MISMATCH", doubt)
    if not converged:
        ctx.warn("W_ESTIMATE", "ICP iteration limit reached. Inspect residuals and try a better initial placement.")
    if choices > 1:
        ctx.warn(
            "W_ESTIMATE",
            "Several principal-axis poses fit equally well. The smallest rotation was selected. Check orientation against a datum.",
        )
    buffer = io.BytesIO()
    np.savez_compressed(buffer, points_mm=output.points, distance_mm=residuals, transform=matrix)
    # For the place of a point the largest distance counts, not the rms: a part that slid along its flat faces shows it
    # only at the few points beside the edges. Twice this and the way that the search had left covered every point of
    # 489 out of 492 scans whose true place was known.
    pose = max(surface, 1e-8, 2 * (float(trimmed.max()) + _to_go([row[2] for row in steps], size)))
    if way and way.certain:
        moved = geometry.apply_transform(way.matrix, output.points) - output.points
        pose = max(pose, float(np.linalg.norm(moved, axis=1).max()))
    checks = []
    if max_rms is not None:
        why = "rms distance of all scan points to the model"
        checks.append(Check("scan.rms_mm", all_rms, max_rms, unit="mm", tol=surface, why=why))
    doubtful = "warn" if max_rms is not None and (doubt or choices > 1 or not converged) else None
    verdict = expected_verdict(checks, op_verdict=doubtful)
    data = {
        "rms_mm": all_rms,
        "transform": matrix.tolist(),
        "points": n,
        "p95_mm": float(np.percentile(residuals, 95)),
        "max_mm": float(residuals.max()),
        "inlier_rms_mm": inlier_rms,
        "size_ratio": ratio,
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
        # The distances themselves are measured far more exactly than the pose is known, so they keep their digits.
        accuracy={"abs_mm": geometry.sig2_up(pose), **{k: max(surface, 1e-8) for k in _DISTANCES}},
        checks=checks,
        summary=f"{verdict.upper() + ' ' if verdict else ''}{n} points, RMS {all_rms:.6f} mm, {len(steps)} iterations",
        verdict=doubtful,
    )
