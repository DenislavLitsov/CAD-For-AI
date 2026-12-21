"""Architectural dimensions survive joins, openings, scaling and saved revisions."""

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope

WALL = {"path_mm": [[0, 0], [3000, 0], [3000, 3000]], "thickness_mm": 200, "height_mm": 2500}


@pytest.mark.brep
def test_wall():
    r = call("arch.wall", **WALL, base_z_mm=180)
    assert r.data["length_mm"] == 6000 and r.data["volume_mm3"] == pytest.approx(3e9)
    assert np.asarray(r.models["out"].bbox()) == pytest.approx(np.array([[0, -100, 180], [3100, 3000, 2680]]))
    assert envelope("check.solid", model=r.models["out"])["verdict"] == "pass"
    loop = [*WALL["path_mm"], [0, 3000], [0, 0]]
    room = call("arch.wall", **{**WALL, "path_mm": loop})
    assert room.data["length_mm"] == 12000 and room.data["segments"] == 4
    assert room.data["volume_mm3"] == pytest.approx((3200**2 - 2800**2) * 2500)


@pytest.mark.brep
def test_opening(ws):
    first = envelope("arch.wall", **WALL, base_z_mm=150, save_as="partition")["models"]["out"]
    cut = envelope("arch.opening", wall=first, at_mm=[-1500, 0], width_mm=900, height_mm=2100, save_as="partition")
    assert cut["data"]["center_mm"] == [1500, 0, 1200]
    assert cut["data"]["removed_mm3"] == 900 * 2100 * 200
    assert cut["models"]["out"] == "partition@v2"
    next_cut = call("arch.opening", wall="partition@v2", at_mm=[1500, 700], width_mm=1100, height_mm=1400)
    assert next_cut.data["segment"] == 1 and next_cut.data["center_mm"] == [3000, 1500, 1550]
    assert next_cut.data["volume_mm3"] == pytest.approx(3e9 - (900 * 2100 + 1100 * 1400) * 200)
    assert ws.load(first).b3d().volume == pytest.approx(3e9)
    with pytest.raises(CadError) as err:
        call("arch.opening", wall=next_cut.models["out"], at_mm=[1500, 700], width_mm=1000, height_mm=1000)
    assert err.value.code == "E_PARAM_CONFLICT"
    for center in [[0, 0], [500, 2300], [3400, 0], [-400, -50]]:
        with pytest.raises(CadError) as err:
            call("arch.opening", wall=first, at_mm=center, width_mm=900, height_mm=800)
        assert err.value.code == "E_PARAM_RANGE"


@pytest.mark.brep
def test_slab():
    outer = [[0, 0], [0, 3000], [3000, 3000], [3000, 0]]
    hole = [[1200, 1200], [1800, 1200], [1800, 1800], [1200, 1800]]
    r = call("arch.slab", outline_mm=outer, voids_mm=[hole], top_z_mm=3000, thickness_mm=200)
    assert r.data["area_mm2"] == 3000**2 - 600**2
    assert r.data["volume_mm3"] == pytest.approx(200 * (3000**2 - 600**2))
    assert r.models["out"].bbox()[0][2] == pytest.approx(2800)
    assert r.models["out"].bbox()[1][2] == pytest.approx(3000)
    miniature = call("arch.scale_for_print", model=r.models["out"], scale_ratio=0.01, min_wall_mm=2.4)
    assert miniature.models["out"].bbox()[1][2] == pytest.approx(30)
    assert miniature.models["out"].bbox()[0][2] == pytest.approx(27.6)


@pytest.mark.brep
@pytest.mark.parametrize("rise,expected", [(2800, 16), (2700, 15), (150, 1)])
def test_stair(rise, expected):
    r = call("arch.stair", total_rise_mm=rise, max_riser_mm=180, tread_mm=280, width_mm=1000)
    assert r.data["risers"] == expected
    assert r.data["riser_mm"] == pytest.approx(rise / expected)
    assert r.data["run_mm"] == expected * 280
    assert r.models["out"].bbox()[1] == pytest.approx([expected * 280, 1000, rise])
    assert r.data["volume_mm3"] == pytest.approx((expected + 1) * rise / 2 * 280 * 1000)


def test_scale_for_print():
    model = "fixture:box:x_mm=5000,y_mm=200,z_mm=2500"
    r = call("arch.scale_for_print", model=model, scale_ratio=0.01, min_wall_mm=2.4)
    assert r.data["thickened_walls"] == 1 and r.data["min_wall_mm"] == pytest.approx(2.4)
    assert r.data["volume_mm3"] == pytest.approx(3000)
    assert r.models["out"].bbox()[1] == pytest.approx((25, 1.2, 25))
    unchanged = call("arch.scale_for_print", model=model, scale_ratio=0.02, min_wall_mm=2.4)
    assert unchanged.data["thickened_walls"] == 0 and unchanged.data["min_wall_mm"] == pytest.approx(4)


@pytest.mark.brep
def test_centerlines_and_cutouts():
    r = call("arch.wall", **WALL)
    door = call("arch.opening", wall=r.models["out"], at_mm=[-1500, 0], width_mm=900, height_mm=2100)
    part = call("arch.scale_for_print", model=door.models["out"], scale_ratio=0.01, min_wall_mm=2.4)
    assert part.data["thickened_walls"] == 2
    assert part.data["parts"]["rows"][0][-1] == "centerlines"
    m = part.models["out"]
    assert m.section(4).area() == pytest.approx((60 - 9) * 2.4)
    assert m.section(23).area() == pytest.approx(60 * 2.4)
    assert part.data["volume_mm3"] == pytest.approx((60 * 25 - 9 * 21) * 2.4)


@pytest.mark.brep
@pytest.mark.parametrize(
    "op,params",
    [
        ("wall", {**WALL, "path_mm": [[0, 0], [0, 0]]}),
        ("wall", {**WALL, "path_mm": [[0, 0], [1000, 1000], [1000, 0], [0, 1000]]}),
        ("slab", {"outline_mm": [[0, 0], [1, 1], [1, 0], [0, 1]], "thickness_mm": 1}),
        ("opening", {"wall": "fixture:box:kernel=brep", "at_mm": [0, 0], "width_mm": 400, "height_mm": 20}),
        ("stair", {"total_rise_mm": 20000, "max_riser_mm": 0.1, "tread_mm": 10, "width_mm": 1000}),
        ("scale_for_print", {"model": "fixture:cube", "scale_ratio": 0, "min_wall_mm": 1}),
    ],
)
def test_invalid(op, params):
    with pytest.raises(CadError) as err:
        call("arch." + op, **params)
    assert err.value.code.startswith("E_") and err.value.code != "E_INTERNAL"
