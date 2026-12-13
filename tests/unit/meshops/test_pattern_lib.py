"""Unit tests of lib/meshops/pattern.py: the transform matrix, Euler angles, rotations between directions, pattern
matrices and transforms of every model kind."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.pointcloud import PointCloudModel
from cad_for_ai.lib.meshops import pattern as tf
from cad_for_ai.testing import approx


def _apply(m4: np.ndarray, p: list[float]) -> np.ndarray:
    return m4[:3, :3] @ np.asarray(p, dtype=float) + m4[:3, 3]


def test_matrix_composition_order() -> None:
    """p' = T(translate) T(about) R_axis Rz Ry Rx M S T(-about) p. For p = (1, 0, 0): scale 2 -> (2, 0, 0); mirror x
    -> (-2, 0, 0); Rz 90 -> (0, -2, 0); translate (0, 0, 5) -> (0, -2, 5). About (1, 0, 0) leaves that point fixed
    under any rotation and scale."""
    m = tf.matrix(translate_mm=(0, 0, 5), rotate_deg=(0, 0, 90), scale=2.0, mirror="x")
    assert _apply(m, [1, 0, 0]) == approx([0.0, -2.0, 5.0], abs=1e-12)
    fixed = tf.matrix(rotate_deg=(30, 40, 50), about_mm=(1, 0, 0), scale=3.0)
    assert _apply(fixed, [1, 0, 0]) == approx([1.0, 0.0, 0.0], abs=1e-12)
    ax = tf.matrix(axis=(0, 0, 1), angle_deg=90)
    assert _apply(ax, [1, 0, 0]) == approx([0.0, 1.0, 0.0], abs=1e-12)
    with pytest.raises(CadError) as info:
        tf.matrix(scale=0.0)
    assert info.value.code == "E_PARAM_RANGE"
    with pytest.raises(CadError) as info:
        tf.matrix(angle_deg=10.0)
    assert info.value.code == "E_PARAM_MISSING"


def test_euler_round_trip() -> None:
    """euler_xyz inverts R = Rz(c) Ry(b) Rx(a) for angles inside (-180, 180) x (-90, 90) x (-180, 180); at b = 90 the
    x angle is folded into z (gimbal lock) but the matrix is the same."""
    for a, b, c in ((10, 20, 30), (-170, 80, 5), (0, -45, 179), (90, 0, -90)):
        r = tf.matrix(rotate_deg=(a, b, c))[:3, :3]
        assert tf.euler_xyz(r) == approx((a, b, c), abs=1e-9)
    lock = tf.matrix(rotate_deg=(30, 90, 10))[:3, :3]
    again = tf.matrix(rotate_deg=tf.euler_xyz(lock))[:3, :3]
    assert tf.euler_xyz(lock)[0] == 0.0 and again == approx(lock, abs=1e-12)


def test_rotation_between_directions() -> None:
    """+x onto -z is 90 deg about +y; equal directions give the identity; opposite directions turn 180 deg (a proper
    rotation, det +1) and map the source onto the target."""
    r = tf.rotation_between((1, 0, 0), (0, 0, -1))
    assert r == approx(tf.matrix(rotate_deg=(0, 90, 0))[:3, :3], abs=1e-12)
    assert tf.rotation_between((0, 0, 2), (0, 0, 1)) == approx(np.eye(3))
    flip = tf.rotation_between((0, 0, 1), (0, 0, -1))
    assert np.linalg.det(flip) == approx(1.0) and flip @ [0, 0, 1] == approx([0, 0, -1], abs=1e-12)


def test_pattern_matrices() -> None:
    """linear n 3 step 15 along +x: offsets 0, 15, 30; polar n 4 about +z: 0, 90, 180, 270 deg (360/n by default),
    about center_mm (10, 0, 0) a point there stays put; unknown keys are E_PARAM_UNKNOWN (negative control)."""
    lin = tf.linear_matrices({"n": 3, "step_mm": 15, "dir": "+x"})
    assert [list(m[:3, 3]) for m in lin] == [[0, 0, 0], [15, 0, 0], [30, 0, 0]]
    pol = tf.polar_matrices({"n": 4})
    moved = np.array([_apply(m, [1, 0, 0]) for m in pol])
    assert moved == approx(np.array([[1, 0, 0], [0, 1, 0], [-1, 0, 0], [0, -1, 0]], dtype=float), abs=1e-12)
    for m in tf.polar_matrices({"n": 3, "center_mm": [10, 0, 0]}):
        assert _apply(m, [10, 0, 0]) == approx([10.0, 0.0, 0.0], abs=1e-12)
    with pytest.raises(CadError) as info:
        tf.linear_matrices({"n": 3, "step": 15})
    assert info.value.code == "E_PARAM_UNKNOWN"


def test_apply_to_a_point_cloud_keeps_its_kind() -> None:
    """A point cloud moved by Rz 90 then +5 in z: (1, 0, 0) -> (0, 1, 5); a uniform scale 2 doubles distances."""
    cloud = PointCloudModel(points=np.array([[1.0, 0.0, 0.0], [0.0, 0.0, 0.0]]))
    out = tf.apply(cloud, tf.matrix(rotate_deg=(0, 0, 90), translate_mm=(0, 0, 5)), feature="mv")
    assert out.kind == "pointcloud" and np.asarray(out.points) == approx(
        np.array([[0.0, 1.0, 5.0], [0.0, 0.0, 5.0]]), abs=1e-12
    )
    big = tf.apply(cloud, tf.matrix(scale=2.0), feature="mv")
    assert math.dist(*np.asarray(big.points)) == approx(2.0)
