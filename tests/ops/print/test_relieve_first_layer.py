"""Acceptance tests of print.relieve_first_layer (section 8.6)."""

from __future__ import annotations

import math

import manifold3d
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import approx, call, polygon


def test_cube_bottom_steps() -> None:
    """A 20 mm cube at 0.2 mm layers, depth 0.4 (inset 0.4: a stepped 45 deg chamfer): layer 1 is pulled in 0.4,
    layer 2 by 0.2, the rest stays: first-layer area 19.2^2 (relieved 400 - 368.64 = 31.36), second 19.6^2, third
    400; the volume loses 0.2 x (400 - 19.2^2) + 0.2 x (400 - 19.6^2) = 6.272 + 3.168 = 9.44 mm3. inset_mm 0.2 with
    depth 0.4 pulls layer 1 in by 0.2 and layer 2 by 0.1 (20^2 - 19.6^2 = 15.84)."""
    res = call("print.relieve_first_layer", model="fixture:cube:size_mm=20")
    assert res.data["relieved_area_mm2"] == approx(31.36, abs=1e-6) and res.data["layers"] == 2
    out = res.models["out"]
    lo, _ = out.bbox()
    for z, side in ((0.1, 19.2), (0.3, 19.6), (0.5, 20.0)):
        assert out.manifold.slice(lo[2] + z).area() == approx(side * side, abs=1e-6)
    assert res.data["volume_mm3"] == approx(8000.0 - 6.272 - 3.168, abs=1e-6)
    half = call("print.relieve_first_layer", model="fixture:cube:size_mm=20", inset_mm=0.2)
    assert half.data["relieved_area_mm2"] == approx(400 - 19.6**2, abs=1e-6)
    assert half.models["out"].manifold.slice(lo[2] + 0.3).area() == approx(19.8**2, abs=1e-6)


def test_hole_grows_and_names() -> None:
    """A 20 x 20 x 5 plate with a 32-gon hole r 3 (through): the first layer's hole grows by 0.4 too (mitred: the
    hole's apothem + 0.4, a 32-gon of circumradius (3 cos(pi/32) + 0.4) / cos(pi/32)): first-layer area
    (19.2^2 - that 32-gon); the cut faces are named <feature>.relief and the old names stay."""
    plate = manifold3d.Manifold.cube((20.0, 20.0, 5.0), center=True).translate((0.0, 0.0, 2.5))
    hole = manifold3d.Manifold.cylinder(7.0, 3.0, 3.0, 32).translate((0.0, 0.0, -1.0))
    model = MeshModel.from_manifold(plate - hole, feature="plate", roles_by_normal=True)
    res = call("print.relieve_first_layer", model=model, feature="foot")
    r = (3.0 * math.cos(math.pi / 32) + 0.4) / math.cos(math.pi / 32)
    first = 19.2**2 - polygon(32).area_mm2(r)
    out = res.models["out"]
    assert out.manifold.slice(0.1).area() == approx(first, abs=1e-6)
    assert "foot.relief" in out.names.names() and "plate.top" in out.names.names()


def test_steep_sides_lose_only_their_own_inset() -> None:
    """A 20 x 20 square frustum 2 mm high whose sides rise 20 deg over the bed (each side moves in k = 1 / tan 20 deg
    per mm of height): layer 1's section at its mid height (0.1) is w1 = 20 - 0.2 k wide, layer 2's (0.3) 20 - 0.6 k.
    Depth 0.4 and inset 0.4: layer 1 is pulled in 0.4 from its own section, so all of it, up to its top at 0.2, is
    (w1 - 0.8) wide, however much smaller layer 2 is (the step over it reaches down only within layer 1's own band);
    relieved_area_mm2 = w1^2 - (w1 - 0.8)^2; layer 2 is 20 - 0.6 k - 0.4 wide. The summary says 'smaller'."""
    k = 1.0 / math.tan(math.radians(20.0))
    top = 10.0 - 2.0 * k
    square = manifold3d.CrossSection.square((20.0, 20.0), center=True)
    frustum = manifold3d.Manifold.extrude(square, 2.0, scale_top=(top / 10.0, top / 10.0))
    res = call("print.relieve_first_layer", model=MeshModel.from_manifold(frustum, feature="foot"))
    w1 = 20.0 - 0.2 * k
    assert res.data["relieved_area_mm2"] == approx(w1**2 - (w1 - 0.8) ** 2, abs=1e-6)
    out = res.models["out"].manifold
    for z in (0.05, 0.1, 0.15, 0.199):
        assert out.slice(z).area() == approx((w1 - 0.8) ** 2, abs=1e-6)
    assert out.slice(0.3).area() == approx((20.0 - 0.6 * k - 0.4) ** 2, abs=1e-6)
    assert "smaller" in res.summary and "relieved 2 layers" in res.summary


def test_too_large_inset() -> None:
    """Negative controls: an inset of 6 on a 10 mm cube removes the whole first outline (E_PARAM_RANGE on inset_mm);
    the repaired inset 0.4 passes."""
    with pytest.raises(CadError) as info:
        call("print.relieve_first_layer", model="fixture:cube", inset_mm=6)
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "inset_mm"
    assert call("print.relieve_first_layer", model="fixture:cube", inset_mm=0.4).data["layers"] == 2
