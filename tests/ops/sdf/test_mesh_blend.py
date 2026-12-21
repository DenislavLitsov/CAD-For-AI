"""Signed-field rounding, label transfer and reuse in independent sculpt operations."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.meshops.decimate import MeshDistance
from cad_for_ai.testing import call, fixture_model


@pytest.mark.parametrize("radius", [0, 1.5])
def test_rounded_box(radius):
    r = call("sdf.from_mesh_blend", model="fixture:cube", blend_mm=radius, voxel_mm=0.25, feature="blend")
    # Rounded cube = eroded core + 6 slabs + 12 quarter cylinders + 8 sphere octants.
    a = 10 - 2 * radius
    expected = a**3 + 6 * a * a * radius + 3 * math.pi * a * radius**2 + 4 / 3 * math.pi * radius**3
    assert r.data["volume_mm3"] == pytest.approx(expected, rel=0.025 if radius else 0.01)
    assert r.data["bodies"] == 1 and r.data["voxel_mm"] == 0.25
    out = r.models["out"]
    assert np.asarray(out.bbox()) == pytest.approx(np.array([[-5, -5, 0], [5, 5, 10]]), abs=0.125)
    assert {"cube.top", "cube.bottom", "blend.round"} <= set(out.names.names())
    if radius:
        assert r.data["volume_mm3"] < 975


def test_reentrant_corner():
    cube, _ = fixture_model("cube")
    corner = cube.evolve(manifold=cube.manifold - cube.translate((5, 5, 0)).manifold)
    r = call("sdf.from_mesh_blend", model=corner, blend_mm=1.5, voxel_mm=0.375)
    v, t, _ = r.models["out"].arrays()
    arc = 1.5 * (1 - 1 / math.sqrt(2))
    distances = MeshDistance(v, t).query(np.array([[0, 0, 5], [arc, arc, 5]]), exact=True)[0]
    assert distances[0] == pytest.approx(math.sqrt(2) * arc, abs=0.1875)
    assert distances[1] < 0.1875


def test_mesh_sculpt_input():
    mesh = {"shape": "mesh", "index": 0, "id": "base"}
    sphere = {"shape": "sphere", "id": "ball", "r_mm": 3, "center_mm": [0, 0, 10], "blend_mm": 1}
    res = call("sdf.sculpt", meshes=["fixture:cube"], parts=[mesh, sphere], voxel_mm=0.4)
    out = res.models["out"]
    assert res.data["bodies"] == 1 and 1040 < out.volume_mm3() < 1080
    assert out.meta["sdf_program"]["meshes"] == ["fixture:cube"]
    assert set(out.names.names()) == {"sculpt1.part[base]", "sculpt1.part[ball]"}
    cut = call("sdf.sculpt", meshes=["fixture:cube"], parts=[mesh, {**sphere, "op": "cut"}], voxel_mm=0.4)
    assert 910 < cut.data["volume_mm3"] < 965
    for index in (-1, 1, True, "base"):
        with pytest.raises(CadError, match="mesh index"):
            call("sdf.sculpt", meshes=["fixture:cube"], parts=[{**mesh, "index": index}])


def test_empty_core_and_grid_limits():
    for params, reason in [({"blend_mm": 5}, "E_GEOM_EMPTY"), ({"blend_mm": 0, "voxel_mm": 1e-10}, "E_TOO_LARGE")]:
        with pytest.raises(CadError) as err:
            call("sdf.from_mesh_blend", model="fixture:cube", **params)
        assert err.value.code == reason
