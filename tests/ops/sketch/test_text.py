"""Acceptance tests of sketch.text (ARCHITECTURE.md 8.3) [brep]: outlines of build123d's bundled single-line font,
stroked size_mm / 10 wide. Expected values come from the font file read independently with fontTools."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep


def _stroke_mm(glyph: str, size_mm: float) -> float:
    """The length of a one-stroke glyph in mm: its moveTo-lineTo segment in font units x size / unitsPerEm."""
    import build123d
    from fontTools.pens.recordingPen import RecordingPen
    from fontTools.ttLib import TTFont

    path = Path(build123d.__file__).parent / "data/fonts/reliefsinglelineclean/ReliefSingleLineClean-Regular.otf"
    font = TTFont(str(path))
    pen = RecordingPen()
    font.getGlyphSet()[font.getBestCmap()[ord(glyph)]].draw(pen)
    (_m, (a,)), (_l, (b,)) = pen.value[0], pen.value[1]
    return math.dist(a, b) / font["head"].unitsPerEm * size_mm


def test_letter_i() -> None:
    """ "I" at size 10: one vertical stroke of length L (from the font, 10880 / 16000 x 10 = 6.8 mm) stroked w = 1 mm
    wide is a stadium: A = L w + pi w^2 / 4 = 7.5854, width w, height L + w, one loop."""
    length = _stroke_mm("I", 10.0)
    res = call("sketch.text", text="I", size_mm=10)
    assert res.data["area_mm2"] == approx(length * 1.0 + math.pi / 4, rel=1e-9)
    assert res.data["width_mm"] == approx(1.0, abs=1e-6)
    assert res.data["height_mm"] == approx(length + 1.0, abs=1e-6)
    assert res.data["loops"] == 1


def test_loops() -> None:
    """ "O8": the O has an outer and an inner outline, the 8 an outer one and two holes: 5 loops; a non-font name
    is E_PARAM_RANGE (only fonts shipped with build123d or a font file)."""
    res = call("sketch.text", text="O8", size_mm=10)
    assert res.data["loops"] == 5
    with pytest.raises(CadError) as err:
        call("sketch.text", text="A", size_mm=10, font="Arial")
    assert err.value.code == "E_PARAM_RANGE" and err.value.param == "font"


def test_stroked_eight_is_a_clean_outline() -> None:
    """The single-line "8" crosses itself; stroked, it is one face with an outer outline and two holes (3 loops).
    Its spline pieces meet at sharp corners, which sketch.info must not report as crossings (they share a vertex
    within the 1e-6 mm join tolerance): 0 self-intersections, no open ends."""
    res = call("sketch.text", text="8", size_mm=10)
    info = call("sketch.info", sketch=res.models["out"])
    assert res.data["loops"] == 3 and info.data["loops"] == 3 and info.data["holes"] == 2
    assert info.data["self_intersections"] == 0 and info.data["open_ends"] == []


def test_missing_glyphs_are_named() -> None:
    """Characters the font has no glyph for are E_PARAM_RANGE naming them (U+2300 DIAMETER SIGN, U+03A9 OMEGA are
    not in the bundled single-line font: OCCT once drew them as the font's missing-glyph box or from whatever
    system font had them, so results depended on the machine); Latin-1 characters such as the degree sign and
    O-slash are in it and draw (negative control)."""
    with pytest.raises(CadError) as err:
        call("sketch.text", text="d \u2300 \u03a9", size_mm=10)
    assert err.value.code == "E_PARAM_RANGE" and err.value.param == "text"
    assert "U+2300 DIAMETER SIGN" in err.value.msg and "U+03A9" in err.value.msg
    ok = call("sketch.text", text="10\u00b0 \u00d8", size_mm=10)
    assert ok.data["loops"] > 0 and ok.data["area_mm2"] > 0


def test_glyph_edges_are_welded() -> None:
    """A pangram with digits at 5 mm: font edges meet only within OCCT's edge tolerance (one pair of ends here 1.3e-6
    mm apart, above the 1e-6 join tolerance) and some are tinier than that tolerance, so the outlines are welded at
    1e-4 mm: sketch.info then finds every contour closed (as many loops as the B-rep text has wires, no open end, no
    crossing) and draw.kerf can compensate it (it raised E_GEOM_EMPTY for an open contour)."""
    res = call("sketch.text", text="The quick brown fox jumps over the lazy dog 0123456789", size_mm=5)
    info = call("sketch.info", sketch=res.models["out"])
    assert info.data["loops"] == res.data["loops"] and info.data["open_ends"] == []
    assert info.data["self_intersections"] == 0
    kerf = call("draw.kerf", target=res.models["out"], kerf_mm=0.1)
    assert kerf.data["contours_outer"] + kerf.data["contours_inner"] == res.data["loops"]
