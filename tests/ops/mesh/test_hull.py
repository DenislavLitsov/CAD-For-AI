"""Acceptance tests of mesh.hull (section 8.5)."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call, envelope, fixture_model, polygon


def test_two_spheres_make_a_capsule() -> None:
    """Hull of two r 5 UV spheres (n = 52 segments, 26 bands) 20 apart along x. Polygon-exact: the hull of a convex
    polyhedron P and its translate by d has V = V(P) + |d| x (area of P projected on the plane normal to d); seen
    along x the UV sphere's outline is its meridian 52-gon, so V = V(P) + 20 x 26 x 25 sin(2 pi/52). Against the
    ideal capsule 4/3 pi 5^3 + pi 5^2 20 = 2094.395 it is short by less than area x sagitta (942.5 x 0.0091)."""
    a, exact = fixture_model("sphere", r_mm=5)
    b = a.translate((20.0, 0.0, 0.0))
    res = call("mesh.hull", models=[a, b], feature="caps")
    assert res.data["volume_mm3"] == approx(exact["volume_mm3"] + 20 * polygon(52).area_mm2(5), rel=1e-9)
    ideal = 4 / 3 * math.pi * 125 + math.pi * 25 * 20
    sagitta = 5 * (1 - math.cos(math.pi / 52))
    assert 0 <= ideal - res.data["volume_mm3"] <= (4 * math.pi * 25 + 2 * math.pi * 5 * 20) * sagitta
    assert res.models["out"].names.names() == ["caps.surface"]


def test_points_hull_is_exact() -> None:
    """The hull of the origin and the three unit points scaled 10 is the corner tetrahedron, V = 10^3 / 6 (an inner
    point changes nothing); a cube (z 0..10) with one extra point (0, 0, 20) adds a pyramid 100 x 10 / 3; hulls of
    named models warn W_NAMES_RESET."""
    res = call("mesh.hull", points_mm=[[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10], [1, 1, 1]])
    assert res.data["volume_mm3"] == approx(1000.0 / 6.0)
    res = call("mesh.hull", models=["fixture:cube"], points_mm=[[0, 0, 20]])
    assert res.data["volume_mm3"] == approx(1000.0 + 100.0 * 10.0 / 3.0)  # cube + pyramid on its top face
    env = envelope("mesh.hull", models=["fixture:cube"], points_mm=[[0, 0, 20]])
    assert "W_NAMES_RESET" in [w["code"] for w in env["warn"]]


def test_tiny_and_flat_point_sets() -> None:
    """The corner tetrahedron of edge 0.1 is a valid hull of 0.1^3 / 6 = 1.667e-4 mm3, below the 0.001 mm3 sliver
    size, and is returned (one convex body has no slivers); four coplanar points are E_PARAM_RANGE on points_mm
    (no volume; add a point off the plane) rather than an empty-result error about booleans."""
    res = call("mesh.hull", points_mm=[[0, 0, 0], [0.1, 0, 0], [0, 0.1, 0], [0, 0, 0.1]])
    assert res.data["volume_mm3"] == approx(0.1**3 / 6.0)
    with pytest.raises(CadError) as info:
        call("mesh.hull", points_mm=[[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]])
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "points_mm" and "coplanar" in info.value.msg
