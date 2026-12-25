"""Known 2.5D swept geometry and explicit entry and clearance motion."""

import math

import manifold3d as md
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import acceptance
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.ops.cam import operations as _cam  # noqa:F401
from cad_for_ai.testing import call, envelope

FEEDS = {"feed_mm_s": 20, "plunge_mm_s": 5, "spindle_rpm": 8000}
CORNER = 3**2 * (1 - math.pi / 4)  # what a 6 mm cutter leaves in a right-angled inner corner
DIP = 9 * math.asin(2 / 3) - 2 * math.sqrt(5)  # how far it reaches into a slot of 4 mm


def plan(name, **changes):
    op = "cam." + name
    return call(op, **{**acceptance(op)[0].params, **changes})


def block(x, y, z=10.0):
    return md.Manifold.cube((x, y, z))


def cut(name, solid, turn=0.0, **changes):
    """The reply for a part made of a manifold, turned about Z, with a 6 mm cutter and real feeds."""
    part = MeshModel.from_manifold(solid.rotate((0, 0, turn)), feature="part", roles_by_normal=True)
    if name == "pocket":
        changes = {"face": "part.top", "stepover_mm": 3, "depth_mm": 2, **changes}
    return envelope(
        "cam." + name, **{**acceptance("cam." + name)[0].params, "stepdown_mm": None, "model": part, **FEEDS, **changes}
    )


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


@pytest.mark.parametrize("name", ["face", "drill"])
def test_a_path_that_nobody_checked_has_no_verdict(name):
    reply = envelope(
        "cam." + name,
        **acceptance("cam." + name)[0].params,
        **{k: FEEDS[k] for k in FEEDS if name == "face" or k != "plunge_mm_s"},
    )
    assert reply["ok"] and not reply["data"]["preview"]
    assert "verdict" not in reply and "checks" not in reply and not reply["summary"].startswith("PASS")


@pytest.mark.parametrize("turn", [0, 33])
def test_rounded_inner_corners_are_no_warning(turn):
    """A cutter rounds every inner corner. A plain pocket has four, an L-shaped outline has one."""
    pocket = cut("pocket", block(40, 30), turn)
    assert pocket["verdict"] == "pass" and "findings" not in pocket
    assert pocket["data"]["uncut_area_mm2"] == pytest.approx(4 * CORNER, abs=0.02)
    assert pocket["checks"]["rows"][0][:2] == ["cam.uncut_area_mm2", "pass"]
    outline = cut("contour", block(50, 30) - block(40, 40, 20).translate((20, 15, -1)), turn)
    assert outline["verdict"] == "pass" and outline["data"]["uncut_area_mm2"] == pytest.approx(CORNER, abs=0.02)
    step = cut("contour", block(50, 30) - block(40, 40, 20).translate((20, 29, -1)), turn)  # 1 mm high
    assert step["verdict"] == "pass" and 0 < step["data"]["uncut_area_mm2"] < CORNER
    assert cut("contour", block(50, 30), turn)["data"]["uncut_area_mm2"] == pytest.approx(0, abs=0.02)
    assert cut("contour", block(50, 30), turn, side="inside")["data"]["uncut_area_mm2"] == pytest.approx(
        4 * CORNER, abs=0.02
    )


@pytest.mark.parametrize("turn", [0, 33])
def test_a_slot_narrower_than_the_cutter_is_reported(turn):
    """The slot is 4 mm wide and 20 mm deep. The cutter dips into its mouth and leaves the rest."""
    reply = cut("contour", block(60, 40) - block(4, 21, 20).translate((28, 20, -1)), turn)
    left = 4 * 20 - DIP
    assert reply["verdict"] == "warn" and reply["summary"].startswith("WARN")
    assert reply["data"]["uncut_area_mm2"] == pytest.approx(left, abs=0.02)
    (row,) = reply["checks"]["rows"]
    assert row[1] == "warn" and row[2] == pytest.approx(left, abs=0.02) and row[3] == pytest.approx(0, abs=0.05)
    (found,) = reply["findings"]["top"]
    x, y, z = found["at"]
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    assert found["code"] == "CAM_UNCUT" and z == 10
    assert 28 < c * x + s * y < 32 and 20 < c * y - s * x < 40


def test_a_comb_and_the_gap_between_two_bodies_are_reported():
    comb = block(100, 6.5)
    for k in range(7):
        comb += block(4, 26).translate((4 + 14 * k, 5, 0))
    pocket = cut("pocket", comb)
    # The back of the comb has two free corners at the bottom and two at the ends. A finger is 24.5 mm long.
    assert pocket["data"]["uncut_area_mm2"] == pytest.approx(7 * (4 * 24.5 - DIP) + 4 * CORNER, abs=0.1)
    assert pocket["verdict"] == "warn" and pocket["findings"]["n"] == 7
    pair = block(20, 20) + block(20, 20).translate((24, 0, 0))
    gap = cut("contour", pair)
    assert gap["verdict"] == "warn" and gap["data"]["uncut_area_mm2"] == pytest.approx(4 * 20 - 2 * DIP, abs=0.02)
    assert cut("contour", block(20, 20) + block(20, 20).translate((27, 0, 0)))["verdict"] == "pass"


def test_many_small_teeth_are_not_taken_for_corners():
    """Each gap of the rack leaves less than a rounded corner does. None of its 30 gaps is cut."""
    outline = [(0, 0), (60, 0), (60, 10)]
    for i in range(30):
        outline += [(59 - 2 * i, 11), (58 - 2 * i, 10)]
    rack = md.Manifold.extrude(md.CrossSection([np.array(outline, float)]), 10)
    reply = cut("contour", rack)
    assert reply["data"]["uncut_area_mm2"] > 20 and reply["verdict"] == "warn"


def test_a_preview_keeps_its_warning_beside_the_uncut_area():
    reply = envelope("cam.pocket", **acceptance("cam.pocket")[0].params)
    assert reply["verdict"] == "warn" and reply["checks"]["rows"][0][1] == "pass"
    assert reply["data"]["uncut_area_mm2"] == pytest.approx(4 * CORNER, abs=0.02)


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
