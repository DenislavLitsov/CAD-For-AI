"""gcode.fill acceptance: the per-layer ratio of a known print, dropped lines (negative control and repair), the
first layer and sparse layers, and the narrow and shell reasons."""

from __future__ import annotations

import csv

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.gcode import synth
from cad_for_ai.ops.gcode import fill as _fill  # noqa: F401 - registers gcode.fill
from cad_for_ai.ops.gcode import read as _read  # noqa: F401 - registers gcode.read and the toolpath fixtures
from cad_for_ai.testing import call

W, H = 0.45, 0.2
S = synth.spacing(W, H)
A = synth.bead_area(W, H)


def _box_layer_length(x: float, y: float, walls: int) -> float:
    """Extruded path length of one layer of synth.box_print (walls, then the solid serpentine)."""
    total = 0.0
    for i in range(walls):
        d = W / 2 + i * S
        total += 2.0 * ((x - 2 * d) + (y - 2 * d))
    inner = W / 2 + walls * S
    hatch = synth.hatch_rect(-x / 2 + inner, -y / 2 + inner, x / 2 - inner, y / 2 - inner, S, "x")
    return total + float(np.hypot(*np.diff(hatch, axis=0).T).sum())


def _tp(text: str) -> object:
    return call("gcode.read", content=text, plate_transform=synth.plate((110, 110)).tolist()).models["out"]


def test_solid_box_ratio_is_the_stadium_edge_loss() -> None:
    """Every layer of the solid 20 x 20 x 2 mm box extrudes L A with L its path length (2 wall loops + serpentine,
    from the synthetic geometry) and A = h (w - h (1 - pi/4)); the section holds 20 x 20 x h. Each of the 10
    layers reads L A / (400 h) within the declared 1e-4 relative accuracy, and none is low."""
    res = call("gcode.fill", toolpath="fixture:gcode_box", model="fixture:box:x_mm=20,y_mm=20,z_mm=2")
    expected = _box_layer_length(20, 20, 2) * A / (400 * H)
    assert res.data["layers_compared"] == 10
    assert "9 layers without exceptions (10 compared, 10 total)" in res.summary
    assert res.data["min_ratio"] == pytest.approx(expected, rel=1e-4)
    assert res.data["low_layers"]["rows"] == [] and res.checks[0].status == "pass"


def test_dropped_lines_fail_and_repaired_passes() -> None:
    """Negative control: on layer 6 (z 1.2) eight serpentine lines of the solid box lose their E (a slicer
    dropping solid infill): each is 20 - 2 (w/2 + 2 s) mm long, so the layer extrudes (L - 8 x that) A over
    400 h, below 0.95 with no reason: the check fails with GCODE_LOW_FILL at that height; the full print (the
    repair) passes."""
    text = synth.box_print(20, 20, 2)
    lines = text.splitlines()
    starts = [i for i, ln in enumerate(lines) if ln == ";LAYER_CHANGE"]
    k0, k1 = starts[5], starts[6]
    solid = next(i for i in range(k0, k1) if lines[i] == ";TYPE:solid_infill")
    hit = [i for i in range(solid, k1) if lines[i].startswith("G1 X") and " E" in lines[i]][10:26:2]
    removed = 0.0
    for i in hit:
        lines[i] = lines[i].split(" E")[0] + " F9000"
    for i in hit:  # the long lines run along x across the hatch
        removed += 20 - 2 * (W / 2 + 2 * S)
    bad = call("gcode.fill", toolpath=_tp("\n".join(lines) + "\n"), model="fixture:box:x_mm=20,y_mm=20,z_mm=2")
    full = _box_layer_length(20, 20, 2)
    assert bad.data["min_ratio"] == pytest.approx((full - removed) * A / (400 * H), rel=1e-3)
    assert bad.data["low_layers"]["rows"][0][0] == pytest.approx(1.2) and bad.data["low_layers"]["rows"][0][4] == ""
    assert bad.checks[0].status == "fail" and bad.findings[0].code == "GCODE_LOW_FILL"
    good = call("gcode.fill", toolpath=_tp(text), model="fixture:box:x_mm=20,y_mm=20,z_mm=2")
    assert good.checks[0].status == "pass" and not good.findings


def test_first_layer_and_sparse_layers() -> None:
    """A first layer printed at M221 S80 reads 0.8 x the full ratio with reason first_layer and leaves the check
    to the other layers (pass); a box with sparse infill on every layer has no judged layer (no check)."""
    text = synth.box_print(20, 20, 1.0)
    body = text.split(";LAYER_CHANGE", 1)
    second = body[1].split(";LAYER_CHANGE", 1)
    under = body[0] + "M221 S80\n;LAYER_CHANGE" + second[0] + "M221 S100\n;LAYER_CHANGE" + second[1]
    res = call("gcode.fill", toolpath=_tp(under), model="fixture:box:x_mm=20,y_mm=20,z_mm=1")
    full = _box_layer_length(20, 20, 2) * A / (400 * H)
    first = [r for r in res.data["low_layers"]["rows"] if r[4] == "first_layer"]
    assert first and first[0][3] == pytest.approx(0.8 * full, rel=1e-4)
    assert res.data["min_ratio"] == pytest.approx(full, rel=1e-4) and res.checks[0].status == "pass"
    sparse = call("gcode.fill", toolpath="fixture:gcode_box:infill=sparse", model="fixture:box:x_mm=20,y_mm=20,z_mm=2")
    assert sparse.data["layers_compared"] == 0 and sparse.data["min_ratio"] is None and not sparse.checks
    assert sparse.verdict == "incomplete"
    assert sparse.data["layers_in_minimum"] == 0
    assert sparse.data["layers_total"] == sparse.data["layers_excluded"] == 10
    assert sparse.data["layer_reasons"]["rows"] == [["excluded", "sparse_infill", 10]]


def test_reason_counts_do_not_double_count_bridge_and_sparse_layers(ws) -> None:
    """Three excluded layers, one first-layer exception and six eligible sections make ten."""
    layers = synth.box_print(20, 20, 2).split(";LAYER_CHANGE")
    layers[2] = layers[2].replace(";TYPE:solid_infill", ";TYPE:bridge")
    layers[3] = layers[3].replace(";TYPE:solid_infill", ";TYPE:sparse_infill")
    layers[4] = (
        layers[4].replace(";TYPE:inner_wall", ";TYPE:bridge").replace(";TYPE:solid_infill", ";TYPE:sparse_infill")
    )
    result = call("gcode.fill", toolpath=_tp(";LAYER_CHANGE".join(layers)), model="fixture:box:x_mm=20,y_mm=20,z_mm=2")
    assert result.verdict == "pass"
    data = result.data
    assert data["layers_total"] == 10 and data["layers_compared"] == 7
    assert data["layers_excluded"] == 3 and data["layers_in_minimum"] == 6 and data["missing_layers"] == 0
    assert data["layer_reasons"]["rows"] == [
        ["exception", "first_layer", 1],
        ["excluded", "bridge", 1],
        ["excluded", "sparse_infill", 1],
        ["excluded", "sparse_infill+bridge", 1],
    ]
    with (ws.root / result.files["per_layer"]).open(encoding="ascii", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["reason"] for row in rows if row["judged"] == "0"] == [
        "bridge",
        "sparse_infill",
        "sparse_infill+bridge",
    ]


def test_narrow_and_shell_reasons() -> None:
    """A 0.8 mm rib (narrower than two 0.45 mm lines) printed as one centre line: ratio (L A) / (0.8 L' h) is low
    with reason narrow; a layer that prints top surface at half volume is low with reason shell. Neither fails
    the check, which has no judged layer without a reason."""
    g = synth.GcodeWriter()
    for k in range(3):
        g.layer(0.2 * (k + 1), H)
        g.path([(110.0, 105.0), (110.0, 115.0)], "outer_wall", W, H)
    g.layer(0.8, H)
    g.path([(110.0, 105.0), (110.0, 115.0)], "top", W, H, volume_scale=0.5)
    res = call("gcode.fill", toolpath=_tp(g.text()), model="fixture:box:x_mm=0.8,y_mm=10,z_mm=0.8")
    reasons = [r[4] for r in res.data["low_layers"]["rows"]]
    assert reasons == ["first_layer", "narrow", "narrow", "shell"]
    assert res.data["low_layers"]["rows"][1][3] == pytest.approx(10 * A / (0.8 * 10 * H), rel=1e-4)
    assert res.data["min_ratio"] is None and not res.checks


def test_missing_layers_are_judged_empty() -> None:
    """The layers are the model's, not only the toolpath's (G-R2). A 2 mm print (10 layers of 0.2 mm) against the
    4 mm box it should be: the 10 layers above z 2 are not printed, so each extrudes 0 of 400 h mm3 (ratio 0,
    judged, no reason): min_ratio 0, 10 GCODE_LOW_FILL findings, the check fails. A layer whose moves all lost
    their E (layer 6 of the 2 mm box, z 1.2) is a gap of one layer height between printed layers: ratio 0, low
    with no reason, fail. The full print against the right model is the passing control
    (test_solid_box_ratio_is_the_stadium_edge_loss)."""
    model4 = "fixture:box:x_mm=20,y_mm=20,z_mm=4"
    res = call("gcode.fill", toolpath=_tp(synth.box_print(20, 20, 2)), model=model4)
    rows = res.data["low_layers"]["rows"]
    assert res.data["min_ratio"] == 0.0 and res.data["layers_compared"] == 20
    assert [r[0] for r in rows] == pytest.approx([2.2 + 0.2 * k for k in range(10)])
    assert all(r[1] == 0 and r[2] == pytest.approx(400 * H) and r[4] == "" for r in rows)
    low = [f for f in res.findings if f.code == "GCODE_LOW_FILL"]
    assert sum(f.count for f in low) == 10 and {f.sev for f in low} == {"fail"}
    assert res.checks[0].status == "fail" and res.verdict == "fail"
    lines = synth.box_print(20, 20, 2).splitlines()
    starts = [i for i, ln in enumerate(lines) if ln == ";LAYER_CHANGE"]
    for i in range(starts[5], starts[6]):
        if lines[i].startswith("G1 X") and " E" in lines[i]:
            lines[i] = lines[i].split(" E")[0]
    gap = call("gcode.fill", toolpath=_tp("\n".join(lines) + "\n"), model="fixture:box:x_mm=20,y_mm=20,z_mm=2")
    assert gap.data["low_layers"]["rows"] == [[pytest.approx(1.2), 0.0, pytest.approx(400 * H), 0.0, ""]]
    assert gap.checks[0].status == "fail" and "1 layer not printed" in (gap.summary or "")
    assert gap.data["missing_layers"] == 1
    assert gap.data["layers_excluded"] == 0
    assert gap.data["layers_in_minimum"] == 9


def test_wrong_model_raises_and_over_extrusion_warns() -> None:
    """gcode.fill registers the toolpath first (F3): the 20 mm box's print against a 10 mm box leaves its walls
    about 5 mm off: E_TWIN_REGISTRATION instead of a passing ratio of 4. At M221 S125 every judged layer extrudes
    1.25 x L A / (400 h) = 1.27 x its section, over the 1.15 bound: GCODE_HIGH_FILL warns on all 9 judged layers
    without a reason (the first layer is first_layer); the min_ratio check still passes."""
    with pytest.raises(CadError) as info:
        call("gcode.fill", toolpath="fixture:gcode_box", model="fixture:box:x_mm=10,y_mm=10,z_mm=2")
    assert info.value.code == "E_TWIN_REGISTRATION" and info.value.param == "model"
    res = call("gcode.fill", toolpath="fixture:gcode_box:flow_pct=125", model="fixture:box:x_mm=20,y_mm=20,z_mm=2")
    full = _box_layer_length(20, 20, 2) * A / (400 * H)
    assert res.data["min_ratio"] == pytest.approx(1.25 * full, rel=1e-4)
    high = [f for f in res.findings if f.code == "GCODE_HIGH_FILL"]
    assert sum(f.count for f in high) == 9 and {f.sev for f in high} == {"warn"}
    assert res.checks[0].status == "pass" and res.verdict == "warn"


def test_summary_says_what_was_judged() -> None:
    """F16: a box whose every layer prints sparse infill has nothing judged and says so; a one-layer box has only
    its first layer judged (reason first_layer), so gcode.min_ratio is not checked and the summary says why."""
    sparse = call("gcode.fill", toolpath="fixture:gcode_box:infill=sparse", model="fixture:box:x_mm=20,y_mm=20,z_mm=2")
    assert sparse.summary.startswith("nothing judged: every layer prints sparse infill or bridges")
    one = call("gcode.fill", toolpath="fixture:gcode_box:z_mm=0.2", model="fixture:box:x_mm=20,y_mm=20,z_mm=0.2")
    assert one.summary.startswith("min ratio not checked: only first_layer layers judged") and not one.checks
    assert one.verdict == "incomplete" and one.data["layer_reasons"]["rows"] == [["exception", "first_layer", 1]]
