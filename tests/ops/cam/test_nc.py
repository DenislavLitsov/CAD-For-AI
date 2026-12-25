"""Motion semantics and postprocessor checks for local preview files."""

import math
import re

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.examples import prepare_inputs
from cad_for_ai.lib.meshops.pattern import matrix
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


def blocks(text):
    """(G code, start, end, arc centre or None) of every move in a posted file, read without the toolkit."""
    at, moves = np.zeros(3), []
    for row in re.sub(r"\(.*?\)", "", text).splitlines():
        words = {k: float(v) for k, v in re.findall(r"([GXYZIJ])(-?[\d.]+)", row)}
        if not words.keys() & set("XYZ"):
            continue
        to = np.array([words.get(k, at[i]) for i, k in enumerate("XYZ")])
        code = int(words["G"])
        moves.append((code, at, to, at[:2] + [words["I"], words["J"]] if code > 1 else None))
        at = to
    return moves


def along(code, start, end, centre):
    """Points on a move, in the direction of travel."""
    t = np.linspace(0, 1, 13)[:, None]
    points = (1 - t) * start + t * end
    if centre is not None:
        a0, a1 = (math.atan2(*(p[:2] - centre)[::-1]) for p in (start, end))
        turn = 1 if code == 3 else -1
        a = a0 + turn * t * ((turn * (a1 - a0) - 1e-9) % math.tau + 1e-9)  # back at the start is a full circle
        r = np.linalg.norm(start[:2] - centre)
        points[:, :2] = centre + r * np.hstack([np.cos(a), np.sin(a)])
    return points


BORE = "G0 Z5\nG0 X25 Y0\nG1 Z-1 F120\nG2 X25 Y0 I-5 J0 F600\nG0 Z5"  # round (20, 0), radius 5, clockwise
BEND = "G0 Z5\nG0 X30 Y0\nG1 Z-1 F120\nG3 X20 Y10 I-10 J0 F600\nG0 Z5"  # a quarter round (20, 0), radius 10


@pytest.mark.parametrize(
    ("program", "move", "arc", "box"),
    [
        (BORE, {"rotate_deg": [0, 0, 90]}, (2, (0, 25), (0, 25), (0, 20)), ((-5, 0), (5, 25))),
        (BORE, {"rotate_deg": [0, 0, 180]}, (2, (-25, 0), (-25, 0), (-20, 0)), ((-25, -5), (0, 5))),
        (BORE, {"mirror": "x"}, (3, (-25, 0), (-25, 0), (-20, 0)), ((-25, -5), (0, 5))),
        (BORE, {"mirror": "y"}, (3, (25, 0), (25, 0), (20, 0)), ((0, -5), (25, 5))),
        (BEND, {"rotate_deg": [0, 0, 90]}, (3, (0, 30), (-10, 20), (0, 20)), ((-10, 0), (0, 30))),
        (BEND, {"mirror": "x"}, (2, (-30, 0), (-20, 10), (-20, 0)), ((-30, 0), (0, 10))),
        (BEND, {"mirror": "y"}, (2, (30, 0), (20, -10), (20, 0)), ((0, -10), (30, 0))),
    ],
)
def test_arcs_turn_and_flip_with_the_path(ws, program, move, arc, box):
    """By hand: a hole milled round (20, 0) lies round (0, 20) after a quarter turn. A mirror also swaps G2 and G3. The
    box of the reply counts what the arcs reach, not only their ends."""
    path = read(ws, "G21 G17 G90 G94\nS8000 M3\n" + program).models["out"]
    moved = call("model.transform", model=path, **move)
    assert np.array([moved.data["bbox_min_mm"][:2], moved.data["bbox_max_mm"][:2]]) == pytest.approx(np.array(box))
    call("cam.post", toolpath=moved.models["out"], controller="linuxcnc", path="moved.nc")
    ((code, start, end, centre),) = [m for m in blocks((ws.root / "moved.nc").read_text()) if m[0] > 1]
    got = [code, *start[:2], *end[:2], *centre]
    assert got == pytest.approx([arc[0], *arc[1], *arc[2], *arc[3]], abs=1e-6)


@pytest.mark.parametrize("controller", ["grbl", "linuxcnc", "fanuc"])
@pytest.mark.parametrize(
    "move",
    [{"rotate_deg": [0, 0, 37]}, {"mirror": "y"}, {"mirror": "x", "axis": "+z", "angle_deg": -110}],
    ids=["turned", "mirrored", "both"],
)
def test_the_posted_file_of_a_moved_path_is_the_moved_file(ws, controller, move):
    """Lines, short and long arcs both ways round, a helix and a full circle: every point along the program of the moved
    path is the moved point of the first program, in the same order."""
    program = (
        "G21 G90\nT2 S9000 M4\nG0 Z4\nG0 X12 Y3\nG1 Z0 F120\nG1 X20 Y5 F600\nG3 X24 Y9 I0 J4\nG2 X30 Y3 I6 J0\n"
        "G3 X26 Y-1 I-2 J-2 Z-2\nG2 X26 Y-1 I3 J1\nG1 X12 Y3\nG0 Z4\nM5"
    )
    path = read(ws, program).models["out"]
    moved = call("model.transform", model=path, **move).models["out"]
    for toolpath, name in ((path, "first.nc"), (moved, "moved.nc")):
        call("cam.post", toolpath=toolpath, controller=controller, path=name)
    m4 = matrix(**{**move, "axis": (0, 0, 1) if "axis" in move else None})
    first, second = (blocks((ws.root / name).read_text()) for name in ("first.nc", "moved.nc"))
    assert len(first) == len(second) == 10
    for a, b in zip(first, second):
        assert along(*b) == pytest.approx(along(*a) @ m4[:3, :3].T, abs=1e-5)
    for column in ("spindle", "spindle_rpm", "tool", "feed_mm_s", "kind", "feature", "run"):
        assert moved.cols[column].tolist() == path.cols[column].tolist()


def test_a_mirrored_milling_path_says_that_it_cuts_the_other_way(ws):
    """The spindle keeps its sense, so climb milling becomes conventional milling: a note behind the summary, no warning.
    A turned path and a mirrored drilling path have nothing to say."""
    mill = call("cam.contour", model="fixture:cube", tool="tool:endmill_6", depth_mm=2).models["out"]
    drill = call("cam.drill", model="fixture:drill_plate", holes="faces(type=cyl)", tool="tool:drill_5").models["out"]
    note = "; mirrored: climb milling is conventional milling now, and the other way round"
    env = envelope("model.transform", model=mill, mirror="x")
    assert env["summary"].endswith(note) and not env.get("warn")
    for path, move in ((mill, {"rotate_deg": [0, 0, 90]}), (drill, {"mirror": "x"})):
        assert note not in envelope("model.transform", model=path, **move)["summary"]


def test_a_path_moved_off_the_origin_cannot_be_posted(ws):
    """A program starts at the work origin. The answer names the start of the moved path. The height for transfers is moved
    as well. The circle round (20, 0) lies round (30, 0) then, and nowhere beside it."""
    round_ = read(ws, "G21 G90\n" + BORE).models["out"]
    box = call("model.transform", model=round_, translate_mm=[10, 0, 0]).data
    assert box["bbox_min_mm"] + box["bbox_max_mm"] == pytest.approx([10, -5, -1, 35, 5, 5])
    path = call("cam.face", model="fixture:cube", tool="tool:endmill_6", stepover_mm=3, depth_mm=1).models["out"]
    moved = call("model.transform", model=path, translate_mm=[10, 0, -4]).models["out"]
    assert moved.header["safe_z_mm"] == path.header["safe_z_mm"] - 4 == moved.bbox()[1][2]
    with pytest.raises(CadError) as err:
        call("cam.post", toolpath=moved, controller="grbl", path="off.nc")
    assert err.value.code == "E_MODEL_INVALID"
    assert err.value.msg == "the path starts at (10, 0, -4), not at the work origin"
    assert not (ws.root / "off.nc").exists()


@pytest.mark.parametrize(
    ("move", "at"),
    [
        ({"mirror": "x", "about_mm": [30, 0, 0]}, (60, 0, 0)),
        ({"rotate_deg": [0, 0, 180], "about_mm": [30.123456, 7.77, 0]}, (60.246912, 15.54, 0)),
        ({"rotate_deg": [0, 0, 90], "about_mm": [30, 10, 0]}, (40, -20, 0)),
        ({"mirror": "y", "rotate_deg": [0, 0, 90], "translate_mm": [5, 6.25, -4]}, (5, 6.25, -4)),
        ({"translate_mm": [5, 0, 0]}, (5, 0, 0)),
    ],
    ids=["mirrored beside", "half turn beside", "turned beside", "mirrored, turned and moved", "moved"],
)
def test_the_advice_for_a_path_off_the_origin_gives_the_wanted_cuts(ws, move, at):
    """The refusal says: leave out translate_mm and about_mm and set the work origin of the machine at the place where the
    refused path starts. By hand: x becomes 60 - x in a mirror about x = 30. The file made this way, run from that origin,
    cuts at the moved points of the first program."""
    path = read(ws, "G21 G90\nG0 Z5\nG0 X10 Y5\nG1 Z-1 F120\nG1 X40 Y5 F600\nG3 X50 Y15 I0 J10\nG0 Z5").models["out"]
    refused = call("model.transform", model=path, **move).models["out"]
    with pytest.raises(CadError) as err:
        call("cam.post", toolpath=refused, controller="grbl", path="off.nc")
    place = ", ".join(map(str, at))
    assert err.value.msg == f"the path starts at ({place}), not at the work origin"
    assert err.value.fix == (
        f"leave out the shift (translate_mm, about_mm) and set the work origin of the machine at ({place}) instead, or "
        "move the part before making the path"
    )
    unshifted = {k: v for k, v in move.items() if k not in ("translate_mm", "about_mm")}
    advised = call("model.transform", model=path, **unshifted).models["out"]
    for toolpath, name in ((path, "first.nc"), (advised, "advised.nc")):
        call("cam.post", toolpath=toolpath, controller="grbl", path=name)
    first, second = (blocks((ws.root / name).read_text()) for name in ("first.nc", "advised.nc"))
    m4 = matrix(**move)
    assert len(first) == len(second) == 6
    for a, b in zip(first, second):
        assert along(*b) + at == pytest.approx(along(*a) @ m4[:3, :3].T + m4[:3, 3], abs=1e-6)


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
