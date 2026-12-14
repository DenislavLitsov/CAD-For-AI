"""Offline replays of the R-slice regression cases (tests/regression/cases/R-slice-*.json) and of the live behaviour
they stand for, with their recorded fixtures: tools.orca runs the stand-in slicer (tests/data/slicers/fake_slicer.py)
writing the recorded output, and the other packages' ops (gcode.read, gcode.fill, gcode.compare) are stubbed with
what the recorded files say. The case files hold only cases that run without a slicer (core issue impl-slice/CS-1:
a case cannot point tools.<name> at a recording); the live runs are in test_live.py (marker slicer).
"""

from __future__ import annotations

import itertools
import json
import math
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.resources import load_json
from cad_for_ai.core.result import Check, Result
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.toolpath import COLUMNS, FDM_COLUMNS, FEATURES, ToolpathModel
from cad_for_ai.lib.slicers.quirks import version_from_header
from cad_for_ai.testing import call, envelope, stub_op
from cad_for_ai.testing.contract import load_cases, run_case

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "slicers"
CASES = {case["id"]: case for _, case in load_cases(ROOT / "regression" / "cases", strict=False)}
FILAMENT_MM2 = math.pi * 0.875**2  # 1.75 mm filament (the recorded files' filament_diameter)


def _case(cid: str) -> dict[str, Any]:
    return dict(CASES[cid])


def _replay(case: dict[str, Any], ws: Any) -> None:
    outcome = run_case(case, workspace=Path(ws.root))
    assert outcome.status == "pass", outcome.failures


def _walls(x0: float, y0: float, x1: float, y1: float, height: float) -> ToolpathModel:
    """Outer-wall loops 0.21 mm (half the generic 0.42 mm outer line) inside a footprint, one per 0.2 mm layer."""
    rows: dict[str, list[float]] = {c: [] for c in (*COLUMNS, *FDM_COLUMNS)}
    a0, b0, a1, b1 = x0 + 0.21, y0 + 0.21, x1 - 0.21, y1 - 0.21
    for layer in range(round(height / 0.2)):
        z = 0.2 * (layer + 1)
        corners = [(a0, b0), (a1, b0), (a1, b1), (a0, b1), (a0, b0)]
        for (p, q), (r, s) in itertools.pairwise(corners):
            for key, value in (
                ("layer", layer), ("x0_mm", p), ("y0_mm", q), ("x1_mm", r), ("y1_mm", s), ("z0_mm", z),
                ("z1_mm", z), ("feature", FEATURES.index("outer_wall")), ("run", layer), ("object", 0),
                ("feed_mm_s", 40.0), ("kind", 1), ("e_mm3", 0.02 * math.hypot(r - p, s - q)), ("width_mm", 0.42),
                ("height_mm", 0.2),
            ):  # fmt: skip
                rows[key].append(value)
    return ToolpathModel(cols={k: np.asarray(v) for k, v in rows.items()}, header={"process": "fdm"})


def _reader(tp: ToolpathModel, layers: int) -> Callable[..., Result]:
    def read(**params: Any) -> Result:
        return Result(data={"layers": layers}, models={"out": tp})

    return read


def _layer_e(path: Path, feature: str | None = None) -> dict[float, float]:
    """Filament length (mm, relative E) extruded per layer z, of one ;TYPE: feature or of all: the recorded G-code
    says M83 (relative extrusion) and ;Z: per layer."""
    out: dict[float, float] = {}
    z, kind = 0.0, ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith(";Z:"):
            z = float(line[3:])
        elif line.startswith(";TYPE:"):
            kind = line[6:]
        elif line.startswith("G1 ") and (feature is None or kind == feature):
            m = re.search(r"E(-?[\d.]+)", line.split(";")[0])
            if m and float(m.group(1)) > 0 and ("X" in line or "Y" in line):
                out[z] = out.get(z, 0.0) + float(m.group(1))
    return out


def _comb() -> MeshModel:
    """The recorded comb (tests/data/slicers/README.md): 30 x 14 x 1.2 base, three 3 x 10 x 6 ribs."""
    base = m3d.Manifold.cube((30, 14, 1.2))
    ribs = [m3d.Manifold.cube((3, 10, 6)).translate((3 + 10 * k, 2, 0)) for k in range(3)]
    return MeshModel.from_manifold(m3d.Manifold.batch_boolean([base, *ribs], m3d.OpType.Add), feature="comb")


def _comb_fill(path: Path) -> Callable[..., dict[str, Any]]:
    """A gcode.fill stub that measures the recorded comb G-code as gcode.fill does: per layer, the extruded volume
    (filament length x pi 0.875^2) over the section volume (section area x 0.2 mm: 30 x 14 = 420 mm2 up to the
    base's top at 1.2 mm, three 3 x 10 ribs = 90 mm2 above). No layer prints sparse infill or bridges, so every
    layer is judged; rows are the layers under min_ratio."""
    per_layer = _layer_e(path)

    def fill(**params: Any) -> dict[str, Any]:
        rows = []
        for z, length in sorted(per_layer.items()):
            expected = (420.0 if z <= 1.2 + 1e-9 else 90.0) * 0.2
            ratio = length * FILAMENT_MM2 / expected
            if ratio < float(params["min_ratio"]):
                rows.append([z, length * FILAMENT_MM2, expected, ratio, None])
        cols = ["z_mm", "extruded_mm3", "expected_mm3", "ratio", "reason"]
        low = min((r[3] for r in rows), default=None)
        return {"layers_compared": len(per_layer), "min_ratio": low, "low_layers": {"cols": cols, "rows": rows}}

    return fill


COMB_WALLS = _walls(95, 103, 125, 117, 6)  # the comb's footprint centred at (110, 110), as recorded


def test_every_quirk_has_its_case() -> None:
    """Every quirk of data/quirks/orca-2.4.json names a regression case; the R-slice ones exist as case files."""
    data = load_json("quirks", "orca-2.4")
    for quirk in data["quirks"]:
        if quirk["case"].startswith("R-slice-"):
            assert quirk["case"] in CASES, quirk["id"]
    for n in range(1, 8):
        assert f"R-slice-{n:04d}" in CASES


def test_case_files_run_without_a_slicer() -> None:
    """The R-slice cases run no slicer (CS-1): none uses slice.run or slice.detect, which would start an installed
    slicer in the default suite (live runs carry the slicer marker in test_live.py)."""
    ops = {cid: case["op"] for cid, case in CASES.items() if cid.startswith("R-slice-")}
    assert not [cid for cid, name in ops.items() if name in ("slice.run", "slice.detect")]


def test_r_slice_0001_version_from_recorded_probe_header(fake_slicer: Callable[..., Path]) -> None:
    """R-slice-0001 (gui_silent): the stand-in slicer prints nothing for --help and writes the recorded OrcaSlicer
    2.4.2 G-code for the probe; slice.detect reports 2.4.2, the version the case reads from the same header."""
    fake_slicer(probe_gcode=str(DATA / "orca242_cube10.gcode"))
    row = call("slice.detect", slicer="orca").data["slicers"]["rows"][0]
    assert row[2] == "2.4.2"
    assert "slicer_version == '2.4.2'" in _case("R-slice-0001")["assert"]
    assert version_from_header((DATA / "orca242_cube10.gcode").read_bytes()[:2000]) == ("OrcaSlicer", "2.4.2")


def test_r_slice_0002_exit_minus_24(fake_slicer: Callable[..., Path]) -> None:
    """R-slice-0002 replayed: a run that exits with the recorded code 4294967272 (-24) and log line fails with
    E_TOOL_FAILED and the fix 'let slice.run write the 3MF'."""
    record = json.loads((DATA / "orca242_minus24.json").read_text(encoding="utf-8"))
    assert record["returncode"] == 4294967272 and record["outputs"] == []
    fake_slicer(exit=-24, no_output=True, log=record["log"], probe_ok=True)
    with stub_op("gcode.read", fn=_reader(_walls(105, 105, 115, 115, 10), 50)), pytest.raises(CadError) as info:
        call("slice.run", model="fixture:cube", compare_to="none")
    assert info.value.code == "E_TOOL_FAILED" and info.value.fix == "let slice.run write the 3MF"
    assert "File Version 2.5.0.0 not supported" in info.value.msg


def test_r_slice_0002_fix_and_settings(fake_slicer: Callable[..., Path], tmp_path: Path) -> None:
    """R-slice-0002's fix with a stand-in that refuses a tagless project like OrcaSlicer 2.4.2 (check_tag): slicing
    the cube read from the recorded tagless 3MF, and fixture:cube, through slice.run writes projects that carry the
    tag and Metadata/project_settings.config, so both slice: 10 mm / 0.2 mm = 50 layers."""
    fake_slicer(check_tag=True, record=str(tmp_path / "rec"))
    cube = _walls(105, 105, 115, 115, 10)
    with stub_op("gcode.read", fn=_reader(cube, 50)), stub_op("gcode.fill"):
        tagless = call("slice.run", model=(DATA / "orca_no_version_tag.3mf").as_posix(), compare_to="none")
        plain = call("slice.run", model="fixture:cube", compare_to="none")
    for res in (tagless, plain):
        assert res.data["layers"] == 50 and res.data["slicer_version"] == "2.4.2"
    from cad_for_ai.lib.slicers.project3mf import read_project_3mf

    projects = sorted((tmp_path / "rec").glob("run*-project.3mf"))
    assert len(projects) == 2
    for path in projects:
        info = read_project_3mf(path)
        assert info.tags["OrcaSlicer"] == "2.4.2" and info.project_settings


def test_r_slice_0003_dropout_caught_by_the_fill_guard(fake_slicer: Callable[..., Path]) -> None:
    """R-slice-0003, fill-guard half, with gcode.fill measuring the recorded files: the good comb slice passes (its
    ribs read 0.9535 of their 90 mm2 x 0.2 mm section, above the prediction 0.98 x (1 - 0.1125 x 78/90) = 0.8845:
    bead edges lose width along the 78 mm outline), and the dropout, whose layers z 3.0 and 3.2 lost their internal
    solid infill (0.590 of the section), raises E_SLICE_FILL_GUARD naming both: the ribs are 3 mm wide (no
    narrow-region reason) and no section changes near z 3 (no shell reason)."""
    comb = _comb()
    fake_slicer(gcode=str(DATA / "orca242_comb.gcode"))
    with (
        stub_op("gcode.read", fn=_reader(COMB_WALLS, 30)),
        stub_op("gcode.fill", fn=_comb_fill(DATA / "orca242_comb.gcode")),
    ):
        good = call("slice.run", model=comb, compare_to="none")
    assert good.data["layers"] == 30
    fake_slicer(gcode=str(DATA / "orca242_comb_dropout.gcode"))
    dropout = DATA / "orca242_comb_dropout.gcode"
    with (
        stub_op("gcode.read", fn=_reader(COMB_WALLS, 30)),
        stub_op("gcode.fill", fn=_comb_fill(dropout)),
        pytest.raises(CadError) as info,
    ):
        call("slice.run", model=comb, compare_to="none")
    assert info.value.code == "E_SLICE_FILL_GUARD" and info.value.msg.startswith("2 layer(s)")
    assert "z 3 mm 0.590 of 0.90" in info.value.msg and "z 3.2 mm 0.590 of 0.90" in info.value.msg


def test_r_slice_0003_dropout_caught_by_the_comparison(fake_slicer: Callable[..., Path]) -> None:
    """R-slice-0003 replayed, comparison half: the good comb slice first, then the dropout with gcode.fill seeing
    nothing (as if the guard missed it): the comparison with the last slice (gcode.compare stubbed with the 2
    layers whose internal solid infill shrank between the recorded files) fails slice.run and says so."""
    good = _layer_e(DATA / "orca242_comb.gcode", "Internal solid infill")
    bad = _layer_e(DATA / "orca242_comb_dropout.gcode", "Internal solid infill")
    short = sum(1 for z in good if bad.get(z, 0.0) < good[z] - 1e-9)
    assert short == 2
    check = Check("gcode.solid_fill_short_layers", short, 0, "<=")
    no_low = {"layers_compared": 30, "min_ratio": 1.0, "low_layers": {"cols": [], "rows": []}}
    comb = _comb()
    with (
        stub_op("gcode.fill", returns=no_low),
        stub_op("gcode.compare", returns={"solid_fill_short_layers": short, "travel_delta_m": 0.0}, checks=[check]),
    ):
        fake_slicer(gcode=str(DATA / "orca242_comb.gcode"))
        with stub_op("gcode.read", fn=_reader(COMB_WALLS, 30)):
            first = envelope("slice.run", model=comb)
        fake_slicer(gcode=str(DATA / "orca242_comb_dropout.gcode"))
        moved = _walls(95.01, 103, 125.01, 117, 6)  # a different toolpath version
        with stub_op("gcode.read", fn=_reader(moved, 30)):
            second = envelope("slice.run", model=comb)
    assert first.get("verdict") is None and second["verdict"] == "fail"
    assert "2 layers short of solid fill" in second["summary"]


def test_r_slice_0006_rotation_kept(fake_slicer: Callable[..., Path], tmp_path: Path) -> None:
    """R-slice-0006: slicing the recorded 3MF of the bar turned 30 deg passes --orient 0 --arrange 0, keeps
    rotation_deg 0 and reads the walls where they belong (placement offset 0 within 0.1 mm) inside the placed
    footprint (110 +- 19.82, 110 +- 14.33)."""
    fake_slicer(record=str(tmp_path / "rec"))
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    hx, hy = (40 * c + 10 * s) / 2, (40 * s + 10 * c) / 2
    with (
        stub_op("gcode.read", fn=_reader(_walls(110 - hx, 110 - hy, 110 + hx, 110 + hy, 6), 30)),
        stub_op("gcode.fill"),
    ):
        res = call("slice.run", model=(DATA / "orca_bar30.3mf").as_posix(), compare_to="none")
    assert res.data["rotation_deg"] == 0.0
    assert max(abs(v) for v in res.data["placement_offset_mm"]) < 0.1
    argv = json.loads((tmp_path / "rec" / "argv1.json").read_text(encoding="utf-8"))
    assert argv[argv.index("--orient") + 1] == "0" and argv[argv.index("--arrange") + 1] == "0"


@pytest.mark.parametrize("cid", ["R-slice-0004", "R-slice-0005", "R-slice-0007"])
def test_offline_cases(cid: str, ws: Any) -> None:
    """The slice.config cases need no slicer: they run as the generic runner runs them."""
    _replay(_case(cid), ws)
