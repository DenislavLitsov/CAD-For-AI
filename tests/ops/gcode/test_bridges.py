"""gcode.bridges acceptance: an exact bridge span, a cantilever's free end, a carried layer, face refs."""

from __future__ import annotations

import manifold3d as m3d
import pytest

from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.gcode import synth
from cad_for_ai.ops.gcode import bridges as _bridges  # noqa: F401 - registers gcode.bridges
from cad_for_ai.ops.gcode import read as _read  # noqa: F401 - registers gcode.read
from cad_for_ai.testing import call

W, H = 0.45, 0.2
S = synth.spacing(W, H)
OX, OY = 100.0, 100.0  # the print sits at the model's coordinates + (100, 100)


def _pads(g: synth.GcodeWriter) -> None:
    """Layer 0: two solid pads x 0..5 and 10..15, y 0..4 (lines along y, the outermost w/2 inside the pad)."""
    g.layer(0.2, H)
    for x0, x1 in ((0.0, 5.0), (10.0, 15.0)):
        g.path(synth.hatch_rect(OX + x0 + W / 2, OY + W / 2, OX + x1 - W / 2, OY + 4 - W / 2, S, "y"), "bottom", W, H)


def _toolpath(text: str) -> object:
    return call("gcode.read", content=text, plate_transform=synth.plate((OX, OY)).tolist()).models["out"]


def test_bridge_span_is_exact() -> None:
    """Layer 1 bridges the 5 mm gap with lines along x from x 2 to 13. A bead point is carried within
    w/2 + w/4 = 0.3375 mm of a pad line; the pads' edge lines lie at 4.775 and 10.225, so each bridge line is in
    the air from 5.1125 to 9.8875: 4.775 mm (+- the 0.1 mm sampling), anchored at both ends (info)."""
    g = synth.GcodeWriter()
    _pads(g)
    g.layer(0.4, H)
    for y in (1.0, 2.0, 3.0):
        g.path([(OX + 2.0, OY + y), (OX + 13.0, OY + y)], "bridge", W, H)
    res = call("gcode.bridges", toolpath=_toolpath(g.text()))
    assert res.data["unsupported_beads"] == 3
    assert res.data["max_unsupported_mm"] == pytest.approx(9.8875 - 5.1125, abs=res.accuracy["abs_mm"])
    assert {f.sev for f in res.findings} == {"info"}


def test_a_thick_bridge_rests_on_the_layer_right_below() -> None:
    """OrcaSlicer lays bridges over infill 0.4 mm high on a 0.2 mm layer and names that height in the file. They rest on
    the layer right below, here the two pads, not on the full deck one layer further down: 4.775 mm in the air."""
    g = synth.GcodeWriter()
    g.layer(0.2, H)
    g.path(synth.hatch_rect(OX + W / 2, OY + W / 2, OX + 15 - W / 2, OY + 4 - W / 2, S, "y"), "bottom", W, H)
    g.layer(0.4, H)
    for x0, x1 in ((0.0, 5.0), (10.0, 15.0)):
        g.path(synth.hatch_rect(OX + x0 + W / 2, OY + W / 2, OX + x1 - W / 2, OY + 4 - W / 2, S, "y"), "bottom", W, H)
    g.layer(0.6, H)
    g.path([(OX + 0.5, OY + 0.3), (OX + 4.5, OY + 0.3)], "outer_wall", W, H)
    g.raw(";HEIGHT:0.4")
    for y in (1.0, 2.0, 3.0):
        g.path([(OX + 2.0, OY + y), (OX + 13.0, OY + y)], "bridge", 0.45, 0.4)
    res = call("gcode.bridges", toolpath=_toolpath(g.text()))
    assert res.data["unsupported_beads"] == 3
    assert res.data["max_unsupported_mm"] == pytest.approx(9.8875 - 5.1125, abs=res.accuracy["abs_mm"])


def test_cantilever_is_free_and_supported_layer_is_clean() -> None:
    """A line from x 2 to 8 over the left pad hangs in the air from 5.1125 to its free end at 8: 2.8875 mm, warn;
    a layer laid on the pads only has no stretch (negative control of the finding)."""
    g = synth.GcodeWriter()
    _pads(g)
    g.layer(0.4, H)
    g.path([(OX + 2.0, OY + 2.0), (OX + 8.0, OY + 2.0)], "outer_wall", W, H)
    res = call("gcode.bridges", toolpath=_toolpath(g.text()))
    assert res.data["unsupported_beads"] == 1
    assert res.data["max_unsupported_mm"] == pytest.approx(8.0 - 5.1125, abs=res.accuracy["abs_mm"])
    assert res.findings[0].sev == "warn" and "free end" in (res.findings[0].hint or "")
    ok = synth.GcodeWriter()
    _pads(ok)
    ok.layer(0.4, H)
    ok.path([(OX + 1.0, OY + 2.0), (OX + 4.0, OY + 2.0)], "outer_wall", W, H)
    clean = call("gcode.bridges", toolpath=_toolpath(ok.text()))
    assert clean.data["unsupported_beads"] == 0 and clean.data["max_unsupported_mm"] == 0.0 and not clean.findings


def test_model_gives_face_refs() -> None:
    """With the model (two pads under a 0.4 mm deck), the bridge's middle (7.5, y, 0.3) lies 0.1 mm above the deck's
    underside between the pads (0.3 below its top): the finding names that face (role bottom) in the model
    frame."""
    pads = m3d.Manifold.cube((5.0, 4.0, 0.2)) + m3d.Manifold.cube((5.0, 4.0, 0.2)).translate((10.0, 0.0, 0.0))
    deck = m3d.Manifold.cube((15.0, 4.0, 0.4)).translate((0.0, 0.0, 0.2))
    arch = MeshModel.from_manifold(pads + deck, feature="arch", roles_by_normal=True)
    g = synth.GcodeWriter()
    _pads(g)
    g.layer(0.4, H)
    g.path(synth.hatch_rect(OX + W / 2, OY + W / 2, OX + 15 - W / 2, OY + 4 - W / 2, S, "x"), "bridge", W, H)
    res = call("gcode.bridges", toolpath=_toolpath(g.text()), model=arch)
    middle = [f for f in res.findings if 5.5 < f.at[0] < 9.5]
    assert middle and all(f.ref is not None and f.ref.endswith("bottom") for f in middle)
    assert all(f.at[2] == pytest.approx(0.3) for f in middle)


def test_layer_below_by_print_height() -> None:
    """G-R11: the solid box written with both ;LAYER_CHANGE and ;LAYER:<n> at every layer change has one layer
    index per layer, and the layer below is found by print height in any case: every bead lies on the layer
    below, no stretch (before the fix: 12 stretches up to 842 mm). A layer printed 0.4 mm above the one below
    (a skipped layer) has nothing carrying it: its beads are stretches over air."""
    text = synth.box_print(20, 20, 1)
    marked = []
    k = 0
    for line in text.splitlines():
        marked.append(line)
        if line == ";LAYER_CHANGE":
            marked.append(f";LAYER:{k}")
            k += 1
    res = call("gcode.bridges", toolpath=_toolpath("\n".join(marked) + "\n"))
    assert res.data["unsupported_beads"] == 0 and res.data["max_unsupported_mm"] == 0.0
    g = synth.GcodeWriter()
    _pads(g)
    g.layer(0.6, H)
    g.path([(OX + 1.0, OY + 2.0), (OX + 4.0, OY + 2.0)], "outer_wall", W, H)
    skipped = call("gcode.bridges", toolpath=_toolpath(g.text()))
    assert skipped.data["unsupported_beads"] == 1
    assert skipped.data["max_unsupported_mm"] == pytest.approx(3.0, abs=skipped.accuracy["abs_mm"])
