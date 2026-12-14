"""gcode.gaps acceptance: exact bead gaps from volume widths, the bead-widening negative control, one body."""

from __future__ import annotations

import pytest

from cad_for_ai.lib.gcode import synth
from cad_for_ai.ops.gcode import gaps as _gaps  # noqa: F401 - registers gcode.gaps
from cad_for_ai.ops.gcode import read as _read  # noqa: F401 - registers the toolpath fixtures
from cad_for_ai.testing import call, fixture_model


def test_gap_is_exact_from_volume_widths() -> None:
    """Two cubes 0.5 mm apart, outer walls w/2 inside each: the beads are gap = 0.5 mm apart edge to edge. With the
    joint-side walls at 1.3 x volume each widens by 0.3 A / h (A = h (w - h (1 - pi/4)), w 0.42, h 0.2), so the
    gap is 0.5 - 0.3 x 0.37708 = 0.38688 mm (the fixture's exact value), within 1e-4 mm (E decimals)."""
    res = call("gcode.gaps", toolpath="fixture:gcode_joint:gap_mm=0.5", model="fixture:two_boxes:gap_mm=0.5")
    assert res.data["min_bead_gap_mm"] == pytest.approx(0.5, abs=1e-4) and res.data["fused_pairs"] == 0
    assert res.data["pairs"]["rows"][0][:2] == ["box_a", "box_b"]
    _, exact = fixture_model("gcode_joint", gap_mm=0.5, widen=1.3)
    assert exact["bead_gap_mm"] == pytest.approx(0.5 - 0.3 * synth.bead_area(0.42, 0.2) / 0.2)
    wide = call("gcode.gaps", toolpath="fixture:gcode_joint:gap_mm=0.5,widen=1.3", model="fixture:two_boxes:gap_mm=0.5")
    assert wide.data["min_bead_gap_mm"] == pytest.approx(exact["bead_gap_mm"], abs=1e-4)


def test_widened_beads_fuse_and_nominal_pass() -> None:
    """R-gcode-0002's mechanism: a 0.35 mm joint whose facing walls carry twice their volume (;WIDTH still says
    0.42): each bead grows by A / h = 0.377 mm, the gap is 0.35 - 0.377 = -0.027 mm: fused, the check fails with
    GCODE_FUSED. Repaired (nominal volume): 0.35 mm, the check (>= 0.25) passes."""
    bad = call("gcode.gaps", toolpath="fixture:gcode_joint:gap_mm=0.35,widen=2", model="fixture:two_boxes:gap_mm=0.35")
    assert bad.data["min_bead_gap_mm"] == pytest.approx(0.35 - synth.bead_area(0.42, 0.2) / 0.2, abs=1e-4)
    assert bad.data["fused_pairs"] == 1 and bad.checks[0].status == "fail" and bad.findings[0].code == "GCODE_FUSED"
    good = call("gcode.gaps", toolpath="fixture:gcode_joint:gap_mm=0.35", model="fixture:two_boxes:gap_mm=0.35")
    assert good.data["min_bead_gap_mm"] == pytest.approx(0.35, abs=1e-4) and good.checks[0].status == "pass"
    assert not good.findings


def test_one_body_has_no_pairs() -> None:
    """A single body has no gaps between parts: min_bead_gap_mm null, no check."""
    res = call("gcode.gaps", toolpath="fixture:gcode_box", model="fixture:box:x_mm=20,y_mm=20,z_mm=2")
    assert res.data["min_bead_gap_mm"] is None and res.data["fused_pairs"] == 0 and not res.checks
