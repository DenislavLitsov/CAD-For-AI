"""The one bed-fit implementation (section 4.10.6), used by print.place, check.fdm and print.arrange.

The footprint's extents along x and y are compared with the bed; rotations about z are tried in step_deg steps over
[0, 180) (a half turn gives the same extents) and the smallest one that fits is returned. Extents of a point set
equal those of its convex hull, so any outline points may be passed: (n, 2) points, or (n, 3) points (model
vertices) whose first two columns are used. Other shapes and non-finite values raise E_PARAM_TYPE.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np

from cad_for_ai.core.errors import CadError

__all__ = ["BED_FIT_DOC", "bed_fit", "bed_fit_report", "rotated_extent"]

BED_FIT_DOC = "the model does not fit the build volume (size: the overshoot)"

_TOL = 1e-9


def _footprint(footprint: np.ndarray) -> np.ndarray:
    """The (n, 2) xy points of a footprint given as (n, 2) or (n, 3) points."""
    p = np.asarray(footprint, dtype=np.float64)
    if p.ndim != 2 or p.shape[1] not in (2, 3):
        raise CadError(
            "E_PARAM_TYPE",
            f"a footprint is (n, 2) or (n, 3) points, not an array of shape {p.shape}",
            "pass the outline's xy points or the model's vertices",
            param="footprint",
        )
    if len(p) == 0:
        raise CadError("E_GEOM_EMPTY", "the footprint has no points", "pass the outline's points", param="footprint")
    if not np.isfinite(p).all():
        raise CadError(
            "E_PARAM_TYPE",
            "the footprint has non-finite coordinates",
            "pass finite points; check the model or outline that gave them",
            param="footprint",
        )
    return p[:, :2]


def rotated_extent(footprint: np.ndarray, angle_deg: float) -> tuple[float, float]:
    """(x extent, y extent) in mm of the footprint ((n, 2), or (n, 3) using x and y) rotated by angle_deg about z."""
    return _extent(_footprint(footprint), angle_deg)


def bed_fit_report(verts: np.ndarray, height_mm: float, bed_mm: Sequence[float]) -> tuple[bool, float | None, float]:
    """Current fit, best feasible turn at one-degree intervals, and current overshoot."""
    pts = _footprint(verts)
    bx, by = float(bed_mm[0]), float(bed_mm[1])
    bz = float(bed_mm[2]) if len(bed_mm) > 2 else math.inf
    if not (math.isfinite(bx) and math.isfinite(by) and bx > 0 and by > 0 and bz > 0):
        raise CadError("E_PARAM_RANGE", "Invalid machine envelope.", "Use positive machine dimensions.", param="bed_mm")
    width, height = _extent(pts, 0)
    over = max(0.0, width - bx, height - by, height_mm - bz)
    if height_mm > bz + _TOL:
        return False, None, over
    if width <= bx + _TOL * max(bx, by, 1.0) and height <= by + _TOL * max(bx, by, 1.0):
        return True, 0.0, 0.0
    if len(pts) > 64:
        from scipy.spatial import ConvexHull, QhullError

        try:
            pts = pts[ConvexHull(pts).vertices]
        except QhullError:
            pass  # A single line can be a valid cutting path.
    best, best_margin = None, -math.inf
    for deg in range(1, 180):
        w, h = _extent(pts, float(deg))
        margin = min(bx - w, by - h)
        if margin >= -_TOL and margin > best_margin + _TOL:
            best, best_margin = float(deg), margin
    return False, best, over


def _extent(p: np.ndarray, angle_deg: float) -> tuple[float, float]:
    a = math.radians(angle_deg)
    c, s = math.cos(a), math.sin(a)
    x = p[:, 0] * c - p[:, 1] * s
    y = p[:, 0] * s + p[:, 1] * c
    return float(x.max() - x.min()), float(y.max() - y.min())


def bed_fit(footprint: np.ndarray, bed_mm: tuple[float, float], *, step_deg: float = 1.0) -> tuple[bool, float | None]:
    """(fits as placed, smallest z rotation in deg that fits or None) for a convex footprint ((n, 2), or (n, 3) model
    vertices, whose x and y are used) on a bed."""
    p = _footprint(footprint)
    if not step_deg > 0:
        raise CadError("E_PARAM_RANGE", f"step_deg must be > 0, not {step_deg}", "pass step_deg=1", param="step_deg")
    bx, by = float(bed_mm[0]), float(bed_mm[1])
    if not (math.isfinite(bx) and math.isfinite(by) and bx > 0 and by > 0):
        raise CadError("E_PARAM_RANGE", f"bed size {bed_mm} must be positive", "pass the bed's x and y", param="bed_mm")
    tol = _TOL * max(bx, by, 1.0)

    def fits(angle: float) -> bool:
        w, h = _extent(p, angle)
        return w <= bx + tol and h <= by + tol

    as_placed = fits(0.0)
    if as_placed:
        return True, 0.0
    n = math.ceil(180.0 / step_deg - _TOL)
    for i in range(1, n):
        angle = i * step_deg
        if angle >= 180.0:
            break
        if fits(angle):
            return False, float(angle)
    return False, None
