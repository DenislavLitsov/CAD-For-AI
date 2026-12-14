"""gcode.register acceptance: a hidden plate offset, a turned print, a model given on the plate, and the residual
check's negative control."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.toolpath import ToolpathModel
from cad_for_ai.lib.gcode import synth
from cad_for_ai.lib.gcode.beads import rigid2d
from cad_for_ai.ops.gcode import read as _read  # noqa: F401 - registers the toolpath fixtures
from cad_for_ai.ops.gcode import register as _register  # noqa: F401 - registers gcode.register
from cad_for_ai.ops.gcode import voxelize as _voxelize  # noqa: F401 - registers gcode.voxelize
from cad_for_ai.testing import call, fixture_model

BOX = "fixture:box:x_mm=20,y_mm=20,z_mm=2"


def _moved(tp: ToolpathModel, m: np.ndarray) -> ToolpathModel:
    cols = dict(tp.cols)
    for xk, yk in (("x0_mm", "y0_mm"), ("x1_mm", "y1_mm")):
        x, y = np.asarray(cols[xk]), np.asarray(cols[yk])
        cols[xk] = m[0, 0] * x + m[0, 1] * y + m[0, 3]
        cols[yk] = m[1, 0] * x + m[1, 1] * y + m[1, 3]
    return ToolpathModel(cols=cols, header=dict(tp.header), plate_transform=tp.plate_transform)


def test_minus_two_mm_x_shift_within_002() -> None:
    """A 20 x 20 x 2 mm box recorded at (110, 110) but printed 2.0 mm to -x (a hidden plate offset): offset_mm
    (-2.0, 0.0) within 0.02 mm, no turn, outer walls exactly w/2 inside (residual ~0), against the recorded plate
    transform; the transform maps the print onto the model (x - 108, y - 110)."""
    res = call("gcode.register", toolpath="fixture:gcode_box:shift_x_mm=-2", model=BOX)
    assert res.data["offset_mm"][0] == pytest.approx(-2.0, abs=0.02)
    assert res.data["offset_mm"][1] == pytest.approx(0.0, abs=0.02)
    assert res.data["rotation_deg"] == pytest.approx(0.0, abs=0.01)
    assert res.data["residual_mm"] < 0.01 and res.data["reference"] == "plate_transform"
    t = np.asarray(res.data["transform"])
    assert t[:2, 3].tolist() == pytest.approx([-108.0, -110.0], abs=0.02)
    assert res.checks[0].id == "gcode.residual_mm" and res.checks[0].status == "pass"


def test_turned_print_is_recovered() -> None:
    """The same print turned 7 deg about the planned centre (110, 110) and moved (0.5, -0.3): rotation_deg 7.0 and
    the centre's shift R(7)(-2, 0) + (0.5, -0.3) = (-1.4851, -0.5437) mm."""
    tp, _ = fixture_model("gcode_box", shift_x_mm=-2)
    m = rigid2d(math.radians(7.0), 0.5, -0.3, about=(110.0, 110.0))
    res = call("gcode.register", toolpath=_moved(tp, m), model=BOX)
    c, s = math.cos(math.radians(7.0)), math.sin(math.radians(7.0))
    assert res.data["rotation_deg"] == pytest.approx(7.0, abs=0.01)
    assert res.data["offset_mm"] == pytest.approx([-2.0 * c + 0.5, -2.0 * s - 0.3], abs=0.02)
    assert res.data["residual_mm"] < 0.01


def test_model_given_in_plate_frame() -> None:
    """slice.run passes the model as placed on the plate: the identity is the nearer reference, so the offset
    is the same -2.0 mm against the model's own (plate) frame."""
    box, _ = fixture_model("box", x_mm=20, y_mm=20, z_mm=2)
    res = call("gcode.register", toolpath="fixture:gcode_box:shift_x_mm=-2", model=box.translate((110, 110, 0)))
    assert res.data["reference"] == "model_frame"
    assert res.data["offset_mm"] == pytest.approx([-2.0, 0.0], abs=0.02)


def test_wrong_model_fails_the_residual_check() -> None:
    """Negative control: the 20 mm box's print registered on a box 0.6 mm wider in x leaves the walls ~0.15 mm
    (RMS) off: gcode.residual_mm > 0.05 fails. The repaired call (the right model) passes."""
    bad = call("gcode.register", toolpath="fixture:gcode_box", model="fixture:box:x_mm=20.6,y_mm=20,z_mm=2")
    assert bad.data["residual_mm"] > 0.05 and bad.checks[0].status == "fail" and bad.verdict == "fail"
    good = call("gcode.register", toolpath="fixture:gcode_box", model=BOX)
    assert good.checks[0].status == "pass" and good.verdict == "pass"


def test_tilted_placement_is_refused() -> None:
    """G-R10: a plate transform that lays the model on its side (a 90 deg turn about x) cannot map the layers back
    into the model frame: gcode.read refuses it (E_PARAM_RANGE on plate_transform), and a toolpath that carries one
    anyway gives E_PARAM_RANGE from registration and from gcode.voxelize, not an internal error or a collapsed
    part."""
    tilt = np.array([[1.0, 0, 0, 110], [0, 0, -1, 111], [0, 1, 0, 10], [0, 0, 0, 1]])
    text = synth.box_print(10, 2, 2)
    with pytest.raises(CadError) as info:
        call("gcode.read", content=text, plate_transform=tilt.tolist())
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "plate_transform"
    tp = synth.toolpath_of(text, tilt)
    for op_name, params in (
        ("gcode.register", {"model": "fixture:box:x_mm=10,y_mm=20,z_mm=2"}),
        ("gcode.voxelize", {"voxel_mm": 0.5}),
    ):
        with pytest.raises(CadError) as info:
            call(op_name, toolpath=tp, **params)
        assert info.value.code == "E_PARAM_RANGE" and info.value.param == "toolpath"


def test_round_outline_turn_is_not_observable() -> None:
    """G-R15: a print of true circles (G2 arcs, radius 4.763 = the mean of the 32-gon's circum- and in-radius 5 and
    4.976, less w/2) on the 32-gon cylinder r 5: the circle has no corners, so the turn is not determined. Its
    accuracy is the wall residual over the walls' lever arm for a turn (RMS of n . perp(p - c), about
    r (pi/32) / sqrt(3) = 0.27 mm/rad): a residual of ~0.007 mm gives ~1.5 deg, over the 1 deg limit, so the turn
    is reported as 0 with abs_deg 180 and "turn n/a" while the offset stays 0. The turned box
    (test_turned_print_is_recovered) is the observable control."""
    rr = (5.0 + 5.0 * math.cos(math.pi / 32)) / 2 - 0.225
    g = synth.GcodeWriter()
    for k in range(5):
        g.layer(round(0.2 * (k + 1), 6), 0.2)
        g.travel(110.0 + rr, 110.0)
        g.feature("outer_wall", 0.45)
        g.arc_to(110.0 + rr, 110.0, -rr, 0.0, clockwise=False, w_mm=0.45, h_mm=0.2, sweep_rad=2 * math.pi)
    tp = synth.toolpath_of(g.text(), synth.plate((110.0, 110.0)))
    res = call("gcode.register", toolpath=tp, model="fixture:cylinder:r_mm=5,h_mm=1,segments=32")
    assert res.data["residual_mm"] < 0.05 and res.checks[0].status == "pass"
    assert res.data["rotation_deg"] == 0.0 and res.accuracy["abs_deg"] == 180.0
    assert res.data["offset_mm"] == pytest.approx([0.0, 0.0], abs=0.02)
    assert "turn n/a (round outline)" in (res.summary or "")
