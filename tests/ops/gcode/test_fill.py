"""gcode.fill acceptance: the per-layer ratio of a known print, dropped lines (negative control and repair), the
first layer and sparse layers, and the narrow and shell reasons."""

from __future__ import annotations

import csv
import re

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.gcode import synth
from cad_for_ai.ops.gcode import fill as _fill  # noqa: F401 - registers gcode.fill
from cad_for_ai.ops.gcode import read as _read  # noqa: F401 - registers gcode.read and the toolpath fixtures
from cad_for_ai.ops.gcode import twin as _twin  # noqa: F401 - registers gcode.twin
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


def _block(infill: dict[int, float], layers: int) -> object:
    """A solid 24 x 16 mm block; the infill lines of layer k (from 0) carry infill[k] of their plastic."""
    g = synth.GcodeWriter()
    d = W / 2 + 2 * S
    for k in range(layers):
        g.layer(round(H * (k + 1), 6), H)
        synth._walls_and_fill(g, 110.0, 110.0, 24.0, 16.0, W, H, 2, "none", "x", "+x")
        hatch = synth.hatch_rect(98 + d, 102 + d, 122 - d, 118 - d, S, "x")
        g.path(hatch, "solid_infill", W, H, volume_scale=infill.get(k, 1.0))
    return _tp(g.text())


@pytest.mark.parametrize("op", ["gcode.fill", "gcode.twin"])
def test_a_finding_names_the_worst_layer(op: str) -> None:
    """Layers 5, 6 and 7 lay 85, 10 and 90 % of their infill. They lie within 2 mm of each other, so they are one
    finding: at layer 6, with its ratio (walls + 0.1 x infill) A / (24 x 16 h). Its size is what that layer lacks,
    0.95 minus the ratio, not a sum over the three. A lone layer at 10 % comes before four pairs at 90 %."""
    d = W / 2 + 2 * S
    walls = sum(2.0 * (24 + 16 - 4 * (W / 2 + i * S)) for i in range(2))
    hatch = synth.hatch_rect(0, 0, 24 - 2 * d, 16 - 2 * d, S, "x")
    worst = (walls + 0.1 * float(np.hypot(*np.diff(hatch, axis=0).T).sum())) * A / (24 * 16 * H)
    res = call(op, toolpath=_block({5: 0.85, 6: 0.1, 7: 0.9}, 12), model="fixture:box:x_mm=24,y_mm=16,z_mm=2.4")
    (low,) = (f for f in res.findings if f.code == "GCODE_LOW_FILL")
    assert low.count == 3 and low.hint.startswith("layer 6 extrudes") and low.at[2] == pytest.approx(1.3)
    assert low.value == pytest.approx(worst, rel=1e-4) and low.size == pytest.approx(0.95 - worst, rel=1e-4)
    pairs = {k: 0.9 for first in (4, 18, 32, 46) for k in (first, first + 1)}
    res = call(op, toolpath=_block({**pairs, 60: 0.1}, 64), model="fixture:box:x_mm=24,y_mm=16,z_mm=12.8")
    low = [f for f in res.findings if f.code == "GCODE_LOW_FILL"]
    assert [f.count for f in low] == [1, 2, 2, 2, 2] and low[0].value == pytest.approx(worst, rel=1e-4)


def test_parts_printed_one_after_the_other_share_their_layers() -> None:
    """Two boxes of 4 and 2 mm height, the second printed when the first is finished: 20 layers by height, all of them
    full. Without the top half of the second box, layers 6 to 10 hold too little."""

    def box(x: float, y: float, z: float, at: float) -> MeshModel:
        return MeshModel.from_manifold(m3d.Manifold.cube((x, y, z)).translate((at, 0, 0)), feature="box")

    first, second, half = box(14, 10, 4, 0), box(10, 12, 2, 30), box(10, 12, 1, 30)
    plate = first.boolean([second], "union", feature="plate")
    one = synth.mesh_print(first)
    res = call("gcode.fill", toolpath=synth.toolpath_of(one + synth.mesh_print(second)), model=plate)
    assert res.verdict == "pass" and res.data["layers_total"] == 20 and res.data["missing_layers"] == 0
    short = call("gcode.fill", toolpath=synth.toolpath_of(one + synth.mesh_print(half)), model=plate)
    assert short.verdict == "fail"
    assert [row[0] for row in short.data["low_layers"]["rows"]] == pytest.approx([1.2, 1.4, 1.6, 1.8, 2.0])


@pytest.mark.parametrize("part", ["letters", "floor"])
def test_a_face_in_the_middle_of_a_layer(part: str) -> None:
    """Letters 3.5 mm high and a floor of 3.7 mm end in the middle of a layer of 0.2 mm. A slicer may print them there or
    not: neither print holds too much or too little, and the layer that follows the section above or below the face
    counts as an exception. One layer more or one less is wrong."""

    def solid(face_mm: float) -> MeshModel:
        cube = m3d.Manifold.cube
        if part == "floor":
            body = cube((40, 24, face_mm)) + cube((40, 2, 12))
        else:
            low = [cube((1.4, 9, face_mm - 1.9)).translate((3 + 5 * i, 2, 1.9)) for i in range(4)]
            high = [cube((1.4, 9, 2.5)).translate((23 + 5 * i, 2, 1.9)) for i in range(3)]
            body = m3d.Manifold.batch_boolean([cube((40, 14, 2)), *low, *high], m3d.OpType.Add)
        return MeshModel.from_manifold(body, feature="part")

    face = 3.7 if part == "floor" else 3.5
    cases = [(-0.3, "LOW"), (-0.1, ""), (0.1, "")]
    cases += [(0.3, "HIGH")] if part == "floor" else []  # the registration refuses walls that the model has not
    exceptions = 0
    for printed, codes in cases:
        given = synth.toolpath_of(synth.mesh_print(solid(face + printed)))
        res = call("gcode.fill", toolpath=given, model=solid(face), min_ratio=0.8)
        assert {f.code for f in res.findings} == ({f"GCODE_{codes}_FILL"} if codes else set()), printed
        if not codes:
            assert res.verdict == "pass"
            exceptions += sum(row[2] for row in res.data["layer_reasons"]["rows"] if row[1] == "face")
    assert exceptions == 1  # a cut at the height of the face itself gives one of the two sections


@pytest.mark.parametrize(("walls", "reason"), [("inner_wall", "bridge"), ("none", "")])
def test_walls_over_air_are_as_thick_as_bridges(walls: str, reason: str) -> None:
    """Slicers lay walls over air 0.4 mm high on a layer of 0.2 mm. A layer that consists of them for a good part says
    nothing about lost or surplus plastic, like one with bridges."""
    block = MeshModel.from_manifold(m3d.Manifold.cube((12, 9, 3)), feature="block")
    layers = re.split(r"(?=^;LAYER_CHANGE)", synth.mesh_print(block), flags=re.MULTILINE)
    layers[8] = re.sub(
        rf";TYPE:{walls}\n((?:;WIDTH.*\n)?)((?:[^;].*\n)*)",
        lambda m: (
            f";TYPE:overhang_wall\n{m[1]};HEIGHT:0.4\n" + re.sub(r" E(\S+)", lambda e: f" E{3 * float(e[1]):.6f}", m[2])
        ),
        layers[8],
    )
    res = call("gcode.fill", toolpath=synth.toolpath_of("".join(layers)), model=block)
    assert res.verdict == "pass" and res.findings == []
    kinds = [row[1] for row in res.data["layer_reasons"]["rows"] if row[0] == "excluded"]
    assert kinds == ([reason] if reason else [])
