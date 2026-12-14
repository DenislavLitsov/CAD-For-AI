"""lib/gcode/parse.py: the streaming G-code parser (modes, arcs, offsets, units, comments, layers, objects)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.toolpath import FEATURES
from cad_for_ai.lib.gcode.parse import (
    ARC_TOL_MM,
    SQUASH,
    arc_points,
    feature_of,
    parse_text,
    read_gcode,
    stadium_width,
)

AREA_175 = math.pi * 1.75**2 / 4.0  # mm2 of 1.75 mm filament


def _parse(text: str, **kw: object):
    return parse_text("; filament_diameter = 1.75\n" + text, **kw)


def test_rows_kinds_features_and_runs() -> None:
    """Travel (kind 0), extrusion (1), E-only retract (2), wipe with negative E (3); non-extrusion rows get the
    travel feature and run -1; runs break at every non-extrusion row."""
    p = _parse(
        "M83\n;LAYER_CHANGE\n;HEIGHT:0.2\nG1 Z0.2 F600\n;TYPE:Outer wall\nG1 X10 E0.5 F1200\nG1 Y10 E0.5\n"
        "G1 X5 Y12 E-0.2\nG1 E-0.6\nG1 X0 Y0 F9000\nG1 E0.8\n;TYPE:Inner wall\nG1 X1 E0.05\n"
    )
    c = p.cols
    assert c["kind"].tolist() == [0, 1, 1, 3, 2, 0, 2, 1]
    outer, inner = FEATURES.index("outer_wall"), FEATURES.index("inner_wall")
    assert c["feature"].tolist() == [0, outer, outer, 0, 0, 0, 0, inner]
    assert c["run"].tolist() == [-1, 0, 0, -1, -1, -1, -1, 1]
    assert c["layer"].tolist() == [0] * 8
    assert c["e_mm3"][1] == pytest.approx(0.5 * AREA_175)
    assert c["e_mm3"][4] == pytest.approx(-0.6 * AREA_175)
    assert c["feed_mm_s"][1] == pytest.approx(20.0)
    assert p.header["features_seen"] == {"Outer wall": "outer_wall", "Inner wall": "inner_wall"}


def test_stadium_width_formula() -> None:
    """w = A / h + h (1 - pi / 4): a bead of w 0.45, h 0.2 holds A = 0.2 (0.45 - 0.2 x 0.2146) mm2 per mm."""
    h, w = 0.2, 0.45
    area = h * (w - h * SQUASH)
    got = stadium_width(np.array([area * 10.0, 0.0]), np.array([10.0, 5.0]), np.array([h, h]))
    assert got[0] == pytest.approx(w, abs=1e-12)
    assert got[1] == 0.0


def test_width_column_recovers_the_bead() -> None:
    """A 10 mm bead extruding E = 10 A / (pi 1.75^2 / 4) reads back w 0.45 exactly (to the E digits)."""
    area = 0.2 * (0.45 - 0.2 * SQUASH)
    e = 10.0 * area / AREA_175
    p = _parse(f"M83\n;LAYER_CHANGE\n;HEIGHT:0.2\nG1 Z0.2\nG1 X10 E{e:.8f}\n")
    assert p.cols["width_mm"][1] == pytest.approx(0.45, abs=1e-6)
    assert p.cols["height_mm"][1] == pytest.approx(0.2)


@pytest.mark.parametrize(("sweep_deg", "clockwise"), [(90.0, False), (90.0, True), (360.0, False), (37.0, True)])
def test_arc_points_length_and_tolerance(sweep_deg: float, clockwise: bool) -> None:
    """Arc r 10 about the origin: the chords add up to r phi within r theta^3 / 24 (equal-length inner chords) and
    every chord stays within ARC_TOL_MM of the circle (radial distance of points and chord midpoints)."""
    r = 10.0
    a0 = 0.3
    a1 = a0 - math.radians(sweep_deg) if clockwise else a0 + math.radians(sweep_deg)
    start = (r * math.cos(a0), r * math.sin(a0))
    end = start if sweep_deg == 360.0 else (r * math.cos(a1), r * math.sin(a1))
    pts, length = arc_points(start, end, (0.0, 0.0), clockwise, ARC_TOL_MM)
    phi = math.radians(sweep_deg)
    assert length == pytest.approx(r * phi, rel=1e-12)
    chords = np.hypot(*np.diff(pts, axis=0).T)
    assert abs(chords.sum() - r * phi) < 1e-3
    mids = (pts[1:] + pts[:-1]) / 2.0
    for q in (pts, mids):
        assert np.all(np.abs(np.hypot(q[:, 0], q[:, 1]) - r) <= ARC_TOL_MM + 1e-12)
    d0, d1 = pts[1] - pts[0], pts[2] - pts[1]
    turn = d0[0] * d1[1] - d0[1] * d1[0]
    assert (turn < 0) == clockwise


def test_g2_g3_rows_and_r_form() -> None:
    """G3 with R 10 from (10, 0) to (0, 10) is the short ccw arc about the origin: the parsed chords add up to
    10 pi / 2 within 1e-3 and the extrusion E is spread over them by length."""
    p = _parse("G90\nM83\nG1 X10 Y0 Z0.2\nG3 X0 Y10 R10 E1.0\n")
    c = p.cols
    ext = c["kind"] == 1
    lengths = np.hypot(c["x1_mm"][ext] - c["x0_mm"][ext], c["y1_mm"][ext] - c["y0_mm"][ext])
    assert lengths.sum() == pytest.approx(5.0 * math.pi, abs=1e-3)
    assert c["e_mm3"][ext].sum() == pytest.approx(AREA_175)
    assert np.all(np.hypot(c["x1_mm"][ext], c["y1_mm"][ext]) <= 10.0 + ARC_TOL_MM)
    assert p.header["arcs"] == 1


def test_arc_without_centre_and_too_short_radius_raise() -> None:
    """G2 with neither I/J nor R, and R shorter than half the chord, are E_GCODE_PARSE naming the line."""
    with pytest.raises(CadError) as info:
        _parse("G1 X0 Y0\nG2 X10 Y0 E1\n")
    assert info.value.code == "E_GCODE_PARSE" and "line 3" in info.value.msg
    with pytest.raises(CadError) as info:
        _parse("G1 X0 Y0\nG2 X10 Y0 R2 E1\n")
    assert info.value.code == "E_GCODE_PARSE"


def test_g92_offsets_relative_moves_and_inches() -> None:
    """G92 X0 at x 50 shifts the logical origin: G1 X10 goes to 60; G91 moves are relative; G20 reads inches."""
    p = _parse("G90\nG1 X50 Y0\nG92 X0\nG1 X10\nG91\nG1 X5 Y5\nG90\nG20\nG1 X1\n")
    c = p.cols
    assert c["x1_mm"].tolist() == pytest.approx([50.0, 60.0, 65.0, 75.4])
    assert c["y1_mm"].tolist() == pytest.approx([0.0, 0.0, 5.0, 5.0])


@pytest.mark.parametrize(
    ("flavor", "e_total"),
    [("marlin", 2.0 - 1.0), ("klipper", 2.0 + 1.0), ("reprap", 2.0 + 1.0), ("auto", 2.0 + 1.0)],
)
def test_e_modes_by_flavor(flavor: str, e_total: float) -> None:
    """M83, G1 E2 (logical E 2), then G91 and G90, then G1 E1: marlin's G90 makes E absolute again, so the move
    goes to E 1, a delta of 1 - 2 = -1 (a wipe); klipper and reprap keep E relative (+1); auto uses the klipper
    rule."""
    p = _parse("M83\nG1 X1 E2\nG91\nG90\nG1 X2 E1\n", flavor=flavor)
    assert p.cols["e_mm3"].sum() / AREA_175 == pytest.approx(e_total)


def test_absolute_e_with_g92_resets() -> None:
    """M82 with G92 E0 at a layer: E values are positions; the deltas are what is extruded."""
    p = _parse("M82\nG92 E0\nG1 X10 E2\nG1 X20 E3\nG92 E0\nG1 X30 E0.5\n")
    assert (p.cols["e_mm3"] / AREA_175).tolist() == pytest.approx([2.0, 1.0, 0.5])


def test_m221_flow_and_m200_volumetric() -> None:
    """M221 S90 scales the following E by 0.9; M200 D1.75 makes E volumetric (mm3)."""
    p = _parse("M83\nG1 X10 E1\nM221 S90\nG1 X20 E1\nM200 D1.75\nG1 X30 E2\nM200 D0\nG1 X40 E1\n")
    assert p.cols["e_mm3"].tolist() == pytest.approx([AREA_175, 0.9 * AREA_175, 0.9 * 2.0, 0.9 * AREA_175])


def test_firmware_retraction() -> None:
    """G10/G11 are retract rows (kind 2, counted in retract_cmds); G10 with P or L sets tools and is ignored."""
    p = _parse("G1 X1\nG10\nG1 X5\nG11\nG10 P0 X0 Y0\nG10 L1 P2\n")
    assert p.cols["kind"].tolist() == [0, 2, 0, 2]
    assert p.header["retract_cmds"] == 1


def test_layers_from_markers_and_from_z() -> None:
    """With ;LAYER_CHANGE markers layers follow them (rows before the first are layer -1); without markers a new
    layer starts at every extrusion at a new z, and heights come from the z steps."""
    marked = _parse("M83\nG1 X1 E0.1\n;LAYER_CHANGE\nG1 Z0.3\nG1 X2 E0.1\n;LAYER_CHANGE\nG1 Z0.5\nG1 X3 E0.1\n")
    assert marked.cols["layer"].tolist() == [-1, 0, 0, 1, 1]
    plain = _parse("M83\nG1 Z0.3\nG1 X2 E0.1\nG1 Z0.5\nG1 X3 E0.1\nG1 Z1.0\nG1 X4 E0.1\n")
    assert plain.cols["layer"].tolist() == [-1, 0, 0, 1, 1, 2]
    ext = plain.cols["kind"] == 1
    assert plain.cols["height_mm"][ext].tolist() == pytest.approx([0.3, 0.2, 0.5])
    assert plain.header["layers"] == 3


def test_objects_from_every_label_style() -> None:
    """OrcaSlicer "; printing object", M486, Klipper EXCLUDE_OBJECT_START and Cura ;MESH: name objects."""
    p = _parse(
        "M83\n; printing object lid id:0 copy 0\nG1 X1 E0.1\n; stop printing object lid id:0 copy 0\nG1 X2 E0.1\n"
        "M486 S3\nG1 X3 E0.1\nM486 S-1\nEXCLUDE_OBJECT_START NAME=base\nG1 X4 E0.1\nEXCLUDE_OBJECT_END NAME=base\n"
        ";MESH:knob\nG1 X5 E0.1\n;MESH:NONMESH\nG1 X6 E0.1\n"
    )
    assert p.cols["object"].tolist() == [0, -1, 1, 2, 3, -1]
    assert p.header["objects"] == ["lid id:0", "object 3", "base", "knob"]


@pytest.mark.parametrize(
    ("lines", "slicer", "version", "time_s"),
    [
        (
            ["; generated by OrcaSlicer 2.4.2 on 2026-01-01 at 10:00:00", "; total estimated time: 1h 2m 3s"],
            "OrcaSlicer",
            "2.4.2",
            3723.0,
        ),
        (
            ["; generated by PrusaSlicer 2.8.1+win64 on 2026-01-01", "; estimated printing time (normal mode) = 5m 2s"],
            "PrusaSlicer",
            "2.8.1+win64",
            302.0,
        ),
        (
            [";FLAVOR:Marlin", ";TIME:1234", ";Generated with Cura_SteamEngine 5.4.0"],
            "Cura_SteamEngine",
            "5.4.0",
            1234.0,
        ),
    ],
)
def test_slicer_version_and_time(lines: list[str], slicer: str, version: str, time_s: float) -> None:
    """The slicer line and the print-time estimate of OrcaSlicer, PrusaSlicer and Cura files."""
    p = _parse("\n".join(lines) + "\nG1 X10 F600\n")
    assert (p.header["slicer"], p.header["version"]) == (slicer, version)
    assert p.header["time_s"] == pytest.approx(time_s) and p.header["time_source"] == "slicer"


def test_feed_time_without_estimate_and_thumbnails_skipped() -> None:
    """Without an estimate time is length / feed: 10 mm at F600 (10 mm/s) = 1 s; thumbnail lines are not
    settings."""
    p = _parse("; thumbnail begin 4x4 120\n; abc: def\n; thumbnail end\nG1 X10 F600\n")
    assert p.header["time_s"] == pytest.approx(1.0) and p.header["time_source"] == "feed"
    assert "abc" not in p.header["settings"]


def test_diameter_assumed_warns() -> None:
    """A file naming no filament diameter: 1.75 mm assumed with a W_ESTIMATE note."""
    p = parse_text("M83\nG1 X1 E1\n")
    assert p.notes and p.notes[0][0] == "W_ESTIMATE"
    assert p.cols["e_mm3"][0] == pytest.approx(AREA_175)


def test_binary_file_is_refused(tmp_path: object) -> None:
    """A binary G-code (bgcode magic GCDE) is E_GCODE_PARSE with the fix to export text."""
    from pathlib import Path

    path = Path(str(tmp_path)) / "plate.gcode"
    path.write_bytes(b"GCDE\x01\x00\x00\x00binary")
    with pytest.raises(CadError) as info:
        read_gcode(path)
    assert info.value.code == "E_GCODE_PARSE"


def test_feature_names_of_the_slicers() -> None:
    """Slicer feature names map to FEATURES (case-insensitive); unknown names are other."""
    assert feature_of("External perimeter") == "outer_wall"
    assert feature_of("WALL-INNER") == "inner_wall"
    assert feature_of("Internal solid infill") == "solid_infill"
    assert feature_of("Bridge infill") == "bridge"
    assert feature_of("Something new") == "other"


def test_line_numbers_and_lowercase() -> None:
    """N-numbered lines with checksums and lower-case words read like plain ones."""
    p = _parse("N1 G1 X5 Y0*45\ng1 x10 y0\n")
    assert p.cols["x1_mm"].tolist() == pytest.approx([5.0, 10.0])


def test_one_layer_marker_family() -> None:
    """G-R11: a file that writes ;LAYER_CHANGE and ;LAYER:<n> (a custom layer-change G-code) keeps one index per
    layer (0, 1, 2), not one per marker (0, 2, 4 before the fix); a Cura file's ;LAYER:<n> sets the index (rafts
    below 0); when ;LAYER:<n> comes first, a later ;LAYER_CHANGE is ignored."""
    body = "".join(f";LAYER_CHANGE\n;LAYER:{k}\nG1 Z{0.2 * (k + 1):.1f}\nG1 X{k + 1} E0.1\n" for k in range(3))
    both = _parse("M83\n" + body)
    assert sorted(set(both.cols["layer"].tolist())) == [0, 1, 2]
    cura = _parse("M83\n;LAYER:-1\nG1 Z0.3\nG1 X1 E0.1\n;LAYER:0\nG1 Z0.5\nG1 X2 E0.1\n;LAYER:1\nG1 Z0.7\nG1 X3 E0.1\n")
    assert cura.cols["layer"][cura.cols["kind"] == 1].tolist() == [-1, 0, 1] and cura.header["layers"] == 2
    first = _parse("M83\n;LAYER:0\nG1 Z0.2\nG1 X1 E0.1\n;LAYER_CHANGE\n;LAYER:1\nG1 Z0.4\nG1 X2 E0.1\n")
    assert first.cols["layer"][first.cols["kind"] == 1].tolist() == [0, 1]


def test_simplify3d_header_and_notes() -> None:
    """The slicer line of Simplify3D, "; generated by Simplify3D(R) Version 4.1.2 on ...", names the slicer and
    version (F11); a file without feature comments notes W_GCODE_NO_FEATURES (F13) and extrusions without a feed
    rate note W_ESTIMATE (their time counts as 0)."""
    p = _parse("; generated by Simplify3D(R) Version 4.1.2 on 2026-01-01\nM83\nG1 X1 E0.1\n")
    assert (p.header["slicer"], p.header["version"]) == ("Simplify3D", "4.1.2")
    codes = [code for code, _ in p.notes]
    assert "W_GCODE_NO_FEATURES" in codes
    assert any(code == "W_ESTIMATE" and "feed rate" in msg for code, msg in p.notes)
    named = _parse(";TYPE:Outer wall\nM83\nG1 X1 E0.1 F600\n")
    assert not named.notes
