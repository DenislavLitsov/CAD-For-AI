"""Unit tests of lib/sdf/primitives.py: signed distances of every shape at points with closed-form answers, the
smooth blends and the curve and polygon helpers."""

from __future__ import annotations

import math

import numpy as np

from cad_for_ai.lib.sdf import primitives as pr
from cad_for_ai.testing import approx


def _d(shape: pr.Shape, pts: list[list[float]]) -> np.ndarray:
    p = np.asarray(pts, dtype=float)
    return np.asarray(shape.sdf(p[:, 0], p[:, 1], p[:, 2]), dtype=float)


def test_sphere_box_and_halfspace() -> None:
    """Sphere r 2 at (1, 0, 0): |p - c| - r. Box centre 0, size 2 x 4 x 6: centre -1 (nearest face x = +-1),
    (3, 0, 0) -> 2, (2, 3, 4) -> corner distance sqrt 3; rounded by 0.5 the corner point is 1.5 sqrt 3 - 0.5.
    Half-space through (0, 0, 1) with normal +z: z - 1 (the solid lies below)."""
    s = pr.Sphere((1, 0, 0), 2)
    assert _d(s, [[1, 0, 0], [4, 0, 0], [1, 0, 5]]) == approx([-2.0, 1.0, 3.0])
    b = pr.Box((0, 0, 0), (2, 4, 6))
    assert _d(b, [[0, 0, 0], [3, 0, 0], [2, 3, 4]]) == approx([-1.0, 2.0, math.sqrt(3)])
    rb = pr.Box((0, 0, 0), (2, 4, 6), round_mm=0.5)
    assert _d(rb, [[2, 3, 4], [3, 0, 0]]) == approx([1.5 * math.sqrt(3) - 0.5, 2.0])
    h = pr.HalfSpace((0, 0, 1), (0, 0, 1))
    assert _d(h, [[5, 5, 0], [0, 0, 3]]) == approx([-1.0, 2.0])
    lo, hi = h.bounds()
    assert not np.isfinite(lo).any() and not np.isfinite(hi).any()


def test_capsule_and_round_cone() -> None:
    """Capsule r 1 from (0, 0, 0) to (10, 0, 0): beside the middle (5, 3, 0) -> 2, beyond the end (13, 0, 0) -> 2,
    on the axis -1. Round cone ra 2 at a, rb 1 at b = (10, 0, 0): beyond b along the axis |x - 10| - 1, behind a
    |x| - 2."""
    c = pr.Capsule((0, 0, 0), (10, 0, 0), 1.0)
    assert _d(c, [[5, 3, 0], [13, 0, 0], [5, 0, 0]]) == approx([2.0, 2.0, -1.0])
    rc = pr.Capsule((0, 0, 0), (10, 0, 0), 2.0, 1.0)
    assert _d(rc, [[14, 0, 0], [-5, 0, 0]]) == approx([3.0, 3.0])
    assert _d(rc, [[5, 0, 0]])[0] < -1.0


def test_capped_cone_as_cylinder() -> None:
    """A capped cone with ra = rb = 2 from z 0 to 10 is a cylinder: side (5, 0, 5) -> 3, cap (0, 0, 15) -> 5, inside
    (0, 0, 5) -> -2, past the rim (5, 0, 15) -> sqrt(3^2 + 5^2)."""
    cone = pr.Cone((0, 0, 0), (0, 0, 10), 2.0, 2.0)
    assert _d(cone, [[5, 0, 5], [0, 0, 15], [0, 0, 5], [5, 0, 15]]) == approx([3.0, 5.0, -2.0, math.sqrt(34)])


def test_torus_ellipsoid_revolve_plate() -> None:
    """Torus R 10 r 2 about z: on the tube centre -2, (13, 0, 0) -> 1, the centre 8; about x the tube centre is (0,
    10, 0). Ellipsoid radii 3, 2, 1: exact on the axes ((4, 0, 0) -> 1, (0, 0, 3) -> 2). A revolved rectangle r 0..5,
    z 0..10 is a cylinder: (8, 0, 5) -> 3, (0, 0, 5) -> -5. A 10 x 10 plate in z = 0 of thickness 2: mid -1, (5, 5,
    3) -> 2, (13, 5, 0) -> 3 (rounded edge)."""
    t = pr.Torus((0, 0, 0), 10, 2, (0, 0, 1))
    assert _d(t, [[10, 0, 0], [13, 0, 0], [0, 0, 0]]) == approx([-2.0, 1.0, 8.0])
    tx = pr.Torus((0, 0, 0), 10, 2, (1, 0, 0))
    assert _d(tx, [[0, 10, 0], [0, 0, 10]]) == approx([-2.0, -2.0])
    e = pr.Ellipsoid((0, 0, 0), (3, 2, 1))
    assert _d(e, [[4, 0, 0], [0, 0, 3], [0, 3, 0]]) == approx([1.0, 2.0, 1.0])
    rev = pr.Revolve((0, 0), np.array([[0, 0], [5, 0], [5, 10], [0, 10]], dtype=float))
    assert _d(rev, [[8, 0, 5], [0, 0, 5], [3, 4, 12]]) == approx([3.0, -5.0, 2.0])
    plate = pr.Plate((0, 0, 0), (1, 0, 0), (0, 1, 0), [[0, 0], [10, 0], [10, 10], [0, 10]], 2.0)
    assert _d(plate, [[5, 5, 0], [5, 5, 3], [13, 5, 0]]) == approx([-1.0, 2.0, 3.0])


def test_scaled_is_a_lower_bound_and_group_is_a_union() -> None:
    """A unit-radius capsule along x squashed to 0.5 in local z: the distance is multiplied by the smallest scale (a
    lower bound of the true distance, exact along the squashed axis); a Group without blend is the minimum."""
    cap = pr.Capsule((0, 0, 0), (10, 0, 0), 1.0)
    flat = pr.Scaled(cap, (0, 0, 0), np.eye(3), (1.0, 1.0, 0.5))
    assert _d(flat, [[5, 0, 2]]) == approx([0.5 * (4.0 - 1.0)])
    assert _d(flat, [[5, 3, 0]])[0] <= 2.0
    g = pr.Group([pr.Sphere((0, 0, 0), 1), pr.Sphere((5, 0, 0), 1)])
    assert _d(g, [[2.5, 0, 0], [0, 0, 0], [5, 2, 0]]) == approx([1.5, -1.0, 1.0])


def test_smooth_blends() -> None:
    """smin with k = 0 is min; smin(a, a, k) = a - k/4 (the most a blend adds); smin <= min everywhere; values more
    than k apart are untouched; smax(a, b, k) = -smin(-a, -b, k)."""
    a = np.linspace(-2, 2, 41)
    b = 0.3 - a
    assert pr.smin(a, b, 0.0) == approx(np.minimum(a, b))
    assert pr.smin(a, a, 1.0) == approx(a - 0.25)
    assert np.all(pr.smin(a, b, 1.0) <= np.minimum(a, b))
    far = np.abs(a - b) >= 1.0
    assert pr.smin(a, b, 1.0)[far] == approx(np.minimum(a, b)[far])
    assert pr.smax(a, b, 1.0) == approx(-pr.smin(-a, -b, 1.0))


def test_rotation_frame_curves_polygon() -> None:
    """rotation_xyz((0, 0, 90)) maps x to y; frame(forward) is orthonormal with x along forward; the Catmull-Rom curve
    passes through its control points at integer knots; resample spaces points evenly; polygon_sdf of the 10 x 10
    square: centre -5, (15, 5) -> 5, (13, 14) -> 5 (corner)."""
    assert pr.rotation_xyz((0, 0, 90)) @ [1, 0, 0] == approx([0.0, 1.0, 0.0], abs=1e-12)
    f = pr.frame((1, 1, 0))
    assert f.T @ f == approx(np.eye(3), abs=1e-12) and f[:, 0] == approx(np.array([1, 1, 0]) / math.sqrt(2))
    pts = np.array([[0, 0, 0], [10, 0, 0], [10, 10, 0], [20, 10, 5]], dtype=float)
    curve, knots = pr.catmull_rom(pts, samples=16)
    for k in range(4):
        assert curve[np.argmin(np.abs(knots - k))] == approx(pts[k], abs=1e-9)
    path, _ = pr.resample(pts[:2], 2.5, smooth=False)
    assert np.linalg.norm(np.diff(path, axis=0), axis=1) == approx(np.full(4, 2.5))
    square = np.array([[0, 0], [10, 0], [10, 10], [0, 10]], dtype=float)
    d = pr.polygon_sdf(np.array([5.0, 15.0, 13.0]), np.array([5.0, 5.0, 14.0]), square)
    assert d == approx([-5.0, 5.0, 5.0])
