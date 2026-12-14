"""Unit tests of lib/heightmap/depth.py: tool frames, critical heights, depth stacks, closing residue and holes."""

from __future__ import annotations

import math

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.heightmap import depth


def _mesh(m: m3d.Manifold) -> MeshModel:
    return MeshModel.from_manifold(m, feature="part", roles_by_normal=True)


@pytest.mark.parametrize("d", [(0, 0, -1), (0, 0, 1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (1, 2, 3)])
def test_rotation_maps_the_tool_to_minus_z(d: tuple[float, float, float]) -> None:
    """R d / |d| = (0, 0, -1) and R is a proper rotation (R^T R = I, det 1)."""
    r = depth.rotation_to_minus_z(d)
    v = np.asarray(d, dtype=float) / np.linalg.norm(d)
    assert r @ v == pytest.approx([0.0, 0.0, -1.0], abs=1e-12)
    assert r.T @ r == pytest.approx(np.eye(3), abs=1e-12)
    assert np.linalg.det(r) == pytest.approx(1.0)


def test_slice_bands_follow_critical_heights() -> None:
    """A 20 x 20 x 10 block with a 10 x 10 x 5 step on top: vertex heights 0, 10, 15, so two bands, sliced at their
    middles 12.5 and 5 (top first), with the bands' exact bounds."""
    part = m3d.Manifold.cube((20, 20, 10)) + m3d.Manifold.cube((10, 10, 5)).translate((0, 0, 10))
    z, lo, hi = depth.slice_bands(_mesh(part))
    assert z.tolist() == [12.5, 5.0] and lo.tolist() == [10.0, 0.0] and hi.tolist() == [15.0, 10.0]


def test_depth_stack_union_grows_downwards() -> None:
    """An inverted step (a 10 x 10 x 10 post under a 20 x 20 x 5 cap): the cap shadows the post, so U at the post's
    depth is the cap's 400 mm2 although the section there is 100 mm2."""
    part = m3d.Manifold.cube((10, 10, 10)).translate((5, 5, 0)) + m3d.Manifold.cube((20, 20, 5)).translate((0, 0, 10))
    stack = depth.depth_stack(_mesh(part))
    assert [round(s.area(), 9) for s in stack.sections] == [400.0, 100.0]
    assert [round(u.area(), 9) for u in stack.union] == [400.0, 400.0]
    assert stack.keys[0] == stack.keys[1]


def test_residue_of_a_square_hole() -> None:
    """A 10 x 10 square hole in a 30 x 30 square: a disc of radius 2 leaves 4 corners of r^2 (1 - pi/4) = 0.8584
    (+- 1e-3, round-join chords); radius 6 (> half the width) fills the whole hole: one piece of 100, not round."""
    u = m3d.CrossSection.square((30, 30), center=True) - m3d.CrossSection.square((10, 10), center=True)
    pieces = depth.residue(u, 2.0)
    assert len(pieces) == 4
    assert all(p.area == pytest.approx(4 * (1 - math.pi / 4), abs=1e-3) and not p.round_hole for p in pieces)
    whole = depth.residue(u, 6.0)
    assert len(whole) == 1 and whole[0].area == pytest.approx(100.0, abs=1e-6) and not whole[0].round_hole


def test_round_hole_is_drilled_not_residue() -> None:
    """A round hole r 3 (64-gon) filled whole by a radius 4 closing is marked round_hole; radius 2 leaves nothing
    above the noise floor (each 5.6 deg vertex leaves about r^2 a^3 / 24)."""
    u = m3d.CrossSection.square((30, 30), center=True) - m3d.CrossSection.circle(3.0, 64)
    filled = depth.residue(u, 4.0)
    assert len(filled) == 1 and filled[0].round_hole
    assert depth.residue(u, 2.0) == []


def test_holes_report_circularity_and_inscribed_radius() -> None:
    """A 10 x 6 rectangular hole: circularity 4 pi A / P^2 = 4 pi 60 / 32^2 = 0.7363, inscribed radius 3."""
    u = m3d.CrossSection.square((30, 30), center=True) - m3d.CrossSection.square((10, 6), center=True)
    (hole,) = depth.holes(u)
    assert hole.area == pytest.approx(60.0)
    assert hole.circularity == pytest.approx(4 * math.pi * 60 / 32**2)
    assert hole.inscribed_r == pytest.approx(3.0, abs=1e-3)
    assert not hole.round
