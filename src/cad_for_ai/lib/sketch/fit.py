"""Chord-parameter cubic fitting with an independent point-to-curve distance check."""

from __future__ import annotations

import itertools
import math
from typing import TYPE_CHECKING, Any

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.lib.sketch.entities import FIXED, plane_frame_of

if TYPE_CHECKING:
    from cad_for_ai.core.ctx import Ctx


def _fit(ctx: Ctx, pts: np.ndarray, u: np.ndarray, closed: bool, tol: float) -> tuple[Any, np.ndarray]:
    """Add the worst observation of each offending span until every residual fits."""
    from scipy.interpolate import CubicSpline

    knots = np.linspace(0, len(u) - 1, 4 if closed else 3, dtype=int)
    for step in range(34):
        ctx.check_cancel()
        curve = CubicSpline(u[knots], pts[knots], bc_type="periodic" if closed else "natural")
        err = np.linalg.norm(curve(u) - pts, axis=1)
        if err.max() <= tol:
            return curve, err
        if len(knots) == len(pts):
            break
        if step >= 31:
            knots = np.arange(len(u))
            continue
        additions = []
        for i, j in itertools.pairwise(knots):
            if j > i + 1:
                k = int(np.argmax(err[i + 1 : j])) + i + 1
                if err[k] > tol:
                    additions.append(k)
        knots = np.unique(np.r_[knots, np.array(additions, dtype=int)])
    raise CadError(
        "E_GEOM_OP_FAILED",
        "spline residual exceeds the requested tolerance",
        "increase tol_mm or translate the samples nearer the origin",
        param="tol_mm",
    )


def _controls(curve: Any) -> np.ndarray:
    """Convert each cubic to Bezier form using its endpoint positions and tangents."""
    p = curve(curve.x)
    slope = curve(curve.x, 1)
    dt = np.diff(curve.x)[:, None] / 3
    return np.stack((p[:-1], p[:-1] + dt * slope[:-1], p[1:] - dt * slope[1:], p[1:]), axis=1)


def _distance(ctx: Ctx, points: np.ndarray, segments: np.ndarray, residual: np.ndarray) -> float:
    """Find closest points among every stationary distance and endpoint in candidate spans.

    Each interpolating parameter supplies an upper bound. A cubic is contained
    in the convex hull of its control points, so bounding boxes prune most spans.
    """
    lo, hi = segments.min(axis=1), segments.max(axis=1)
    farthest = 0.0
    work = 0
    for j, k in enumerate(np.argsort(-residual)):
        if j % 128 == 0:
            ctx.check_cancel()
        best = float(residual[k])
        if best <= farthest:
            break
        p = points[k]
        candidates = np.flatnonzero(((lo <= p + best) & (hi >= p - best)).all(axis=1))
        work += len(candidates)
        if work > 250_000:
            raise CadError("E_TOO_LARGE", "too many overlapping spline spans", "split the curve into shorter paths")
        for idx in candidates:
            a, b, c, d = segments[idx]
            # Coefficients of C(t)-p and of its derivative on 0..1.
            coef = np.array([a - p, 3 * (b - a), 3 * (c - 2 * b + a), d - 3 * c + 3 * b - a])
            grad = coef[1:] * np.arange(1, 4)[:, None]
            poly = sum(np.convolve(coef[:, i], grad[:, i]) for i in range(2))
            roots = np.roots(poly[::-1])
            uv = np.r_[0.0, 1.0, roots.real[(np.abs(roots.imag) < 1e-8) & (roots.real > 0) & (roots.real < 1)]]
            delta = np.polynomial.polynomial.polyval(uv, coef)
            best = min(best, float(np.linalg.norm(delta, axis=0).min()))
        farthest = max(farthest, best)
    return farthest


def _sample(curve: Any, segments: np.ndarray, tol: float, closed: bool) -> np.ndarray:
    """Bound chord interpolation error by max |C''| h² / 8 per subinterval."""
    curvature = 6 * np.linalg.norm(np.diff(segments, n=2, axis=1), axis=2).max(axis=1)
    counts = np.maximum(1, np.ceil(np.sqrt(curvature / (8 * tol))))
    if not counts.sum() <= 100_000:
        raise CadError(
            "E_TOO_LARGE", "the fitted profile would exceed 100000 chords", "increase tol_mm", param="tol_mm"
        )
    steps = counts.astype(int)
    start = np.repeat(np.cumsum(steps) - steps, steps)
    t = np.repeat(curve.x[:-1], steps) + np.repeat(np.diff(curve.x) / steps, steps) * (np.arange(len(start)) - start)
    return curve(t if closed else np.r_[t, curve.x[-1]])


def _length(curve: Any) -> float:
    """Integrate speed per polynomial span using Gaussian quadrature, refining sharp spans."""
    from scipy.integrate import quad

    h = np.diff(curve.x)
    integral = None
    for n in (12, 24):
        nodes, weights = np.polynomial.legendre.leggauss(n)
        t = curve.x[:-1, None] + h[:, None] * (1 + nodes) / 2
        value = h * (np.linalg.norm(curve(t, 1), axis=2) @ weights) / 2
        if integral is not None:
            for i in np.flatnonzero(np.abs(value - integral) > 1e-10 * (1 + value)):
                value[i] = quad(lambda u: float(np.linalg.norm(curve(u, 1))), curve.x[i], curve.x[i + 1], epsabs=1e-10)[
                    0
                ]
        integral = value
    return float(value.sum())


def fit(ctx: Ctx, samples: Any, tol: float, closed: bool, plane: str) -> tuple[SketchModel, dict[str, Any]]:
    if len(samples) > 10_000:
        raise CadError("E_TOO_LARGE", "more than 10000 spline points", "split the measured path into sections")
    p = np.asarray(samples, dtype=float).reshape(-1, 2)
    if len(p):
        p = p[np.r_[True, np.linalg.norm(np.diff(p, axis=0), axis=1) > 1e-10]]
    if closed and len(p) > 1 and math.dist(p[0], p[-1]) <= 1e-10:
        p = p[:-1]
    if len(p) < (3 if closed else 2) or not np.isfinite(p).all():
        raise CadError(
            "E_PARAM_RANGE",
            "not enough distinct finite points",
            "use two points for a path or three for a loop",
            param="points_mm",
        )
    frame = plane_frame_of(ctx, plane)
    if closed:
        if np.linalg.matrix_rank(p - p[0]) < 2:
            raise CadError(
                "E_PARAM_RANGE",
                "closed spline points are collinear",
                "use at least three non-collinear points",
                param="points_mm",
            )
        p = np.vstack([p, p[0]])
    elif math.dist(p[0], p[-1]) <= 1e-10:
        raise CadError("E_PARAM_RANGE", "the path ends at its start", "pass closed=true for a loop", param="closed")
    else:
        d = p[-1] - p[0]
        t = (p - p[0]) @ d / (d @ d)
        dev = float(np.linalg.norm(p - p[0] - t[:, None] * d, axis=1).max())
        if dev <= tol and np.all(np.diff(t) >= 0):
            entity = {"id": "e0", "type": "line", "p0": p[0].tolist(), "p1": p[-1].tolist()}
            return SketchModel(plane=frame, entities=[entity], solve=FIXED), {
                "control_points": 2,
                "length_mm": float(np.linalg.norm(d)),
                "max_dev_mm": dev,
            }
    u = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    if not np.all(np.diff(u) > 0) or not math.isfinite(float(u[-1])):
        raise CadError(
            "E_PARAM_RANGE",
            "poorly spaced samples",
            "rescale the coordinates and remove duplicate points",
            param="points_mm",
        )
    curve, residual = _fit(ctx, p, u, closed, tol)
    segments = _controls(curve)
    max_dev = _distance(ctx, p, segments, residual)
    tess = min(float(ctx.settings.tess_tol_mm), tol)
    polyline = _sample(curve, segments, tess, closed)
    poles = np.vstack([segments[:, 0:3].reshape(-1, 2), segments[-1, -1]])
    entity = {
        "id": "e0",
        "type": "spline",
        "closed": closed,
        "pts": polyline.tolist(),
        "cubic_poles_mm": poles.tolist(),
        "cubic_knots": curve.x.tolist(),
    }
    return SketchModel(plane=frame, entities=[entity], solve=FIXED), {
        "control_points": len(poles),
        "length_mm": _length(curve),
        "max_dev_mm": max_dev,
    }
