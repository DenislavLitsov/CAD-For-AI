"""Placing a model on a printer's bed (section 8.6, print.place): the plate transform and the bed fit.

Placement convention (the same as slice.run's): turn the model about z by rotate_deg, then move the turned footprint's
centre (the centre of the xy bounding box of the turned vertices) to the plate point `at_xy` (default: the bed
centre) and the lowest point to z = 0. The bed is the rectangle 0..bed_x by 0..bed_y with the build height bed_z.

The fit uses kernel.bed.bed_fit (extents of the turned footprint against the bed) plus the placed bounding box
against the bed rectangle and the build height, so a model pushed off the bed by `at_xy` does not fit either.
Rotations follow model.transform: rotate_deg [x, y, z] are extrinsic turns, R = Rz Ry Rx.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.bed import bed_fit

__all__ = [
    "Placement",
    "axis_rotation",
    "bed_size",
    "clean_matrix",
    "euler_matrix",
    "euler_xyz",
    "place_points",
    "plate_matrix",
    "rotation_to",
]

_EPS = 1e-12
FIT_TOL_MM = 1e-6  # placed extents may pass the bed by this much (float noise of the turn)


def axis_rotation(axis: Sequence[float], angle_deg: float) -> np.ndarray:
    """3 x 3 rotation by angle_deg about `axis` (right-handed, Rodrigues); entries below 1e-12 become 0."""
    a = np.asarray(axis, dtype=np.float64)
    n = float(np.linalg.norm(a))
    if not n > 0:
        raise ValueError("the rotation axis has no length")
    a = a / n
    t = math.radians(float(angle_deg))
    k = np.array([[0.0, -a[2], a[1]], [a[2], 0.0, -a[0]], [-a[1], a[0], 0.0]])
    r = np.eye(3) + math.sin(t) * k + (1.0 - math.cos(t)) * (k @ k)
    r[np.abs(r) < _EPS] = 0.0
    return r


def euler_matrix(rotate_deg: Sequence[float]) -> np.ndarray:
    """3 x 3 matrix of extrinsic x, y, z turns in degrees (model.transform's rotate_deg): R = Rz Ry Rx."""
    rx, ry, rz = (float(v) for v in rotate_deg)
    return axis_rotation((0, 0, 1), rz) @ axis_rotation((0, 1, 0), ry) @ axis_rotation((1, 0, 0), rx)


def euler_xyz(r: np.ndarray) -> tuple[float, float, float]:
    """Extrinsic x, y, z angles in degrees with R = Rz(c) Ry(b) Rx(a), b in [-90, 90] (x angle 0 at b = +-90);
    values within 1e-9 deg of 0 are written as 0, and -180 as 180."""
    r = np.asarray(r, dtype=np.float64)[:3, :3]
    sb = -float(np.clip(r[2, 0], -1.0, 1.0))
    b = math.asin(sb)
    if abs(abs(sb) - 1.0) < 1e-12:
        a = 0.0
        c = math.atan2(-r[0, 1], r[1, 1])
    else:
        a = math.atan2(r[2, 1], r[2, 2])
        c = math.atan2(r[1, 0], r[0, 0])
    out = []
    for v in (a, b, c):
        d = math.degrees(v)
        if abs(d) < 1e-9:
            d = 0.0
        if abs(d + 180.0) < 1e-9:
            d = 180.0
        out.append(round(d, 9) + 0.0)
    return out[0], out[1], out[2]


def rotation_to(src: Sequence[float], dst: Sequence[float]) -> np.ndarray:
    """The smallest rotation taking direction src to dst; opposite directions turn 180 deg about x (or y when src
    is along x)."""
    a = np.asarray(src, dtype=np.float64)
    b = np.asarray(dst, dtype=np.float64)
    a = a / np.linalg.norm(a)
    b = b / np.linalg.norm(b)
    c = float(np.clip(a @ b, -1.0, 1.0))
    v = np.cross(a, b)
    s = float(np.linalg.norm(v))
    if s < 1e-12:
        if c > 0:
            return np.eye(3)
        axis = np.array([1.0, 0.0, 0.0]) if abs(a[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        axis = axis - (axis @ a) * a
        return axis_rotation(axis, 180.0)
    return axis_rotation(v / s, math.degrees(math.atan2(s, c)))


def clean_matrix(m: np.ndarray) -> np.ndarray:
    """A copy with entries within 1e-12 of 0 written as 0 and -0.0 as 0 (stable output)."""
    out = np.array(m, dtype=np.float64)
    out[np.abs(out) < 1e-12] = 0.0
    return out + 0.0


def plate_matrix(points: np.ndarray, rotate_deg: float, at_xy: Sequence[float]) -> np.ndarray:
    """4 x 4 model -> plate transform: turn about z by rotate_deg, then move the turned footprint's centre to at_xy
    and the lowest point to z = 0 (slice.run's placement convention)."""
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    rot = np.eye(4)
    rot[:3, :3] = axis_rotation((0, 0, 1), rotate_deg)
    xy = pts[:, :2] @ rot[:2, :2].T
    cx = (float(xy[:, 0].min()) + float(xy[:, 0].max())) / 2.0
    cy = (float(xy[:, 1].min()) + float(xy[:, 1].max())) / 2.0
    move = np.eye(4)
    move[:3, 3] = [float(at_xy[0]) - cx, float(at_xy[1]) - cy, -float(pts[:, 2].min())]
    return clean_matrix(move @ rot)


def bed_size(bed_mm: Sequence[float]) -> tuple[float, float, float]:
    """(x, y, z) of a printer's bed_mm ([x, y] or [x, y, z]; z missing or 0 means unlimited height)."""
    vals = [float(v) for v in bed_mm]
    if len(vals) < 2 or not all(math.isfinite(v) for v in vals) or vals[0] <= 0 or vals[1] <= 0:
        raise CadError(
            "E_PROFILE_INVALID",
            f"the printer's bed_mm {list(bed_mm)} is not [x, y, z] with positive x and y",
            "fix bed_mm in the printer profile",
            param="printer",
        )
    z = vals[2] if len(vals) > 2 and vals[2] > 0 else math.inf
    return vals[0], vals[1], z


@dataclass(frozen=True)
class Placement:
    """A model placed on the bed: the transform, its bounding box and whether it fits."""

    matrix: np.ndarray  # 4 x 4 model -> plate
    bbox_min: tuple[float, float, float]
    bbox_max: tuple[float, float, float]
    fits: bool
    extents_fit: bool  # the turned footprint's extents fit the bed (bed_fit as placed)
    on_bed: bool  # the placed box lies inside the bed rectangle
    height_fits: bool
    turn_deg: float | None  # smallest extra z turn that makes the extents fit (None: none does)
    overshoot_mm: float  # how far the placed box leaves the bed rectangle or the build height (0 when it fits)


def place_points(
    points: np.ndarray,
    bed_mm: Sequence[float],
    rotate_deg: float = 0.0,
    at_xy: Sequence[float] | None = None,
) -> Placement:
    """Place a model's vertices on the bed (module docstring) and test the fit."""
    bx, by, bz = bed_size(bed_mm)
    pts = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    if len(pts) == 0:
        raise CadError("E_GEOM_EMPTY", "the model has no vertices", "pass a closed solid", param="model")
    target = (bx / 2.0, by / 2.0) if at_xy is None else (float(at_xy[0]), float(at_xy[1]))
    m = plate_matrix(pts, rotate_deg, target)
    placed = pts @ m[:3, :3].T + m[:3, 3]
    lo = placed.min(axis=0)
    hi = placed.max(axis=0)
    extents_fit, turn = bed_fit(placed[:, :2], (bx, by))
    if extents_fit:
        turn = 0.0
    tol = FIT_TOL_MM
    on_bed = bool(lo[0] >= -tol and lo[1] >= -tol and hi[0] <= bx + tol and hi[1] <= by + tol)
    height = float(hi[2] - lo[2])
    height_fits = height <= bz + tol
    over = max(0.0, -float(lo[0]), -float(lo[1]), float(hi[0]) - bx, float(hi[1]) - by)
    if not height_fits:
        over = max(over, height - bz)
    fits = bool(extents_fit and on_bed and height_fits)
    return Placement(
        matrix=m,
        bbox_min=(float(lo[0]) + 0.0, float(lo[1]) + 0.0, 0.0),
        bbox_max=(float(hi[0]) + 0.0, float(hi[1]) + 0.0, height),
        fits=fits,
        extents_fit=bool(extents_fit),
        on_bed=on_bed,
        height_fits=bool(height_fits),
        turn_deg=None if turn is None else float(turn),
        overshoot_mm=0.0 if fits else over,
    )
