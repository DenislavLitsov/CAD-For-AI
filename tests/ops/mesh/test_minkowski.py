"""Acceptance tests of mesh.minkowski (section 8.5)."""

from __future__ import annotations

import math

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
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


def _shape(solid):
    return MeshModel.from_manifold(solid, feature="input")


def test_concave_sum_preserves_the_missing_corner():
    # L = A union B with sides 10 x 4 and 4 x 10, both extruded 2 mm.
    # L + unit cube has an 11 x 11 envelope minus a 6 x 6 corner.
    angle = _shape(m3d.Manifold.cube((10, 4, 2)) + m3d.Manifold.cube((4, 10, 2)))
    tool = _shape(m3d.Manifold.cube((1, 1, 1)))
    offset = (12, -8, 3)
    for a, b in [(angle, tool), (tool, angle)]:
        result = call("mesh.minkowski", a=a.translate(offset), b=b)
        out = result.models["out"]
        assert result.data["bodies"] == 1 and result.data["volume_mm3"] == pytest.approx((11**2 - 6**2) * 3)
        assert result.data["area_mm2"] == pytest.approx(2 * (11**2 - 6**2) + 44 * 3)
        assert result.data["size_mm"] == pytest.approx([11, 11, 3])
        assert len(out.names.names()) == 1
        assert out.winding(np.array([[21, 1, 4], [13, 1, 4]])).tolist() == [0, 1]
    # L+L has two arms of width 8 and an extra 14 by 14 central box.
    result = call("mesh.minkowski", a=angle, b=angle)
    assert result.data["volume_mm3"] == pytest.approx((20 * 8 * 2 - 8 * 8 + 6 * 6) * 4)


@pytest.mark.parametrize(("spacing", "count", "volume"), [(10, 10, 2160), (5, 1, 1836)])
def test_distributed_sum_unites_overlap(spacing, count, volume):
    base = m3d.Manifold.cube((4, 4, 4), center=True)
    inputs = _shape(
        m3d.Manifold.batch_boolean([base.translate((i * spacing, 0, 0)) for i in range(10)], m3d.OpType.Add)
    )
    tool = _shape(m3d.Manifold.cube((2, 2, 2), center=True))
    result = call("mesh.minkowski", a=inputs, b=tool)
    assert result.data["bodies"] == count
    assert result.data["volume_mm3"] == pytest.approx(volume)
    assert result.data["size_mm"] == pytest.approx([9 * spacing + 6, 6, 6])
    assert result.data["tris"] == result.models["out"].tris()


def test_enclosed_void_remains_inside_a_component():
    def cube(d):
        return m3d.Manifold.cube((d, d, d), center=True)

    hollow = cube(10) - cube(6)
    # The cavity shrinks by 2 mm while the outside grows by 2 mm.
    for count in (1, 2):
        body = hollow if count == 1 else hollow + hollow.translate((20, 0, 0))
        result = call("mesh.minkowski", a=_shape(body), b=_shape(cube(2)))
        assert result.data["volume_mm3"] == pytest.approx(count * (12**3 - 4**3))
        assert result.models["out"].winding(np.array([[0, 0, 0], [4, 0, 0]])).tolist() == [0, 1]


def test_multiple_cavities_and_islands_at_tool_limits(monkeypatch):
    solid = m3d.Manifold.cube((20, 10, 10))
    for x in (2, 12):
        solid -= m3d.Manifold.cube((6, 6, 6)).translate((x, 2, 2))
    source = _shape(solid + solid.translate((0, -30, 0)))
    tool = _shape(m3d.Manifold.cube((2, 2, 2)).translate((20, -5, 1)))
    budget = source.tris() * tool.tris()
    for a, b in ((source, tool), (tool, source)):
        result = call("mesh.minkowski", a=a, b=b, max_triangle_pairs=budget)
        assert result.data["triangle_pairs"] == budget
        assert result.data["volume_mm3"] == pytest.approx(2 * (22 * 12**2 - 2 * 4**3))
        assert result.data["bbox_min_mm"] == pytest.approx([20, -35, 1])
        assert result.data["bbox_max_mm"] == pytest.approx([42, 7, 13])
        assert result.data["bbox_error_mm"] < 1e-9
    monkeypatch.setattr(MeshModel, "minkowski", lambda *a, **kw: pytest.fail("over-budget native call"))
    with pytest.raises(CadError) as err:
        call("mesh.minkowski", a=source, b=tool, max_triangle_pairs=budget - 1)
    assert err.value.code == "E_TOO_LARGE" and err.value.param == "max_triangle_pairs"


def test_both_operands_have_multiple_bodies_and_cancellation():
    base = m3d.Manifold.cube((1, 1, 1))
    a = _shape(base + base.translate((5, 0, 0)))
    b = _shape(base + base.translate((0, 5, 0)))
    result = call("mesh.minkowski", a=a, b=b)
    assert result.data["bodies"] == 4 and result.data["volume_mm3"] == pytest.approx(32)

    class Stop:
        def progress(self, frac, note):
            assert 0 <= frac <= 1 and "body pairs" in note
            if frac > 0:
                raise InterruptedError

    with pytest.raises(InterruptedError):
        a.minkowski(b, feature="cancelled", ctx=Stop())
