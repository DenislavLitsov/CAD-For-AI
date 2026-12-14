"""gcode.compare acceptance: identical files, the seam-jump pair, dropped solid fill (negative control and
repair) and face names of moved seams."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.lib.gcode import synth
from cad_for_ai.ops.gcode import compare as _compare  # noqa: F401 - registers gcode.compare
from cad_for_ai.ops.gcode import read as _read  # noqa: F401 - registers gcode.read and the toolpath fixtures
from cad_for_ai.testing import call, envelope, fixture_model

A = synth.bead_area(0.45, 0.2)
S = synth.spacing(0.45, 0.2)


def _travel_m(tp: object) -> float:
    c = tp.cols  # type: ignore[attr-defined]
    t = c["kind"] == 0
    return float(
        np.sqrt(
            (c["x1_mm"][t] - c["x0_mm"][t]) ** 2
            + (c["y1_mm"][t] - c["y0_mm"][t]) ** 2
            + (c["z1_mm"][t] - c["z0_mm"][t]) ** 2
        ).sum()
        / 1000.0
    )


def test_identical_files_have_all_deltas_zero() -> None:
    """A toolpath against itself: every delta 0, every layer compared and unchanged, every check passes."""
    res = call("gcode.compare", a="fixture:gcode_box", b="fixture:gcode_box")
    for key in ("time_delta_pct", "travel_delta_m", "filament_delta_g", "retractions_delta", "seams_moved"):
        assert res.data[key] == 0
    assert res.data["layers_compared"] == 10 and res.data["solid_fill_short_layers"] == 0
    assert all(row[1] == 0 for row in res.data["features"]["rows"])
    assert res.verdict == "pass" and not res.findings


def test_seam_jump_pair_fails_the_default_comparison() -> None:
    """R-gcode-0001's mechanism: the pillars grown 0.2 mm in x, their seams jumped to the outer sides and the order
    to a zigzag: travel grows by the two diagonals minus two sides per layer (travel b - travel a measured on the
    toolpaths, over 5 m), every seam moved (4 x 150), and the default comparison fails on travel."""
    a, _ = fixture_model("gcode_pillars", variant="a")
    b, _ = fixture_model("gcode_pillars", variant="b")
    res = call("gcode.compare", a=a, b=b)
    assert res.data["travel_delta_m"] == pytest.approx(_travel_m(b) - _travel_m(a), rel=1e-9)
    assert res.data["travel_delta_m"] > 5.0 and res.data["seams_moved"] == 600
    status = {c.id: c.status for c in res.checks}
    assert status["gcode.travel_delta_m"] == "fail" and res.verdict == "fail"
    assert res.data["time_delta_pct"] > 3.0 and status["gcode.time_delta_pct"] == "fail"  # the detours cost time
    assert any(f.code == "GCODE_SEAM_MOVED" and f.count == 600 for f in res.findings)


def test_dropped_solid_fill_is_short_and_counted() -> None:
    """Negative control: two unchanged layers of b lose four serpentine lines each (the narrow_solid_dropout
    quirk): those layers are short by 4 x (20 - 2 (w/2 + 2 s)) A mm3, solid_fill_short_layers = 2 fails the check
    with GCODE_SOLID_FILL_SHORT (one place, count 2); the repaired b (identical to a) passes."""
    text = synth.box_print(20, 20, 2)
    lines = text.splitlines()
    starts = [i for i, ln in enumerate(lines) if ln == ";LAYER_CHANGE"] + [len(lines)]
    for k in (3, 7):
        first = next(i for i in range(starts[k], starts[k + 1]) if lines[i] == ";TYPE:solid_infill")
        hit = [i for i in range(first, starts[k + 1]) if lines[i].startswith("G1 X") and " E" in lines[i]][6:14:2]
        for i in hit:
            lines[i] = lines[i].split(" E")[0] + " F9000"
    plate = synth.plate((110, 110)).tolist()
    a = call("gcode.read", content=text, plate_transform=plate).models["out"]
    b = call("gcode.read", content="\n".join(lines) + "\n", plate_transform=plate).models["out"]
    res = call("gcode.compare", a=a, b=b)
    assert res.data["solid_fill_short_layers"] == 2
    short = [f for f in res.findings if f.code == "GCODE_SOLID_FILL_SHORT"]
    lost = 4 * (20 - 2 * (0.45 / 2 + 2 * S)) * A
    assert sum(f.count for f in short) == 2  # the runtime clusters the two (2 mm apart in z) into one place
    assert all(f.value == pytest.approx(-lost, rel=1e-4) for f in short)
    assert next(c for c in res.checks if c.id == "gcode.solid_fill_short_layers").status == "fail"
    again = call("gcode.compare", a=a, b=a)
    assert again.data["solid_fill_short_layers"] == 0 and again.verdict == "pass"


def test_model_names_the_faces_of_moved_seams() -> None:
    """Seams moved from side +x to side -x of the box (one per layer, 10 layers): with the model they are named
    box.side[-x] (registered into the model frame); without it they carry no ref."""
    res = call(
        "gcode.compare",
        a="fixture:gcode_box:seam=+x",
        b="fixture:gcode_box:seam=-x",
        model="fixture:box:x_mm=20,y_mm=20,z_mm=2",
    )
    assert res.data["seams_moved"] == 10
    moved = [f for f in res.findings if f.code == "GCODE_SEAM_MOVED"]
    assert sum(f.count for f in moved) == 10 and {f.ref for f in moved} <= {"box.side[-x]", "box.bottom", "box.top"}
    assert any(f.ref == "box.side[-x]" for f in moved)
    bare = call("gcode.compare", a="fixture:gcode_box:seam=+x", b="fixture:gcode_box:seam=-x")
    assert all(f.ref is None for f in bare.findings if f.code == "GCODE_SEAM_MOVED")


def _drop_solid(text: str, layer: int, lines_out: int = 8) -> str:
    """The G-code with `lines_out` serpentine lines of layer `layer`'s solid infill left without E."""
    lines = text.splitlines()
    starts = [i for i, ln in enumerate(lines) if ln == ";LAYER_CHANGE"] + [len(lines)]
    first = next(i for i in range(starts[layer], starts[layer + 1]) if lines[i] == ";TYPE:solid_infill")
    hit = [i for i in range(first, starts[layer + 1]) if lines[i].startswith("G1 X") and " E" in lines[i]]
    for i in hit[10 : 10 + 2 * lines_out : 2]:
        lines[i] = lines[i].split(" E")[0] + " F9000"
    return "\n".join(lines) + "\n"


def test_moved_print_compares_in_the_model_frame(ws: object) -> None:
    """G-R1: each toolpath goes back to the model frame by its own recorded plate transform. The same box placed
    2 mm further in x (its transform says so) is the same print: every layer unchanged, no seam moved, no change.
    Re-centred by 0.1 mm (as slice.run centres a footprint that grew elsewhere) with 8 solid-infill lines dropped
    on layer 6, the layer is still compared and short: solid_fill_short_layers 1 fails. Without recorded
    transforms the comparison stays on the plate, where the moved box shows 10 moved seams: W_GCODE_PLATE_FRAME
    warns, and with no layer unchanged the solid-fill check is unverifiable (warn, value null)."""
    a = synth.toolpath_of(synth.box_print(20, 20, 2), synth.plate((110, 110)))
    moved = synth.toolpath_of(synth.box_print(20, 20, 2, at_mm=(112, 110)), synth.plate((112, 110)))
    res = call("gcode.compare", a=a, b=moved)
    assert res.data["seams_moved"] == 0 and res.data["solid_fill_short_layers"] == 0
    assert res.data["layers_compared"] == 10 and res.verdict == "pass" and res.summary == "no change"
    text = _drop_solid(synth.box_print(20, 20, 2, at_mm=(110.1, 110)), 5)
    short = call("gcode.compare", a=a, b=synth.toolpath_of(text, synth.plate((110.1, 110))))
    assert short.data["solid_fill_short_layers"] == 1 and short.data["seams_moved"] == 0
    assert next(c for c in short.checks if c.id == "gcode.solid_fill_short_layers").status == "fail"
    plain_a = synth.toolpath_of(synth.box_print(20, 20, 2))
    plain_b = synth.toolpath_of(synth.box_print(20, 20, 2, at_mm=(112, 110)))
    env = envelope("gcode.compare", a=plain_a, b=plain_b)
    assert env["data"]["seams_moved"] == 10 and "W_GCODE_PLATE_FRAME" in {w["code"] for w in env["warn"]}
    rows = {row[0]: row for row in env["checks"]["rows"]}
    assert rows["gcode.solid_fill_short_layers"][1:3] == ["warn", None] and env["verdict"] == "warn"
