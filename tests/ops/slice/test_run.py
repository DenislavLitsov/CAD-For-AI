"""Acceptance tests of slice.run (section 8.12) without a slicer: tools.orca runs tests/data/slicers/fake_slicer.py
(through the core's run_tool, as the real program would), and gcode.read, gcode.fill, gcode.compare, print.arrange
and print.zones are stubbed. Placement: the generic printer's printable area is 0..220 x 0..220, so a model's
footprint centre lands at (110, 110) unless at_mm says otherwise."""

from __future__ import annotations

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
from cad_for_ai.lib.gcode import synth
from cad_for_ai.lib.slicers.base import place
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


def printed(mesh: Any, shift: tuple[float, float] = (0, 0)) -> Any:
    """The toolpath of a solid print of a mesh where it stands, its first lines 0.225 mm (half a 0.45 mm line) inside
    the outline, one layer per 0.2 mm; shift: printed so far beside it."""
    move = np.eye(4)
    move[:2, 3] = shift
    return synth.toolpath_of(synth.mesh_print(mesh.transform(move)))


def walls(x0: float, y0: float, x1: float, y1: float, height: float, *, shift: tuple[float, float] = (0, 0)) -> Any:
    """`printed` for a box with this footprint."""
    solid = m3d.Manifold.cube((x1 - x0, y1 - y0, height)).translate((x0, y0, 0))
    return printed(MeshModel.from_manifold(solid, feature="box"), shift)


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
        assert calls == [] and first.data["compared_to"] is None and first.verdict == "pass"
        moved = walls(105, 105, 115, 115, 10, shift=(0.1, 0))  # another toolpath: a new version
        with stub_op("gcode.read", fn=reader(moved)):
            env = envelope("slice.run", model="fixture:cube")
    assert len(calls) == 1
    assert calls[0]["a"] == dict(first.models)["toolpath"] == "cube-toolpath@v1"
    assert calls[0]["b"] == "cube-toolpath@v2"
    assert env["verdict"] == "fail"
    assert "vs last: travel +50.2 m, 14 seams moved" in env["summary"]
    assert env["data"]["compared_to"].startswith("r:")
    assert ["gcode.travel_delta_m", "fail"] in [row[:2] for row in env["checks"]["rows"]]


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


@pytest.mark.parametrize(("thick", "line", "answer"), [(2.15, 0.0, "refused"), (2.1, 0.0, "warn"), (2.1, 0.95, "pass")])
def test_a_layer_with_narrow_gaps_is_judged_by_the_others(replay: Any, thick: float, line: float, answer: str) -> None:
    """Between the walls of ribs 2.1 mm thick remains a gap of 0.4 mm. Whether a slicer fills it depends on settings, so
    only the other layers tell that three layers lost the line in it. They hold 0.80 of the section where 0.88 is the
    least, a doubt; in ribs 0.05 mm thicker 0.78, less than nine tenths of it, which is certain."""
    ribs = box(20, 18, 2, *[((thick, 14, 8.1), (2 + 6 * i, 2, 1.9)) for i in range(3)])
    full, two = (split(sliced(ribs, settings=GRID, loops=n)) for n in (None, 2))

    def layer(k: int, share: float) -> str:
        g = synth.GcodeWriter()
        for i in range(3):
            x = 102 + thick / 2 + 6 * i
            g.path([(x, 103.2), (x, 116.8)], "solid_infill", thick - 1.67, 0.2, volume_scale=max(share, 1e-6))
        return two[k] + "\n".join(g.lines[g.lines.index(";TYPE:solid_infill") - 1 :]) + "\n"

    text = "".join([*full[:11], *(layer(k, line if k in (25, 26, 27) else 1.0) for k in range(11, len(two)))])
    env = replay(text, ribs)
    if answer == "refused":
        assert (
            env["error"]["code"] == "E_SLICE_FILL_GUARD" and "3 layer(s) hold too little plastic" in env["error"]["msg"]
        )
        assert "z 5 mm" in env["error"]["msg"] and "-plate.gcode" in env["error"]["msg"]
        return
    assert env["ok"] and env["verdict"] == answer, env.get("error")
    if answer == "warn":
        (found,) = env["findings"]["top"]
        assert found["code"] == "GCODE_LOW_FILL" and found["z_mm"] == approx([4.8, 5.4]) and "3 layers" in found["hint"]


def test_two_models_arranged(fake: Any, ws: Any) -> None:
    """Two models are placed by print.arrange (stubbed: centres (60, 110) and (160, 110)) on one plate: two
    objects in the project 3MF and in the objects table; the union's walls pass the bounds check."""
    placed = {"cols": ["model", "plate", "x_mm", "y_mm", "rotation_deg"], "rows": []}
    placed["rows"] = [["fixture:cube", 1, 60.0, 110.0, 0.0], ["fixture:cube:size_mm=20", 1, 160.0, 110.0, 0.0]]
    small, large = (
        m3d.Manifold.cube((x, x, x)).translate((at - x / 2, 110 - x / 2, 0)) for x, at in ((10, 60), (20, 160))
    )
    tp = printed(MeshModel.from_manifold(small + large, feature="cubes"))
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
    spots = call("print.arrange", models=["lid", "base"]).data["placed"]["rows"]
    lid, base = (place(ws.load(name), (x, y), turn)[0] for name, _, x, y, turn in spots)
    table = {"cols": ["name", "role", "direction_deg", "volume_mm3"], "rows": []}
    with (
        stub_op("print.zones", returns={"zones": table}) as calls,
        stub_op("gcode.read", fn=reader(printed(lid.boolean([base], "union", feature="plate")))),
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


# -- the G-code against the model, with the real gcode operations ------------------------------------------------------

CUBE_GCODE = (DATA / "orca242_cube10.gcode").read_text(encoding="utf-8")


def box(x: float, y: float, z: float, *more: tuple[tuple[float, float, float], tuple[float, float, float]]) -> Any:
    """A box in the first octant with more boxes (size, corner) added to it."""
    solid = m3d.Manifold.cube((x, y, z))
    for size, corner in more:
        solid += m3d.Manifold.cube(size).translate(corner)
    return MeshModel.from_manifold(solid, feature="part")


def sliced(mesh: Any, at_mm: tuple[float, float] = (110, 110), rotate_deg: float = 0.0, **kw: Any) -> str:
    """The G-code of a solid print of a mesh where slice.run places it. Like OrcaSlicer with classic walls, it prints
    nothing where the model is thinner than a line."""
    return synth.mesh_print(place(mesh, at_mm, rotate_deg)[0], slicer="OrcaSlicer 2.4.2", **kw)


def lose(text: str, layers: Any, types: tuple[str, ...] = (), keep: int = 0) -> str:
    """G-code whose given layers (from 0) print no line of the given ;TYPE: comments (default: of any); keep: every
    keep-th of these lines stays."""
    out, layer, kind, n = [], -1, "", 0
    for line in text.splitlines():
        if line.startswith(";LAYER_CHANGE"):
            layer += 1
        elif line.startswith(";TYPE:"):
            kind = line[6:]
        elif layer in layers and (not types or kind in types) and re.match(r"G1 X.* E\.?\d", line):
            n += 1
            if not keep or n % keep:
                line = re.sub(r" E\.?\d\S*", "", line)
        out.append(line)
    return "\n".join(out) + "\n"


def cut(text: str, layers: int) -> str:
    """G-code that ends after so many layers."""
    head, *parts = split(text)
    tail = parts[-1][parts[-1].index("; EXECUTABLE_BLOCK_END") :]
    return head + "".join(parts[:layers]) + tail


@pytest.fixture
def replay(fake: Any, tmp_path: Path) -> Any:
    """Slice with a stand-in that writes the given G-code; everything after the slicer is real."""

    def run(text: str, model: Any = "fixture:cube", **params: Any) -> dict[str, Any]:
        path = tmp_path / "given.gcode"
        path.write_text(text, encoding="utf-8")
        fake(gcode=str(path))
        return envelope("slice.run", model=model, detail="full", **{"compare_to": "none", **params})

    return run


@pytest.mark.parametrize(
    ("damage", "z_mm"),
    [
        (lambda t: cut(t, 49), "z 9.8 to 10 mm"),
        (lambda t: cut(t, 46), "z 9.2 to 10 mm"),
        (lambda t: cut(t, 10), "z 2 to 10 mm"),
        (lambda t: lose(t, {0}), "z 0 to 0.2 mm"),
        (lambda t: lose(t, {24, 25}), "z 4.8 to 5.2 mm"),
        (lambda t: lose(t, {24, 25}, ("Outer wall", "Inner wall")), "z 4.8 to 5.2 mm"),
    ],
)
def test_lost_layers_are_refused(replay: Any, damage: Any, z_mm: str) -> None:
    """The recorded slice of the 10 mm cube without its top, its first layer, two layers in the middle or the walls of
    these: no geometry explains the loss, so there is no result, also when two equal runs would pass their check."""
    env = replay(damage(CUBE_GCODE), runs=2)
    assert not env["ok"] and env["error"]["code"] == "E_SLICE_FILL_GUARD", env.get("summary")
    assert "not in the G-code" in env["error"]["msg"] and z_mm in env["error"]["msg"]


def test_a_complete_slice_passes(replay: Any) -> None:
    """The recorded slice itself holds the whole cube: pass, although one run without a comparison checks nothing
    else."""
    env = replay(CUBE_GCODE)
    assert env["verdict"] == "pass" and env["data"]["unprinted_mm3"] == 0 and not env.get("findings")


@pytest.mark.parametrize("offset", [0.15, 0.3, -0.15, -0.3])
def test_a_printer_with_a_z_offset(replay: Any, offset: float) -> None:
    """The recorded slice as a printer with a z offset gets it: every height moves, also by more than half a layer. It is
    still complete, and a lost first layer still shows."""
    moved = re.sub(
        r"^(G1 Z|G1 X\S+ Y\S+ Z|;Z:)(\.?\d\S*)",
        lambda m: f"{m[1]}{float(m[2]) + offset:g}",
        CUBE_GCODE,
        flags=re.MULTILINE,
    )
    moved = moved.replace("; z_offset = 0", f"; z_offset = {offset}")
    env = replay(moved, overrides={"z_offset": offset})
    assert env["ok"] and env["verdict"] == "pass", env.get("error")
    assert env["data"]["fill_missing_layers"] == 0 and env["data"]["fill_layers_total"] == 50
    env = replay(lose(moved, {0}), overrides={"z_offset": offset})
    assert not env["ok"] and env["error"]["code"] == "E_SLICE_FILL_GUARD" and "z 0 to 0.2 mm" in env["error"]["msg"]


def test_a_missing_part_of_a_plate_is_refused(replay: Any) -> None:
    """Three cubes ordered and one printed; then a saved plate of two different boxes whose right one is missing: the
    message says how much is missing and names the part."""
    env = replay(CUBE_GCODE, ["fixture:cube"] * 3, runs=2)
    assert env["error"]["code"] == "E_SLICE_FILL_GUARD" and "2000 mm3" in env["error"]["msg"]
    left, right = box(12, 9, 4), box(8, 14, 6)
    spots = {"left": {"at_mm": [60, 70]}, "right": {"at_mm": [100, 80]}}
    plate = call("print.plate", models={"left": left, "right": right}, placements=spots).models["out"]
    env = replay(sliced(left, (60, 70)), plate)
    assert env["error"]["code"] == "E_SLICE_FILL_GUARD"
    assert "672 mm3" in env["error"]["msg"] and "right" in env["error"]["msg"]
    both = place(left, (60, 70), 0)[0].boolean([place(right, (100, 80), 0)[0]], "union", feature="plate")
    assert replay(synth.mesh_print(both, slicer="OrcaSlicer 2.4.2"), plate)["verdict"] == "pass"


def test_a_plate_without_its_infill_is_refused(replay: Any) -> None:
    """Every layer of a 1.6 mm plate counts as near its top or bottom. That explains a small loss, not a print of
    the walls alone (about a tenth of the plastic)."""
    env = replay(sliced(box(30, 30, 1.6), loops=2), box(30, 30, 1.6))
    assert not env["ok"] and env["error"]["code"] == "E_SLICE_FILL_GUARD"


@pytest.mark.parametrize("placement", [{}, {"rotate_deg": 30, "at_mm": [90, 125]}])
def test_a_fin_that_is_not_printed_fails(replay: Any, placement: dict[str, Any]) -> None:
    """A plate with a 0.3 mm fin, thinner than a line, of which the G-code holds only the plate: 39 of 49 layers and
    12 x 0.3 x 7.8 = 28.08 mm3 are missing. The check fails, the finding lies in the fin in the model's own frame, and a
    second slice that equals the first does not make it a pass."""
    part = box(16, 16, 2, ((12, 0.3, 7.9), (2, 8, 1.9)))
    env = replay(
        sliced(part, tuple(placement.get("at_mm", (110, 110))), placement.get("rotate_deg", 0)), part, **placement
    )
    assert env["ok"] and env["verdict"] == "fail" and env["data"]["unprinted_mm3"] == approx(28.08, rel=1e-3)
    assert "28.1 mm3" in env["summary"]
    (found,) = [f for f in env["findings"]["top"] if f["code"] == "SLICE_NOT_PRINTED"]
    x, y, z = found["at"]
    assert found["sev"] == "fail" and 2 < x < 14 and 8 < y < 8.3 and 2 < z < 9.8
    assert found["z_mm"] == approx([2.0, 9.8]) and "0.3 mm" in found["hint"]
    again = replay(
        sliced(part, tuple(placement.get("at_mm", (110, 110))), placement.get("rotate_deg", 0)),
        part,
        compare_to="last",
        runs=2,
        **placement,
    )
    assert again["verdict"] == "fail"


def test_the_fix_keeps_the_other_overrides(replay: Any) -> None:
    """With classic walls the finding proposes the Arachne generator, added to the overrides that were passed. A gap in a
    pin that goes on above, or a lost end of it, asks for another slice."""
    part = box(16, 16, 2, ((12, 0.3, 7.9), (2, 8, 1.9)))
    text = sliced(part, settings={"wall_generator": "classic"})
    env = replay(text, part, overrides={"wall_generator": "classic", "brim_width": 0})
    (found,) = env["findings"]["top"]
    assert found["fix"] == {"param": "overrides", "value": {"wall_generator": "arachne", "brim_width": 0}}
    pin = box(16, 16, 2, ((0.8, 3, 7.9), (6, 8, 1.9)))
    gap = replay(lose(sliced(pin), {20, 21, 22, 23, 24}), pin)
    assert gap["verdict"] == "fail" and "5 layers skipped" in gap["findings"]["top"][0]["hint"]
    # one line fits into the pin, so its end was lost and is not just too thin
    end = replay(sliced(box(16, 16, 2, ((0.8, 3, 7.3), (6, 8, 1.9)))), pin)
    hint = "0.8 mm thick, wide enough for one 0.42 mm line: slice again or make it 0.84 mm"
    assert end["verdict"] == "fail" and end["findings"]["top"][0]["hint"] == hint


@pytest.mark.parametrize(
    ("name", "end"), [("bracket", "or make it 0.84 mm"), ("bracket_for_the_left_door", "or make ...")]
)
def test_a_hint_does_not_end_inside_a_number(replay: Any, name: str, end: str) -> None:
    """The hint names the part of a plate. When the name is so long that the hint would get over 100 characters, whole words
    are left out, not half of "0.84 mm"."""
    pin, short = (box(16, 16, 2, ((0.8, 3, z), (6, 8, 1.9))) for z in (7.9, 7.3))
    spots = {name: {"at_mm": [60, 70]}, "foot": {"at_mm": [100, 80]}}
    plate = call("print.plate", models={name: pin, "foot": box(9, 9, 4)}, placements=spots).models["out"]
    foot = place(box(9, 9, 4), (100, 80), 0)[0]
    printed_part = place(short, (60, 70), 0)[0].boolean([foot], "union", feature="plate")
    text = synth.mesh_print(printed_part, slicer="OrcaSlicer 2.4.2")
    (found,) = replay(text, plate)["findings"]["top"]
    assert (
        found["hint"].startswith(f"{name}: 0.8 mm thick") and found["hint"].endswith(end) and len(found["hint"]) <= 100
    )


def test_strips_and_spots_of_one_layer_warn(replay: Any) -> None:
    """What only one layer lacks gives a warning, with a hint that fits: a stroke of 0.3 mm that is raised by one layer,
    and a post whose last layer (1.2 x 1.2 mm) is lost. The last layer of a post of 3 x 2 mm is no small spot."""
    stroke = box(20, 15, 2, ((0.3, 9, 0.2), (6, 3, 2)))
    env = replay(sliced(stroke), stroke)
    (found,) = env["findings"]["top"]
    assert (
        env["verdict"] == "warn" and found["sev"] == "warn" and env["data"]["unprinted_mm3"] == approx(0.54, rel=0.01)
    )
    assert found["hint"] == "a strip 0.3 mm wide on one layer only: too thin for 0.42 mm lines"
    for x, y, code in ((1.2, 1.2, None), (3, 2, "E_SLICE_FILL_GUARD")):
        lower, whole = (box(20, 15, 2, ((x, y, z), (6, 3, 2))) for z in (3.8, 4))
        env = replay(sliced(lower), whole)
        if code:
            assert env["error"]["code"] == code and "z 5.8 to 6 mm" in env["error"]["msg"]
        else:
            (found,) = env["findings"]["top"]
            assert env["verdict"] == "warn" and found["hint"].startswith("one layer of a spot 1.2 mm wide is missing")


def test_settings_that_close_holes_are_not_compared(replay: Any) -> None:
    """With slicing_mode=close_holes the slicer prints no walls round the holes, as it was asked to. The slice is given
    back, but with a warning that says what was not compared."""
    drilled = MeshModel.from_manifold(
        m3d.Manifold.cube((24, 16, 2)) - m3d.Manifold.cylinder(9, 2, 2, 48).translate((8, 7, -1)), feature="part"
    )
    text = sliced(box(24, 16, 2), settings={"slicing_mode": "close_holes"})
    env = replay(text, drilled, overrides={"slicing_mode": "close_holes"})
    assert env["ok"] and env["verdict"] == "warn" and env["data"]["unprinted_mm3"] is None
    assert "outlines not compared: slicing_mode=close_holes" in env["summary"]


@pytest.mark.parametrize("offset", [0.0, 1.7])
def test_a_small_post_without_infill_passes(replay: Any, offset: float) -> None:
    """A post of 6 mm on a plate: the lines of 15 % infill miss its inside, so 31 layers hold two walls. That is right, as
    long as the last four layers are solid. When the file asks for 100 % infill, the same print has lost lines."""
    solid = m3d.Manifold.cube((24, 16, 3)) + m3d.Manifold.cylinder(7, 3, 3, 48).translate((8 + offset, 7, 3))
    part = MeshModel.from_manifold(solid, feature="part")
    settings = {"wall_loops": 2, "sparse_infill_density": "15%", "top_shell_layers": 4, "bottom_shell_layers": 4}
    full, walls = (split(sliced(part, settings=settings, loops=n)) for n in (None, 2))
    text = "".join([*full[:16], *walls[16:47], *full[47:]])
    env = replay(text, part)
    assert env["ok"] and env["verdict"] == "pass", env.get("error")
    assert env["data"]["fill_guard_low_layers"] == 31 and env["data"]["unprinted_mm3"] == 0
    for damaged in ("".join([*full[:16], *walls[16:]]), text.replace("density = 15%", "density = 100%")):
        env = replay(damaged, part)
        assert not env["ok"] and env["error"]["code"] == "E_SLICE_FILL_GUARD"


def split(text: str) -> list[str]:
    return re.split(r"(?=^;LAYER_CHANGE)", text, flags=re.MULTILINE)


GRID = {
    "wall_loops": 2,
    "sparse_infill_density": "15%",
    "sparse_infill_pattern": "grid",
    "minimum_sparse_infill_area": 15,
    "infill_wall_overlap": "15%",
    "top_shell_layers": 4,
    "bottom_shell_layers": 4,
}


@pytest.mark.parametrize("lost", [range(14, 16), range(10, 20), range(4, 26)], ids=len)
def test_a_tube_without_its_infill_is_refused(replay: Any, lost: range) -> None:
    """A tube of 32 mm with a wall of 7 mm. Its inside is 5.3 mm wide, so it fits between two lines of a grid with 15 %
    infill, 6 mm apart, but the lines cross the ring. Two layers, ten or all that the solid ones leave open lack them.
    The message counts these layers."""
    ring = m3d.Manifold.cylinder(6, 16, 16, 64) - m3d.Manifold.cylinder(8, 9, 9, 64).translate((0, 0, -1))
    tube = MeshModel.from_manifold(ring, feature="tube")
    layers, walls = (split(sliced(tube, settings=GRID, loops=n)) for n in (None, 2))
    assert replay("".join(layers), tube)["verdict"] == "pass"
    env = replay("".join(walls[k] if k - 1 in lost else layer for k, layer in enumerate(layers)), tube)
    assert not env["ok"] and env["error"]["code"] == "E_SLICE_FILL_GUARD", env.get("summary")
    assert f"{len(lost)} layer(s) hold too little plastic" in env["error"]["msg"]


def test_ribs_that_lost_their_inside_are_refused(replay: Any) -> None:
    """The known fault of a slicer: ribs 3 mm thick lose the solid lines between their walls on two layers. The slicer
    fills their inside solid because it has less than 15 mm2."""
    ribs = box(20, 15.2, 2, *[((3, 11.2, 8.1), (2 + 6 * i, 2, 1.9)) for i in range(3)])
    layers, walls = (split(sliced(ribs, settings=GRID, loops=n)) for n in (None, 2))
    assert replay("".join(layers), ribs)["verdict"] == "pass"
    env = replay("".join([*layers[:25], *walls[25:27], *layers[27:]]), ribs)
    assert env["error"]["code"] == "E_SLICE_FILL_GUARD" and "2 layer(s) hold too little plastic" in env["error"]["msg"]


@pytest.mark.parametrize(("floor_mm", "printed_mm"), [(3.7, 3.6), (2.1, 2.2)])
def test_a_floor_that_ends_in_the_middle_of_a_layer(replay: Any, floor_mm: float, printed_mm: float) -> None:
    """A floor under ribs with an empty gap of 0.4 mm between their walls. The slicer prints its last layer or leaves it
    out. Both are right, although a section with the floor in it has five times the area of the ribs."""
    comb = [((2.1, 14, 8.5), (2 + 6 * i, 2, 1.5)) for i in range(3)]
    full, two = (split(sliced(box(20, 18, printed_mm, *comb), settings=GRID, loops=n)) for n in (None, 2))
    k = round(printed_mm / 0.2) + 1
    env = replay("".join([*full[:k], *two[k:]]), box(20, 18, floor_mm, *comb))
    assert env["ok"] and env["verdict"] == "pass", env.get("error") or env["findings"]


def test_a_small_loss_warns(replay: Any) -> None:
    """A plate of a large block and a tube. On three layers the tube has lost its infill, 5 % of the plastic of these
    layers: no proof, but a warning that names the part, the heights and the volume, and the reply keeps its files. When
    the tube is alone on the bed the same loss is a third of its layers and stops the call."""
    ring = m3d.Manifold.cylinder(6, 8, 8, 64) - m3d.Manifold.cylinder(8, 2.4, 2.4, 64).translate((0, 0, -1))
    parts = {"block": box(44, 30, 6), "tube": MeshModel.from_manifold(ring, feature="tube")}
    spots = {"block": {"at_mm": [60, 70]}, "tube": {"at_mm": [110, 80]}}
    plate = call("print.plate", models=parts, placements=spots).models["out"]
    placed = [place(parts[name], tuple(spots[name]["at_mm"]), 0)[0] for name in parts]

    def printed_with(tube_loops: int | None) -> list[str]:
        """The block with its infill, the tube solid or with its walls only."""
        block, tube = (
            split(synth.mesh_print(mesh, slicer="OrcaSlicer 2.4.2", settings=GRID, loops=n))
            for mesh, n in zip(placed, (None, tube_loops))
        )
        return [block[0], *(a + b.split("\n", 3)[3] for a, b in zip(block[1:], tube[1:]))]

    whole, hollow = printed_with(None), printed_with(2)
    assert replay("".join(whole), plate)["verdict"] == "pass"
    env = replay("".join([*whole[:14], *hollow[14:17], *whole[17:]]), plate)
    assert env["ok"] and env["verdict"] == "warn", env.get("error")
    (found,) = env["findings"]["top"]
    assert (
        found["code"] == "GCODE_LOW_FILL" and found["sev"] == "warn" and found["fix"] == {"param": "runs", "value": 2}
    )
    x, y, z = found["at"]
    assert 2.4 < math.hypot(x - 110, y - 80) < 8 and 2.6 < z < 3.2 and found["z_mm"] == approx([2.6, 3.2])
    assert found["hint"] == "tube: 3 layers may lack lines, or a narrow inside stays empty: compare two runs (runs=2)"
    # 15 % of what lies between the walls of the tube, a ring from 3.26 to 7.14 mm, 0.6 mm high
    assert found["size"] == approx(0.15 * math.pi * (7.14**2 - 3.26**2) * 0.6, rel=0.02)
    assert "3 layer(s) may lack lines: z 2.6 to 3.2 mm" in env["summary"]
    assert {"gcode", "project_3mf", "per_layer"} <= set(env["files"]) and env["data"]["unprinted_mm3"] == 0
    # two losses one above the other, 1 mm apart, are one place with all of its layers, heights and plastic
    env = replay("".join([*whole[:14], *hollow[14:17], *whole[17:22], *hollow[22:24], *whole[24:]]), plate)
    (both,) = env["findings"]["top"]
    assert both["hint"].startswith("tube: 5 layers may lack lines") and both["z_mm"] == approx([2.6, 4.6])
    assert both["size"] == approx(5 / 3 * found["size"], rel=1e-3) and both.get("count", 1) == 1
    assert "5 layer(s) may lack lines: z 2.6 to 4.6 mm" in env["summary"]
    alone, walls = (split(sliced(parts["tube"], settings=GRID, loops=n)) for n in (None, 2))
    env = replay("".join([*alone[:14], *walls[14:17], *alone[17:]]), parts["tube"])
    assert not env["ok"] and "3 layer(s) hold too little plastic" in env["error"]["msg"]


def test_less_plastic_on_purpose_passes(replay: Any) -> None:
    """The recorded cube with the top surface at a flow of 0.6 or a density of 60 %: right when the file asks for it, as
    some printer presets do for the flow. Without the setting the same plastic is a loss."""
    for key, value, share in (("top_solid_infill_flow_ratio", "0.6", 0.6), ("top_surface_density", "60%", 0.6)):
        layers = split(CUBE_GCODE)
        top = re.compile(r"(;TYPE:Top surface\n)((?:(?!;TYPE:).*\n)*)")
        assert top.search(layers[-1])
        layers[-1] = top.sub(
            lambda m, s=share: m[1] + re.sub(r" E(\.?\d\S*)", lambda e: f" E{s * float(e[1]):.5f}", m[2]), layers[-1]
        )
        text = "".join(layers)
        env = replay(text)
        assert env["error"]["code"] == "E_SLICE_FILL_GUARD" and "z 10 mm" in env["error"]["msg"], key
        asked = re.sub(rf"(?m)^; {key} = .*$", f"; {key} = {value}", text)
        assert asked != text
        env = replay(asked, overrides={key: value})
        assert env["ok"] and env["verdict"] == "pass" and env["data"]["unprinted_mm3"] == 0, env.get("error")


def test_the_end_of_a_gusset_may_hold_less(replay: Any) -> None:
    """The last layer of a triangular rib is a spot of 1.0 x 0.67 mm. OrcaSlicer lays 0.29 of its plastic there, 0.095 mm3
    less than fits: the slice is right and passes."""
    rib = m3d.Manifold.extrude(m3d.CrossSection([[(0, 0), (6, 0), (0, 9)]]), 1.0).rotate((90, 0, 0))
    solid = m3d.Manifold.cube((26, 18, 2)) + rib.translate((8, 8, 1.9))
    part = MeshModel.from_manifold(solid ^ m3d.Manifold.cube((40, 40, 10)), feature="part")
    layers = split(sliced(part))
    layers[-1] = re.sub(r" E(\S+)", lambda m: f" E{0.31 * float(m[1]):.6f}", layers[-1])
    env = replay("".join(layers), part)
    assert env["ok"] and env["verdict"] == "pass", env.get("error")
    assert env["data"]["fill_min_ratio"] == approx(0.29, abs=0.01) and env["data"]["fill_guard_low_layers"] == 1


def test_an_unprinted_wall_beside_other_parts_fails(replay: Any) -> None:
    """A 16 x 0.4 x 10 mm wall that stands free beside a block: every layer is printed, only the wall is not."""
    part = box(16, 12, 10, ((16, 0.4, 10), (0, 15, 0)))
    env = replay(sliced(part), part)
    assert env["verdict"] == "fail" and env["data"]["unprinted_mm3"] == approx(64.0, rel=1e-3)
    assert env["data"]["fill_missing_layers"] == 0


def test_a_layer_that_lost_lines_is_refused(replay: Any) -> None:
    """On sparse layers of the recorded 20 mm cube (2 walls, 15 % infill), the inner walls or two of three infill lines
    of layers 20 to 29 vanish: the plastic of these layers no longer covers the walls and the infill."""
    text = (DATA.parent / "gcode" / "orca242_cube20.gcode").read_text(encoding="utf-8")
    assert replay(text, "fixture:cube:size_mm=20")["verdict"] == "pass"
    for types, keep in ((("Inner wall",), 0), (("Sparse infill",), 3)):
        env = replay(lose(text, range(20, 30), types, keep), "fixture:cube:size_mm=20")
        assert not env["ok"] and env["error"]["code"] == "E_SLICE_FILL_GUARD", types
        assert "10 layer(s)" in env["error"]["msg"] and "z 4.2 mm" in env["error"]["msg"]


def test_too_much_plastic_warns(replay: Any) -> None:
    """The recorded cube with every extrusion doubled: gcode.fill's own warning reaches the reply."""
    double = re.sub(
        r"^(G1 X\S+ Y\S+ E)(\.?\d\S*)", lambda m: f"{m[1]}{2 * float(m[2]):.5f}", CUBE_GCODE, flags=re.MULTILINE
    )
    env = replay(double, runs=2)
    assert env["verdict"] == "warn"
    assert "GCODE_HIGH_FILL" in [f["code"] for f in env["findings"]["top"]]


def test_pointed_parts_lose_only_their_tip(replay: Any) -> None:
    """A cone 12 mm high loses its last 0.4 mm, less than a line width, which is no loss. A needle of 30 mm is thinner than a line over its
    last 3.4 mm: a warning that says so."""
    cone = MeshModel.from_manifold(m3d.Manifold.cylinder(12, 8, 0, 64), feature="cone")
    env = replay(sliced(cone), cone)
    assert env["verdict"] == "pass" and env["data"]["fill_missing_layers"] == 2 and env["data"]["unprinted_mm3"] == 0
    needle = MeshModel.from_manifold(m3d.Manifold.cylinder(30, 2, 0, 64), feature="needle")
    env = replay(sliced(needle), needle)
    assert env["verdict"] == "warn"
    (found,) = env["findings"]["top"]
    assert found["code"] == "SLICE_NOT_PRINTED" and found["sev"] == "warn" and found["z_mm"] == approx([26.6, 30.0])


def test_a_hollow_print_is_held_to_its_walls(replay: Any) -> None:
    """The recorded cube without its sparse infill: right when the settings in the file ask for 0 % infill, a loss
    when they ask for 15 %. A hollow print still needs its walls and its solid top."""
    hollow = lose(CUBE_GCODE, range(50), ("Sparse infill",))
    assert replay(hollow)["error"]["code"] == "E_SLICE_FILL_GUARD"
    asked = hollow.replace("; sparse_infill_density = 15%", "; sparse_infill_density = 0%")
    env = replay(asked, overrides={"sparse_infill_density": "0%"})
    assert env["ok"] and env["verdict"] == "pass"
    for layers, types in (
        ({30}, ("Outer wall", "Inner wall")),
        ({47, 48, 49}, ("Top surface", "Internal solid infill")),
    ):
        env = replay(lose(asked, layers, types), overrides={"sparse_infill_density": "0%"})
        assert not env["ok"] and env["error"]["code"] == "E_SLICE_FILL_GUARD", types


def test_layers_above_the_model_are_suspect(replay: Any) -> None:
    """G-code of a part 0.8 mm higher than the model (within the 1 mm that placement checks allow) is another part's."""
    env = replay(sliced(box(20, 16, 10.8)), box(20, 16, 10))
    assert not env["ok"] and env["error"]["code"] == "E_TOOL_SUSPECT" and "4 layers above" in env["error"]["msg"]
