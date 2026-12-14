"""Unit tests of lib/heightmap/visibility.py: directions, surface samples and which samples a direction reaches."""

from __future__ import annotations

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.heightmap import visibility as vis


def test_direction_tokens_and_vectors() -> None:
    """Tokens give unit axes; vectors are normalised; anything else is a ValueError."""
    assert vis.direction("-z").tolist() == [0.0, 0.0, -1.0]
    assert vis.direction("+X").tolist() == [1.0, 0.0, 0.0]
    assert vis.direction((0, 3, 4)).tolist() == pytest.approx([0.0, 0.6, 0.8])
    assert vis.direction("[0, 0, 2]").tolist() == pytest.approx([0.0, 0.0, 1.0])
    for bad in ("down", (0, 0, 0), "1 2"):
        with pytest.raises(ValueError):
            vis.direction(bad)


def test_sample_areas_sum_to_the_surface() -> None:
    """Each sample carries its share of its triangle: the sum is the mesh area, 6 x 10^2 = 600 for a cube."""
    cube = MeshModel.from_manifold(m3d.Manifold.cube((10, 10, 10)), feature="cube", roles_by_normal=True)
    s = vis.surface_points(cube, spacing_mm=1.0)
    assert float(s.area.sum()) == pytest.approx(600.0)
    assert np.allclose(np.linalg.norm(s.normals, axis=1), 1.0)


def test_cube_from_above() -> None:
    """A -z tool reaches the top (faces +z) and the walls (parallel, open beside them), never the bottom."""
    cube = MeshModel.from_manifold(m3d.Manifold.cube((10, 10, 10)), feature="cube", roles_by_normal=True)
    s = vis.surface_points(cube, spacing_mm=2.0)
    hit = vis.reached(cube, s, np.array([0.0, 0.0, -1.0]), parallel="test")
    top, bottom = s.normals[:, 2] > 0.99, s.normals[:, 2] < -0.99
    walls = ~top & ~bottom
    assert hit[top].all() and not hit[bottom].any() and hit[walls].all()


def test_overhang_hides_the_floor() -> None:
    """A 20 x 20 x 2 plate with a 10 x 10 x 2 cap held 4 mm above it by a 2 x 2 post: from -z the plate's top under
    the cap (minus the post) is hidden, the rest of it is reached; free parallel walls are reached without a test."""
    plate = m3d.Manifold.cube((20, 20, 2)).translate((-10, -10, 0))
    post = m3d.Manifold.cube((2, 2, 4)).translate((-1, -1, 2))
    cap = m3d.Manifold.cube((10, 10, 2)).translate((-5, -5, 6))
    part = MeshModel.from_manifold(plate + post + cap, feature="t", roles_by_normal=True)
    s = vis.surface_points(part, spacing_mm=0.5)
    d = np.array([0.0, 0.0, -1.0])
    hit = vis.reached(part, s, d, parallel="test")
    floor = (np.abs(s.pts[:, 2] - 2.0) < 1e-9) & (s.normals[:, 2] > 0.99)
    under = floor & (np.abs(s.pts[:, 0]) < 5) & (np.abs(s.pts[:, 1]) < 5)
    assert not hit[under].any() and hit[floor & ~under].all()
    hidden = float(s.area[under].sum())
    assert hidden == pytest.approx(100.0 - 4.0, rel=0.05)
    free = vis.reached(part, s, d, parallel="free")
    side = np.abs(s.normals[:, 2]) < 1e-9
    assert free[side].all()
