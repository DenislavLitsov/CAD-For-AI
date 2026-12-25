"""Closed-form controls for driven slides, reversing paths and hidden contacts."""

from __future__ import annotations

import math

import manifold3d as m3d
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.asm import AsmModel, Coupling, Joint, PartRef
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import call


def _assembly(solids, joints, couplings=()):
    models = {k: MeshModel.from_manifold(v, feature=k) for k, v in solids.items()}
    return AsmModel(
        parts={k: PartRef(v.version_hash(), k) for k, v in models.items()},
        joints=tuple(joints),
        couplings=tuple(couplings),
    ).with_parts(models)


def _carriage(offset_y=0.0):
    """Two sliders share an eccentric rotating support. Their relative speed is exactly 3."""
    slider = m3d.Manifold.cube((0.1, 2, 1), center=True)
    solids = {
        "base": m3d.Manifold.cube().translate((0, 0, -6)),
        "table": m3d.Manifold.cube().translate((0, 0, -3)),
        "a": slider,
        "b": slider.translate((4, offset_y, 0)),
    }
    origin, axis = (30, -40, 0), (1, 0, 0)
    return _assembly(
        solids,
        [
            Joint("spin", "revolute", "base", "table", origin, (0, 0, 1), (15, 195), 15),
            Joint("advance", "prismatic", "table", "a", origin, axis, (1, 3), 1),
            Joint("back", "prismatic", "table", "b", origin, axis, (-2.5, 1.5), 1.5),
        ],
        [Coupling("advance", "back", -2, 3.5), Coupling("advance", "spin", 90, -75)],
    )


def _analytic(q: float, y: float = 0.0) -> tuple[float, float]:
    # The common rotation cancels. Centres along X are q-1 and 4-2(q-1).
    dx = abs(7 - 3 * q) - 0.1
    dy = abs(y) - 2
    return math.hypot(max(0, dx), max(0, dy)), max(0, -dx) * max(0, -dy)


_PAIR = [["a", "b"]]


@pytest.mark.parametrize("stroke,entry,exit_at", [([1, 3], 2.3, 7.1 / 3), ([3, 1], 7.1 / 3, 2.3)])
def test_coupled_contact_order_and_replay(stroke, entry, exit_at):
    rig = _carriage()
    # Both original grid neighbours are clear. A narrow crossing is hidden between them.
    for i in range(9):
        assert _analytic(1 + i * 0.25)[0] > 0
    sweep = call("asm.sweep", asm=rig, joint="advance", range_mm=stroke, pairs=_PAIR, step_deg=37, step_mm="0.05cm")
    data = sweep.data
    assert sweep.verdict == "fail"
    assert data["first_contact_mm"] == pytest.approx(entry, abs=1e-6)
    assert data["interference_range_mm"] == pytest.approx([entry, exit_at], abs=1e-6)
    assert sweep.summary.endswith(f"mm3 between {entry:.4g} and {exit_at:.4g} mm")
    assert data["max_step_mm"] == pytest.approx(0.5)
    assert data["max_step_deg"] == pytest.approx(22.5)
    assert data["max_relative_travel_mm"] == pytest.approx(0.75)
    assert data["min_gap_lower_mm"] == 0
    assert data["first_contact_pair"] == ["a/all", "b/all"]
    assert data["first_contact_pose"] == {"advance": data["first_contact_mm"]}
    for key in ("first_contact_pose", "at_pose"):
        q = data[key]["advance"]
        point = call("asm.interference", asm=rig, pose=data[key], pairs=_PAIR)
        replay = point.data
        expected_gap, expected_volume = _analytic(q)
        assert point.accuracy["abs_mm"] <= 1e-6
        assert replay["min_gap_mm"] == pytest.approx(expected_gap, abs=point.accuracy["abs_mm"])
        assert replay["max_overlap_mm3"] == pytest.approx(expected_volume, abs=1e-8)
    assert data["max_overlap_mm3"] == pytest.approx(_analytic(data["at_mm"])[1], abs=1e-8)


def test_contact_on_return_path_uses_fraction_of_equal_duration_segments():
    rig = _carriage()
    steps = [{"advance": n} for n in (1, 1.25, 1.1, 3, 1)]
    report = call("asm.sweep", asm=rig, path=steps, pairs=_PAIR, step_deg=45, step_mm=0.35).data
    # The first contact is on the third segment. Its length differs from the first two.
    expected = (2 + (2.3 - 1.1) / (3 - 1.1)) / 4
    assert report["first_contact_path_ratio"] == pytest.approx(expected, abs=1e-6)
    assert report["first_contact_pose"]["advance"] == pytest.approx(2.3, abs=1e-6)
    assert report["max_step_mm"] <= 0.35 + 1e-10
    assert report["max_step_deg"] <= 45 + 1e-10
    assert report["max_overlap_mm3"] > 0


def test_step_convergence_and_missed_clearance_are_bounded_by_analytic_gap():
    rig = _carriage(2.25)
    exact = _analytic(7 / 3, 2.25)[0]
    assert exact == pytest.approx(0.25)
    widths = []
    for step in (1.0, 0.25, 0.0625):
        common = {"asm": rig, "joint": "advance", "pairs": _PAIR, "step_mm": step, "step_deg": 180, "refine": False}
        report = call("asm.sweep", **common)
        data = report.data
        assert data["min_gap_lower_mm"] <= exact + 1e-10
        assert exact <= data["min_gap_mm"] + 1e-10
        assert data["min_gap_mm"] - exact <= report.accuracy["abs_mm"] + 1e-10
        assert data["first_contact_mm"] is None and data["interference_range_mm"] is None
        assert "first_contact_pose" not in data
        widths.append(data["max_relative_travel_mm"])
        assert data["max_step_mm"] <= step + 1e-10
        small = call("asm.sweep", min_gap_mm=0.20, **common)
        assert small.verdict == "pass"
        assert small.data["min_gap_lower_mm"] >= 0.20
        assert small.data["unresolved_intervals"] == 0
        assert "review_interval" not in small.data
        large = call("asm.sweep", min_gap_mm=0.26, **common)
        assert large.verdict == "fail"
        # A coarse grid can expose a failure without sampling the exact minimum.
        at_sample = _analytic(large.data["at_mm"], 2.25)[0]
        assert large.data["min_gap_mm"] == pytest.approx(at_sample, abs=1e-8)
        assert large.data["min_gap_lower_mm"] <= exact + 1e-10
        assert exact - 1e-10 <= at_sample < 0.26
        assert at_sample - exact <= large.accuracy["abs_mm"]
        refined = call("asm.sweep", min_gap_mm=0.26, **{**common, "refine": True})
        assert refined.verdict == "fail"
        assert refined.data["min_gap_mm"] == pytest.approx(exact, abs=1e-8)
        assert refined.accuracy["abs_mm"] <= 0.00101
    assert widths[0] > widths[1] > widths[2]


def test_narrow_obstruction_on_touching_rail_requires_a_finer_linear_step():
    bed = m3d.Manifold.cube((5, 2, 1), center=True).translate((1, 0, -0.5))
    obstacle = m3d.Manifold.cube((0.006, 0.1, 0.1), center=True).translate((0.0625, 0, 0.05))
    foot = m3d.Manifold.cube((0.01, 0.1, 0.1), center=True).translate((0, 0, 0.05))
    joint = Joint("travel", "prismatic", "rail", "car", (0, 0, 0), (1, 0, 0), (0, 2))
    rig = _assembly({"rail": bed + obstacle, "car": foot}, [joint])
    coarse = call("asm.sweep", asm=rig, joint="travel")
    data = coarse.data
    assert coarse.verdict == "incomplete" and data["max_overlap_mm3"] == 0
    assert data["unresolved_intervals"] == data["poses"] - 1 == 16
    assert data["max_step_mm"] == pytest.approx(0.125)
    review = data["review_interval"]
    assert review["pair"] == data["pair"]
    assert review["from_pose"] == {"travel": 0}
    assert review["to_pose"] == {"travel": 0.125}
    assert review["travel_mm"] == pytest.approx(0.125)
    assert (review["from_ratio"], review["to_ratio"]) == pytest.approx((0, 1 / 16))
    # A pass must never be inferred from zero sampled overlap on a sliding contact.
    for path in (None, [review["from_pose"], review["to_pose"]]):
        motion = {"path": path} if path else {"joint": "travel"}
        fine = call("asm.sweep", asm=rig, step_mm=0.1, **motion)
        assert fine.verdict == "fail"
        assert fine.data["max_overlap_mm3"] == pytest.approx(0.006 * 0.1 * 0.1)
        assert fine.data["at_pose"]["travel"] == pytest.approx(0.0625)


@pytest.mark.parametrize("step", [0, -0.01, "1deg", 1e-9])
def test_impossible_linear_sampling_request_is_rejected(step):
    with pytest.raises(CadError) as error:
        call("asm.sweep", asm="fixture:asm_slide", joint="travel", step_mm=step)
    assert error.value.code in {"E_PARAM_RANGE", "E_UNIT_DIMENSION", "E_TOO_LARGE"}


@pytest.mark.parametrize("reverse", [False, True])
def test_relative_step_and_first_penetration_on_guide(reverse):
    bed = m3d.Manifold.cube((5, 2, 1), center=True).translate((1, 0, -0.5))
    boss = m3d.Manifold.cube((0.006, 0.1, 0.1), center=True).translate((0.0625, 0, 0.05))
    foot = m3d.Manifold.cube((0.01, 0.1, 0.1), center=True).translate((0, 0, 0.05))
    joint = Joint("travel", "prismatic", "rail", "car", (0, 0, 0), (1, 0, 0), (0, 0.125))
    rig = _assembly({"rail": bed + boss, "car": foot}, [joint])
    start, stop = (0.125, 0) if reverse else (0, 0.125)
    result = call("asm.sweep", asm=rig, joint="travel", range_mm=[start, stop], max_relative_step_mm="5 um")
    data = result.data
    assert result.verdict == "fail"
    assert data["max_relative_travel_mm"] <= 0.005 + 1e-12
    assert data["first_contact_pose"] == {"travel": start}
    assert data["first_overlap_pair"] == ["car/all", "rail/all"]
    # Intersect two linear intervals. The guide itself is always tangent.
    expected = 0.0625 + (0.008 if reverse else -0.008)
    position = data["first_overlap_pose"]["travel"]
    assert position == pytest.approx(expected, abs=2e-8)
    assert data["first_overlap_path_ratio"] == pytest.approx((position - start) / (stop - start))
    assert data["first_overlap_mm3"] == pytest.approx((0.008 - abs(position - 0.0625)) * 0.01, abs=1e-14)
    assert data["first_overlap_mm3"] > 0
    replay = call("asm.interference", asm=rig, pose=data["first_overlap_pose"])
    assert replay.data["max_overlap_mm3"] == data["first_overlap_mm3"]


def test_relative_grid_accounts_for_both_moving_parts():
    params = {
        "asm": _carriage(2.25),
        "joint": "advance",
        "pairs": _PAIR,
        "step_deg": 180,
        "step_mm": 10,
        "refine": False,
    }
    result = call("asm.sweep", **params, max_relative_step_mm="0.5mm")
    # The slides travel 2 and 4 mm in opposite directions. The carrier's
    # 180 degree rotation is common to both and must cancel from the bound.
    assert result.data["poses"] == 13
    assert result.data["max_relative_travel_mm"] == pytest.approx(0.5)
    assert "first_overlap_pose" not in result.data
    with pytest.raises(CadError) as err:
        call("asm.sweep", **params, max_relative_step_mm=1e-8)
    assert err.value.code == "E_TOO_LARGE"


def _flap(length: float, tab_at_deg: float | None = None, apart: float = 0.0) -> AsmModel:
    """A flap 1 mm thick on a base, turned up about its lower edge, which stays on the edge of the base all the time, or
    `apart` mm over it. A tab of 1 mm hangs in the way: the far edge of the flap's upper side meets it after tab_at_deg."""
    base = m3d.Manifold.cube((length, 20, 10)).translate((0, 0, -10 - apart))
    if tab_at_deg is not None:
        x, a = 0.8 * length, math.radians(tab_at_deg)
        base += m3d.Manifold.cube((10, 10, 1)).translate((x - 10, 5, x * math.tan(a) + 1 / math.cos(a)))
    flap = m3d.Manifold.cube((length, 20, 1))
    return _assembly({"base": base, "flap": flap}, [Joint("turn", "revolute", "base", "flap", (0, 0, 0), (0, -1, 0))])


def test_a_contact_step_finds_what_stands_in_the_way_of_a_long_flap():
    """The flap touches its base in every pose, so the gap is always 0 and rules nothing out. A 600 mm flap moves 6 mm
    between two samples and passes over a tab. Sampled every 1 mm it meets the tab, at the angle that the geometry
    gives. A 40 mm flap moves less than that anyway and takes no more poses."""
    params = {"joint": "turn", "range_deg": [0, 60]}
    for angle in (4.5, 9.5, 15.0, 20.0):
        rig = _flap(600, angle)
        plain = call("asm.sweep", asm=rig, **params)
        assert plain.verdict == "incomplete" and "first_overlap_deg" not in plain.data
        found = call("asm.sweep", asm=rig, contact_step_mm=1, **params)
        assert found.verdict == "fail" and found.data["first_overlap_deg"] == pytest.approx(angle, abs=0.01)
        assert found.data["poses"] < 2000
    small = _flap(40)
    assert (
        call("asm.sweep", asm=small, contact_step_mm=1, **params).data["poses"]
        == call("asm.sweep", asm=small, **params).data["poses"]
    )


def test_a_contact_step_gives_a_very_long_arm_longer_steps():
    """A flap of 20 m moves 21 m in 60 deg. The sweep spends 4,000 poses on it, and says how far the parts move between
    two of them."""
    data = call("asm.sweep", asm=_flap(20_000), joint="turn", range_deg=[0, 60], contact_step_mm=1).data
    assert 4000 <= data["poses"] < 4600
    assert 5 < data["max_relative_travel_mm"] < 21_000 / 1500 and data["max_overlap_mm3"] == 0


def test_only_the_smallest_gap_is_refined():
    """A pin with 48 sides turns in a bore of 48 sides that is 0.35 mm wider: the gap has a small minimum every 7.5 deg,
    0.3385 mm where the pin's corners stand before the middle of the bore's faces. An arm on the pin lands on a post
    after 60 deg. That contact is the smallest gap, so nothing is gained by searching for the exact place of the others.
    Instead of the post a peg can stand beside the way of the arm, an edge towards the axis. The corners of the arm pass
    it at 0.02 mm, atan(2 / 30) before and behind its middle, and that place is searched for."""
    post = m3d.Manifold.cube((10, 6, 10)).translate((15, 2, 11)).rotate((0, 0, 60))
    peg = m3d.Manifold.cube((2, 2, 10), center=True).rotate((0, 0, 45))
    peg = peg.translate((math.hypot(30, 2) + 0.02 + math.sqrt(2), 0, 13)).rotate((0, 0, 33.3))
    ring = m3d.Manifold.cylinder(10, 9, 9, 48) - m3d.Manifold.cylinder(12, 5.35, 5.35, 48).translate((0, 0, -1))
    pin = m3d.Manifold.cylinder(20, 5, 5, 48) + m3d.Manifold.cube((30, 4, 5)).translate((0, -2, 11))
    found = []
    for obstacle in (post, peg):
        solids = {"frame": ring + obstacle, "arm": pin}
        rig = _assembly(solids, [Joint("turn", "revolute", "frame", "arm", (0, 0, 0), (0, 0, 1))])
        found.append(call("asm.sweep", asm=rig, joint="turn", range_deg=[1, 60]).data)
    lands, passes = found
    assert lands["min_gap_mm"] == lands["max_overlap_mm3"] == 0 and lands["poses"] < 150
    assert lands["first_contact_deg"] == pytest.approx(60, abs=0.01)
    assert passes["min_gap_mm"] == pytest.approx(0.02, abs=1e-6)
    assert abs(passes["at_deg"] - 33.3) == pytest.approx(math.degrees(math.atan2(2, 30)), abs=0.01)


def test_a_gap_below_the_touch_depth_is_contact():
    """The flap turns 0.0000005 mm over the edge of its base, as parts from STL files do. Such a gap would have to be
    ruled out in steps of 0.001 mm of travel. With touch_mm the parts touch, and the sweep ends like that of a flap that
    lies on the edge."""
    rig, params = _flap(40, apart=5e-7), {"joint": "turn", "range_deg": [0, 60]}
    with pytest.raises(CadError) as err:
        call("asm.sweep", asm=rig, **params)
    assert err.value.code == "E_TOO_LARGE"
    data = call("asm.sweep", asm=rig, touch_mm=0.001, **params).data
    assert data["min_gap_mm"] == 0 and data["first_contact_deg"] == 0 and data["max_overlap_mm3"] == 0
    assert data["poses"] == call("asm.sweep", asm=_flap(40), **params).data["poses"]
    apart = call("asm.sweep", asm=_flap(40, apart=0.05), touch_mm=0.001, **params).data
    assert apart["min_gap_mm"] == pytest.approx(0.05, abs=1e-6)
