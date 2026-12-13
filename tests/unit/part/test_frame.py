"""Unit tests of lib/part/frame.py: the part.hole face frame of section 8.4 (faces parallel to XY keep the global X
and Y; other faces: origin at the centroid, y up the slope, x = y x n; Point3 values projected along n; axis -n)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.part.frame import face_frame_of, place_points


def test_xy_faces_keep_the_global_x_and_y() -> None:
    """Top face at z 8 (centroid (3, 4, 8), n +z): (15, 0) lands on (15, 0, 8), the Point3 (1, 2, 30) on (1, 2, 8),
    and the axis is -z; the bottom face (n -z) gives the same x, y and the axis +z."""
    top = face_frame_of((3.0, 4.0, 8.0), (0.0, 0.0, 1.0))
    assert top.xy_parallel
    pts = place_points(top, [[15.0, 0.0], [1.0, 2.0, 30.0]])
    assert np.allclose(pts[0], (15.0, 0.0, 8.0)) and np.allclose(pts[1], (1.0, 2.0, 8.0))
    assert top.axis == (0.0, 0.0, -1.0)
    bottom = face_frame_of((3.0, 4.0, 0.0), (0.0, 0.0, -1.0))
    assert np.allclose(place_points(bottom, [[15.0, 0.0]])[0], (15.0, 0.0, 0.0))
    assert bottom.axis == (0.0, 0.0, 1.0)


def test_nearly_level_faces_project_along_their_normal() -> None:
    """A face tilted by 0.5 deg about x (n = (0, sin a, cos a), |n . z| = cos a > 0.999) counts as parallel to XY:
    (0, 10) is the global point q = (0, 10, 5) projected along n onto the plane through the centroid (0, 0, 5):
    q - 10 sin a n = (0, 10 cos^2 a, 5 - 10 sin a cos a)."""
    a = math.radians(0.5)
    n = (0.0, math.sin(a), math.cos(a))
    frame = face_frame_of((0.0, 0.0, 5.0), n)
    assert frame.xy_parallel
    p = place_points(frame, [[0.0, 10.0]])[0]
    assert np.allclose(p, (0.0, 10.0 * math.cos(a) ** 2, 5.0 - 10.0 * math.sin(a) * math.cos(a)), atol=1e-12)


def test_side_face_frame_of_the_acceptance_box() -> None:
    """side[+x] of a 10 x 20 x 30 box centred at the origin (centroid (5, 0, 0), n +x): y = +z, x = y x n = +y, so
    at_mm (0, 0) is (5, 0, 0), (3, 4) is (5, 3, 4), and the axis is -x (the 8.4 acceptance)."""
    frame = face_frame_of((5.0, 0.0, 0.0), (1.0, 0.0, 0.0))
    assert not frame.xy_parallel
    assert np.allclose(frame.y_dir, (0, 0, 1)) and np.allclose(frame.x_dir, (0, 1, 0))
    a, b = place_points(frame, [[0.0, 0.0], [3.0, 4.0]])
    assert np.allclose(a, (5, 0, 0)) and np.allclose(b, (5, 3, 4))
    assert frame.axis == (-1.0, 0.0, 0.0)


def test_sloped_face_has_y_up_the_slope_and_x_to_the_right() -> None:
    """A face sloping at 60 deg (n = (0, -sin 30, cos 30), seen from outside facing -y and up): y = z - (z . n) n,
    normalised, = (0, cos 30, sin 30) (up the slope), x = y x n = (1, 0, 0); the frame is orthonormal."""
    c30, s30 = math.cos(math.radians(30)), math.sin(math.radians(30))
    frame = face_frame_of((1.0, 2.0, 3.0), (0.0, -s30, c30))
    assert not frame.xy_parallel
    assert np.allclose(frame.y_dir, (0.0, c30, s30))
    assert np.allclose(frame.x_dir, (1.0, 0.0, 0.0))
    x, y, n = (np.asarray(v) for v in (frame.x_dir, frame.y_dir, frame.normal))
    assert np.allclose([x @ y, x @ n, y @ n], 0.0) and np.allclose(np.cross(x, y), n)
    assert np.allclose(place_points(frame, [[2.0, 0.0]])[0], (3.0, 2.0, 3.0))


def test_bad_points_and_degenerate_normals() -> None:
    """Four coordinates: E_PARAM_TYPE on at_mm; a NaN: E_PARAM_RANGE on at_mm; a zero normal: E_GEOM_OP_FAILED."""
    frame = face_frame_of((0.0, 0.0, 0.0), (0.0, 0.0, 1.0))
    with pytest.raises(CadError) as info:
        place_points(frame, [[1.0, 2.0, 3.0, 4.0]])
    assert info.value.code == "E_PARAM_TYPE" and info.value.param == "at_mm"
    with pytest.raises(CadError) as info:
        place_points(frame, [[float("nan"), 0.0]])
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "at_mm"
    with pytest.raises(CadError) as info:
        face_frame_of((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
    assert info.value.code == "E_GEOM_OP_FAILED"
