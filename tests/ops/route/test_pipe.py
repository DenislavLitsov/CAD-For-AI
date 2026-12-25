"""Length and topology of spatial routes."""

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope

ELBOW = [[0, 0, 0], [100, 0, 0], [100, 100, 0]]


def test_pipe():
    r = call("route.pipe", points_mm=ELBOW, od_mm=10, bend_r_mm=20)
    d = r.data
    assert d["length_mm"] == pytest.approx(160 + math.pi * 10)
    assert d["straight_mm"] == pytest.approx(160)
    assert d["arcs"]["rows"][0][4] == pytest.approx((80, 20, 0))
    assert d["bends"] == 1 and d["min_bend_ratio"] == 2
    assert d["volume_mm3"] == pytest.approx(math.pi * 25 * d["length_mm"], rel=0.005)
    m = r.models["out"]
    assert m.bbox()[1] == pytest.approx((105, 100, 5)) and m.genus() == 0
    solid = envelope("check.solid", model=m)
    assert solid["verdict"] == r.verdict == "pass"
    assert [c.id for c in r.checks] == [row[0] for row in solid["checks"]["rows"]]  # the pass shows what it rests on


def test_hollow_spatial():
    line = [[0, 0, 0], [100, 0, 0], [100, 50, 0], [100, 50, 100]]
    r = call("route.pipe", points_mm=line, od_mm=10, bend_r_mm=20, wall_mm=1)
    assert r.data["bends"] == 2
    assert r.data["length_mm"] == pytest.approx(250 - 4 * 20 + 20 * math.pi)
    assert r.data["volume_mm3"] == pytest.approx(9 * math.pi * r.data["length_mm"], rel=0.005)
    m = r.models["out"]
    assert m.genus() == 1 and m.bodies() == 1
    assert m.section(75).area() == pytest.approx(9 * math.pi, rel=0.005)
    assert envelope("check.solid", model=m)["verdict"] == "pass"


def test_straight_and_shared_tangency():
    r = call("route.pipe", points_mm=[[0, 0, 0], [50, 0, 0], [75, 0, 0]], od_mm=6, bend_r_mm=15)
    assert r.data["length_mm"] == 75 and r.data["bends"] == 0 and r.data["min_bend_ratio"] is None
    r = call("route.pipe", points_mm=[[0, 0, 0], [50, 0, 0], [50, 40, 0], [100, 40, 0]], od_mm=6, bend_r_mm=20)
    assert r.data["length_mm"] == pytest.approx(60 + math.pi * 20)


@pytest.mark.parametrize(
    "change",
    [
        {"points_mm": [[0, 0, 0], [0, 0, 0]]},
        {"bend_r_mm": 5},
        {"wall_mm": 5},
        {"bend_r_mm": 101},
        {"points_mm": [[0, 0, 0], [50, 0, 0], [50, 30, 0], [0, 30, 0]]},
        {"points_mm": [[0, 0, 0], [100, 0, 0], [100, 100, 0], [50, 100, 0], [50, -50, 0]]},
    ],
)
def test_invalid(change):
    with pytest.raises(CadError) as err:
        call("route.pipe", **{"points_mm": ELBOW, "od_mm": 10, "bend_r_mm": 20, **change})
    assert err.value.code in {"E_PARAM_RANGE", "E_GEOM_OP_FAILED"}
