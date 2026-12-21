"""Acceptance of part.thread (section 8.4): with std.thread stubbed, d and pitch come from it; a cosmetic thread is a
tag + a dimension intent that later ops carry; wrong hole sizes and flat faces are rejected; a modelled internal
thread removes the screw-motion volume."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.part.features import volume_of
from cad_for_ai.ops.part import fillet as _fillet  # noqa: F401 - registers part.fillet
from cad_for_ai.ops.part import hole as _hole  # noqa: F401 - registers part.hole
from cad_for_ai.ops.part import primitive as _primitive  # noqa: F401 - registers part.primitive
from cad_for_ai.ops.part import thread as _thread  # noqa: F401 - registers part.thread
from cad_for_ai.testing import call, stub_op

pytestmark = pytest.mark.brep

M6 = {"d_mm": 6.0, "pitch_mm": 1.0, "d1_mm": 4.917, "d2_mm": 5.350, "d3_mm": 4.773}  # ISO 724 values for M6x1


def tapped_block(d: float = 5.0) -> object:
    """A 20 x 20 x 10 block centred at the origin with a d through hole on its axis (hole h, wall h.wall[0])."""
    blk = call("part.primitive", shape="box", size_mm=[20, 20, 10], feature="blk").models["out"]
    return call("part.hole", model=blk, face="blk.top", at_mm=[[0, 0]], diameter_mm=d, feature="h").models["out"]


def test_cosmetic_thread_takes_d_and_pitch_from_std_thread() -> None:
    """M6x1 in the d5 tap-drill hole: d_mm 6 and pitch_mm 1 come from std.thread (stubbed), asked for the face's
    10 mm length as an internal thread; the geometry is unchanged."""
    holed = tapped_block()
    with stub_op("std.thread", returns=M6) as calls:
        res = call("part.thread", model=holed, face="h.wall[0]", spec="M6x1")
    assert res.data["d_mm"] == 6 and res.data["pitch_mm"] == 1
    assert res.data["length_mm"] == pytest.approx(10)
    assert not res.data["modelled"] and res.data["internal"]
    assert res.data["volume_removed_mm3"] == 0 and res.data["end_relief_mm"] == 0
    assert calls == [
        {
            "spec": "M6x1",
            "length_mm": pytest.approx(10.0),
            "internal": True,
            "allowance_mm": 0,
            "kernel": "mesh",
            "hand": "right",
        }
    ]
    assert volume_of(res.models["out"].shape) == pytest.approx(volume_of(holed.shape), rel=1e-12)


def test_cosmetic_thread_tag_and_intent_survive_later_ops() -> None:
    """The face gets tag thread_1 and a dimension intent thread_1 (diameter 5, the tap drill); meta.threads records
    the spec; a later part.fillet on the block's outer edges carries tag and intent (kernel.carry)."""
    with stub_op("std.thread", returns=M6):
        res = call("part.thread", model=tapped_block(), face="h.wall[0]", spec="M6x1", length_mm=8)
    model = res.models["out"]
    assert model.tags["thread_1"] == "h.wall[0]"
    intent = next(i for i in model.intents if i.id == "thread_1")
    assert intent.kind == "dimension" and intent.targets == ("h.wall[0]",)
    assert intent.params["nominal_mm"] == pytest.approx(5.0) and intent.params["measure"] == "diameter"
    assert model.meta["threads"]["thread_1"]["spec"] == "M6x1"
    assert model.meta["threads"]["thread_1"]["length_mm"] == pytest.approx(8.0)
    later = call("part.fillet", model=model, edges="edges(parallel=z,convex)", radius_mm=1).models["out"]
    assert later.tags["thread_1"] == "h.wall[0]"
    assert any(i.id == "thread_1" for i in later.intents)


def test_wrong_hole_size_and_flat_face_are_rejected() -> None:
    """A d10 hole is too large for M6 (E_PARAM_RANGE naming face); a flat face is not a cylinder (E_PARAM_TYPE);
    a length beyond the face is E_PARAM_RANGE with a retry; the d5 hole passes (above)."""
    with stub_op("std.thread", returns=M6):
        with pytest.raises(CadError) as err:
            call("part.thread", model=tapped_block(10.0), face="h.wall[0]", spec="M6x1")
        assert err.value.code == "E_PARAM_RANGE" and err.value.param == "face"
        with pytest.raises(CadError) as err:
            call("part.thread", model=tapped_block(), face="blk.top", spec="M6x1")
        assert err.value.code == "E_PARAM_TYPE"
        with pytest.raises(CadError) as err:
            call("part.thread", model=tapped_block(), face="h.wall[0]", spec="M6x1", length_mm=12)
        assert err.value.code == "E_PARAM_RANGE" and err.value.retry == {"length_mm": 10.0}


def test_modelled_internal_thread_removes_the_screw_volume() -> None:
    """Modelled M6x1 through the 10 mm block: a screw motion of the ISO 68-1 basic groove. Its part outside
    the d5 hole is a trapezoid from r 2.5 to 3 (d/2), P/8 = 0.125 wide at r 3 and 0.125 + 2 x 0.5 tan 30 = 0.702350
    at r 2.5: A = 0.206838, centroid r_c = 2.5 + 0.5 (0.702350 + 2 x 0.125) / (3 x 0.827350) = 2.691847. Any
    axial slice of a screw groove holds 2 pi r_c A / P, so 10 mm remove 10 x 2 pi r_c A / P = 34.983 (generalised
    Pappus)."""
    holed = tapped_block()
    with stub_op("std.thread", returns=M6):
        res = call("part.thread", model=holed, face="h.wall[0]", spec="M6x1", modelled=True, feature="th")
    area = 0.5 * (0.125 + 0.125 + math.tan(math.radians(30))) * 0.5
    rc = 2.5 + 0.5 * (0.125 + math.tan(math.radians(30)) + 2 * 0.125) / (3 * (0.25 + math.tan(math.radians(30))))
    assert area == pytest.approx(0.206838, abs=1e-6) and rc == pytest.approx(2.691847, abs=1e-6)
    removed = volume_of(holed.shape) - volume_of(res.models["out"].shape)
    assert res.data["length_mm"] == pytest.approx(10.0)
    assert removed == pytest.approx(10.0 * 2 * math.pi * rc * area, rel=1e-3)
    assert any(n.startswith("th.thread") for n in res.models["out"].names.names())


def test_left_hand_length_and_engagement():
    import build123d as bd

    block = tapped_block()
    params = {"model": block, "face": "h.wall[0]", "spec": "M6", "hand": "left", "length_mm": 3.5}
    tag = call("part.thread", **params, min_full_turns=4)
    assert tag.verdict == "fail"
    assert tag.models["out"].meta["threads"]["thread_1"]["hand"] == "left"
    result = call("part.thread", **params, modelled=True, min_full_turns=3)
    assert result.verdict == "pass"
    data = result.data
    assert data["hand"] == "left" and data["lead_mm"] == -1
    assert data["full_turns"] == 3 and 3.29 < data["turns"] <= 3.51
    assert data["unused_wall_mm"] + data["length_mm"] == pytest.approx(10)
    assert data["volume_removed_mm3"] == pytest.approx(data["length_mm"] * 3.4983, rel=0.002)
    # A left-handed helical surface repeats after a positive quarter turn
    # and a negative quarter pitch. Sample occupancy away from the seam.
    solid = bd.Solid(result.models["out"].shape)
    assert solid.is_valid
    z = data["start_mm"][2] + 1.5 * data["direction"][2]

    def ring(height):
        return [
            solid.is_inside((2.8 * math.cos(i * math.pi / 12), 2.8 * math.sin(i * math.pi / 12), height))
            for i in range(24)
        ]

    first, advanced = ring(z), ring(z - 0.25)
    assert any(first) and not all(first)
    assert advanced[6:] + advanced[:6] == first
    assert advanced[-6:] + advanced[:-6] != first


def test_modelled_external_thread_on_a_plain_boss() -> None:
    """Modelled M6x1 on a d6 x 10 cylinder (the boss at d): the groove runs inward to the basic minor radius
    3 - 5H/8 = 2.458734 (H = sqrt(3)/2), P/4 = 0.25 wide there and 0.25 + 2 x 0.541266 tan 30 = 0.875 at r 3:
    A = 0.304462, r_c = 2.458734 + 0.541266 (0.25 + 2 x 0.875) / (3 x 1.125) = 2.779484, 5.31715 mm3 per mm. The
    groove may stop up to 0.2 P short of the face's end (the OCCT helical boolean is not clean there); the removed
    volume follows the threaded length it reports."""
    cyl = call("part.primitive", shape="cylinder", r_mm=3, h_mm=10, feature="c").models["out"]
    with stub_op("std.thread", returns=M6):
        res = call("part.thread", model=cyl, face="c.wall", spec="M6x1", modelled=True, feature="th")
    h = math.sqrt(3) / 2
    r_in = 3 - 5 * h / 8
    wide = 0.25 + 2 * (3 - r_in) * math.tan(math.radians(30))
    area = 0.5 * (0.25 + wide) * (3 - r_in)
    rc = r_in + (3 - r_in) * (0.25 + 2 * wide) / (3 * (0.25 + wide))
    assert area == pytest.approx(0.304462, abs=1e-6) and rc == pytest.approx(2.779484, abs=1e-6)
    length = res.data["length_mm"]
    assert 9.8 - 1e-9 <= length <= 10.0 + 1e-9
    removed = volume_of(cyl.shape) - volume_of(res.models["out"].shape)
    assert removed == pytest.approx(length * 2 * math.pi * rc * area, rel=1e-3)


@pytest.mark.parametrize(("spec", "depth"), [("M3", 5), ("M4", 6), ("M6", 8), ("M8", 8)])
@pytest.mark.parametrize(("side", "sense"), [("top", -1), ("bottom", 1)])
def test_blind_tap_starts_at_the_open_end(spec, depth, side, sense):
    """The axis is empty beyond the cylinder at a conical drill point, but its perimeter is closed."""
    from build123d import Face

    block = call("part.primitive", shape="box", size_mm=[22, 20, 12], feature="blk").models["out"]
    blank = call(
        "part.hole",
        model=block,
        face=f"blk.{side}",
        at_mm=[[0, 0]],
        kind="tapped",
        spec=spec,
        depth_mm=depth,
        feature="h",
    ).models["out"]
    result = call("part.thread", model=blank, face="h.wall[0]", spec=spec, modelled=True, feature="cut")
    values = result.data
    assert values["modelled"] and values["internal"]
    assert values["direction"] == pytest.approx([0, 0, sense])
    assert values["start_mm"] == pytest.approx([0, 0, -6 * sense], abs=1e-7)
    assert values["requested_length_mm"] == pytest.approx(depth)
    assert 0 < values["end_relief_mm"] <= 0.2 * values["pitch_mm"] + 1e-8
    assert values["length_mm"] + values["end_relief_mm"] == pytest.approx(depth)
    if spec == "M3":
        # The 2.5 mm tap drill leaves a groove geometrically similar to the M6 section
        # above, at half scale. Each mm therefore removes a quarter of its volume per mm.
        assert values["volume_removed_mm3"] == pytest.approx(values["length_mm"] * 3.4983 / 4, rel=0.001)
    final_z = sense * (values["length_mm"] - 6)
    assert values["end_mm"] == pytest.approx([0, 0, final_z])
    part = result.models["out"]
    assert values["volume_removed_mm3"] == pytest.approx(volume_of(blank.shape) - volume_of(part.shape), rel=1e-6)
    assert "h.tip[0]" in part.names.names()
    bounds = [
        Face(f).bounding_box() for i, f in enumerate(part.faces()) if (part.names.name(i) or "").startswith("cut.")
    ]
    assert min(box.min.Z for box in bounds) == pytest.approx(min(final_z, -6 * sense), abs=0.0002)
    assert max(box.max.Z for box in bounds) == pytest.approx(max(final_z, -6 * sense), abs=0.0002)


def test_partial_thread_and_rotated_blind_bore():
    block = call("part.primitive", shape="box", size_mm=[22, 20, 12], feature="blk").models["out"]
    blank = call(
        "part.hole", model=block, face="blk.bottom", at_mm=[[0, 0]], kind="tapped", spec="M6", depth_mm=8, feature="h"
    ).models["out"]
    turned = call("model.transform", model=blank, rotate_deg=[0, 90, 0], translate_mm=[20, 0, 0]).models["out"]
    thread = call("part.thread", model=turned, face="h.wall[0]", spec="M6", length_mm=3)
    assert thread.data["start_mm"] == pytest.approx([14, 0, 0], abs=1e-6)
    assert thread.data["end_mm"] == pytest.approx([17, 0, 0], abs=1e-6)
    assert thread.data["direction"] == pytest.approx([1, 0, 0], abs=1e-6)
    assert thread.data["volume_removed_mm3"] == 0


def test_partial_cylinder_is_not_a_complete_thread_face():
    model = call("part.primitive", shape="box", size_mm=[10, 20, 10], feature="blk").models["out"]
    slot = call("part.hole", model=model, face="blk.top", at_mm=[[4, 0]], diameter_mm=5, feature="h").models["out"]
    with pytest.raises(CadError) as fault:
        call("part.thread", model=slot, face="h.wall[0]", spec="M6", modelled=True)
    assert fault.value.code == "E_PARAM_TYPE" and fault.value.param == "face"
