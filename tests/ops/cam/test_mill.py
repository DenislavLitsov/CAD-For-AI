"""Known 2.5D swept geometry and explicit entry and clearance motion."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import acceptance
from cad_for_ai.ops.cam import operations as _cam  # noqa:F401
from cad_for_ai.testing import call


def plan(name, **changes):
    op = "cam." + name
    return call(op, **{**acceptance(op)[0].params, **changes})


@pytest.mark.parametrize("name", ["face", "pocket", "contour", "drill"])
def test_clearance_motion(name):
    result = plan(name)
    tp = result.models["out"]
    d = result.data
    c = tp.cols
    assert tp.process == "cnc" and d["moves"] == len(tp) == len(c["kind"])
    assert np.isfinite(np.asarray(list(c.values()))).all()
    assert c["z1_mm"][0] == c["z1_mm"][-1] == d["safe_z_mm"]
    for axis in "xyz":
        assert np.array_equal(c[axis + "0_mm"][1:], c[axis + "1_mm"][:-1])
    moves_xy = (c["x1_mm"] != c["x0_mm"]) | (c["y1_mm"] != c["y0_mm"])
    assert np.all(c["z0_mm"][moves_xy & (c["kind"] == 0)] == d["safe_z_mm"])
    assert np.all(c["z1_mm"][moves_xy & (c["kind"] == 0)] == d["safe_z_mm"])
    assert d["preview"] and result.verdict == "warn" and not c["spindle"].any()
    assert d["cut_length_mm"] > 0 and d["rapid_length_mm"] > 0 and d["time_s"] > 0


def test_face():
    r = plan("face", feed_mm_s=4, plunge_mm_s=1, spindle_rpm=5000)
    assert r.data["passes"] == 10 and r.data["coverage_ratio"] == pytest.approx(1.0)
    assert not r.data["preview"] and r.data["time_s"] == pytest.approx(10 * (56 / 4 + 5.5))
    assert np.all(r.models["out"].cols["spindle_rpm"] == 5000)
    other = plan("face", model="fixture:box:x_mm=30,y_mm=17,z_mm=5", stepover_mm=4, depth_mm=3, stepdown_mm=2)
    assert other.data["levels"] == 2 and other.data["passes"] == 10
    assert other.data["coverage_ratio"] == pytest.approx(1)


def test_pocket():
    r = plan("pocket")
    target = 400 - 4 * 3**2 * (1 - math.pi / 4)
    assert r.data["removed_mm3"] == pytest.approx(target * 5, rel=1e-6)
    assert r.data["coverage_ratio"] == pytest.approx(target / 400, rel=1e-6)
    assert r.data["min_wall_distance_mm"] == pytest.approx(3)
    c = r.models["out"].cols
    assert max(abs(c["x1_mm"])) == pytest.approx(7)
    assert max(abs(c["y1_mm"])) == pytest.approx(7)
    r = plan("pocket", model="fixture:box:x_mm=40,y_mm=20,z_mm=10", depth_mm=2, stepdown_mm=0.7)
    assert r.data["levels"] == 3 and r.data["removed_mm3"] == pytest.approx((target + 400) * 2, abs=0.002)


@pytest.mark.brep
def test_through_hole_remains_an_island():
    plate = call("part.primitive", shape="box", size_mm=[60, 40, 8], feature="blk").models["out"]
    drilled = call("part.hole", model=plate, face="blk.top", at_mm=[[0, 0]], diameter_mm=10).models["out"]
    d = plan("pocket", model=drilled, face="blk.top", depth_mm=1)
    assert d.data["removed_mm3"] == pytest.approx(2400 - math.pi * 25 - 36 * (1 - math.pi / 4), rel=2e-4)
    assert d.data["min_wall_distance_mm"] == pytest.approx(3, abs=0.001)


def test_contour():
    r = plan("contour")
    assert r.data["path_length_mm"] == pytest.approx(160 + 6 * math.pi, rel=1e-6)
    inside = plan("contour", side="inside", stepdown_mm=4)
    assert inside.data["levels"] == 3
    assert inside.data["path_length_mm"] == pytest.approx(3 * (2 * 44 + 2 * 24))
    assert inside.models["out"].cols["z1_mm"].min() == 0


def test_drill():
    result = plan("drill")
    tip = 2.5 / math.tan(math.radians(59))
    assert result.data["depth_mm"] == pytest.approx(10 + tip)
    assert result.data["cycles"] == 4
    rows = result.data["holes"]["rows"]
    assert [row[0] for row in rows] == pytest.approx([-30, -10, 10, 30])
    assert all(row[3] for row in rows)
    assert min(result.models["out"].cols["z1_mm"]) == pytest.approx(-tip)


@pytest.mark.brep
def test_blind_tip_stops_at_floor():
    plate = call("part.primitive", shape="box", size_mm=[40, 30, 12], feature="blk").models["out"]
    hole = call(
        "part.hole", model=plate, face="blk.top", at_mm=[[0, 0]], diameter_mm=5, depth_mm=4, feature="bore"
    ).models["out"]
    r = plan("drill", model=hole, holes="bore.wall[0]")
    assert r.data["depth_mm"] == pytest.approx(4) and not r.data["holes"]["rows"][0][3]


@pytest.mark.parametrize(
    "op,change",
    [
        ("face", {"stepover_mm": 7}),
        ("face", {"model": "fixture:sphere"}),
        ("face", {"tool": "tool:drill_5"}),
        ("contour", {"model": "fixture:box:x_mm=4,y_mm=30,z_mm=10", "side": "inside"}),
        ("pocket", {"face": "box.bottom"}),
        ("pocket", {"face": "box.side[+x]"}),
        ("pocket", {"stepover_mm": 7}),
        ("contour", {"depth_mm": 20}),
        ("contour", {"stepdown_mm": 1e-7}),
        ("drill", {"tool": "tool:drill_4.2"}),
        ("drill", {"tool": "tool:endmill_6"}),
        ("drill", {"holes": "plate.top"}),
        ("face", {"feed_mm_s": -1}),
    ],
)
def test_bad_tool(op, change):
    with pytest.raises(CadError) as err:
        plan(op, **change)
    assert err.value.code != "E_INTERNAL"
