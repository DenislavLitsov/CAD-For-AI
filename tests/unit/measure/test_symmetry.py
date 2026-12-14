"""lib/measure/symmetry.py: inertia frames, mirror and rotation matrices, and the symmetry search."""

from __future__ import annotations

import math

import manifold3d as m3d
import numpy as np

from cad_for_ai.lib.measure import symmetry as ls
from cad_for_ai.testing import approx


def _arrays(m: m3d.Manifold) -> tuple[np.ndarray, np.ndarray]:
    mesh = m.to_mesh64()
    return np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts, dtype=np.int64)


def test_inertia_frame_of_a_box() -> None:
    """A box a x b x c = 10 x 20 x 30 from the origin: centroid (5, 10, 15); unit-density moments
    V (b^2 + c^2) / 12 ... ascending: about z (V (a^2 + b^2) / 12), y, x."""
    v, t = _arrays(m3d.Manifold.cube((10, 20, 30)))
    cen, vals, vecs = ls.inertia_frame(v, t)
    vol = 6000.0
    assert cen == approx([5, 10, 15])
    assert vals == approx([vol * (100 + 400) / 12, vol * (100 + 900) / 12, vol * (400 + 900) / 12])
    assert np.abs(vecs[:, 0]) == approx([0, 0, 1], abs=1e-12)


def test_reflection_and_rotation() -> None:
    """The mirror about x = 2 maps (5, 1, 1) to (-1, 1, 1) and is an involution; the quarter turn about z through
    (1, 0, 0) maps (2, 0, 0) to (1, 1, 0); a full turn is the identity."""
    m = ls.reflection(np.array([2.0, 0, 0]), np.array([1.0, 0, 0]))
    assert m @ np.array([5.0, 1, 1, 1]) == approx([-1, 1, 1, 1]) and m @ m == approx(np.eye(4))
    r = ls.rotation(np.array([1.0, 0, 0]), np.array([0, 0, 1.0]), math.pi / 2)
    assert r @ np.array([2.0, 0, 0, 1]) == approx([1, 1, 0, 1], abs=1e-12)
    assert ls.rotation(np.zeros(3), np.array([0, 1.0, 0]), 2 * math.pi) == approx(np.eye(4), abs=1e-12)


def test_find_symmetry_square_prism() -> None:
    """A square prism 10 x 10 x 4: mirror planes x, y, z through the centroid and the two diagonals (5 planes); the
    axis z is 4-fold."""
    v, t = _arrays(m3d.Manifold.cube((10, 10, 4), True))
    sym = ls.find_symmetry(v, t, tol_mm=1e-6, max_planes=10)
    planes, axes = ls.rows(sym)
    assert len(planes) == 5
    z_axis = [a for a in axes if abs(a[0][2]) > 0.99]
    assert z_axis and z_axis[0][2] == 4
