"""Unit tests of lib/pip/zones: directions, face groups, neck points and zone hulls."""

from __future__ import annotations

import math

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.pip import zones
from cad_for_ai.testing import approx


def test_directions() -> None:
    """Tokens and vectors become unit vectors; the solid-infill angle is atan2(y, x) mod 180, none when vertical;
    the principal axis of points along a line is that line (z-major sign)."""
    assert zones.parse_direction("+y") == approx(np.array([0.0, 1.0, 0.0]))
    assert zones.parse_direction([0, 0, -2]) == approx(np.array([0.0, 0.0, -1.0]))
    assert zones.parse_direction(None) is None and zones.parse_direction([0, 0, 0]) is None
    with pytest.raises(CadError):
        zones.parse_direction("up")
    assert zones.direction_deg(np.array([1.0, 1.0, 0.0]) / math.sqrt(2)) == approx(45.0)
    assert zones.direction_deg(np.array([-1.0, 0.0, 0.0])) == 0.0
    assert zones.direction_deg(np.array([0.0, 0.0, 1.0])) is None
    pts = np.array([[0, 0, z] for z in range(5)], dtype=float) * -1.0
    assert zones.principal_axis(pts) == approx(np.array([0.0, 0.0, 1.0]))


def test_icosphere_directions() -> None:
    """42 unit directions; every direction lies within 21 deg of one of them (support >= 0.93)."""
    d = zones.ICO_DIRS
    assert d.shape == (42, 3) and np.linalg.norm(d, axis=1) == approx(np.ones(42))
    rng = np.random.default_rng(1)
    u = rng.normal(size=(20000, 3))
    u /= np.linalg.norm(u, axis=1, keepdims=True)
    assert float((u @ d.T).max(axis=1).min()) >= 0.93


def test_face_groups_split_disconnected_faces() -> None:
    """Two separate cubes' triangles form two groups of 8 vertices each."""
    a = manifold3d.Manifold.cube((1.0, 1.0, 1.0))
    b = manifold3d.Manifold.cube((1.0, 1.0, 1.0)).translate((5.0, 0.0, 0.0))
    mm = (a + b).to_mesh64()
    verts = np.asarray(mm.vert_properties)[:, :3]
    tris = np.asarray(mm.tri_verts)
    groups = zones.face_groups(verts, tris, np.ones(len(tris), dtype=bool))
    assert sorted(len(g) for g in groups) == [8, 8]


def test_zone_growth_holds_the_reach() -> None:
    """A 32-gon ring of radius 3 at z 0 and 6 (a neck's wall), reach 2 and grow 0.2: the zone contains the prism and
    every point 2.2 mm from it (points on the prism's surface pushed 2.2 mm along random outward-leaning directions),
    and reaches exactly 2.2 / ICO_INRADIUS beyond it along the axes (the icosphere holds the six axis directions);
    ICO_INRADIUS is the inscribed radius of the 42 directions' hull (0.9342)."""
    n, r = 32, 3.0
    ang = 2 * math.pi * np.arange(n) / n
    ring = np.column_stack([r * np.cos(ang), r * np.sin(ang)])
    pts = np.vstack([np.column_stack([ring, np.full(n, 0.0)]), np.column_stack([ring, np.full(n, 6.0)])])
    zone = zones.zone_manifold([pts], np.array([0.0, 0.0, 1.0]), 2.0, 0.2)
    prism = manifold3d.Manifold.cylinder(6.0, r, r, n)
    assert (prism - zone).volume() == approx(0.0, abs=1e-9)
    big = 2.2 / zones.ICO_INRADIUS
    _, _, z0, x1, _, z1 = zone.bounding_box()
    assert (x1, z0, z1) == (approx(r + big), approx(-big), approx(6.0 + big))
    rng = np.random.default_rng(3)
    u = rng.normal(size=(300, 3))
    u /= np.linalg.norm(u, axis=1, keepdims=True)
    base = pts[rng.integers(0, len(pts), 300)]
    probes = base + 2.2 * u
    ball = manifold3d.Manifold.sphere(1e-3, 8)
    inside = [not (zone ^ ball.translate(tuple(q))).is_empty() for q in probes]
    assert all(inside)
    assert zones.ICO_INRADIUS == approx(0.9342, abs=1e-4)
    with pytest.raises(CadError) as info:
        zones.zone_manifold([pts[:2]], np.array([0.0, 0.0, 1.0]), 0.0, 0.0)
    assert info.value.code == "E_GEOM_EMPTY"


def test_neck_points_follow_the_axis() -> None:
    """Sections of two separate squares (one at x 0, one at x 10): the piece holding the axis through (10, 0) is
    taken, as a slab from z bottom to top."""
    cs = manifold3d.CrossSection.square((2.0, 2.0), center=True)
    two = cs + cs.translate((10.0, 0.0))
    pts = zones.neck_points([(0.0, 0.2, two), (0.2, 0.4, two)], (10.0, 0.0, 0.3), np.array([0.0, 0.0, 1.0]))
    assert pts[:, 0].min() == approx(9.0) and pts[:, 0].max() == approx(11.0)
    assert pts[:, 2].min() == 0.0 and pts[:, 2].max() == approx(0.4)
