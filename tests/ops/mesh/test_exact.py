"""Exact clipping, including coincident planes, internal shells, repeated names and small overlaps."""

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.mesh import rebuild as _rebuild  # noqa: F401
from cad_for_ai.testing import call, fixture_model


@pytest.mark.parametrize(("op", "volume"), [("cut", 500), ("intersect", 500), ("union", 1500)])
def test_box_clipping(op, volume):
    result = call("mesh.boolean_exact", a="fixture:cube", b="fixture:mesh_cube_shifted:dx_mm=5", op=op)
    assert result.data["volume_mm3"] == volume
    mesh = result.models["out"]
    assert mesh.volume_mm3() == pytest.approx(volume) and mesh.bodies() == 1
    assert all(mesh.names.name(int(i)) for i in mesh.arrays()[2])
    if op == "union":
        assert {"cube.top~1", "cube.top~2"} <= set(mesh.names.names())


def test_bore_and_rotation():
    cube, _ = fixture_model("cube")
    drill, _ = fixture_model("cylinder", r_mm=2, h_mm=16, segments=16)
    cut = call("mesh.boolean_exact", a=cube, b=drill.translate((0, 0, -1)), op="cut")
    assert cut.data["volume_mm3"] == pytest.approx(1000 - 10 * 8 * 4 * math.sin(math.pi / 8), abs=1e-10)
    assert any("cylinder" in n for n in cut.models["out"].names.names())
    diamond = cube.evolve(manifold=cube.manifold.rotate((0, 0, 45)))
    common = call("mesh.boolean_exact", a=cube, b=diamond, op="intersect")
    assert common.data["volume_mm3"] == pytest.approx(2000 * (math.sqrt(2) - 1), abs=1e-10)
    rotated = cube.evolve(manifold=cube.manifold.rotate((26, 14, 39)))
    values = {
        op: call("mesh.boolean_exact", a=cube, b=rotated, op=op).data["volume_mm3"]
        for op in ("union", "cut", "intersect")
    }
    assert values["union"] + values["intersect"] == pytest.approx(2000, abs=1e-10)
    assert values["cut"] + values["intersect"] == pytest.approx(1000, abs=1e-10)


def test_overlap_and_thin_sliver():
    cube, _ = fixture_model("cube")
    shifted = cube.translate((2, 3, 4))
    assert call("mesh.boolean_exact", a=cube, b=shifted, op="intersect").data["volume_mm3"] == 8 * 7 * 6
    thin = 2.0**-20
    sliver = call("mesh.boolean_exact", a=cube, b=cube.translate((thin, 0, 0)), op="cut")
    assert sliver.data["volume_mm3"] == 100 * thin
    assert sliver.models["out"].volume_mm3() == pytest.approx(100 * thin, rel=1e-8)


def test_coincident_contained_and_disjoint():
    a, _ = fixture_model("cube")
    inner, _ = fixture_model("cube", size_mm=4)
    for dx in (0, 10, 14):
        assert call("mesh.boolean_exact", a=a, b=a.translate((dx, 0, 0)), op="union").data["volume_mm3"] == (
            1000 if not dx else 2000
        )
        with pytest.raises(CadError) as err:
            call("mesh.boolean_exact", a=a, b=a.translate((dx, 0, 0)), op="intersect" if dx else "cut")
        assert err.value.code == "E_GEOM_EMPTY"
    hollow = call("mesh.boolean_exact", a=a, b=inner.translate((0, 0, 1)), op="cut")
    assert hollow.data["volume_mm3"] == 936
    assert (
        call("mesh.boolean_exact", a=hollow.models["out"], b=inner.translate((0, 0, 1)), op="union").data["volume_mm3"]
        == 1000
    )


def test_complexity_guard():
    with pytest.raises(CadError) as err:
        call("mesh.boolean_exact", a="fixture:sphere:r_mm=10", b="fixture:sphere:r_mm=10", op="cut")
    assert err.value.code == "E_TOO_LARGE" and "mesh.decimate" in err.value.fix
