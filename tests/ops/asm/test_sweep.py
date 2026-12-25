"""Known clearances, first-contact angles and replayable assembly poses."""

from __future__ import annotations

import math

import manifold3d as m3d
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.asm import AsmModel, Coupling, Joint, PartRef
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import call


def _rig(fixed, moving, *, extra=False):
    solids = {"fixed": fixed, "moving": moving}
    links = [Joint("hinge", "revolute", "fixed", "moving", (0, 0, 0))]
    if extra:
        solids["slide"] = m3d.Manifold.cube().translate((100, 100, 100))
        links.append(Joint("travel", "prismatic", "fixed", "slide", (0, 0, 0)))
    parts = {k: MeshModel.from_manifold(v, feature=k) for k, v in solids.items()}
    return AsmModel(parts={k: PartRef(v.version_hash(), k) for k, v in parts.items()}, joints=tuple(links)).with_parts(
        parts
    )


def _replay(asm, data):
    pairs = [[p.split("/")[0] for p in data["pair"]]]
    actual = call("asm.interference", asm=asm, pose=data["at_pose"], pairs=pairs)
    assert actual.data["min_gap_mm"] == pytest.approx(data["min_gap_mm"], abs=1e-6)


def test_slide_fixture_has_closed_form_gap_in_either_direction() -> None:
    ref = "fixture:asm_slide"
    # Independent reference from adjacent 10 mm cubes. The moving centre starts
    # at x=14.5 and advances in -X. Both cubes weigh 1.24 g.
    for advance in (0, 0.125, 1, 3.9375, 4):
        gap = call("asm.interference", asm=ref, pose={"travel": advance})
        assert gap.data["min_gap_mm"] == pytest.approx(14.5 - advance - 10, abs=1e-9)
    for stroke in ([0, 4], [4, 0], [1, 2.75], [2.75, 1]):
        data = call("asm.sweep", asm=ref, joint="travel", range_mm=stroke).data
        assert data["at_mm"] == max(stroke)
        assert data["min_gap_mm"] == pytest.approx(4.5 - max(stroke), abs=1e-9)
        _replay(ref, data)
    path = [{"travel": 3.9}, {"travel": 4}, {"travel": 3.8}]
    data = call("asm.sweep", asm=ref, path=path, also=[{"op": "measure.mass"}], refine=False).data
    assert data["at_path_ratio"] == pytest.approx(0.5)
    assert len(data["also"]["rows"]) == data["poses"]
    for pose, op, _, summary in data["also"]["rows"]:
        assert op == "measure.mass"
        expected = (14.5 - pose["travel"]) / 2
        independent = call("measure.mass", model=ref, pose=pose)
        assert independent.data["mass_g"] == pytest.approx(2.48)
        assert independent.data["com_mm"][0] == pytest.approx(expected)
        assert independent.summary == summary
    _replay(ref, data)


def test_rotating_shared_edge_stays_in_contact() -> None:
    # The pivot line is common to the base and lid for every angle. A gap
    # of 1.8e-15 mm once led to hundreds of fictitious entry/exit probes.
    for angle in (0, 15.625, 19.375, 20, 25.625, 37, 45, 70, 90):
        state = call("asm.interference", asm="fixture:asm_hinge", pose={"hinge": angle})
        assert state.data["min_gap_mm"] == state.data["max_overlap_mm3"] == 0
    for start, end in [(0, 90), (90, 0)]:
        result = call("asm.sweep", asm="fixture:asm_hinge", joint="hinge", range_deg=[start, end])
        assert result.data["first_contact_deg"] == start
        assert result.data["poses"] == 18 * 2**3 + 1
        assert result.verdict == "incomplete"


def test_polygon_clearance() -> None:
    n, outer, inner = 6, 6, 4
    hole = m3d.Manifold.cylinder(12, outer, outer, n, center=True)
    sleeve = m3d.Manifold.cube((20, 20, 10), center=True) - hole
    pin = m3d.Manifold.cylinder(12, inner, inner, n, center=True)
    rig = _rig(sleeve, pin)
    at_home = call("asm.interference", asm=rig)
    assert at_home.data["min_gap_mm"] == pytest.approx((outer - inner) * math.cos(math.pi / n))
    result = call("asm.sweep", asm=rig, joint="hinge", range_deg=[0, 360], step_deg=13, min_gap_mm=1.3)
    assert result.verdict == "fail"
    assert result.data["min_gap_mm"] == pytest.approx(outer * math.cos(math.pi / n) - inner, abs=1e-6)
    assert result.data["at_deg"] % 60 == pytest.approx(30, abs=0.01)
    _replay(rig, result.data)


def test_thin_wall() -> None:
    # A cube centred on (20, 0) first meets y=1.6 when its leading corner reaches the wall.
    wall = m3d.Manifold.cube((5, 0.3, 10), center=True).translate((20, 1.75, 0))
    block = m3d.Manifold.cube((0.2, 0.2, 0.2), center=True).translate((20, 0, 0))
    rig = _rig(wall, block)
    for angle in (0, 10, 20):
        assert call("asm.interference", asm=rig, pose={"hinge": angle}).data["min_gap_mm"] > 0
    result = call("asm.sweep", asm=rig, joint="hinge", range_deg=[0, 20], step_deg=10)
    expected = math.degrees(math.asin(1.6 / math.hypot(20.1, 0.1)) - math.atan2(0.1, 20.1))
    assert result.verdict == "fail"
    assert result.data["first_contact_deg"] == pytest.approx(expected, abs=0.01)
    assert result.data["max_overlap_mm3"] > 0
    assert result.data["interference_range_deg"][0] < result.data["interference_range_deg"][1]
    _replay(rig, result.data)


def test_overlap_up_to_a_depth_can_count_as_contact() -> None:
    """A block turns about an upright axis on a floor that reaches 0.00005 mm into it, towards a wall whose face is 6 mm
    from the axis. Its corner (8, 1) reaches that face at asin(6 / sqrt(65)) - atan(1 / 8) = 40.966 deg. Shared volume
    counts from the start, or from the wall on when 0.001 mm of depth is contact, and the angle is not read later
    because of it, although the film under the block hangs together with the corner in the wall."""
    film = 0.00005
    floor = m3d.Manifold.cube((40, 40, 10), center=True).translate((0, 0, -5 + film))
    wall = m3d.Manifold.cube((40, 6, 10), center=True).translate((0, 9, 5))
    block = m3d.Manifold.cube((16, 2, 4), center=True).translate((0, 0, 2))
    met = math.degrees(math.asin(6 / math.hypot(8, 1)) - math.atan(1 / 8))
    rig = _rig(floor + wall, block)
    plain = call("asm.sweep", asm=rig, joint="hinge", range_deg=[0, 60]).data
    assert plain["first_overlap_deg"] == 0 and plain["first_overlap_mm3"] == pytest.approx(32 * film, rel=1e-6)
    for span in ([0, 60], [0, -60]):
        data = call("asm.sweep", asm=rig, joint="hinge", range_deg=span, touch_mm=0.001).data
        assert data["first_overlap_deg"] == pytest.approx(math.copysign(met, span[1]), abs=0.03)
        assert abs(data["first_overlap_pose"]["hinge"]) >= abs(data["first_overlap_deg"])
        assert data["first_overlap_mm3"] > 0 and data["first_contact_deg"] == 0
    free = call("asm.sweep", asm=rig, joint="hinge", range_deg=[0, 40], touch_mm=0.001).data
    assert free["max_overlap_mm3"] == 0 and "first_overlap_deg" not in free


@pytest.mark.parametrize(("touch_mm", "late"), [(0.0, 0.0), (0.001, 0.05), (0.05, 2.0)])
def test_the_angle_of_the_first_overlap_leads_back_to_the_start(touch_mm: float, late: float) -> None:
    """The same block without a floor, beside a wall 6 mm away. With some depth allowed, the first pose that counts is
    up to 2 deg late, and the angle is right all the same. So is that of a face that lands flat: an arm of 4 mm width
    reaches the side of a post after 30 deg."""
    wall = m3d.Manifold.cube((40, 6, 10), center=True).translate((0, 9, 5))
    block = m3d.Manifold.cube((16, 2, 4), center=True).translate((0, 0, 2))
    corner = math.degrees(math.asin(6 / math.hypot(8, 1)) - math.atan(1 / 8))
    post = m3d.Manifold.cube((10, 6, 10)).translate((15, 2, 0)).rotate((0, 0, 30))
    arm = m3d.Manifold.cube((30, 4, 5)).translate((0, -2, 0))
    for solids, met in (((wall, block), corner), ((post, arm), 30.0)):
        data = call("asm.sweep", asm=_rig(*solids), joint="hinge", range_deg=[0, 60], touch_mm=touch_mm).data
        assert data["first_overlap_deg"] == pytest.approx(met, abs=0.01)
        assert 0 <= data["first_overlap_pose"]["hinge"] - met < late + 0.01


def test_a_dent_beside_a_resting_face_is_no_contact() -> None:
    """The block rests on a floor that is 0.00005 mm too high, and a small bump beside the floor reaches 0.05 mm into
    it."""
    floor = m3d.Manifold.cube((12, 40, 10), center=True).translate((0, 0, -5 + 0.00005))
    block = m3d.Manifold.cube((16, 2, 4), center=True).translate((0, 0, 2))
    bump = m3d.Manifold.cube((0.5, 0.5, 5)).translate((7, 0, -4.95))
    foot = m3d.Manifold.cube((8, 1, 1)).translate((0, 0, -4.9))
    for solid, volume in ((floor, None), (floor + foot + bump, 0.25 * 0.05)):
        rig = _rig(solid, block)
        data = call("asm.sweep", asm=rig, joint="hinge", range_deg=[0, 3], touch_mm=0.001).data
        if volume is None:
            assert data["max_overlap_mm3"] == 0
        else:
            assert data["first_overlap_deg"] == 0 and data["first_overlap_mm3"] == pytest.approx(volume, rel=1e-6)


def test_path() -> None:
    wall = m3d.Manifold.cube((2, 60, 30), center=True).translate((26, 0, 0))
    sphere = m3d.Manifold.sphere(1, 32).translate((20, 0, 0))
    rig = _rig(wall, sphere, extra=True)
    path = [{"hinge": "-30deg", "travel": "1mm"}, {"hinge": "30deg", "travel": "6mm"}]
    result = call("asm.sweep", asm=rig, path=path, step_deg=7, min_gap_mm=3)
    assert result.data["min_gap_mm"] == pytest.approx(4, abs=1e-6)
    assert result.data["at_path_ratio"] == pytest.approx(0.5, abs=1e-5)
    assert result.data["at_pose"] == pytest.approx({"hinge": 0, "travel": 3.5}, abs=1e-4)
    _replay(rig, result.data)
    coupled = rig.evolve(couplings=(Coupling("hinge", "travel", 0.5),))
    sweep = call("asm.sweep", asm=coupled, joint="hinge", range_deg=[30, -30])
    assert sweep.data["at_pose"] == pytest.approx({"hinge": 0}, abs=1e-5)
    _replay(coupled, sweep.data)


@pytest.mark.parametrize("refine", [True, False])
def test_slide_with_extra_check(refine: bool) -> None:
    rig = _rig(m3d.Manifold.cube(), m3d.Manifold.cube().translate((5, 0, 0)), extra=True)
    result = call("asm.sweep", asm=rig, joint="travel", range_mm=[-1, 1], also=[{"op": "measure.bbox"}], refine=refine)
    assert result.data["at_mm"] == -1
    rows = result.data["also"]["rows"]
    assert result.data["poses"] == len(rows)
    assert result.data["at_pose"] == {"travel": -1, "hinge": 0}
    travel = [row[0]["travel"] for row in rows]
    if refine:
        assert len(travel) > 3 and travel == sorted(set(travel))
        assert travel[0] == -1 and 0 in travel and travel[-1] == 1
    else:
        assert travel == [-1, 0, 1]


def _slider(fixed):
    moving = m3d.Manifold.cube((0.2, 0.2, 0.2), center=True).translate((0, 0, 0.1))
    joint = Joint("slide", "prismatic", "fixed", "moving", (0, 0, 0), (1, 0, 0))
    return _rig(fixed, moving).evolve(joints=(joint,))


@pytest.mark.parametrize("refine", [True, False])
def test_clearance_dip_between_positive_samples(refine: bool) -> None:
    # Gaps at 0, 1 and 2 mm are all >1.01. The two cubes pass each other 1 mm apart.
    fixed = m3d.Manifold.cube((0.2, 0.2, 0.2), center=True).translate((0.4, 1.2, 0.1))
    rig = _slider(fixed)
    sweep = call("asm.sweep", asm=rig, joint="slide", range_mm=[0, 2], min_gap_mm=1.01, refine=refine)
    assert sweep.verdict == "fail"
    assert sweep.data["min_gap_mm"] == pytest.approx(1.0, abs=1e-6)
    _replay(rig, sweep.data)


def test_boss_on_continuously_touching_bed() -> None:
    bed = m3d.Manifold.cube((5, 2, 1), center=True).translate((1, 0, -0.5))
    boss = m3d.Manifold.cube((0.2, 0.2, 0.2), center=True).translate((0.4, 0, 0.1))
    rig = _slider(bed + boss)
    sweep = call("asm.sweep", asm=rig, joint="slide", range_mm=[0, 2])
    assert sweep.verdict == "fail"
    assert sweep.data["max_overlap_mm3"] > 0
    replay = call("asm.interference", asm=rig, pose=sweep.data["at_pose"])
    assert replay.data["max_overlap_mm3"] == pytest.approx(sweep.data["max_overlap_mm3"])
    # A finite set of touching samples cannot rule out a narrower obstacle.
    flat = call("asm.sweep", asm=_slider(bed), joint="slide", range_mm=[0, 2])
    assert flat.verdict == "incomplete"
    assert flat.data["poses"] < 100


def test_extra_with_required_model_and_optional_asm() -> None:
    rig = _slider(m3d.Manifold.cube().translate((10, 0, 0)))
    result = call("asm.sweep", asm=rig, joint="slide", range_mm=[0, 2], also=[{"op": "check.intent"}])
    assert result.verdict == "incomplete"  # No intents on this assembly.
    assert result.data["also"]["rows"][0][1:3] == ["check.intent", "incomplete"]


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"joint": "unknown"},
        {"path": [{}]},
        {"joint": "hinge", "path": [{}, {}]},
        {"joint": "hinge", "range_mm": [0, 1]},
        {"joint": "hinge", "step_deg": 0},
        {"joint": "hinge", "step_deg": 0.00001},
        {"joint": "hinge", "also": [{"op": "asm.sweep"}]},
    ],
)
def test_bad_sweep(params: dict) -> None:
    with pytest.raises(CadError) as err:
        call("asm.sweep", asm="fixture:asm_hinge", **params)
    assert err.value.code.startswith(("E_PARAM_", "E_UNIT_", "E_TOO_LARGE"))
