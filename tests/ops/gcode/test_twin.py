"""gcode.twin acceptance: a clean box, a print-in-place joint with a zone, fused beads and a no-seam face, and a
wrong model."""

from __future__ import annotations

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.model import Intent
from cad_for_ai.lib.gcode import synth
from cad_for_ai.ops.gcode import read as _read  # noqa: F401 - registers the toolpath fixtures
from cad_for_ai.ops.gcode import twin as _twin  # noqa: F401 - registers gcode.twin
from cad_for_ai.testing import call, envelope, fixture_model

BOX = "fixture:box:x_mm=20,y_mm=20,z_mm=2"


def test_no_solid_layers_is_incomplete() -> None:
    res = call("gcode.twin", toolpath="fixture:gcode_box:infill=sparse", model=BOX)
    assert res.data["extruded_vs_model_min_ratio"] is None
    assert res.verdict == "incomplete" and "fill n/a" in res.summary


def test_twin_of_a_clean_box() -> None:
    """The solid box printed where it was placed: no offset, walls w/2 inside (residual 0), every layer at its
    extruded / section ratio (gcode.fill's min_ratio), no zones, one body (no gap), verdict pass."""
    res = call("gcode.twin", toolpath="fixture:gcode_box", model=BOX)
    fill = call("gcode.fill", toolpath="fixture:gcode_box", model=BOX)
    assert res.data["registration_mm"] == pytest.approx(0.0, abs=1e-6)
    assert res.data["wall_residual_mm"] == pytest.approx(0.0, abs=1e-6)
    assert res.data["extruded_vs_model_min_ratio"] == pytest.approx(fill.data["min_ratio"])
    assert res.data["zones"]["rows"] == [] and res.data["min_bead_gap_mm"] is None
    assert res.verdict == "pass"


def test_twin_with_zone_intent_gap_and_no_seam() -> None:
    """Two cubes 0.35 mm apart whose facing walls carry twice their volume, with a solid_zone intent on box_a's
    joint face (grown 4 mm) and a no_seam intent on box_a.side[+x] where its walls start: the zone prints solid
    (fill ~1), the beads fuse (gap 0.35 - A/h = -0.027 mm: fail), the 50 seams on the tagged face warn."""
    model, _ = fixture_model("two_boxes", gap_mm=0.35)
    model = model.evolve(
        intents=(
            Intent("joint_zone", "solid_zone", ("box_a.side[+x]",), {"direction": [1, 0, 0]}),
            Intent("clean_face", "no_seam", ("box_a.side[+x]",), {}),
        )
    )
    res = call("gcode.twin", toolpath="fixture:gcode_joint:gap_mm=0.35,widen=2", model=model)
    zone = res.data["zones"]["rows"][0]
    assert zone[0] == "joint_zone" and zone[1] == pytest.approx(1.0, abs=0.02)
    assert res.data["min_bead_gap_mm"] == pytest.approx(-0.0271, abs=1e-3)
    assert res.data["seams_on_tagged_faces"] == 50
    status = {c.id: c.status for c in res.checks}
    assert status["gcode.min_bead_gap_mm"] == "fail" and status["gcode.seams_on_tagged_faces"] == "warn"
    assert res.verdict == "fail"
    codes = {f.code for f in res.findings}
    assert {"GCODE_FUSED", "GCODE_SEAM_ON_FACE"} <= codes


def test_twin_raises_on_a_wrong_model() -> None:
    """Negative control: the 20 mm box's toolpath against a box 0.6 mm wider leaves the walls over 0.05 mm off:
    E_TWIN_REGISTRATION (the right model passes: test_twin_of_a_clean_box)."""
    with pytest.raises(CadError) as info:
        call("gcode.twin", toolpath="fixture:gcode_box", model="fixture:box:x_mm=20.6,y_mm=20,z_mm=2")
    assert info.value.code == "E_TWIN_REGISTRATION"


def test_twin_without_placement_or_intents(ws: object) -> None:
    """G-R8/F4 and F5: a toolpath read without a plate transform, checked against the box in its own frame (the
    print sits at (110, 110) on the plate): nothing says where it was placed, so registration_mm is null and the
    summary starts "unplaced" (the plate position is no offset). The model has no solid_zone intents: no zones are
    measured, W_NO_INTENTS says so and the summary says "no zones". Passed as placed on the plate, the same model
    gives registration_mm 0. The checks are named after the metrics they judge (G-R13)."""
    tp = synth.toolpath_of(synth.box_print(20, 20, 2))
    env = envelope("gcode.twin", toolpath=tp, model=BOX)
    assert env["data"]["registration_mm"] is None and env["summary"].startswith("unplaced")
    assert "no zones" in env["summary"] and "W_NO_INTENTS" in {w["code"] for w in env["warn"]}
    ids = [row[0] for row in env["checks"]["rows"]]
    assert ids == ["gcode.wall_residual_mm", "gcode.extruded_vs_model_min_ratio"]
    box, _ = fixture_model("box", x_mm=20, y_mm=20, z_mm=2)
    placed = call("gcode.twin", toolpath=tp, model=box.translate((110, 110, 0)))
    assert placed.data["registration_mm"] == pytest.approx(0.0, abs=1e-6)
