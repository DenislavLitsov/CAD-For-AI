"""Map displays are pinned, bounded and do not write into a project."""

import json
import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.plate import Bed
from cad_for_ai.lib.prep.plate import build_plate
from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer.maps import inspect_map

THICKNESS = {"mode": "thickness", "limit_mm": 4, "samples": 2000}
OVERHANG = {"mode": "overhang", "nozzle_mm": 0.4, "overhang_deg": 45}


def test_maps_use_the_physical_plate(ws, tmp_path):
    cube = fixture_model("cube")[0]
    assembly, _layout = build_plate({"one": cube, "two": cube}, {}, Bed.create([175, 125, 155], 5, 2.5))
    saved = ws.save(assembly, "layout", op="test", result=None)
    earlier = ws.names()
    for params in [THICKNESS, OVERHANG]:
        root = tmp_path / params["mode"]
        root.mkdir()
        data = inspect_map(assembly, {**params, "model": "layout", "expected": saved.hash, "v": 1}, root)
        assert data["hash"] == saved.hash
        json.dumps(data, allow_nan=False)
        if params == THICKNESS:
            assert data["data"]["sampled"] == 2000 and data["data"]["below"] == 0
            assert data["data"]["min_mm"] == pytest.approx(10)
            assert all(70 < p[0] < 105 and 55 < p[1] < 70 and -0.001 <= p[2] <= 10.001 for p in data["data"]["points"])
        else:
            assert data["data"]["triangles"] == []
            assert data["data"]["overhang_mm2"] == 0
    assert ws.names() == earlier


@pytest.mark.parametrize(
    "args",
    [
        dict(THICKNESS, samples=-1),
        dict(THICKNESS, samples=20_000_000),
        dict(THICKNESS, limit_mm=True),
        dict(THICKNESS, limit_mm=math.inf),
        dict(OVERHANG, nozzle_mm=0.1),
        dict(OVERHANG, overhang_deg=91),
        dict(OVERHANG, op="model.script"),
        dict(OVERHANG, file="other.stl"),
        {"mode": "other"},
    ],
)
def test_map_requests_cannot_supply_extra_parameters(args, tmp_path):
    model = fixture_model("cube")[0]
    with pytest.raises(ValueError):
        inspect_map(model, {**args, "model": "part", "v": 1, "expected": model.version_hash()}, tmp_path)
    assert not list(tmp_path.iterdir())


def test_map_refuses_changed_identity(tmp_path):
    model = fixture_model("cube")[0]
    with pytest.raises(CadError, match="E_VIEW_STALE_REV"):
        inspect_map(model, {**THICKNESS, "model": "part", "v": 1, "expected": "a" * 64}, tmp_path)
