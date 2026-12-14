"""Unit tests of lib/heightmap/molding.py: parting classes, concave creases, fillet spans and thick samples."""

from __future__ import annotations

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.heightmap import molding


def test_parting_classes() -> None:
    """Heights above h + tol are above, below h - tol below, the rest on the parting plane; None (auto) is neither."""
    h = np.array([0.0, 4.9999999, 5.0, 5.0000001, 10.0])
    above, below = molding.parting_classes(h, 5.0, 1e-6)
    assert above.tolist() == [False, False, False, False, True]
    assert below.tolist() == [True, False, False, False, False]
    a0, b0 = molding.parting_classes(h, None, 1e-6)
    assert not a0.any() and not b0.any()


def test_a_cube_has_no_sharp_internal_corner() -> None:
    """Every edge of a cube is convex: no concave crease, no corner."""
    cube = MeshModel.from_manifold(m3d.Manifold.cube((10, 10, 10)), feature="cube", roles_by_normal=True)
    assert molding.sharp_corners(cube, 5.0) == []


def test_concave_creases_of_a_step() -> None:
    """A 20 x 10 x 5 block with a 10 x 10 x 5 step on half of it has one concave edge (10 long) where the step's side
    meets the lower top: one crease chain, length 10."""
    part = m3d.Manifold.cube((20, 10, 5)) + m3d.Manifold.cube((10, 10, 5)).translate((0, 0, 5))
    model = MeshModel.from_manifold(part, feature="step", roles_by_normal=True)
    spots = molding.sharp_corners(model, 1.0)
    assert len(spots) == 1
    assert spots[0].data["length_mm"] == pytest.approx(10.0)
    assert spots[0].x == pytest.approx(10.0) and spots[0].z == pytest.approx(5.0)


def test_span_of_arcs() -> None:
    """Points on a quarter circle span 90 deg about the axis; a full 36-gon spans 350 (360 minus one gap)."""
    t = np.radians(np.linspace(0.0, 90.0, 10))
    quarter = np.column_stack([np.cos(t), np.sin(t), np.zeros_like(t)])
    assert molding._span_deg(quarter, np.array([0.0, 0.0, 1.0]), np.zeros(3)) == pytest.approx(90.0)
    t = np.radians(np.arange(36) * 10.0)
    full = np.column_stack([np.cos(t), np.sin(t), np.zeros_like(t)])
    assert molding._span_deg(full, np.array([0.0, 0.0, 1.0]), np.zeros(3)) == pytest.approx(350.0)


def test_thick_spots() -> None:
    """Samples thicker than the limit only, size = value = thickness."""
    samples = np.array([[0, 0, 0, 2.0], [1, 0, 0, 6.0], [2, 0, 0, 4.0]])
    spots = molding.thick_spots(samples, 4.0)
    assert [(s.x, s.size, s.value) for s in spots] == [(1.0, 6.0, 6.0)]
    assert molding.thick_spots(None, 1.0) == []
