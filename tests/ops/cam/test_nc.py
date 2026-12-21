"""Motion semantics and postprocessor checks for local preview files."""

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.examples import prepare_inputs
from cad_for_ai.testing import call, envelope, fixture_model


def read(ws, text):
    name = "part.nc"
    (ws.root / name).write_text(text, encoding="utf-8")
    return call("cam.read", path=name)


def test_read(ws):
    path = "cam_read_square.nc"
    prepare_inputs("cam.read", {"path": path}, ws.root)
    result = call("cam.read", path=path)
    assert result.data["moves"] == 2
    assert result.data["time_s"] == pytest.approx(2)
    assert result.data["cut_length_mm"] == 20 and result.data["rapid_length_mm"] == 0
    assert result.models["out"].process == "cnc"
    # Modal coordinates, comments, a unit change and a line number.
    program = "G90G20\nG0 Z1\nN10 G1 X.5 F60 (pass)\nG91\n Y1 ; keep feed\nG21 G90\nG1 X0 Y0 F600"
    r = read(ws, program)
    assert r.data["moves"] == 4 and r.data["rapid_length_mm"] == pytest.approx(25.4)
    assert r.data["cut_length_mm"] == pytest.approx(38.1 + math.hypot(12.7, 25.4))
    assert r.data["time_s"] == pytest.approx(1.5 + math.hypot(12.7, 25.4) / 10)
    assert r.models["out"].cols["x1_mm"] == pytest.approx([0, 12.7, 12.7, 0])


@pytest.mark.parametrize("controller", ["grbl", "linuxcnc", "fanuc"])
def test_post(ws, controller):
    result = call("cam.post", toolpath="fixture:cnc_square", controller=controller, path="out/demo.nc")
    path = ws.root / result.files["out"]
    program = path.read_text("ascii")
    assert result.data["moves"] == 3 and result.data["readback_max_error_mm"] == 0
    assert result.data["bytes"] == path.stat().st_size and result.data["lines"] == len(program.splitlines())
    assert ("O1000" in program) == (controller == "fanuc")
    assert ("G91.1" in program) == (controller == "linuxcnc")
    back = call("cam.read", path="out/demo.nc")
    assert back.data["dialect"] == controller
    assert back.data["cut_length_mm"] == 30 and back.data["time_s"] == 3


def test_arcs_and_helix(ws):
    r = read(ws, "G21 G17 G90 G94\nG1 X5 F600\nG3 X-5 I-5 Z3\nG2 X5 R5\nG90.1 G2 I0 J0")
    expected = 5 + math.hypot(math.pi * 5, 3) + math.pi * 15
    assert r.data["cut_length_mm"] == pytest.approx(expected)
    assert r.data["time_s"] == pytest.approx(expected / 10)
    tp = r.models["out"]
    assert np.asarray(tp.bbox()) == pytest.approx(np.array([[-5, -5, 0], [5, 5, 3]]))
    assert tp.cols["arc"].tolist() == [0, 3, 2, 2]
    call("cam.post", toolpath=tp, controller="grbl", path="round.nc")
    back = call("cam.read", path="round.nc")
    assert back.data["cut_length_mm"] == pytest.approx(expected)
    large = read(ws, "G0 X1\nG3 X0 Y1 R-1 F120")
    assert large.data["cut_length_mm"] == pytest.approx(1.5 * math.pi)


def test_repost_spindle_modes(ws):
    tp = read(ws, "G21 G90\nT3 S6000 M4\nG0 Z4\nG1 Z0 F60\nM5\nG0 Z5\nM30").models["out"]
    call("cam.post", toolpath=tp, controller="linuxcnc", path="check.ngc")
    p = (ws.root / "check.ngc").read_text()
    assert "T3" in p and "S6000 M4" in p and "M5" in p
    assert call("cam.read", path="check.ngc").models["out"].cols["spindle"].tolist() == [-1, -1, 0]


def test_preview_is_visible_after_post(ws):
    path = call("cam.face", model="fixture:cube", tool="tool:endmill_6", stepover_mm=3, depth_mm=1).models["out"]
    e = envelope("cam.post", toolpath=path, controller="grbl", path="preview.nc")
    assert any(w["code"] == "W_ESTIMATE" for w in e["warn"])
    program = (ws.root / "preview.nc").read_text()
    assert "PREVIEW" in program and " M3" not in program
    assert call("cam.read", path="preview.nc").models["out"].header["preview"]


@pytest.mark.parametrize(
    "block",
    [
        "G81 X1 Y2 Z-1 R3",
        "G1 X1",
        "G1 X2 X4 F600",
        "G2 X3 Y5 F100",
        "G3 X6 R1 F100",
        "G1 X0 F-1",
        "G1 X3 E4 F20",
        "G18",
        "G92 X5",
        "G90 G91",
        "G93",
        "G1 X?",
        "G1 X1 F2\nM2\nG1 X2",
    ],
)
def test_unsupported(ws, block):
    with pytest.raises(CadError) as err:
        read(ws, "G21\n" + block)
    assert err.value.code == "E_GCODE_PARSE" and "line" in err.value.msg


def test_protect_output(ws):
    existing = ws.root / "keep.nc"
    existing.write_text("unchanged")
    aux = read(ws, "M8\nG1 X3 F100").models["out"]
    multi = read(ws, "T1 G0 X1\nT2 G0 X2").models["out"]
    fdm = fixture_model("gcode_box")[0]
    for tp in [aux, multi, fdm]:
        with pytest.raises(CadError) as err:
            call("cam.post", toolpath=tp, controller="grbl", path="keep.nc")
        assert err.value.code in {"E_PARAM_CONFLICT", "E_KERNEL_MISMATCH"}
        assert existing.read_text() == "unchanged"
    for path in ["../bad.nc", "bad.cmd"]:
        with pytest.raises(CadError):
            call("cam.post", toolpath="fixture:cnc_square", controller="grbl", path=path)
        assert not (ws.root / path).exists()
