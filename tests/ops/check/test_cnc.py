"""Acceptance tests of check.cnc (section 8.11): pockets, inner corners against the tool, tool access, walls, holes.

measure.features is another package's op: every test that reaches it stubs it (stub_op)."""

from __future__ import annotations

import math
from typing import Any

import manifold3d as m3d
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.fixtures import sagitta_segments
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import call, envelope, fixture_model, profile, stub_op

_NO_HOLES = {"holes": {"cols": ["ref", "d_mm", "depth_mm", "through", "cbore", "csk", "thread_match"], "rows": []}}


def _check(res: Any, cid: str) -> Any:
    return next(c for c in res.checks if c.id == cid)


def _codes(res: Any, code: str) -> list[Any]:
    return [f for f in res.findings if f.code == code]


def _cnc(**params: Any) -> Any:
    with stub_op("measure.features", returns=_NO_HOLES):
        return call("check.cnc", **params)


def test_deep_pocket_ratio() -> None:
    """fixture:pocket_block: a 10 x 10 pocket 50 deep in a 30 x 30 x 60 block. The pocket opens at the top face
    (z 60) and its floor is at z 10: depth 50, width 2 x the inscribed radius 5 = 10, ratio 50 / 10 = 5.0 > 4 (the
    machine's max_depth_width_ratio): CNC_DEEP_POCKET, check warn. Negative control: 30 deep gives 3.0, which
    passes."""
    res = _cnc(model="fixture:pocket_block")
    assert res.data["max_depth_width_ratio"] == pytest.approx(5.0, abs=1e-9)
    assert _check(res, "cnc.max_depth_width_ratio").status == "warn"
    deep = _codes(res, "CNC_DEEP_POCKET")
    assert len(deep) == 1 and deep[0].size == pytest.approx(5.0) and deep[0].limit == 4.0
    assert deep[0].at[2] == pytest.approx(10.0)
    ok = _cnc(model="fixture:pocket_block:depth_mm=30")
    assert ok.data["max_depth_width_ratio"] == pytest.approx(3.0, abs=1e-9)
    assert _check(ok, "cnc.max_depth_width_ratio").status == "pass"
    assert not _codes(ok, "CNC_DEEP_POCKET")


def test_sharp_pocket_corners_against_a_4mm_tool() -> None:
    """The sharp 10 x 10 pocket against tool:endmill_4 (rt 2): each of the 4 corners leaves (rt^2 - rc^2)(1 - pi/4)
    = 4 (1 - pi/4) = 0.8584 mm2 per section (rc 0), so 4 CNC_INNER_RADIUS findings of that size (+- 1e-3: the
    round-join chords of the closing); min_inner_radius_mm 0 < tool_r_mm 2: fail."""
    res = _cnc(model="fixture:pocket_block", tools=["tool:endmill_4"])
    assert res.data["tool_r_mm"] == 2.0
    assert res.data["min_inner_radius_mm"] == 0.0
    corners = _codes(res, "CNC_INNER_RADIUS")
    assert len(corners) == 4
    for f in corners:
        assert f.size == pytest.approx(4.0 * (1.0 - math.pi / 4.0), abs=1e-3)
        assert f.z_mm[0] == pytest.approx(35.0) and f.ref is not None and f.ref.startswith("pocket.side")
    assert _check(res, "cnc.min_inner_radius_mm").status == "fail"
    assert res.verdict == "fail"


def test_rounded_pocket_corners_are_polygon_exact() -> None:
    """Corners of radius rc = 1 (an n-gon arc, n = sagitta_segments(1), vertices on the arc) against rt 2: the residue
    per corner is rt^2 (1 - pi/4) minus the corner material rc^2 - Q, Q = (n/4) (1/2) rc^2 sin(2 pi/n) the polygon's
    quarter disc; the largest tool that fits the corner has the arc's inscribed radius rc cos(pi/n) (+- 0.5 %).
    Negative control: rc = 2.5 > rt passes and leaves no residue."""
    n = sagitta_segments(1.0)
    q = n / 4 * 0.5 * math.sin(2 * math.pi / n)
    res = _cnc(model="fixture:pocket_block:corner_r_mm=1", tools=["tool:endmill_4"])
    corners = _codes(res, "CNC_INNER_RADIUS")
    assert len(corners) == 4
    for f in corners:
        assert f.size == pytest.approx(4.0 * (1.0 - math.pi / 4.0) - (1.0 - q), abs=1e-3)
    assert res.data["min_inner_radius_mm"] == pytest.approx(math.cos(math.pi / n), rel=5e-3)
    ok = _cnc(model="fixture:pocket_block:corner_r_mm=2.5", tools=["tool:endmill_4"])
    n2 = sagitta_segments(2.5)
    assert ok.data["min_inner_radius_mm"] == pytest.approx(2.5 * math.cos(math.pi / n2), rel=5e-3)
    assert _check(ok, "cnc.min_inner_radius_mm").status == "pass"
    assert not _codes(ok, "CNC_INNER_RADIUS")


def test_t_slot_inaccessible_surface() -> None:
    """fixture:t_slot: a 40 long T-slot, neck 6 wide and 5 deep, slot 14 wide and 6 high, from the top. A -z end mill
    reaches the neck but nothing under the lips: the ceiling under them faces away from it, (14 - 6) x 40 = 320, the
    floor under them is hidden by them, (14 - 6) x 40 = 320, and the slot's side walls are hidden too, 2 x 6 x 40 =
    480: 8.11's "surface reached from no setup" is 1120 mm2 (the fixture's hidden_mm2), exact for whole faces and
    within the declared boundary bound where the neck's shadow splits the floor. Findings name each face (wide.top,
    wide.bottom, wide.side[+y], wide.side[-y]); check fail. The criterion's "equal to its undercut ceiling area"
    (320) contradicts 8.11's definition; see the impl notes. Adding the setup +z (from below) reaches none of it:
    still 1120 (the area never grows with setups). Negative control: +x (the tool entering the slot's open end)
    reaches the ceiling, floor and walls along the slot: 0, pass."""
    model, exact = fixture_model("t_slot")
    assert exact["ceiling_mm2"] == 320.0 and exact["hidden_mm2"] == 1120.0
    res = _cnc(model=model)
    bound = res.accuracy["inaccessible_area_mm2"]
    assert res.data["inaccessible_area_mm2"] == pytest.approx(exact["hidden_mm2"], abs=bound)
    assert bound <= 0.02 * exact["hidden_mm2"]
    found = _codes(res, "CNC_INACCESSIBLE")
    assert {f.ref for f in found} == {"wide.top", "wide.bottom", "wide.side[+y]", "wide.side[-y]"}
    top = sum(f.size for f in found if f.ref == "wide.top")
    walls = sum(f.size for f in found if f.ref.startswith("wide.side"))
    assert top == pytest.approx(exact["ceiling_mm2"], abs=1e-6) and walls == pytest.approx(480.0, abs=1e-6)
    assert sum(f.size for f in found) == pytest.approx(res.data["inaccessible_area_mm2"])
    assert _check(res, "cnc.inaccessible_area_mm2").status == "fail"
    both = _cnc(model=model, setups=["-z", "+z"])
    assert both.data["inaccessible_area_mm2"] == pytest.approx(res.data["inaccessible_area_mm2"], abs=1e-9)
    side = _cnc(model=model, setups=["-z", "+x"])
    assert side.data["inaccessible_area_mm2"] == 0.0
    assert _check(side, "cnc.inaccessible_area_mm2").status == "pass"


def test_sealed_void_is_inaccessible_from_every_setup() -> None:
    """A 30 mm cube with a sealed 10 mm cube void: no tool reaches the void's 6 faces, 6 x 100 = 600 mm2, from one
    setup or from all six (the area can only shrink as setups are added, never grow)."""
    block = m3d.Manifold.cube((30.0, 30.0, 30.0), center=True) - m3d.Manifold.cube((10.0, 10.0, 10.0), center=True)
    model = MeshModel.from_manifold(block, feature="block", roles_by_normal=True)
    for setups in (["-z"], ["-z", "+z"], ["-z", "+z", "+x", "-x", "+y", "-y"]):
        res = _cnc(model=model, setups=setups)
        assert res.data["inaccessible_area_mm2"] == pytest.approx(600.0, abs=1e-6), setups


def test_block_bottom_is_stock_and_a_sphere_is_not() -> None:
    """A plain box from -z: the bottom lies on the stock (bounding box) face, so nothing is inaccessible and the box
    has no inner corner (min_inner_radius_mm null). A sphere r 10 from -z: its lower half faces away from the tool and
    only the lowest point touches the stock: about 2 pi r^2 = 628.3 mm2 inaccessible (the polygon sphere's lower
    half, +- 1 %)."""
    box = _cnc(model="fixture:box")
    assert box.data["inaccessible_area_mm2"] == 0.0 and box.data["min_inner_radius_mm"] is None
    sphere = _cnc(model="fixture:sphere:r_mm=10")
    assert sphere.data["inaccessible_area_mm2"] == pytest.approx(2 * math.pi * 100, rel=0.01)


@pytest.mark.brep
def test_bracket_is_reachable_from_the_top() -> None:
    """fixture:bracket (B-rep: 60 x 40 x 8 plate, d10 through hole, r2 vertical fillets) with setups ["-z"] (the
    section 5 pipeline example): every face is on the stock, faces the tool or is a wall it reaches: inaccessible 0;
    the round hole is drilled, not an inner corner: min_inner_radius_mm null."""
    with stub_op(
        "measure.features",
        returns={
            "holes": {"cols": ["ref", "d_mm", "depth_mm", "through"], "rows": [["hole.wall[0]", 10.0, 8.0, True]]}
        },
    ):
        res = call("check.cnc", model="fixture:bracket:kernel=brep", setups=["-z"])
    assert res.data["inaccessible_area_mm2"] == 0.0
    assert res.data["min_inner_radius_mm"] is None
    assert res.data["deep_holes"] == 0 and res.data["nonstandard_drills"] == 0
    assert res.verdict == "pass"


def test_holes_through_measure_features() -> None:
    """Holes come from measure.features (stubbed, called with kinds ["holes"]): d 5 x 60 deep is 12 x d > 10 x d
    (CNC_DEEP_HOLE, size 12); d 5.05 is no jobber-drill size (0.1 mm series) and no listed drill (CNC_DRILL_SIZE);
    d 6 x 10 is fine. Negative control: only standard, shallow holes give 0 and 0."""
    table = {
        "cols": ["ref", "d_mm", "depth_mm", "through", "cbore", "csk", "thread_match"],
        "rows": [
            ["box.side[+x]", 5.0, 60.0, False, False, False, None],
            ["box.top", 5.05, 5.0, False, False, False, None],
            ["box.bottom", 6.0, 10.0, True, False, False, None],
        ],
    }
    with stub_op("measure.features", returns={"holes": table}) as calls:
        res = call("check.cnc", model="fixture:box")
    assert calls and calls[0]["kinds"] == ["holes"]
    assert res.data["deep_holes"] == 1 and res.data["nonstandard_drills"] == 1
    deep = _codes(res, "CNC_DEEP_HOLE")
    assert len(deep) == 1 and deep[0].size == pytest.approx(12.0) and deep[0].ref == "box.side[+x]"
    size = _codes(res, "CNC_DRILL_SIZE")
    assert len(size) == 1 and size[0].value == pytest.approx(5.05) and size[0].at is not None
    assert _check(res, "cnc.deep_holes").status == "warn"
    good = {"cols": table["cols"], "rows": [table["rows"][2], ["box.top", 3.3, 20.0, False, False, False, "M4"]]}
    with stub_op("measure.features", returns={"holes": good}):
        ok = call("check.cnc", model="fixture:box")
    assert ok.data["deep_holes"] == 0 and ok.data["nonstandard_drills"] == 0


def test_features_missing_warns() -> None:
    """When measure.features cannot run (E_NOT_IMPLEMENTED), the hole metrics are null and W_CHECK_NO_FEATURES is
    warned. The rest of the check still runs. Missing data cannot give an overall pass."""

    def missing(**params: Any) -> Any:
        raise CadError("E_NOT_IMPLEMENTED", "measure.features is planned", "install a provider")

    with stub_op("measure.features", fn=missing):
        env = envelope("check.cnc", model="fixture:pocket_block:depth_mm=30")
        plain = call("check.cnc", model="fixture:cube")
        assert plain.verdict == "incomplete" and plain.summary.startswith("INCOMPLETE")
        assert plain.data["drill_reach"] is None and plain.data["short_drills"] is None
    assert env["data"]["deep_holes"] is None and env["data"]["nonstandard_drills"] is None
    assert any(w["code"] == "W_CHECK_NO_FEATURES" for w in env.get("warn", []))


def _two_pockets(t_mm: float) -> MeshModel:
    """A 30 x 16 x 10 block with two 12 x 12 pockets 8 deep separated by a wall t_mm thick (outer walls 3 - t/2 and
    2, floors 2)."""
    block = m3d.Manifold.cube((30.0, 16.0, 10.0)).translate((-15.0, -8.0, 0.0))
    a = m3d.Manifold.cube((12.0, 12.0, 9.0)).translate((-t_mm / 2 - 12.0, -6.0, 2.0))
    b = m3d.Manifold.cube((12.0, 12.0, 9.0)).translate((t_mm / 2, -6.0, 2.0))
    return MeshModel.from_manifold(block - a - b, feature="ribbed", roles_by_normal=True)


def test_thin_wall() -> None:
    """Two pockets separated by a 0.5 mm wall: the thinnest wall (inscribed spheres on voxels of min_wall / 2, each
    measured across the wall on the mesh; accuracy abs_mm = voxel / 2) is 0.5 < min_wall_mm 0.8: CNC_THIN_WALL,
    check warn. Negative control: with a 2 mm wall every wall is 2.0 (+- voxel / 2) and the check passes."""
    res = _cnc(model=_two_pockets(0.5))
    assert res.data["thin_wall_min_mm"] == pytest.approx(0.5, abs=res.accuracy["abs_mm"])
    assert _check(res, "cnc.thin_wall_min_mm").status == "warn"
    thin = _codes(res, "CNC_THIN_WALL")
    assert thin and thin[0].value == pytest.approx(0.5, abs=res.accuracy["abs_mm"])
    ok = _cnc(model=_two_pockets(2.0))
    assert ok.data["thin_wall_min_mm"] == pytest.approx(2.0, abs=ok.accuracy["abs_mm"])
    assert _check(ok, "cnc.thin_wall_min_mm").status == "pass"
    assert not _codes(ok, "CNC_THIN_WALL")


@pytest.mark.parametrize("n", [12, 16])
def test_coarse_round_hole_is_drilled_not_a_corner(n: int) -> None:
    """A 40 x 40 x 10 plate with one d6 through hole tessellated as a 12- or 16-gon (circularity pi / (n tan(pi/n))
    >= 0.977: round). A 1.5 mm tool leaves (tan(pi/n) - pi/n) 1.5^2 at each facet corner, but the hole is drilled,
    not milled: no inner corner (min_inner_radius_mm null), no CNC_INNER_RADIUS, verdict pass."""
    plate = m3d.Manifold.cube((40.0, 40.0, 10.0), center=True) - m3d.Manifold.cylinder(20.0, 3.0, 3.0, n, center=True)
    res = _cnc(model=MeshModel.from_manifold(plate, feature="plate", roles_by_normal=True))
    assert res.data["min_inner_radius_mm"] is None
    assert not _codes(res, "CNC_INNER_RADIUS") and res.verdict == "pass"


def test_corner_findings_carry_the_corner_radius() -> None:
    """CNC_INNER_RADIUS gives the corner's radius as value with the limit in mm: the sharp pocket's corners read 0,
    the rounded pocket's (rc 1, an n-gon arc) its inscribed radius cos(pi/n) (+- 0.5 %), limit 2 (the 4 mm tool)."""
    sharp = _codes(_cnc(model="fixture:pocket_block", tools=["tool:endmill_4"]), "CNC_INNER_RADIUS")
    assert sharp and all(f.value == 0.0 and f.limit == 2.0 and f.unit == "mm" for f in sharp)
    n = sagitta_segments(1.0)
    round_ = _codes(_cnc(model="fixture:pocket_block:corner_r_mm=1", tools=["tool:endmill_4"]), "CNC_INNER_RADIUS")
    assert round_ and all(f.value == pytest.approx(math.cos(math.pi / n), rel=5e-3) for f in round_)


def test_machine_limits_apply() -> None:
    """The machine profile's min_inner_radius_mm is a floor for the corner limit: the T-slot's 6 mm neck takes tools
    up to r 3 (min_inner_radius_mm 3 >= the 3 mm end mill's 1.5 passes), a machine requiring r 4 fails it with
    CNC_INNER_RADIUS; a 5-axis profile warns that only the listed setups are checked."""
    big = {"inherits": "cnc_3axis_generic", "min_inner_radius_mm": 4.0}
    with profile("machine", "big_corners", big) as machine:
        res = _cnc(model="fixture:t_slot", machine=machine)
    check = _check(res, "cnc.min_inner_radius_mm")
    assert check.limit == 4.0 and check.status == "fail" and _codes(res, "CNC_INNER_RADIUS")
    with stub_op("measure.features", returns=_NO_HOLES):
        env = envelope("check.cnc", model="fixture:cube", machine="machine:cnc_5axis_generic")
    assert any(w["code"] == "W_ESTIMATE" for w in env.get("warn", []))


def test_setup_travel_is_checked_in_each_spindle_frame():
    part = fixture_model("box", x_mm=16, y_mm=12, z_mm=10)[0].translate((35, 127, -44))
    with profile("machine", "test_room", {"inherits": "cnc_3axis_generic", "travel_mm": [16, 12, 10]}) as machine:
        result = _cnc(model=part, machine=machine, setups=["-z", "+x"])
        assert result.data["machine"] == machine and result.data["travel_mm"] == [16, 12, 10]
        assert result.verdict == "fail" and not result.data["fits_travel"]
        rows = result.data["setup_travel"]["rows"]
        assert rows[0][2:] == [[16, 12, 10], True, 0.0, True]
        assert rows[1][2:] == [[10, 12, 16], False, None, False]
        travel = _codes(result, "CNC_TRAVEL")
        assert len(travel) == 1 and (travel[0].size, travel[0].value, travel[0].limit) == (6, 16, 10)
        tilt = _cnc(model=part, machine=machine, setups=["0,1,-1"])
        assert tilt.data["setup_travel"]["rows"][0][2][2] == pytest.approx(22 / math.sqrt(2))
        assert _check(tilt, "cnc.fits_travel").status == "fail"
    with profile("machine", "turn_room", {"inherits": "cnc_3axis_generic", "travel_mm": [14, 20, 10]}) as machine:
        result = _cnc(model=part, machine=machine)
        assert result.data["setup_travel"]["rows"][0][3:] == [False, 90, True]
        assert result.data["fits_travel"] and result.verdict == "pass"


def test_travel_missing_or_invalid():
    with profile("machine", "no_travel", {"process": "mill", "tools": ["tool:endmill_3"]}) as machine:
        result = _cnc(model="fixture:cube", machine=machine)
        assert result.data["fits_travel"] is None and result.data["travel_mm"] is None
        assert result.data["setup_travel"]["rows"][0][3:] == [None, None, None]
        assert all(c.id != "cnc.fits_travel" for c in result.checks)
    with (
        pytest.raises(CadError) as fault,
        profile("machine", "bad_travel", {"inherits": "cnc_router_generic", "travel_mm": [1, -2, 10]}) as machine,
    ):
        _cnc(model="fixture:cube", machine=machine)
    assert fault.value.code == "E_PROFILE_INVALID"


def test_drill_hint_names_a_standard_size() -> None:
    """A d 0.8 hole is below the jobber series (1 mm and up) and no drill is listed: mill it; d 13.2 suggests the
    nearest series size 13 (0.1 mm steps to 13, then 0.5 mm steps)."""
    table = {"cols": ["ref", "d_mm", "depth_mm"], "rows": [["box.top", 0.8, 2.0], ["box.side[+x]", 13.2, 5.0]]}
    with stub_op("measure.features", returns={"holes": table}):
        res = call("check.cnc", model="fixture:box", tools=["tool:endmill_3"])
    hints = {f.value: f.hint for f in _codes(res, "CNC_DRILL_SIZE")}
    assert "mill it" in hints[0.8] and "use 13 mm" in hints[13.2]


def test_parameter_errors() -> None:
    """A lathe profile, a word that is no direction, a profile of another kind and a tool list without an end mill
    are refused with the parameter named; a vector string is a direction."""
    with pytest.raises(CadError) as bad_setup:
        _cnc(model="fixture:cube", setups=["down"])
    assert bad_setup.value.code == "E_PARAM_TYPE" and bad_setup.value.param == "setups"
    assert '"0,0,-1"' in bad_setup.value.fix
    assert _cnc(model="fixture:cube", setups=["0,0,-1"]).data["inaccessible_area_mm2"] == 0.0
    with pytest.raises(CadError) as wrong_machine:
        _cnc(model="fixture:cube", machine="molding:generic_abs")
    assert wrong_machine.value.param == "machine" and wrong_machine.value.retry == {
        "machine": "machine:cnc_3axis_generic"
    }
    with pytest.raises(CadError) as no_mill:
        _cnc(model="fixture:cube", tools=["tool:drill_5"])
    assert no_mill.value.param == "tools" and no_mill.value.retry == {"tools": ["tool:endmill_3"]}
    with pytest.raises(CadError) as wrong_kind:
        _cnc(model="fixture:cube", tools=["material:pla"])
    assert wrong_kind.value.param == "tools"
