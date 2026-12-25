"""Acceptance tests of slice.run (section 8.12) without a slicer: tools.orca runs tests/data/slicers/fake_slicer.py
(through the core's run_tool, as the real program would), and gcode.read, gcode.fill, gcode.compare, print.arrange
and print.zones are stubbed. Placement: the generic printer's printable area is 0..220 x 0..220, so a model's
footprint centre lands at (110, 110) unless at_mm says otherwise."""

from __future__ import annotations

import itertools
import json
import math
import re
import sys
import time
from pathlib import Path
from typing import Any

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.result import Check, Result
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.toolpath import COLUMNS, FDM_COLUMNS, FEATURES, ToolpathModel
from cad_for_ai.lib.slicers.project3mf import read_project_3mf
from cad_for_ai.testing import approx, call, envelope, fixture_model, stub_op

DATA = Path(__file__).resolve().parents[2] / "data" / "slicers"
FAKE = DATA / "fake_slicer.py"


@pytest.fixture
def fake(ws: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """tools.orca of the test workspace runs the fake slicer; returns a function setting its scenario."""
    root = Path(ws.root)
    root.mkdir(parents=True, exist_ok=True)
    conf = {"exe": Path(sys.executable).as_posix(), "args": [FAKE.as_posix()]}
    (root / "cadforai.json").write_text(json.dumps({"cadforai": 1, "tools": {"orca": conf}}), encoding="utf-8")

    def configure(**scenario: Any) -> Path:
        path = tmp_path / "scenario.json"
        path.write_text(json.dumps(scenario), encoding="utf-8")
        monkeypatch.setenv("FAKE_SLICER_SCENARIO", str(path))
        return path

    configure()
    return configure


def walls(x0: float, y0: float, x1: float, y1: float, height: float, *, shift: tuple[float, float] = (0, 0)) -> Any:
    """A toolpath of outer-wall loops 0.225 mm (half a 0.45 mm line) inside a box footprint, one per 0.2 mm layer."""
    rows: dict[str, list[float]] = {c: [] for c in (*COLUMNS, *FDM_COLUMNS)}
    a0, b0, a1, b1 = x0 + 0.225 + shift[0], y0 + 0.225 + shift[1], x1 - 0.225 + shift[0], y1 - 0.225 + shift[1]
    for layer in range(round(height / 0.2)):
        z = 0.2 * (layer + 1)
        corners = [(a0, b0), (a1, b0), (a1, b1), (a0, b1), (a0, b0)]
        for (p, q), (r, s) in itertools.pairwise(corners):
            for key, value in (
                ("layer", layer), ("x0_mm", p), ("y0_mm", q), ("x1_mm", r), ("y1_mm", s), ("z0_mm", z),
                ("z1_mm", z), ("feature", FEATURES.index("outer_wall")), ("run", layer), ("object", 0),
                ("feed_mm_s", 40.0), ("kind", 1), ("e_mm3", 0.02 * math.hypot(r - p, s - q)), ("width_mm", 0.45),
                ("height_mm", 0.2),
            ):  # fmt: skip
                rows[key].append(value)
    return ToolpathModel(cols={k: np.asarray(v) for k, v in rows.items()}, header={"process": "fdm"})


def reader(tp: Any, **data: Any) -> Any:
    """A gcode.read stub returning `tp` as models.out and `data` as its metrics."""

    def read(**params: Any) -> Result:
        return Result(data={"layers": data.get("layers", 50), **data}, models={"out": tp})

    return read


CUBE = walls(105, 105, 115, 115, 10)  # fixture:cube (10 mm) at the plate centre


def no_low(**params: Any) -> dict[str, Any]:
    return {"layers_compared": 50, "min_ratio": 1.0, "low_layers": {"cols": [], "rows": []}}


def test_argv_and_project(fake: Any, ws: Any, tmp_path: Path) -> None:
    """argv is an argument list with an isolated datadir and --orient 0 --arrange 0; the project 3MF kept in files
    carries the probed version tag (the fake's 2.4.2) and the cube placed at 105..115 mm (plate centre 110)."""
    fake(record=str(tmp_path / "rec"))
    with stub_op("gcode.read", fn=reader(CUBE)), stub_op("gcode.fill", fn=no_low), stub_op("gcode.compare"):
        res = call("slice.run", model="fixture:cube")
    argv = json.loads((tmp_path / "rec" / "argv1.json").read_text(encoding="utf-8"))  # argv0 is the probe
    assert argv[:2] == ["--datadir", "_datadir"] and argv[-1] == "project.3mf"
    assert argv[argv.index("--orient") + 1] == "0" and argv[argv.index("--arrange") + 1] == "0"
    project = read_project_3mf(Path(ws.root) / res.files["project_3mf"])
    assert project.tags["OrcaSlicer"] == "2.4.2"
    assert project.objects[0]["parts"][0]["bounds_mm"] == [[105.0, 105.0, 0.0], [115.0, 115.0, 10.0]]
    assert res.data["slicer_version"] == "2.4.2" and res.data["rotation_deg"] == 0.0
    assert dict(res.models)["toolpath"] == "cube-toolpath@v1"  # dict() gives the stored refs


def test_plate_rechecks_before_slicing(fake: Any, tmp_path: Path) -> None:
    record = tmp_path / "rec"
    fake(record=str(record))
    models = {"left": "fixture:cube", "right": "fixture:cube"}
    for x, options, code in [
        (35, {"rotate_deg": 90}, "E_PARAM_CONFLICT"),
        (35, {"at_mm": [70, 80]}, "E_PARAM_CONFLICT"),
        (35, {"zones": "auto"}, "E_PARAM_CONFLICT"),
        (35, {"overrides": {"brim_type": "outer_only", "brim_width": 3}}, "E_PARAM_RANGE"),
        (30, {}, "E_PARAM_RANGE"),
        (29, {}, "E_PARAM_RANGE"),
    ]:
        plate = call(
            "print.plate", models=models, placements={"left": {"at_mm": [20, 20]}, "right": {"at_mm": [x, 20]}}
        )
        result = envelope("slice.run", model=plate.models["out"], **options)
        assert not result["ok"] and result["error"]["code"] == code, result
    assembly = call("asm.create", parts=models)
    refused = envelope("slice.run", model=assembly.models["out"])
    assert refused["error"]["code"] == "E_KERNEL_MISMATCH"
    assert not (record / "argv1.json").exists()


def test_recorded_output_collected(fake: Any, ws: Any) -> None:
    """The recorded OrcaSlicer slice of the 10 mm cube, collected without a slicer: time 361 s from its header,
    filament 0.53 cm3 = 530 mm3 (gcode.read gives no volume here) and 530 x 1.24 / 1000 = 0.6572 g (pla); the
    kept G-code is the recorded file byte for byte; registration offset (0, 0)."""
    fake(gcode=str(DATA / "orca242_cube10.gcode"))
    with stub_op("gcode.read", fn=reader(CUBE)), stub_op("gcode.fill", fn=no_low), stub_op("gcode.compare"):
        res = call("slice.run", model="fixture:cube")
    d = res.data
    assert d["time_s"] == 361 and d["layers"] == 50
    assert d["filament_mm3"] == approx(530.0) and d["filament_g"] == approx(0.6572)
    assert d["placement_offset_mm"] == approx([0.0, 0.0], abs=1e-9)
    kept = Path(ws.root) / res.files["gcode"]
    assert kept.read_bytes() == (DATA / "orca242_cube10.gcode").read_bytes()
    assert res.files["log"].startswith(".cadforai/logs/")
    assert d["effective_flow_ratio"] == 1.0 and len(d["config_hash"]) == 16


def test_second_slice_compares_with_first(fake: Any) -> None:
    """With gcode.compare stubbed: the first slice has nothing to compare with; the second compares the first
    slice's toolpath (a) with its own (b), its failing check fails slice.run and the key changes join the summary."""
    failing = Check("gcode.travel_delta_m", 50.2, 5.0, "<=", unit="m")
    with (
        stub_op("gcode.fill", fn=no_low),
        stub_op("gcode.compare", returns={"travel_delta_m": 50.2, "seams_moved": 14}, checks=[failing]) as calls,
    ):
        with stub_op("gcode.read", fn=reader(CUBE)):
            first = call("slice.run", model="fixture:cube")
        assert calls == [] and first.data["compared_to"] is None and first.verdict is None
        moved = walls(105, 105, 115, 115, 10, shift=(0.1, 0))  # another toolpath: a new version
        with stub_op("gcode.read", fn=reader(moved)):
            env = envelope("slice.run", model="fixture:cube")
    assert len(calls) == 1
    assert calls[0]["a"] == dict(first.models)["toolpath"] == "cube-toolpath@v1"
    assert calls[0]["b"] == "cube-toolpath@v2"
    assert env["verdict"] == "fail"
    assert "vs last: travel +50.2 m, 14 seams moved" in env["summary"]
    assert env["data"]["compared_to"].startswith("r:")
    assert env["checks"]["rows"][0][:2] == ["gcode.travel_delta_m", "fail"]


def test_compare_to_none_skips(fake: Any) -> None:
    """compare_to="none" never calls gcode.compare, even with an earlier slice in the index."""
    with (
        stub_op("gcode.read", fn=reader(CUBE)),
        stub_op("gcode.fill", fn=no_low),
        stub_op("gcode.compare", returns={"travel_delta_m": 0.0}) as calls,
    ):
        call("slice.run", model="fixture:cube")
        res = call("slice.run", model="fixture:cube", compare_to="none")
    assert calls == [] and res.data["compared_to"] is None


def test_compare_to_a_result(fake: Any, tmp_path: Path) -> None:
    """compare_to=<result id> compares with that result's models.toolpath. An id the workspace does not hold is
    E_REF_NOT_FOUND on param compare_to before anything is sliced (the stand-in slicer records no run)."""
    with (
        stub_op("gcode.read", fn=reader(CUBE)),
        stub_op("gcode.fill", fn=no_low),
        stub_op("gcode.compare", returns={"travel_delta_m": 0.0}) as calls,
    ):
        rid = envelope("slice.run", model="fixture:cube", compare_to="none")["id"]
        res = call("slice.run", model="fixture:cube", compare_to=rid)
        fake(record=str(tmp_path / "rec"))
        with pytest.raises(CadError) as info:
            call("slice.run", model="fixture:cube", compare_to="r:deadbeef")
    assert calls[0]["a"] == f"{rid}.models.toolpath" and res.data["compared_to"] == rid
    assert info.value.code == "E_REF_NOT_FOUND" and info.value.param == "compare_to"
    assert not (tmp_path / "rec").exists()


PRISM_WALLS = walls(100, 100, 120, 120, 20)  # fixture:prism r 10 h 20 at the plate centre (bounds 100..120)
COLS = ["z_mm", "extruded_mm3", "expected_mm3", "ratio", "reason"]


def prism_fill(low: dict[float, float]) -> Any:
    """A gcode.fill stub for fixture:prism (100 layers of 0.2 mm, section 312.14 mm2): every judged layer reads 0.99
    (a correct solid layer: bead edges lose about 1 %), the layers of `low` their own ratio; rows are the layers
    under min_ratio, as gcode.fill lists them."""

    def fill(**params: Any) -> dict[str, Any]:
        assert params["min_ratio"] == approx(10.0)  # slice.run asks for every judged layer
        rows = []
        for k in range(100):
            z = round(0.2 * (k + 1), 6)
            ratio = low.get(z, 0.99)
            if ratio < params["min_ratio"]:
                rows.append([z, ratio * 62.43, 62.43, ratio, None])
        return {
            "layers_compared": 100,
            "min_ratio": min(r[3] for r in rows),
            "low_layers": {"cols": COLS, "rows": rows},
        }

    return fill


def test_fill_guard_first_layer_ignored(fake: Any) -> None:
    """A prism (no section change): gcode.fill reports the first layer at 0.9 of its section, under the prediction
    0.98 x (1 - 0.1125 x 0.2002) = 0.958 (section minus a quarter line width along the 62.8 mm outline); the guard
    accepts it (a first layer is a geometry reason) and counts it in fill_guard_low_layers."""
    with stub_op("gcode.read", fn=reader(PRISM_WALLS, layers=100)), stub_op("gcode.fill", fn=prism_fill({0.2: 0.9})):
        res = call("slice.run", model="fixture:prism", compare_to="none")
    assert res.data["fill_guard_low_layers"] == 1


def test_fill_guard_middle_layer_raises(fake: Any) -> None:
    """The same prism with its middle layer (z 10 mm) at 0.9: under its prediction 0.958 with no geometry reason,
    so E_SLICE_FILL_GUARD naming the layer, its prediction and the kept G-code; nothing is added to the slices
    index. A layer at 0.96 (above 0.958) is not low."""
    with (
        stub_op("gcode.read", fn=reader(PRISM_WALLS, layers=100)),
        stub_op("gcode.fill", fn=prism_fill({10.0: 0.9, 12.0: 0.96})),
        pytest.raises(CadError) as info,
    ):
        call("slice.run", model="fixture:prism", compare_to="none")
    assert info.value.code == "E_SLICE_FILL_GUARD" and "1 layer(s)" in info.value.msg
    assert "z 10 mm 0.900 of 0.977" in info.value.msg and "-plate.gcode" in info.value.msg


def test_two_models_arranged(fake: Any, ws: Any) -> None:
    """Two models are placed by print.arrange (stubbed: centres (60, 110) and (160, 110)) on one plate: two
    objects in the project 3MF and in the objects table; the union's walls pass the bounds check."""
    placed = {"cols": ["model", "plate", "x_mm", "y_mm", "rotation_deg"], "rows": []}
    placed["rows"] = [["fixture:cube", 1, 60.0, 110.0, 0.0], ["fixture:cube:size_mm=20", 1, 160.0, 110.0, 0.0]]
    tp = walls(55, 100, 170, 120, 20)
    with (
        stub_op("print.arrange", returns={"plates": 1, "placed": placed, "utilisation_ratio": 0.01}) as arranged,
        stub_op("gcode.read", fn=reader(tp, layers=100)),
        stub_op("gcode.fill", fn=no_low),
    ):
        res = call("slice.run", model=["fixture:cube", "fixture:cube:size_mm=20"], compare_to="none")
    assert arranged[0]["models"] == ["fixture:cube", "fixture:cube:size_mm=20"]
    project = read_project_3mf(Path(ws.root) / res.files["project_3mf"])
    assert len(project.objects) == 2
    assert project.objects[1]["parts"][0]["bounds_mm"] == [[150.0, 100.0, 0.0], [170.0, 120.0, 20.0]]
    assert [row[1:3] for row in res.data["objects"]["rows"]] == [[60.0, 110.0], [160.0, 110.0]]
    two_plates = {**placed, "rows": [placed["rows"][0], [*placed["rows"][1][:1], 2, 60.0, 110.0, 0.0]]}
    with stub_op("print.arrange", returns={"plates": 2, "placed": two_plates}), pytest.raises(CadError) as info:
        call("slice.run", model=["fixture:cube", "fixture:cube:size_mm=20"], compare_to="none")
    assert info.value.code == "E_PARAM_RANGE" and "2 plates" in info.value.msg


def test_zones_become_modifier_parts(fake: Any, ws: Any) -> None:
    """zones="intents": print.zones (stubbed) gives zone "neck" (a 4 x 4 x 12 box at the centre of the cube, which
    spans -5..5 in x and y) with load
    direction 90 deg; with rotate_deg 30 it becomes a modifier part of the cube, placed with it, solid with lines at
    90 + 30 = 120 deg."""
    zone = MeshModel.from_manifold(m3d.Manifold.cube((4, 4, 12)).translate((-2, -2, -1)), feature="neck")
    table = {"cols": ["name", "role", "direction_deg", "volume_mm3"], "rows": [["neck", "solid", 90.0, 192.0]]}
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    half = 5 * (c + s)  # the turned cube's footprint half width
    tp = walls(110 - half, 110 - half, 110 + half, 110 + half, 10)
    with (
        stub_op("print.zones", returns={"zones": table}, models={"zone_neck": zone}) as zcalls,
        stub_op("gcode.read", fn=reader(tp)),
        stub_op("gcode.fill", fn=no_low),
    ):
        res = call("slice.run", model="fixture:cube", zones="intents", rotate_deg=30, compare_to="none")
    assert zcalls[0]["source"] == "intents" and zcalls[0]["model"] == "fixture:cube"
    parts = read_project_3mf(Path(ws.root) / res.files["project_3mf"]).objects[0]["parts"]
    assert [(p["name"], p["subtype"]) for p in parts] == [("cube", "normal_part"), ("neck", "modifier_part")]
    assert parts[1]["settings"]["solid_infill_direction"] == "120"
    assert parts[1]["settings"]["sparse_infill_density"] == "100%"
    (x0, y0, z0), (x1, y1, z1) = parts[1]["bounds_mm"]
    assert ((x0 + x1) / 2, (y0 + y1) / 2, z0, z1) == approx((110.0, 110.0, -1.0, 11.0), abs=1e-6)
    assert res.data["rotation_deg"] == 30.0


def test_a_zone_with_a_model_in_front_is_for_that_model(fake: Any, ws: Any) -> None:
    """Two parts on a plate: a face named alone gets a zone on both, "lid::box.top" on the lid only. The face was looked up
    on the lid and its number then used on the other part too."""
    for name, x in (("lid", 20), ("base", 30), ("spare", 10)):
        ws.save(fixture_model("box", x_mm=x, y_mm=12, z_mm=4)[0], name, op="test", result=None)
    _, _, x, y, _ = call("print.arrange", models=["lid", "base"]).data["placed"]["rows"][0]
    table = {"cols": ["name", "role", "direction_deg", "volume_mm3"], "rows": []}
    with (
        stub_op("print.zones", returns={"zones": table}) as calls,
        stub_op("gcode.read", fn=reader(walls(x - 5, y - 5, x + 5, y + 5, 4))),
        stub_op("gcode.fill", fn=no_low),
    ):
        given = {"model": ["lid", "base"], "compare_to": "none"}
        call("slice.run", **given, zones=["lid::box.top", "box.bottom"])
        assert [(c["model"], c["tags"]) for c in calls] == [
            ("lid", ["box.top", "box.bottom"]),
            ("base", ["box.bottom"]),
        ]
        calls.clear()
        call("slice.run", **given, zones=["base@v1::box.top"])
        assert [(c["model"], c["tags"]) for c in calls] == [("base", ["box.top"])]
        with pytest.raises(CadError) as info:
            call("slice.run", **given, zones=["spare::box.top"])
    assert (info.value.code, info.value.param) == ("E_PARAM_CONFLICT", "zones") and "spare@v1" in info.value.msg


def test_support_blockers_follow_parent(fake: Any, ws: Any) -> None:
    zone = call("print.support_blocker", model="fixture:cube", region="cube.side[+x]").models["zone_1"]
    with stub_op("gcode.read", fn=reader(walls(115, 105, 125, 115, 10))), stub_op("gcode.fill", fn=no_low):
        result = call(
            "slice.run",
            model="fixture:cube",
            support_blockers=[zone],
            at_mm=[120, 110],
            rotate_deg=90,
            compare_to="none",
        )
    parts = read_project_3mf(Path(ws.root) / result.files["project_3mf"]).objects[0]["parts"]
    assert [p["subtype"] for p in parts] == ["normal_part", "support_blocker"]
    assert np.asarray(parts[1]["bounds_mm"]) == pytest.approx(np.array([[115, 114.5, 0], [125, 115.5, 10]]))
    for bad in (["fixture:cube"], [call("print.support_blocker", model="fixture:box", region="all").models["zone_1"]]):
        with pytest.raises(CadError) as exc:
            call("slice.run", model="fixture:cube", support_blockers=bad)
        assert exc.value.code == "E_PARAM_CONFLICT"


def test_toolpath_outside_model_is_suspect(fake: Any) -> None:
    """Walls 3 mm right of the placed cube reach 3 - 0.225 = 2.775 mm outside (> 1 mm): E_TOOL_SUSPECT; walls
    0.5 mm right are inside the margin and report placement_offset_mm (0.5, 0)."""
    with (
        stub_op("gcode.read", fn=reader(walls(105, 105, 115, 115, 10, shift=(3, 0)))),
        stub_op("gcode.fill"),
        pytest.raises(CadError) as info,
    ):
        call("slice.run", model="fixture:cube", compare_to="none")
    assert info.value.code == "E_TOOL_SUSPECT" and "mm outside the placed model" in info.value.msg
    with (
        stub_op("gcode.read", fn=reader(walls(105, 105, 115, 115, 10, shift=(0.5, 0)))),
        stub_op("gcode.fill", fn=no_low),
    ):
        res = call("slice.run", model="fixture:cube", compare_to="none")
    assert res.data["placement_offset_mm"] == approx([0.5, 0.0], abs=1e-9)


def test_exit_minus_24_decoded(fake: Any) -> None:
    """A slicer exiting -24 (4294967272 on Windows) is E_TOOL_FAILED with fix 'let slice.run write the 3MF'."""
    fake(exit=-24, no_output=True, log="Version Check: File Version 2.5.0.0 not supported by current cli version\n")
    with stub_op("gcode.read", fn=reader(CUBE)), pytest.raises(CadError) as info:
        call("slice.run", model="fixture:cube")
    assert info.value.code == "E_TOOL_FAILED" and info.value.fix == "let slice.run write the 3MF"


def test_runs_determinism(fake: Any, tmp_path: Path) -> None:
    """runs=2 with identical runs: deterministic, check slice.deterministic passes; runs whose G-code differs:
    deterministic false, the check fails the verdict (W_NONDETERMINISTIC warns)."""
    with stub_op("gcode.read", fn=reader(CUBE)), stub_op("gcode.fill", fn=no_low):
        same = envelope("slice.run", model="fixture:cube", runs=2, compare_to="none")
        fake(counter=str(tmp_path / "count.txt"))
        differ = envelope("slice.run", model="fixture:cube", runs=2, compare_to="none")
    assert same["data"]["deterministic"] is True and same["verdict"] == "pass"
    assert differ["data"]["deterministic"] is False and differ["verdict"] == "fail"
    assert "W_NONDETERMINISTIC" in [w["code"] for w in differ.get("warn") or []]


def test_model_too_big_and_conflicts(fake: Any) -> None:
    """A 300 x 40 bar fits 220 x 220 at no angle (at 45 deg it spans 340 / sqrt 2 = 240 mm): E_PARAM_RANGE on param
    model before any slicing. A 250 x 20 bar fits turned: at 34 deg it spans 250 cos 34 + 20 sin 34 = 218.4 by
    250 sin 34 + 20 cos 34 = 156.4 mm (at 33 deg 220.6 mm), so the retry is rotate_deg 34. The 10 mm cube at at_mm
    (0, 0) would hang off the plate: param at_mm with the plate centre (110, 110) as the retry. at_mm with a list of
    models is E_PARAM_CONFLICT."""
    with pytest.raises(CadError) as info:
        call("slice.run", model="fixture:box:x_mm=300,y_mm=40,z_mm=5")
    assert info.value.code == "E_PARAM_RANGE" and "printable area" in info.value.msg
    assert info.value.param == "model" and info.value.retry is None
    with pytest.raises(CadError) as info:
        call("slice.run", model="fixture:box:x_mm=250,y_mm=20,z_mm=5")
    assert info.value.param == "rotate_deg" and info.value.retry == {"rotate_deg": 34.0}
    with pytest.raises(CadError) as info:
        call("slice.run", model="fixture:cube", at_mm=[0, 0])
    assert info.value.param == "at_mm" and info.value.retry == {"at_mm": [110.0, 110.0]}
    with pytest.raises(CadError) as info:
        call("slice.run", model=["fixture:cube", "fixture:cube"], at_mm=[50, 50])
    assert info.value.code == "E_PARAM_CONFLICT"


def test_missing_slicer(ws: Any) -> None:
    """tools.orca.exe naming no program: E_TOOL_MISSING (exit 4) with the install fix."""
    root = Path(ws.root)
    root.mkdir(parents=True, exist_ok=True)
    conf = {"cadforai": 1, "tools": {"orca": {"exe": "cadforai-no-such-slicer"}}}
    (root / "cadforai.json").write_text(json.dumps(conf), encoding="utf-8")
    with pytest.raises(CadError) as info:
        call("slice.run", model="fixture:cube")
    assert info.value.code == "E_TOOL_MISSING" and "tools.orca.exe" in info.value.fix


def test_slices_index_entry(fake: Any, ws: Any) -> None:
    """The workspace index 'slices' keeps the last slice per (model, printer, material, slicer) with the keys
    report.card reads: model, toolpath, time."""
    with stub_op("gcode.read", fn=reader(CUBE)), stub_op("gcode.fill", fn=no_low):
        rid = envelope("slice.run", model="fixture:cube", compare_to="none")["id"]
    entries = json.loads((Path(ws.root) / ".cadforai" / "index" / "slices.json").read_text(encoding="utf-8"))
    entry = entries["fixture:cube|printer:fdm_generic_0.4|material:pla|orca"]
    assert entry["model"] == "fixture:cube" and entry["toolpath"].endswith("-toolpath@v1")
    assert entry["rid"] == rid and entry["time"] > 0 and entry["version"] == "2.4.2"


def test_a_slice_inside_a_check_is_not_the_last_slice(fake: Any, ws: Any) -> None:
    """A regression case slices again. The user's next slice is still compared with the user's own last one, and no
    toolpath appears in the project."""
    with stub_op("gcode.read", fn=reader(CUBE)), stub_op("gcode.fill", fn=no_low), stub_op("gcode.compare"):
        call("slice.run", model="fixture:cube", compare_to="none")
        last, names = ws.index("slices").items(), ws.names()
        case = {"id": "R-1", "op": "slice.run", "with": {"model": "fixture:cube"}, "assert": ["layers == 50"]}
        (Path(ws.root) / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": [case]}), "utf-8")
        assert call("check.regress").verdict == "pass"
    assert ws.index("slices").items() == last and ws.names() == names


def test_gcode_ops_get_the_plate_transform(fake: Any) -> None:
    """One model: gcode.read records the model -> plate transform (the cube, centred at the origin, moved to
    (110, 110): a translation by (110, 110, 0)), and gcode.fill and gcode.compare get the model in its own frame."""
    with (
        stub_op("gcode.read", fn=reader(CUBE)) as reads,
        stub_op("gcode.fill", fn=no_low) as fills,
        stub_op("gcode.compare", returns={"travel_delta_m": 0.0}) as compares,
    ):
        call("slice.run", model="fixture:cube")
        call("slice.run", model="fixture:cube")
    expected = [[1, 0, 0, 110], [0, 1, 0, 110], [0, 0, 1, 0], [0, 0, 0, 1]]
    assert np.allclose(reads[0]["plate_transform"], expected)
    assert reads[0]["path"].startswith(".cadforai/out/") and reads[0]["path"].endswith("-plate.gcode")
    assert fills[0]["model"] == "fixture:cube" and fills[0]["min_ratio"] == approx(10.0)
    assert compares[0]["model"] == "fixture:cube"


def test_turned_footprint_centred_on_at_mm(fake: Any, ws: Any) -> None:
    """An L (legs 20 mm, 4 mm thick) turned 45 deg at at_mm (100, 120): its turned footprint spans 20 sqrt 2 by
    24 / sqrt 2 mm (x -14.142 .. 14.142, y 0 .. 16.971 about the turn's origin) and its centre lands on (100, 120),
    as the objects table says. A right-angled prism with legs 120 (x) and 190 mm (y) turned 25 deg: its corners
    (120, 0) and (0, 190) go to (120 cos 25, 120 sin 25) and (-190 sin 25, 190 cos 25), so it spans
    120 cos 25 + 190 sin 25 = 189.1 mm in x and 190 cos 25 = 172.2 mm in y: centred on the plate it fits 220 x 220
    (turned about its unturned box centre it would hang 1.5 mm off the plate's front edge)."""
    pts = [(0, 0), (20, 0), (20, 4), (4, 4), (4, 20), (0, 20)]
    ell = MeshModel.from_manifold(m3d.Manifold.extrude(m3d.CrossSection([pts]), 5), feature="ell")
    hx, hy = 20 / math.sqrt(2), 12 / math.sqrt(2)
    with (
        stub_op("gcode.read", fn=reader(walls(100 - hx, 120 - hy, 100 + hx, 120 + hy, 5), layers=25)),
        stub_op("gcode.fill", fn=no_low),
    ):
        res = call("slice.run", model=ell, rotate_deg=45, at_mm=[100, 120], compare_to="none")
    assert res.data["objects"]["rows"][0][1:4] == [100.0, 120.0, 45.0]
    project = read_project_3mf(Path(ws.root) / res.files["project_3mf"])
    (x0, y0, z0), (x1, y1, _) = project.objects[0]["parts"][0]["bounds_mm"]
    assert ((x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0, z0) == approx((100, 120, 2 * hx, 2 * hy, 0), abs=1e-6)
    tri = MeshModel.from_manifold(
        m3d.Manifold.extrude(m3d.CrossSection([[(0, 0), (120, 0), (0, 190)]]), 4), feature="tri"
    )
    c, s = math.cos(math.radians(25)), math.sin(math.radians(25))
    w, h = 120 * c + 190 * s, 190 * c
    with (
        stub_op("gcode.read", fn=reader(walls(110 - w / 2, 110 - h / 2, 110 + w / 2, 110 + h / 2, 4), layers=20)),
        stub_op("gcode.fill", fn=no_low),
    ):
        res = call("slice.run", model=tri, rotate_deg=25, compare_to="none")
    assert res.data["objects"]["rows"][0][1:3] == [110.0, 110.0]


def test_not_an_fdm_printer_or_filament(fake: Any, tmp_path: Path) -> None:
    """A resin printer would crash the slicer and a metal has no filament temperatures: E_PARAM_RANGE on param
    printer (retry printer:fdm_generic_0.4) or material (retry material:pla) before the slicer runs."""
    fake(record=str(tmp_path / "rec"))
    with pytest.raises(CadError) as info:
        call("slice.run", model="fixture:cube", printer="printer:sla_generic_msla")
    assert info.value.code == "E_PARAM_RANGE" and info.value.retry == {"printer": "printer:fdm_generic_0.4"}
    with pytest.raises(CadError) as info:
        call("slice.run", model="fixture:cube", material="material:al6061")
    assert info.value.param == "material"
    assert not (tmp_path / "rec").exists()


def test_failed_run_keeps_its_inputs(fake: Any, ws: Any) -> None:
    """A slicer that exits -5 without G-code (after a good probe) fails with E_TOOL_FAILED, and the run's inputs
    (project 3MF, the three presets and the slicer's own log) are kept in one zip that the message names, since the
    run folder is temporary."""
    import zipfile

    fake(exit=-5, no_output=True, log="Slic3r::CLI::run 2652: load settings failed\n", probe_ok=True)
    with pytest.raises(CadError) as info:
        call("slice.run", model="fixture:cube", compare_to="none")
    assert info.value.code == "E_TOOL_FAILED" and "load settings failed" in info.value.msg
    found = re.search(r"\(inputs kept in (\.cadforai/out/[^ )]+-inputs\.zip)\)", info.value.msg)
    assert found is not None
    with zipfile.ZipFile(Path(ws.root) / found.group(1)) as z:
        names = set(z.namelist())
    assert {"project.3mf", "machine.json", "process.json", "filament.json", "00000.log"} <= names


def test_slicer_timeout_names_slicer_timeout_s(fake: Any) -> None:
    """A slicer run over slicer_timeout_s (a stand-in that waits 30 s, limit 1 s) is killed with its process tree:
    E_TIMEOUT on param slicer_timeout_s, whose retry raises that limit (4 x 1 s), not the call's timeout_s."""
    fake(sleep_s=30)
    t0 = time.monotonic()
    with pytest.raises(CadError) as info:
        call("slice.run", model="fixture:cube", slicer_timeout_s=1, compare_to="none")
    assert time.monotonic() - t0 < 25
    assert info.value.code == "E_TIMEOUT" and info.value.param == "slicer_timeout_s"
    assert info.value.retry == {"slicer_timeout_s": 4.0}


def test_missing_estimates_are_not_zero(fake: Any) -> None:
    from cad_for_ai.ops.slice.run import _filament_mm3

    assert _filament_mm3(Result(), {}) is None
    assert _filament_mm3(Result(data={"extruded_mm3": 0}), {"filament_cm3": 0.2}) == 200
    fake(time_s=0)
    with stub_op("gcode.read", fn=reader(CUBE)), stub_op("gcode.fill", fn=no_low):
        trial = call("slice.run", model="fixture:cube", compare_to="none")
    assert trial.data["time_s"] is None and "time unknown" in trial.summary


def test_required_fill_and_settings_evidence(fake: Any) -> None:
    params = {
        "model": "fixture:cube",
        "compare_to": "none",
        "require_settings_match": True,
        "min_fill_ratio": 0.95,
        "min_fill_layers": 20,
    }
    complete = {**no_low(), "layers_total": 50, "layers_in_minimum": 49, "layers_excluded": 0, "missing_layers": 0}
    with stub_op("gcode.read", fn=reader(CUBE)), stub_op("gcode.fill", returns=complete):
        fake(echo_config=True)
        accepted = call("slice.run", **params)
        assert accepted.verdict == "pass"
        assert accepted.data["settings_match"] and accepted.data["settings_unreported"] == 0
        assert accepted.data["fill_min_ratio"] == 1.0 and accepted.data["fill_layers_in_minimum"] == 49
        fake(echo_config=True, unknown=["layer_height"])
        incomplete = call("slice.run", **params)
        assert incomplete.verdict == "incomplete" and incomplete.data["settings_match"] is None
        assert incomplete.data["settings_unreported"] > 0
        fake(echo_config=True, config={"layer_height": "0.4"})
        disagrees = call("slice.run", **params)
        assert disagrees.verdict == "fail"
        assert disagrees.data["settings_different"] >= 1 and disagrees.data["settings_match"] is False
    fake(echo_config=True)
    with (
        stub_op("gcode.read", fn=reader(CUBE)),
        stub_op("gcode.fill", returns={**complete, "min_ratio": None, "layers_in_minimum": 0}),
    ):
        # There is no minimum on an entirely sparse or exceptional toolpath.
        insufficient = call("slice.run", **(params | {"min_fill_layers": None}))
        assert insufficient.verdict == "incomplete"
        assert insufficient.data["fill_min_ratio"] is None
        assert call("slice.run", **params).verdict == "fail"
    with stub_op("gcode.read", fn=reader(CUBE)), stub_op("gcode.fill", returns={**complete, "min_ratio": 0.9499}):
        trial = call("slice.run", **params)
        assert trial.verdict == "fail"
        assert any(c.id == "slice.fill_min_ratio" and c.status == "fail" for c in trial.checks)


def test_settings_read_otherwise_warn(fake: Any) -> None:
    """The G-code's config block is compared with what was passed: a slicer that echoes every preset key but reads
    sparse_infill_density 0.4 as 0.4% (the key takes a percentage) and does not know wall_count warns
    W_SLICE_SETTINGS_IGNORED naming both; echoing everything as passed warns nothing."""
    fake(echo_config=True)
    with stub_op("gcode.read", fn=reader(CUBE)), stub_op("gcode.fill", fn=no_low):
        clean = envelope("slice.run", model="fixture:cube", compare_to="none")
        fake(echo_config=True, config={"sparse_infill_density": "0.4%"}, unknown=["wall_count"])
        env = envelope(
            "slice.run",
            model="fixture:cube",
            overrides={"sparse_infill_density": 0.4, "wall_count": 3},
            compare_to="none",
        )
    assert "W_SLICE_SETTINGS_IGNORED" not in [w["code"] for w in clean.get("warn") or []]
    warned = [w for w in env.get("warn") or [] if w["code"] == "W_SLICE_SETTINGS_IGNORED"]
    assert len(warned) == 1
    assert "sparse_infill_density '0.4' read as '0.4%'" in warned[0]["msg"] and "wall_count" in warned[0]["msg"]
