"""Acceptance tests of mesh.minkowski (section 8.5)."""

from __future__ import annotations

import math

from cad_for_ai.testing import approx, call, fixture_model


def test_box_plus_box_is_a_box() -> None:
    """A 10 mm cube plus a 2 mm cube centred on the origin is a 12 mm cube: 1728 (Minkowski sums of boxes add their
    edge lengths)."""
    a = call("mesh.primitive", shape="box", size_mm=[10, 10, 10]).models["out"]
    b = call("mesh.primitive", shape="box", size_mm=[2, 2, 2]).models["out"]
    assert call("mesh.minkowski", a=a, b=b).data["volume_mm3"] == approx(1728.0)


def test_cube_plus_sphere_is_the_rounded_cube() -> None:
    """Cube a = 10 (axis-aligned) plus a convex polyhedron P centred on the origin: the sum is the union of slabs, so
    V = a^3 + a^2 (w_x + w_y + w_z) + a (A_x + A_y + A_z) + V(P), with w P's widths and A the areas of its
    projections along the axes. For the 16-segment UV sphere of radius 1 every width is 2 and every projection is a
    regular 16-gon of radius 1 (the equator along z, a meridian along x and y): A = 8 sin(2 pi/16)."""
    ball = call("mesh.primitive", shape="sphere", r_mm=1, segments=16).models["out"]
    cube = call("mesh.primitive", shape="box", size_mm=[10, 10, 10]).models["out"]
    v_ball = ball.volume_mm3()
    proj = 8 * math.sin(2 * math.pi / 16)  # 16-gon of radius 1: n/2 r^2 sin(2 pi / n)
    expected = 1000 + 100 * 6 + 10 * 3 * proj + v_ball
    assert call("mesh.minkowski", a=cube, b=ball).data["volume_mm3"] == approx(expected, rel=1e-9)
    _, exact = fixture_model("cube")
    assert exact["volume_mm3"] == 1000.0
