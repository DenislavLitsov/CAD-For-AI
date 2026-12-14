"""gcode.read acceptance: exact widths from volume, arc lengths, E modes, M221, the recorded OrcaSlicer cube,
plate transforms and inline content."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.gcode import synth
from cad_for_ai.lib.gcode.beads import beads_of
from cad_for_ai.lib.gcode.parse import ARC_TOL_MM, SQUASH
from cad_for_ai.ops.gcode import read as _read  # noqa: F401 - registers gcode.read
from cad_for_ai.ops.gcode import register as _register  # noqa: F401 - registers gcode.register
from cad_for_ai.ops.gcode import stats as _stats  # noqa: F401 - registers gcode.stats
from cad_for_ai.testing import call, envelope, fixture_model

DATA = Path(__file__).resolve().parents[2] / "data" / "gcode"
AREA_175 = math.pi * 1.75**2 / 4.0


def _toolpath(res: object) -> object:
    return res.models["out"]  # type: ignore[attr-defined]


def test_widths_from_volume_are_exact() -> None:
    """Beads of (w, h) = (0.40, 0.2), (0.45, 0.2), (0.60, 0.3), each 10 mm long, extrude E = L h (w - h (1 - pi/4))
    / (pi 1.75^2 / 4): width_mm reads back w (stadium formula) within 1e-5 mm (E written to 7 decimals) while the
    slicer's ;WIDTH, written 0.5 here, stays in slicer_width_mm."""
    g = synth.GcodeWriter()
    expected = []
    for k, (w, h) in enumerate([(0.40, 0.2), (0.45, 0.2), (0.60, 0.3)]):
        g.layer(0.2 + 0.3 * k, h)
        g.travel(0.0, 0.0)
        g.feature("outer_wall", 0.5)
        g.extrude_to(10.0, 0.0, w, h)
        expected.append(w)
    tp = _toolpath(call("gcode.read", content=g.text()))
    b = beads_of(tp)
    assert b.w.tolist() == pytest.approx(expected, abs=1e-5)
    assert b.sw.tolist() == pytest.approx([0.5, 0.5, 0.5])
    area = [h * (w - h * SQUASH) * 10.0 for w, h in [(0.40, 0.2), (0.45, 0.2), (0.60, 0.3)]]
    assert b.e.tolist() == pytest.approx(area, rel=1e-6)


def test_arc_lengths_exact_within_chord() -> None:
    """G3 quarter arc r 10 (length 5 pi) and G2 full circle r 5 (10 pi): the extruding chords add up to the arc
    lengths within the 0.01 mm chord tolerance, every chord end and middle lies within 0.01 mm of its circle,
    and the volume is the bead volume of the true arc length."""
    g = synth.GcodeWriter()
    g.layer(0.2, 0.2)
    g.travel(20.0, 10.0)
    g.feature("outer_wall", 0.45)
    g.arc_to(10.0, 20.0, -10.0, 0.0, clockwise=False, w_mm=0.45, h_mm=0.2, sweep_rad=math.pi / 2)
    g.travel(15.0, 0.0)
    g.arc_to(15.0, 0.0, -5.0, 0.0, clockwise=True, w_mm=0.45, h_mm=0.2, sweep_rad=2 * math.pi)
    tp = _toolpath(call("gcode.read", content=g.text()))
    c = tp.cols
    ext = c["kind"] == 1
    x0, y0, x1, y1 = (c[k][ext] for k in ("x0_mm", "y0_mm", "x1_mm", "y1_mm"))
    length = np.hypot(x1 - x0, y1 - y0)
    quarter = c["run"][ext] == 0  # the quarter arc is the first continuous path, the circle the second
    assert length[quarter].sum() == pytest.approx(5.0 * math.pi, abs=ARC_TOL_MM)
    assert length[~quarter].sum() == pytest.approx(10.0 * math.pi, abs=ARC_TOL_MM)
    for cx, cy, r, m in ((10.0, 10.0, 10.0, quarter), (10.0, 0.0, 5.0, ~quarter)):
        for px, py in ((x1[m], y1[m]), ((x0[m] + x1[m]) / 2, (y0[m] + y1[m]) / 2)):
            assert np.all(np.abs(np.hypot(px - cx, py - cy) - r) <= ARC_TOL_MM)
    area = 0.2 * (0.45 - 0.2 * SQUASH)
    assert c["e_mm3"][ext].sum() == pytest.approx(15.0 * math.pi * area, rel=1e-6)


def test_m82_and_m83_give_equal_volumes() -> None:
    """The same box printed with relative (M83) and absolute E (M82, G92 E0 per layer) gives equal volumes, row by
    row (to the 7 written decimals)."""
    rel = _toolpath(call("gcode.read", content=synth.box_print(10, 10, 0.6, relative_e=True)))
    ab = _toolpath(call("gcode.read", content=synth.box_print(10, 10, 0.6, relative_e=False)))
    assert len(rel) == len(ab)
    assert np.allclose(rel.cols["e_mm3"], ab.cols["e_mm3"], rtol=1e-5, atol=1e-6)
    assert ab.header["filament_mm3"] == pytest.approx(rel.header["filament_mm3"], rel=1e-6)


def test_m221_scales_volumes() -> None:
    """M221 S90 at the start scales every volume by 0.9."""
    plain = call("gcode.read", content=synth.box_print(10, 10, 0.6))
    slow = call("gcode.read", content=synth.box_print(10, 10, 0.6, flow_pct=90))
    assert slow.data["extruded_mm3"] == pytest.approx(0.9 * plain.data["extruded_mm3"], rel=1e-12)


def test_recorded_orca_cube_has_100_layers() -> None:
    """The recorded OrcaSlicer 2.4.2 slice of fixture:cube:size_mm=20 (tests/data/gcode/README.md) parses to 100
    layers of 0.2 mm; after registration on the cube the beads (centre line +- w/2) span the cube +- 0.5 mm."""
    res = call("gcode.read", path=str(DATA / "orca242_cube20.gcode"))
    assert res.data["layers"] == 100
    assert (res.data["slicer"], res.data["slicer_version"]) == ("OrcaSlicer", "2.4.2")
    tp = _toolpath(res)
    reg = call("gcode.register", toolpath=tp, model="fixture:cube:size_mm=20")
    b = beads_of(tp).transformed(np.asarray(reg.data["transform"]))
    walls = b.subset(b.features(["outer_wall"]))
    lo = np.minimum(walls.p0, walls.p1).min(axis=0) - walls.w.max() / 2
    hi = np.maximum(walls.p0, walls.p1).max(axis=0) + walls.w.max() / 2
    assert np.all(np.abs(lo - (-10.0)) <= 0.5) and np.all(np.abs(hi - 10.0) <= 0.5)
    assert (b.z - b.h).min() == pytest.approx(0.0, abs=0.5) and b.z.max() == pytest.approx(20.0, abs=0.5)
    assert res.data["extruded_mm3"] > 0 and res.data["time_s"] == pytest.approx(28 * 60 + 11)


def test_plate_transform_and_inline_content() -> None:
    """plate_transform is kept on the toolpath; path or content is required (E_PARAM_MISSING), not both
    (E_PARAM_CONFLICT); a bad matrix is E_PARAM_TYPE; a .gcode path is a toolpath anywhere (the reader)."""
    text = synth.box_print(10, 10, 0.4)
    pt = synth.plate((110.0, 110.0)).tolist()
    tp = _toolpath(call("gcode.read", content=text, plate_transform=pt))
    assert np.allclose(tp.plate_transform, pt)
    with pytest.raises(CadError) as info:
        call("gcode.read")
    assert info.value.code == "E_PARAM_MISSING"
    with pytest.raises(CadError) as info:
        call("gcode.read", path=str(DATA / "orca242_cube20.gcode"), content=text)
    assert info.value.code == "E_PARAM_CONFLICT"
    with pytest.raises(CadError) as info:
        call("gcode.read", content=text, plate_transform=[[1, 0], [0, 1]])
    assert info.value.code == "E_PARAM_TYPE"
    stats = call("gcode.stats", toolpath=str(DATA / "orca242_cube20.gcode"))
    assert stats.data["layers"] == 100


def test_missing_file_and_empty_gcode() -> None:
    """A missing path is E_REF_NOT_FOUND; G-code without moves is E_GEOM_EMPTY."""
    with pytest.raises(CadError) as info:
        call("gcode.read", path="no_such_file.gcode")
    assert info.value.code == "E_REF_NOT_FOUND"
    with pytest.raises(CadError) as info:
        call("gcode.read", content="; nothing here\nM104 S200\n")
    assert info.value.code == "E_GEOM_EMPTY"


def test_bounds_are_bead_edges() -> None:
    """G-R7/F17: the bounds are the printed beads' edges, not the nozzle centre lines. The synthetic 20 x 20 x 2 mm
    box at (110, 110) has its outer wall w/2 inside the outline, so its beads reach 100 .. 120 in x and y; z runs
    from the first layer's bottom (0.2 - 0.2 = 0) to 2.0. The recorded OrcaSlicer cube (outer wall 0.42 wide,
    centre 0.21 inside, first layer 0.2) spans its 20 mm cube at (110, 110) within 0.01 mm."""
    res = call("gcode.read", content=synth.box_print(20, 20, 2))
    assert res.data["bounds_min_mm"] == pytest.approx([100.0, 100.0, 0.0], abs=1e-4)
    assert res.data["bounds_max_mm"] == pytest.approx([120.0, 120.0, 2.0], abs=1e-4)
    assert "beads 20.00 x 20.00 x 2.00 mm" in (res.summary or "")
    cube = call("gcode.read", path=str(DATA / "orca242_cube20.gcode"))
    assert cube.data["bounds_min_mm"] == pytest.approx([100.0, 100.0, 0.0], abs=0.01)
    assert cube.data["bounds_max_mm"] == pytest.approx([120.0, 120.0, 20.0], abs=0.01)


def test_names_and_escaped_content(ws: object) -> None:
    """F1: a G-code file read in a workspace is saved as <stem>-toolpath, so part.gcode does not overwrite the
    mesh named part. F2: content pasted as one line with literal \\n (a shell keeps the escapes of a describe
    example) is split there and reads like real lines; the op's own example reads one layer (singular)."""
    from cad_for_ai.core.workspace import Workspace

    root = Path(ws.root)  # type: ignore[attr-defined]
    (root / "part.gcode").write_text(synth.box_print(10, 10, 0.4), encoding="utf-8")
    box, _ = fixture_model("box", x_mm=10, y_mm=10, z_mm=0.4)
    Workspace.find(explicit=root).save(box, "part", op="test", result=None)
    env = envelope("gcode.read", path="part.gcode")
    assert env["models"]["out"] == "part-toolpath@v1"
    assert Workspace.find(explicit=root).load("part").kind == "mesh"
    sample = "; filament_diameter = 1.75\nM83\n;LAYER_CHANGE\n;HEIGHT:0.2\nG1 Z0.2\n;TYPE:Outer wall\nG1 X10 E0.4\n"
    escaped = call("gcode.read", content=sample.replace("\n", "\\n"))
    assert escaped.data["extruded_mm3"] == pytest.approx(0.4 * AREA_175) and escaped.data["layers"] == 1
    assert escaped.summary.startswith("1 layer, ")
