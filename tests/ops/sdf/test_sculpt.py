"""Acceptance tests of sdf.sculpt (section 8.5)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call


def test_sphere_volume() -> None:
    """Sculpting a sphere r 10 at voxel 0.25 gives 4/3 pi 10^3 = 4188.79 within 0.5 % (marching cubes on the exact
    distance field, simplify(voxel/10)); one body named sculpt.part[ball]; the program is in meta.sdf_program."""
    res = call(
        "sdf.sculpt", parts=[{"id": "ball", "shape": "sphere", "center_mm": [0, 0, 10], "r_mm": 10}], voxel_mm=0.25
    )
    exact = 4 / 3 * math.pi * 1000
    assert abs(res.data["volume_mm3"] - exact) <= 0.005 * exact
    assert res.data["bodies"] == 1
    out = res.models["out"]
    assert out.names.names() == ["sculpt1.part[ball]"]
    assert out.meta["sdf_program"]["voxel_mm"] == 0.25
    assert np.asarray(out.bbox()) == pytest.approx(np.array([[-10, -10, 0], [10, 10, 20]]), abs=0.125)


def test_blend_cut_keep_and_labels() -> None:
    """Two r 5 spheres 8 apart (overlap lens 2 pi (5 - 4)^2 (2 x 5 + 4) / 3 = 29.32) unite to
    2 x 523.599 - 29.32 = 1017.88; a blend of 2 mm adds material in the crease, a cut sphere removes material, and keep
    with a half-space at z = 0 (normal -z) leaves the upper half; every triangle names the part nearest to it."""
    a = {"id": "a", "shape": "sphere", "center_mm": [-4, 0, 0], "r_mm": 5}
    b = {"id": "b", "shape": "sphere", "center_mm": [4, 0, 0], "r_mm": 5}
    lens = 2 * math.pi * (5 - 4) ** 2 * (2 * 5 + 4) / 3
    union = 2 * 4 / 3 * math.pi * 125 - lens
    plain = call("sdf.sculpt", parts=[a, b], voxel_mm=0.2)
    assert abs(plain.data["volume_mm3"] - union) <= 0.005 * union
    blended = call("sdf.sculpt", parts=[a, {**b, "blend_mm": 2}], voxel_mm=0.2)
    assert blended.data["volume_mm3"] > plain.data["volume_mm3"] + 1.0
    half = call(
        "sdf.sculpt",
        parts=[a, b, {"id": "floor", "shape": "halfspace", "point_mm": [0, 0, 0], "normal": [0, 0, -1], "op": "keep"}],
        voxel_mm=0.2,
    )
    assert abs(half.data["volume_mm3"] - union / 2) <= 0.01 * union
    names = half.models["out"].names.names()
    assert {"sculpt1.part[a]", "sculpt1.part[b]", "sculpt1.part[floor]"} <= set(names)
    cut = call(
        "sdf.sculpt",
        parts=[a, b, {"id": "hole", "shape": "sphere", "center_mm": [0, 0, 0], "r_mm": 2, "op": "cut"}],
        voxel_mm=0.2,
    )
    assert cut.data["volume_mm3"] < plain.data["volume_mm3"] - 20.0
    assert "sculpt1.part[hole]" in cut.models["out"].names.names()


def test_mirror_y_is_symmetric() -> None:
    """With mirror_y a part placed at y = +3 also appears at y = -3: the bounding box is symmetric about y = 0 (the
    field is exactly symmetric; the mesh within simplify's voxel/10 = 0.01) and the volume is twice the single
    capsule's (the halves do not touch); both copies carry the part's name."""
    cap = {"id": "arm", "shape": "capsule", "a_mm": [0, 3, 0], "b_mm": [10, 3, 0], "r_mm": 1}
    single = call("sdf.sculpt", parts=[cap], voxel_mm=0.1)
    both = call("sdf.sculpt", parts=[cap], voxel_mm=0.1, mirror_y=True)
    lo, hi = both.models["out"].bbox()
    assert lo[1] == pytest.approx(-hi[1], abs=0.1 / 10)
    assert hi[1] == pytest.approx(4.0, abs=0.1 / 2)
    assert both.data["bodies"] == 2
    assert both.data["volume_mm3"] == pytest.approx(2 * single.data["volume_mm3"], rel=0.01)
    assert both.models["out"].names.names() == ["sculpt1.part[arm]"]


def test_mirror_y_cut_on_one_side_cuts_both() -> None:
    """mirror_y mirrors cuts too: a 20 x 20 x 10 box (4000 mm3) with an r 2 sphere cut centred on its top face at
    y = +5 loses two half balls, 2 x 2/3 pi 2^3 = 33.51 mm3 (within the voxel bound: area x voxel/2)."""
    box = {"id": "body", "shape": "box", "center_mm": [0, 0, 5], "size_mm": [20, 20, 10]}
    hole = {"id": "dent", "shape": "sphere", "center_mm": [0, 5, 10], "r_mm": 2, "op": "cut"}
    res = call("sdf.sculpt", parts=[box, hole], voxel_mm=0.1, mirror_y=True)
    lost = 2 * 2 / 3 * 3.141592653589793 * 8
    bound = (2 * (400 + 200 + 200) + 2 * 2 * 3.141592653589793 * 4) * 0.1 / 2
    assert abs(res.data["volume_mm3"] - (4000 - lost)) <= bound
    assert res.data["volume_mm3"] < call("sdf.sculpt", parts=[box], voxel_mm=0.1).data["volume_mm3"] - 0.8 * lost


def test_part_errors() -> None:
    """Negative controls: an unknown shape (did_you_mean), an unknown key, a missing key and an added half-space
    without bounds_mm are parameter errors on parts; a sphere r 0.05 sampled at voxel 0.25 holds no sample, which
    is E_GEOM_EMPTY naming voxel_mm."""
    with pytest.raises(CadError) as info:
        call("sdf.sculpt", parts=[{"shape": "spere", "center_mm": [0, 0, 0], "r_mm": 1}])
    assert info.value.code == "E_PARAM_RANGE" and "sphere" in info.value.did_you_mean
    with pytest.raises(CadError) as info:
        call("sdf.sculpt", parts=[{"shape": "sphere", "center_mm": [0, 0, 0], "radius_mm": 1}])
    assert info.value.code == "E_PARAM_UNKNOWN"
    with pytest.raises(CadError) as info:
        call("sdf.sculpt", parts=[{"shape": "sphere", "center_mm": [0, 0, 0]}])
    assert info.value.code == "E_PARAM_MISSING"
    with pytest.raises(CadError) as info:
        call("sdf.sculpt", parts=[{"shape": "halfspace", "point_mm": [0, 0, 0], "normal": [0, 0, 1]}])
    assert info.value.code == "E_PARAM_MISSING" and info.value.param == "bounds_mm"
    with pytest.raises(CadError) as info:  # a part smaller than half a voxel: no sample inside, the fix is voxel_mm
        call("sdf.sculpt", parts=[{"shape": "sphere", "center_mm": [0.1, 0.1, 0.1], "r_mm": 0.05}], voxel_mm=0.25)
    assert info.value.code == "E_GEOM_EMPTY" and info.value.param == "voxel_mm"


def test_bounds_errors() -> None:
    """Negative controls: bounds_mm that is empty, has one point, or has min >= max is E_PARAM_RANGE on bounds_mm.
    Bounds clip the solid: a sphere r 5 clipped at z = 0 keeps the upper half, 2/3 pi 125 = 261.80, within the voxel
    bound (area 3 pi 25 x voxel/2); an added half-space (solid below z = 0) clipped to [-5, 5]^3 is the 10 x 10 x 5
    box, 500 within (2 x 100 + 4 x 50) x voxel/2."""
    ball = {"id": "b", "shape": "sphere", "center_mm": [0, 0, 0], "r_mm": 5}
    for bad in ([], [[0, 0, 0]], [[0, 0, 0], [0, 1, 1]]):
        with pytest.raises(CadError) as info:
            call("sdf.sculpt", parts=[ball], bounds_mm=bad)
        assert info.value.code == "E_PARAM_RANGE" and info.value.param == "bounds_mm"
    half = call("sdf.sculpt", parts=[ball], voxel_mm=0.2, bounds_mm=[[-6, -6, 0], [6, 6, 6]])
    exact = 2 / 3 * math.pi * 125
    assert abs(half.data["volume_mm3"] - exact) <= 3 * math.pi * 25 * 0.2 / 2
    assert half.models["out"].bbox()[0][2] == pytest.approx(0.0, abs=0.1)
    floor = {"id": "floor", "shape": "halfspace", "point_mm": [0, 0, 0], "normal": [0, 0, 1]}
    slab = call("sdf.sculpt", parts=[floor], voxel_mm=0.2, bounds_mm=[[-5, -5, -5], [5, 5, 5]])
    assert abs(slab.data["volume_mm3"] - 500.0) <= (2 * 100 + 4 * 50) * 0.2 / 2
