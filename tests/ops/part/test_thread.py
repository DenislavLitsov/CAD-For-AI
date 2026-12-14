"""Acceptance of part.thread (section 8.4): with std.thread stubbed, d and pitch come from it; a cosmetic thread is a
tag + a dimension intent that later ops carry; wrong hole sizes and flat faces are rejected; a modelled internal
thread (beta) removes the screw-motion volume."""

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
    assert res.data == {"d_mm": 6.0, "pitch_mm": 1.0, "length_mm": pytest.approx(10.0)}
    assert calls == [
        {"spec": "M6x1", "length_mm": pytest.approx(10.0), "internal": True, "allowance_mm": 0, "kernel": "mesh"}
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
    """Modelled M6x1 (beta) through the 10 mm block: a screw motion of the ISO 68-1 basic groove. Its part outside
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
