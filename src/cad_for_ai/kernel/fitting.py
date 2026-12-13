"""Primitive fits (section 4.10.6): algebraic least squares refined with Gauss-Newton; mesh face types come from
these fits (fit_rms_mm <= 2 x tess_tol_mm).

All fits are deterministic: directions are sign-normalised (largest component positive) and rms values are the root
mean square of the geometric residuals (distance to the fitted surface) in mm. scipy is imported inside functions.
`fit_cone` (an addition to section 4.10.6) returns its axis oriented from the apex into the cone, since the apex
side matters there.
"""

from __future__ import annotations

import math

import numpy as np

from cad_for_ai.core.types import Vec3

__all__ = ["fit_circle2d", "fit_cone", "fit_cylinder", "fit_plane", "fit_sphere", "sign_normalised"]

_GN_STEPS = 20
_CONE_GN_STEPS = 30


def _vec(v: np.ndarray) -> Vec3:
    return (float(v[0]) + 0.0, float(v[1]) + 0.0, float(v[2]) + 0.0)


def sign_normalised(d: np.ndarray) -> np.ndarray:
    """A unit vector whose largest-magnitude component is positive (the axis convention of section 2.5)."""
    d = np.asarray(d, dtype=np.float64)
    n = float(np.linalg.norm(d))
    if n == 0.0:
        raise ValueError("zero direction")
    d = d / n
    if d[int(np.argmax(np.abs(d)))] < 0:
        d = -d
    return d


def _points(p: np.ndarray, dim: int, need: int) -> np.ndarray:
    a = np.asarray(p, dtype=np.float64).reshape(-1, dim)
    if len(a) < need:
        raise ValueError(f"need at least {need} points, got {len(a)}")
    if not np.isfinite(a).all():
        raise ValueError("points must be finite")
    return a


def fit_plane(p: np.ndarray) -> tuple[Vec3, Vec3, float]:
    """(point, unit normal, rms_mm) of points (n, 3): the centroid and the direction of least variance."""
    a = _points(p, 3, 3)
    c = a.mean(axis=0)
    _, _, vt = np.linalg.svd(a - c, full_matrices=False)
    n = sign_normalised(vt[-1])
    rms = float(np.sqrt(np.mean(((a - c) @ n) ** 2)))
    return _vec(c), _vec(n), rms


def fit_circle2d(p: np.ndarray) -> tuple[tuple[float, float], float, float]:
    """((cx, cy), radius_mm, rms_mm) of points (n, 2): Kasa algebraic fit, then Gauss-Newton on the geometric
    residuals |p - c| - r."""
    a = _points(p, 2, 3)
    shift = a.mean(axis=0)
    q = a - shift
    m = np.column_stack([2 * q, np.ones(len(q))])
    rhs = (q**2).sum(axis=1)
    sol, *_ = np.linalg.lstsq(m, rhs, rcond=None)
    c = sol[:2]
    r = float(np.sqrt(max(sol[2] + c @ c, 0.0)))
    for _ in range(_GN_STEPS):
        d = q - c
        dist = np.linalg.norm(d, axis=1)
        dist[dist == 0] = 1e-300
        res = dist - r
        jac = np.column_stack([-d / dist[:, None], -np.ones(len(q))])
        step, *_ = np.linalg.lstsq(jac, -res, rcond=None)
        c = c + step[:2]
        r = r + float(step[2])
        if np.abs(step).max() < 1e-13 * max(1.0, abs(r)):
            break
    rms = float(np.sqrt(np.mean((np.linalg.norm(q - c, axis=1) - r) ** 2)))
    centre = c + shift
    return (float(centre[0]) + 0.0, float(centre[1]) + 0.0), abs(r), rms


def fit_sphere(p: np.ndarray) -> tuple[Vec3, float, float]:
    """(centre, radius_mm, rms_mm) of points (n, 3): algebraic fit, then Gauss-Newton on |p - c| - r."""
    a = _points(p, 3, 4)
    shift = a.mean(axis=0)
    q = a - shift
    m = np.column_stack([2 * q, np.ones(len(q))])
    rhs = (q**2).sum(axis=1)
    sol, *_ = np.linalg.lstsq(m, rhs, rcond=None)
    c = sol[:3]
    r = float(np.sqrt(max(sol[3] + c @ c, 0.0)))
    for _ in range(_GN_STEPS):
        d = q - c
        dist = np.linalg.norm(d, axis=1)
        dist[dist == 0] = 1e-300
        res = dist - r
        jac = np.column_stack([-d / dist[:, None], -np.ones(len(q))])
        step, *_ = np.linalg.lstsq(jac, -res, rcond=None)
        c = c + step[:3]
        r = r + float(step[3])
        if np.abs(step).max() < 1e-13 * max(1.0, abs(r)):
            break
    rms = float(np.sqrt(np.mean((np.linalg.norm(q - c, axis=1) - abs(r)) ** 2)))
    return _vec(c + shift), abs(r), rms


def _cyl_residuals(q: np.ndarray, c: np.ndarray, d: np.ndarray, r: float) -> np.ndarray:
    v = q - c
    perp = v - np.outer(v @ d, d)
    return np.linalg.norm(perp, axis=1) - r


def _axis_basis(d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    helper = np.array([1.0, 0.0, 0.0]) if abs(d[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(d, helper)
    u /= np.linalg.norm(u)
    return u, np.cross(d, u)


def _cyl_from_axis(q: np.ndarray, d: np.ndarray) -> tuple[np.ndarray, float, float]:
    u, w = _axis_basis(d)
    (cx, cy), r, rms = fit_circle2d(np.column_stack([q @ u, q @ w]))
    return cx * u + cy * w, r, rms


def fit_cylinder(p: np.ndarray, n: np.ndarray | None = None) -> tuple[Vec3, Vec3, float, float]:
    """(axis point, unit axis, radius_mm, rms_mm) of points (n, 3), optionally helped by surface normals `n` (any
    number of rows sampled on the same surface, e.g. triangle normals): the axis starts as the direction most
    perpendicular to the normals (else the best of the three principal directions), the circle is fitted in the
    perpendicular plane, then axis point, direction and radius are refined by Gauss-Newton on the distance to the
    axis minus the radius. The axis point is the projection of the points' centroid onto the axis."""
    a = _points(p, 3, 5)
    shift = a.mean(axis=0)
    q = a - shift
    candidates: list[np.ndarray] = []
    if n is not None:
        nn = np.asarray(n, dtype=np.float64).reshape(-1, 3)
        nn = nn[np.linalg.norm(nn, axis=1) > 0]
        if len(nn) >= 2:
            nn = nn / np.linalg.norm(nn, axis=1)[:, None]
            candidates.append(np.linalg.svd(nn, full_matrices=False)[2][-1])
    if not candidates:
        candidates.extend(np.linalg.svd(q, full_matrices=False)[2])
    best = None
    for d0 in candidates:
        d = d0 / np.linalg.norm(d0)
        c, r, rms = _cyl_from_axis(q, d)
        if best is None or rms < best[3]:
            best = (c, d, r, rms)
    assert best is not None
    c, d, r, _ = best
    # Gauss-Newton on (axis point offset in the plane perpendicular to d: 2, axis tilt: 2, radius: 1).
    for _ in range(_GN_STEPS):
        u, w = _axis_basis(d)
        res = _cyl_residuals(q, c, d, r)
        eps = 1e-7 * max(1.0, abs(r))
        jac = np.empty((len(q), 5))
        base = (c, d, r)
        for k, delta in enumerate((u, w)):
            jac[:, k] = (_cyl_residuals(q, base[0] + eps * delta, d, r) - res) / eps
        for k, delta in enumerate((u, w)):
            dd = d + 1e-7 * delta
            jac[:, 2 + k] = (_cyl_residuals(q, c, dd / np.linalg.norm(dd), r) - res) / 1e-7
        jac[:, 4] = -1.0
        step, *_ = np.linalg.lstsq(jac, -res, rcond=None)
        c = c + step[0] * u + step[1] * w
        d = d + step[2] * u + step[3] * w
        d = d / np.linalg.norm(d)
        r = r + float(step[4])
        if np.abs(step).max() < 1e-12 * max(1.0, abs(r)):
            break
    rms = float(np.sqrt(np.mean(_cyl_residuals(q, c, d, abs(r)) ** 2)))
    d = sign_normalised(d)
    # the axis point nearest to the centroid of the points (origin of q)
    point = c - (c @ d) * d + shift
    return _vec(point), _vec(d), abs(r), rms


def _cone_residuals(q: np.ndarray, c: np.ndarray, d: np.ndarray, r0: float, k: float) -> np.ndarray:
    """Distances to the cone whose radius is r0 + k h at height h = (q - c) . d along the axis (c, d)."""
    v = q - c
    h = v @ d
    perp = v - np.outer(h, d)
    return (np.linalg.norm(perp, axis=1) - (r0 + k * h)) / np.sqrt(1.0 + k * k)


def _cone_from_axis(q: np.ndarray, d: np.ndarray) -> tuple[np.ndarray, float, float, float]:
    """(axis point, r0, slope k, rms) for a fixed axis direction: an algebraic fit of |p_perp - a|^2 as a quadratic in
    the height (5 linear unknowns), then the radial distances as a line r0 + k h."""
    u, w = _axis_basis(d)
    x, y, h = q @ u, q @ w, q @ d
    m = np.column_stack([2 * x, 2 * y, np.ones_like(x), h, h * h])
    sol, *_ = np.linalg.lstsq(m, x * x + y * y, rcond=None)
    rho = np.hypot(x - sol[0], y - sol[1])
    (r0, k), *_ = np.linalg.lstsq(np.column_stack([np.ones_like(h), h]), rho, rcond=None)
    c = sol[0] * u + sol[1] * w
    rms = float(np.sqrt(np.mean(_cone_residuals(q, c, d, float(r0), float(k)) ** 2)))
    return c, float(r0), float(k), rms


def fit_cone(p: np.ndarray, n: np.ndarray | None = None) -> tuple[Vec3, Vec3, float, float]:
    """(apex, unit axis from the apex into the cone, half_angle_deg, rms_mm) of points (n, 3) on a cone, optionally
    helped by surface normals `n` (e.g. triangle normals): the normals of a cone make one angle with its axis, so the
    axis starts as the normal of the plane through their tips (else the best of the three principal directions of the
    points); the axis point, radius and slope then come from a linear fit and are refined with the axis direction by
    Gauss-Newton on the distance to the cone. A cylinder (slope 0) raises ValueError."""
    a = _points(p, 3, 6)
    shift = a.mean(axis=0)
    q = a - shift
    candidates: list[np.ndarray] = []
    if n is not None:
        nn = np.asarray(n, dtype=np.float64).reshape(-1, 3)
        nn = nn[np.linalg.norm(nn, axis=1) > 0]
        if len(nn) >= 3:
            nn = nn / np.linalg.norm(nn, axis=1)[:, None]
            candidates.append(np.linalg.svd(nn - nn.mean(axis=0), full_matrices=False)[2][-1])
    candidates.extend(np.linalg.svd(q, full_matrices=False)[2])
    best = None
    for d0 in candidates:
        d = d0 / np.linalg.norm(d0)
        c, r0, k, rms = _cone_from_axis(q, d)
        if best is None or rms < best[4]:
            best = (c, d, r0, k, rms)
    assert best is not None
    c, d, r0, k, cur = best
    # Gauss-Newton on (axis point offset: 2, axis tilt: 2, radius at h = 0: 1, slope: 1), a step kept only when it
    # lowers the rms (halved up to 8 times): the distance to the axis has a kink at an apex point, where a full
    # step from an exact start can make things worse.
    for _ in range(_CONE_GN_STEPS):
        u, w = _axis_basis(d)
        res = _cone_residuals(q, c, d, r0, k)
        eps = 1e-7 * max(1.0, abs(r0))
        jac = np.empty((len(q), 6))
        for j, delta in enumerate((u, w)):
            jac[:, j] = (_cone_residuals(q, c + eps * delta, d, r0, k) - res) / eps
        for j, delta in enumerate((u, w)):
            dd = d + 1e-7 * delta
            jac[:, 2 + j] = (_cone_residuals(q, c, dd / np.linalg.norm(dd), r0, k) - res) / 1e-7
        jac[:, 4] = (_cone_residuals(q, c, d, r0 + eps, k) - res) / eps
        jac[:, 5] = (_cone_residuals(q, c, d, r0, k + 1e-7) - res) / 1e-7
        step, *_ = np.linalg.lstsq(jac, -res, rcond=None)
        for _half in range(8):
            c1 = c + step[0] * u + step[1] * w
            d1 = d + step[2] * u + step[3] * w
            d1 = d1 / np.linalg.norm(d1)
            r1, k1 = r0 + float(step[4]), k + float(step[5])
            new = float(np.sqrt(np.mean(_cone_residuals(q, c1, d1, r1, k1) ** 2)))
            if new < cur:
                break
            step = step / 2.0
        else:
            break  # no step lowers the rms: converged
        c, d, r0, k, cur = c1, d1, r1, k1, new
        if np.abs(step).max() < 1e-12 * max(1.0, abs(r0)):
            break
    if not (np.isfinite(k) and abs(k) > 1e-9):
        raise ValueError("the points lie on a cylinder, not a cone")
    rms = float(np.sqrt(np.mean(_cone_residuals(q, c, d, r0, k) ** 2)))
    apex = c - (r0 / k) * d + shift
    opening = d if k > 0 else -d
    return _vec(apex), _vec(opening), math.degrees(math.atan(abs(k))), rms
