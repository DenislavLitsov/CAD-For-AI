"""Acceptance tests of mesh.split (section 8.5)."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call, polygon


def test_cube_at_mid_height() -> None:
    """Splitting fixture:cube (z 0..10) at z = 5 gives models above and below of 500.000 each; each side's new face is
    <feature>.cut, a 10 x 10 = 100 plane facing -z (above) or +z (below), and the old names stay."""
    res = call("mesh.split", model="fixture:cube", plane="plane:z=5", feature="cut1")
    assert res.data["volumes_mm3"] == approx([500.0, 500.0])
    above, below = res.models["above"], res.models["below"]
    for side, nz in ((above, -1.0), (below, 1.0)):
        face = side.face_props(side.names.ids("cut1.cut")[0])
        assert face.area_mm2 == approx(100.0) and face.normal == approx((0.0, 0.0, nz), abs=1e-12)
    assert "cube.top" in above.names.names() and "cube.bottom" in below.names.names()


def test_cutter_inside_outside() -> None:
    """A 32-segment cylinder r 3 (z 0..20) through the cube: inside = the 32-gon prism part in the cube,
    16 x 9 sin(2 pi/32) x 10; inside + outside = 1000; the cutter's faces become <feature>.cut."""
    res = call("mesh.split", model="fixture:cube", cutter="fixture:cylinder:r_mm=3,h_mm=20,segments=32", feature="core")
    inside_v, outside_v = res.data["volumes_mm3"]
    assert inside_v == approx(polygon(32).cylinder_mm3(3, 10))
    assert inside_v + outside_v == approx(1000.0)
    assert "core.cut" in res.models["inside"].names.names() and "core.cut" in res.models["outside"].names.names()


def test_split_errors() -> None:
    """Negative controls: a plane above the part leaves one side empty (E_GEOM_EMPTY on plane, naming the cube's z
    span 0 .. 10 and a retry through its middle, plane:z=5); xz (normal -y) beside a box spanning y 0..10 likewise
    retries plane:y=5; a cutter apart from the model leaves nothing inside it (E_GEOM_EMPTY on cutter); neither plane
    nor cutter is E_PARAM_MISSING; both is E_PARAM_CONFLICT."""
    with pytest.raises(CadError) as info:
        call("mesh.split", model="fixture:cube", plane="plane:z=20")
    assert info.value.code == "E_GEOM_EMPTY" and info.value.param == "plane"
    assert info.value.retry == {"plane": "plane:z=5"} and "0 .. 10" in info.value.msg
    box = call("mesh.primitive", shape="box", size_mm=[10, 10, 10], center=False).models["out"]
    with pytest.raises(CadError) as info:
        call("mesh.split", model=box, plane="xz")
    assert info.value.param == "plane" and info.value.retry == {"plane": "plane:y=5"}
    far = call("mesh.primitive", shape="box", size_mm=[2, 2, 2], center=False).models["out"].translate((50, 0, 0))
    with pytest.raises(CadError) as info:
        call("mesh.split", model="fixture:cube", cutter=far)
    assert info.value.code == "E_GEOM_EMPTY" and info.value.param == "cutter"
    with pytest.raises(CadError) as info:
        call("mesh.split", model="fixture:cube")
    assert info.value.code == "E_PARAM_MISSING"
    with pytest.raises(CadError) as info:
        call("mesh.split", model="fixture:cube", plane="xy", cutter="fixture:cube")
    assert info.value.code == "E_PARAM_CONFLICT"
