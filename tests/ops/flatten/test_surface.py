"""Planar, rolled, folded and non-developable open patches."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.names import NameTable
from cad_for_ai.testing import call, envelope


@pytest.mark.brep
def test_cylinder():
    wall = call("flatten.surface", model="fixture:cylinder:r_mm=10,h_mm=20,kernel=brep", faces="cylinder.wall")
    assert wall.data["max_strain_pct"] == 0 and wall.data["mapping"] == "cylinder"
    flat = wall.models["out"]
    assert flat.bbox()[1] == pytest.approx((20 * math.pi, 20, 0))
    assert flat.regions("OUTLINE").area == pytest.approx(400 * math.pi)
    corner = call("flatten.surface", model="fixture:bracket", faces="round.blend[plate.side[s]^plate.side[w]]")
    assert corner.data["area_mm2"] == pytest.approx(8 * math.pi)


@pytest.mark.brep
def test_cone_and_trimmed_plane():
    model = call("part.primitive", shape="cone", r_mm=10, r2_mm=5, h_mm=10, feature="taper").models["out"]
    wall = call("flatten.surface", model=model, faces="taper.wall")
    outer = math.pi * 15 * math.hypot(10, 5)
    assert wall.data["area_mm2"] == pytest.approx(outer)
    assert wall.data["mapping"] == "cone"
    assert wall.models["out"].regions("OUTLINE").area == pytest.approx(outer, rel=0.001)
    plate = call("flatten.surface", model="fixture:bracket", faces="plate.end")
    assert plate.data["area_mm2"] == pytest.approx(60 * 40 - 4 * (4 - math.pi) - 25 * math.pi)
    assert len(plate.models["out"].regions("OUTLINE").interiors) == 1


def test_patch(ws):
    mesh = call("flatten.surface", model="fixture:cylinder:r_mm=10,h_mm=20,segments=32", faces="cylinder.wall")
    area = 32 * 20 * math.sin(math.pi / 32) * 20
    assert mesh.data["area_mm2"] == pytest.approx(area)
    assert mesh.data["max_strain_pct"] < 1e-6
    with np.load(ws.root / mesh.files["mapping"], allow_pickle=False) as mp:
        assert len(mp["points_mm"]) == len(mp["pattern_mm"]) == 66
        a, b = mp["triangles"][:, [0, 1]].T
        assert np.linalg.norm(mp["pattern_mm"][a] - mp["pattern_mm"][b], axis=1) == pytest.approx(
            np.linalg.norm(mp["points_mm"][a] - mp["points_mm"][b], axis=1)
        )
    folded = call("flatten.surface", model="fixture:box", faces="box.top+box.side[+x]")
    assert folded.data["area_mm2"] == pytest.approx(10 * 20 + 20 * 30)
    assert folded.data["max_strain_pct"] < 1e-6
    assert folded.verdict == "pass" and [c.id for c in folded.checks] == ["flatten.max_strain_pct"]


def test_pyramid_needs_strain():
    vertices = np.array([[0.0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0.5, 0.5, 0.5]])
    faces = np.array([[0, 1, 4], [1, 2, 4], [2, 3, 4], [3, 0, 4], [2, 1, 0], [3, 2, 0]])
    model = MeshModel.from_arrays(
        vertices, faces, np.array([1] * 4 + [2] * 2), NameTable({1: "part.sides", 2: "part.base"})
    )
    result = envelope("flatten.surface", model=model, faces="part.sides")
    assert result["verdict"] == "warn" and result["data"]["max_strain_pct"] > 10
    assert result["checks"]["rows"][0][:2] == ["flatten.max_strain_pct", "warn"]
    assert any(w["code"] == "W_ESTIMATE" for w in result["warn"])


@pytest.mark.parametrize("ref", ["faces()", "box.top+box.bottom", "edges()"])
def test_unflattenable(ref):
    with pytest.raises(CadError) as err:
        call("flatten.surface", model="fixture:box", faces=ref)
    assert err.value.code != "E_INTERNAL"
