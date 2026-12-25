"""A check only reads: whatever check.intent, report.card and check.regress call inside, the names of the project, their
versions and its files are the same before and after (sections 4.11 and 8.15).

Every kind of requirement is checked with the real operations and all the evidence it can use. The bytes of names.json
are compared, so a new name, a new version and a renewed one all count, and the bytes of all files of the project."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

import pytest

import cad_for_ai as cad
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.kernel.model import intent_kinds
from cad_for_ai.testing import call, envelope

_BOX = [12.0, 22.0, 34.0]
# kind -> (targets, params) on the box "b" of _BOX mm
ON_THE_BOX: dict[str, tuple[list[str], dict[str, Any]]] = {
    "assert": ([], {"op": "measure.bbox", "assert": ["size_mm[2] == 34"]}),
    "bed_face": (["b.side[+x]"], {}),
    "dimension": (["b.bottom", "b.top"], {"nominal_mm": 34, "plus_mm": 0.1, "minus_mm": 0.1}),
    "draft": (["b.side[+x]"], {"min_deg": 0}),
    "envelope": (["all"], {"max_size_mm": [12.5, 22.5, 34.5]}),
    "fixture": (["b.bottom"], {}),
    "load": (["b.top"], {"force_n": [0, 0, -5]}),
    "max_deflection": (["b.top"], {"max_mm": 1}),
    "max_mass": (["all"], {"max_g": 20, "material": "material:pla"}),
    "min_radius": (["b.top"], {"min_mm": 1}),
    "min_wall": (["b.top"], {"min_mm": 1}),
    "symmetry": (["all"], {"plane": "yz", "tol_mm": 0.1}),
}
# kind -> (fixture, targets, params, what check.intent gets besides the model)
ELSEWHERE: dict[str, tuple[str, list[str], dict[str, Any], dict[str, Any]]] = {
    "clearance": ("asm_hinge", ["base", "lid"], {"min_gap_mm": 0.1, "joint": "hinge"}, {}),
    "contact": ("two_boxes", ["box_a.side[+x]", "box_b.side[-x]"], {"max_gap_mm": 0.6}, {}),
    "fit": ("two_boxes", ["box_a.side[+x]", "box_b.side[-x]"], {"fit": "H7/g6"}, {}),
    "keep_out": ("asm_hinge", ["lid"], {"min_gap_mm": 0.1}, {}),
    "no_seam": ("neck", ["neck.wall"], {}, {"gcode": "fixture:gcode_neck"}),
    "solid_zone": ("neck", ["bodies()"], {"direction": "+z"}, {"gcode": "fixture:gcode_neck"}),
    "stop": ("asm_hinge", ["base", "lid"], {"joint": "hinge", "at_deg": 90}, {}),
    "z_gap_layers": ("two_boxes", ["box_a.top", "box_b.bottom"], {"min_layers": 2}, {}),
}


_MOVE = {"op": "model.transform", "with": {"translate_mm": [1, 0, 0]}}


def _names(ws: Workspace) -> bytes:
    return (ws.state / "names.json").read_bytes()


def _part(kind: str, name: str = "part") -> dict[str, Any]:
    """Save a model with one requirement of `kind` under `name`; what check.intent needs to judge it."""
    if kind in ON_THE_BOX:
        targets, params = ON_THE_BOX[kind]
        call("mesh.primitive", shape="box", size_mm=_BOX, feature="b", save_as=name)
        call("model.intent", model=name, kind=kind, targets=targets, params=params)
        if kind in ("load", "max_deflection"):  # judged together with a support and a load
            call("model.intent", model=name, kind="fixture", targets=["b.bottom"])
        if kind == "max_deflection":
            call("model.intent", model=name, kind="load", targets=["b.top"], params={"force_n": [0, 0, -5]})
        return {"model": name, "run_fe": True}
    fixture, targets, params, evidence = ELSEWHERE[kind]
    call("model.intent", model=f"fixture:{fixture}", kind=kind, targets=targets, params=params, save_as=name)
    return {"model": name, **evidence}


def test_every_kind_of_requirement_is_here() -> None:
    assert {*ON_THE_BOX, *ELSEWHERE} == set(intent_kinds())


@pytest.mark.parametrize("kind", [*ON_THE_BOX, *ELSEWHERE])
def test_a_checked_requirement_leaves_the_names_alone(ws: Workspace, kind: str) -> None:
    """check.intent on the newest and on a pinned version; the same check locked in as a case and run twice."""
    asked = _part(kind)
    before = _names(ws)
    first = envelope("check.intent", **asked)
    assert first["ok"], first
    assert _names(ws) == before
    assert envelope("check.intent", **{**asked, "model": "part@v1"})["ok"]
    assert _names(ws) == before
    locked = envelope("report.regress", from_result=first["id"], asserts=["failed >= 0"], title=kind)
    assert locked["ok"] and locked["data"]["holds"] is True, locked
    for _ in range(2):
        assert call("check.regress").verdict == "pass"
        assert _names(ws) == before


def test_the_part_that_should_lie_on_its_side_is_not_turned(ws: Workspace) -> None:
    """The box stands on end, 12 x 22 x 34 mm, and is asked to lie on a side. The check turns a copy: the box that the
    next call finds under the name still stands, also when a fixed version was checked."""
    asked = _part("bed_face")
    for model in ("part", "part@v2"):
        assert call("check.intent", **{**asked, "model": model}).verdict == "pass"
        assert call("measure.bbox", model="part").data["size_mm"] == pytest.approx(_BOX)
        assert [row["v"] for row in ws.models("part")] == [1, 2]


def test_report_card_leaves_the_names_alone(ws: Workspace) -> None:
    """One box with every requirement a box can have, and one assembly with those of a joint."""
    call("mesh.primitive", shape="box", size_mm=_BOX, feature="b", save_as="part")
    for kind, (targets, params) in ON_THE_BOX.items():
        call("model.intent", model="part", kind=kind, targets=targets, params=params)
    joined = "fixture:asm_hinge"
    for kind in ("clearance", "keep_out", "stop"):
        _, targets, params, _ = ELSEWHERE[kind]
        call("model.intent", model=joined, kind=kind, targets=targets, params=params, save_as="hinge")
        joined = "hinge"
    before = _names(ws)
    for model in ("part", "part@v5", "hinge"):
        card = call("report.card", model=model, run_fe=model == "part")
        assert [row[2] for row in card.data["groups"]["rows"] if row[0] == "intent"] != ["error"], card.data
        assert _names(ws) == before
    assert call("measure.bbox", model="part").data["size_mm"] == pytest.approx(_BOX)


def test_a_card_of_an_assembly_does_not_touch_an_unrelated_part(ws: Workspace) -> None:
    """The lid of the box is called cover inside the assembly, and the project has a part of that name: the turned lid
    must not become a version of it."""
    _part("bed_face", "lid")
    call("mesh.primitive", shape="box", size_mm=[1, 2, 3], feature="z", save_as="cover")
    call("asm.create", parts={"cover": "lid"}, save_as="case")
    before = _names(ws)
    assert call("check.intent", model="case").verdict == "pass"
    call("report.card", model="case", process="cnc")
    assert _names(ws) == before
    assert call("measure.bbox", model="cover").data["size_mm"] == pytest.approx([1, 2, 3])


@pytest.mark.brep
def test_a_case_that_edits_a_part_edits_a_copy(ws: Workspace) -> None:
    """A fillet of 5 mm on one upright edge of a 60 x 40 x 10 mm plate leaves 24000 - (1 - pi / 4) x 25 x 10 =
    23946.35 mm3. The case passes at every run, because every run rounds the plate as it is, not the last result."""
    call("part.primitive", shape="box", size_mm=[60, 40, 10], feature="b", save_as="plate")
    edges = "b.side[+x]^b.side[+y]"
    rounded = envelope("part.fillet", model="plate", edges=edges, radius_mm=5, save_as="rounded")
    asserts = ["edges_filleted == 1", "volume_mm3 < 23946.4", "volume_mm3 > 23946.3"]
    call("report.regress", from_result=rounded["id"], asserts=asserts, title="the corner can be rounded")
    before = _names(ws)
    for _ in range(3):
        res = call("check.regress")
        assert res.verdict == "pass" and res.data["cases"]["rows"][0][1] == "pass", res.data
        assert _names(ws) == before
    assert call("measure.volume", model="plate").data["volume_mm3"] == pytest.approx(24000)


@pytest.mark.parametrize(
    ("op", "params"),
    [
        ("check.rules", {"model": "blank", "pack": "laser.basic"}),
        ("check.laser", {"target": "blank"}),
        ("asm.sweep", {"asm": "rig", "joint": "hinge", "also": [_MOVE]}),
    ],
    ids=["rules", "laser", "sweep"],
)
def test_other_reports_leave_no_names_behind(ws: Workspace, op: str, params: dict[str, Any]) -> None:
    """Operations that cut a section or place a copy inside keep it to themselves."""
    call("mesh.primitive", shape="box", size_mm=[60, 40, 1], feature="b", save_as="blank")
    if op == "asm.sweep":
        call("model.tag", model="fixture:asm_hinge", name="cover", select="lid/all", save_as="rig")
    before = _names(ws)
    env = envelope(op, **params)
    assert env["ok"], env
    assert _names(ws) == before


@pytest.mark.brep
def test_a_sheet_price_leaves_no_names_behind(ws: Workspace) -> None:
    """cost.sheet recognises the plate as sheet metal and unfolds it to know its area: neither step is saved."""
    call("part.primitive", shape="box", size_mm=[60, 40, 1], feature="b", save_as="blank")
    before = _names(ws)
    assert call("cost.sheet", model="blank", sheet="sheet:steel_1mm", price_money_per_kg=2, cut_money_per_m=1).data
    assert _names(ws) == before


def test_the_case_file_of_an_earlier_version_still_runs(ws: Workspace) -> None:
    """A case that names where its result goes was written by hand or by an earlier version: it runs, and the name it
    gives is not taken from the project."""
    call("mesh.primitive", shape="box", size_mm=_BOX, feature="b", save_as="part")
    moved = {"model": "part", "translate_mm": [5, 0, 0], "save_as": "moved"}
    case = {"id": "R-0001", "op": "model.transform", "with": moved, "assert": ["ok"]}
    (Path(ws.root) / "checks.cadforai.json").write_text(json.dumps({"cadforai": 1, "cases": [case]}), "utf-8")
    before = _names(ws)
    assert call("check.regress").verdict == "pass"
    assert _names(ws) == before


def _files(ws: Workspace) -> dict[str, bytes]:
    """The files of the project without the toolkit's own and without the stored cases."""
    paths = [path for path in Path(ws.root).rglob("*") if path.is_file() and ".cadforai" not in path.parts]
    return {path.relative_to(ws.root).as_posix(): path.read_bytes() for path in paths if path.name != "cases.json"}


def _lid(z_mm: float) -> None:
    call("mesh.primitive", shape="box", size_mm=[30, 20, z_mm], feature="p", save_as="lid")


def _plate(w_mm: float) -> None:
    call("sketch.rect", w_mm=w_mm, h_mm=20, save_as="plate")


def _job(depth_mm: float) -> None:
    model = "fixture:box:x_mm=50,y_mm=30,z_mm=10"
    call("cam.contour", model=model, tool="tool:endmill_6", depth_mm=depth_mm, side="outside", save_as="job")


@pytest.mark.parametrize(
    ("make", "op", "asked"),
    [
        (_lid, "io.write", {"model": "lid@v1", "path": "out/lid.stl"}),
        (_plate, "draw.pdf", {"target": "plate@v1", "path": "plate.pdf"}),
        (_job, "cam.post", {"toolpath": "job@v1", "controller": "grbl", "path": "nc/op 1/job.nc"}),
    ],
    ids=["export", "drawing", "machine program"],
)
def test_a_case_leaves_the_file_that_it_writes_alone(ws: Workspace, make: Any, op: str, asked: dict[str, Any]) -> None:
    """An export, a drawing and a machine program of version 1 are locked in after the part has changed. The case is run
    then and at every check, on the newest part, and the file with version 1 stays as it was; one that somebody has
    deleted does not come back."""
    make(4)
    wrote = envelope(op, **asked)
    assert wrote["ok"], wrote
    make(8)
    before = _files(ws)
    assert asked["path"] in before
    locked = envelope("report.regress", from_result=wrote["id"], asserts=["bytes > 100"], title=op, file="cases.json")
    assert locked["ok"] and locked["data"]["holds"] is True, locked
    assert _files(ws) == before
    for _ in range(2):
        assert call("check.regress", file="cases.json").verdict == "pass"
        assert _files(ws) == before
    (Path(ws.root) / asked["path"]).unlink()
    assert call("check.regress", file="cases.json").verdict == "pass"
    assert asked["path"] not in _files(ws)


def _cases(ws: Workspace, *cases: dict[str, Any]) -> dict[str, list[Any]]:
    """Run stored cases with check.regress: id -> [status, value, limit, why]."""
    (Path(ws.root) / "cases.json").write_text(json.dumps({"cadforai": 1, "cases": list(cases)}), "utf-8")
    table = call("check.regress", file="cases.json").data["cases"]
    return {row[0]: [*row[1:], None][:4] for row in table["rows"]}


def test_a_case_about_the_place_of_a_file(ws: Workspace) -> None:
    """The user's export answers with the name it was given, in its metrics, its files and its summary. What a case, a
    requirement or a rule says about that holds inside a check too, although the file goes elsewhere there: also for a
    step of a recipe, for the output of a recipe, and for a full path. No answer tells the folder of the check."""
    _lid(5)
    asked = {"op": "io.write", "with": {"model": "lid", "path": "Out/My Lid.stl"}}
    named = ["path == 'Out/My Lid.stl'", "files.out == path", "sidecar == 'Out/My Lid.stl.cadforai.json'"]
    wrote = envelope(asked["op"], **asked["with"])
    assert wrote["summary"].startswith("wrote Out/My Lid.stl, stl 684 bytes")
    recipe = {
        "steps": {"out": {**asked, "assert": named}, "top": {**asked, "with": {"model": "lid", "path": "lid.stl"}}}
    }
    outputs = {"pipeline": {"cadforai": 1, "name": "r", **recipe, "outputs": {"file": "$out.files.out"}}}
    full = {"model": "lid", "path": (Path(ws.root) / "Out/My Lid.stl").as_posix()}
    rows = _cases(
        ws,
        {"id": "call", **asked, "assert": [*named, "bytes == 684", "summary == 'x'"]},
        {"id": "full path", **asked, "with": full, "assert": named},
        {"id": "step", "op": "design.run", "with": recipe, "assert": ["verdict == 'pass'", "'check-' not in summary"]},
        {"id": "output", "op": "design.run", "with": outputs, "assert": ["outputs.file == 'Out/My Lid.stl'"]},
        {"id": "refused", **asked, "with": {"model": "lid", "path": "a/lid.xyzw"}, "assert": ["tris == 12"]},
        {"id": "verdict", **asked, "assert": ["verdict == 'pass'"]},
    )
    assert rows.pop("call")[:2] == ["fail", wrote["summary"]]
    assert rows.pop("verdict")[3] == wrote["summary"]
    refused = rows.pop("refused")
    assert refused[0] == "error" and "no writer for '.xyzw'" in refused[3], refused
    assert {name: row[0] for name, row in rows.items()} == {"full path": "pass", "step": "pass", "output": "pass"}, rows
    locked = envelope("report.regress", from_result=wrote["id"], asserts=named, title="where", file="cases.json")
    assert locked["ok"] and locked["data"]["holds"] is True, locked
    call("model.intent", model="lid", kind="assert", targets=[], params={**asked, "with": full, "assert": named})
    assert call("check.intent", model="lid").verdict == "pass"
    pack = {"rules": "place", "checks": [{"id": "a", **asked, "assert": named, "sev": "fail", "why": "it goes there"}]}
    folder = Path(ws.root) / "cadforai_profiles" / "rules"
    folder.mkdir(parents=True)
    (folder / "place.json").write_text(json.dumps(pack), "utf-8")
    assert call("check.rules", model="lid", pack="place").verdict == "pass"


def test_a_case_about_a_file_in_a_folder_that_the_project_allows(ws: Workspace, tmp_path: Path) -> None:
    """The project may write to a folder beside it. The answer names the full path there, and the step after it finds the
    file under that name. The path of the place that a check gives the file does not grow with that of the folder."""
    beside = tmp_path / "Beside it 100%"
    (beside / "deep").mkdir(parents=True)
    settings = {"cadforai": 1, "settings": {"allow_roots": [beside.as_posix()]}}
    (Path(ws.root) / "cadforai.json").write_text(json.dumps(settings), "utf-8")
    path = (beside / "deep" / "lid.stl").as_posix()
    asked = {"op": "io.write", "with": {"model": "lid", "path": path}}
    _lid(9)
    wrote = envelope(asked["op"], **asked["with"])
    assert wrote["ok"] and wrote["data"]["path"] == path, wrote
    before = {file: file.read_bytes() for file in (beside / "deep").iterdir()}
    _lid(5)
    size = {"op": "measure.volume", "with": {"model": path}, "needs": ["out"]}
    recipe = {"cadforai": 1, "name": "r", "steps": {"out": asked, "size": size}}
    recipe["outputs"] = {"file": "$out.files.out", "mm3": "$size.data.volume_mm3"}
    rows = _cases(
        ws,
        {"id": "beside", **asked, "assert": [f"path == '{path}'", "path in summary"]},
        {
            "id": "step",
            "op": "design.run",
            "with": {"pipeline": recipe},
            "assert": [f"outputs.file == '{path}'", "abs(outputs.mm3 - 3000) < 0.1"],
        },
    )
    assert {name: row[0] for name, row in rows.items()} == {"beside": "pass", "step": "pass"}, rows
    assert {file: file.read_bytes() for file in (beside / "deep").iterdir()} == before
    places = [place.relative_to(ws.state / "out").as_posix() for place in (ws.state / "out").rglob("lid.stl")]
    assert places and all(len(place) < 50 for place in places), places


@pytest.mark.skipif(os.name != "nt", reason="only Windows has a limit for the length of a path")
@pytest.mark.parametrize(
    "fmt", ["stl", *[pytest.param(fmt, marks=pytest.mark.brep) for fmt in ("step", "iges", "brep")]]
)
def test_a_place_with_too_long_a_path(ws: Workspace, fmt: str) -> None:
    """The place for the file of a check has a longer path than the file in the project. When Windows does not take that
    one, the case is not judged, and the reason is the length: Windows only says that there is no such file, and a writer
    of the CAD kernel only that it could not write."""
    _lid(5)
    model = "lid" if fmt == "stl" else "fixture:box:kernel=brep"
    room = 225 - len(str(ws.root)) - len("/exports/.step")
    if room < 5:
        pytest.skip("the temporary folder leaves no room for a file name")
    for name in ("x" * room, "/".join(["y" * 9] * (room // 10)) + "/z"):
        asked = {"op": "io.write", "with": {"model": model, "path": f"exports/{name}.{fmt}", "sidecar": False}}
        wrote = envelope(asked["op"], **asked["with"])
        assert wrote["ok"], wrote
        before = _files(ws)
        try:
            (ws.state / ("x" * (262 - len(str(ws.state)) - 1))).write_text("")
        except OSError:
            wanted, reason = "error", "E_FILE_APART: the path is too long for Windows ("
        else:  # this computer takes long paths
            wanted, reason = "pass", ""
        row = _cases(ws, {"id": "long", **asked, "assert": ["ok", "bytes > 600"]})["long"]
        assert row[0] == wanted and str(row[3] or "").startswith(reason), row
        assert _files(ws) == before


# Steps that export the lid and measure the file again, by its name or by what the export answers.
_AGAIN = {
    "by its name": {"op": "measure.volume", "with": {"model": "out/lid.stl"}, "needs": ["export"]},
    "by its full path": {"op": "measure.volume", "with": {"model": "FOLDER/out/lid.stl"}, "needs": ["export"]},
    "by the answer": {"op": "measure.volume", "with": {"model": "$export.files.out"}},
    "read as a model": {"op": "io.read", "with": {"path": "out/lid.stl"}, "needs": ["export"]},
}


@pytest.mark.parametrize("first", ["another lid", "no file"])
@pytest.mark.parametrize("again", _AGAIN.values(), ids=_AGAIN)
@pytest.mark.parametrize("workers", [False, True], ids=["here", "in workers"])
def test_a_recipe_reads_the_file_that_it_wrote(ws: Workspace, again: dict[str, Any], first: str, workers: bool) -> None:
    """The recipe exports the lid of 30 x 20 mm and measures the file. In a check it finds its own file, 9 mm high, under
    the name it gave: neither the lid of 5 mm that the project keeps under that name, nor nothing. Then the lid becomes
    7 mm high. Before the export the file is still the one of the project."""
    _lid(5)
    if first == "another lid":
        call("io.write", model="lid", path="out/lid.stl")
    _lid(9)
    steps = {
        "export": {"op": "io.write", "with": {"model": "lid", "path": "out/lid.stl"}},
        "size": json.loads(json.dumps(again).replace("FOLDER", Path(ws.root).as_posix())),
    }
    if first == "another lid":
        steps["old"] = {"op": "measure.volume", "with": {"model": "out/lid.stl"}, "assert": ["volume_mm3 < 3001"]}
        steps["export"]["needs"] = ["old"]
    outputs = {"mm3": "$size.data.volume_mm3"}
    recipe = {"cadforai": 1, "name": "export", "steps": steps, "outputs": outputs}
    wanted = ["abs(outputs.mm3 - 5400) < 0.1", "verdict != 'fail'"]
    case = {"id": "R-1", "op": "design.run", "with": {"pipeline": recipe}, "assert": wanted}
    (Path(ws.root) / "cases.json").write_text(json.dumps({"cadforai": 1, "cases": [case]}), "utf-8")
    before = _files(ws)

    def check() -> Any:
        if not workers:
            return call("check.regress", file="cases.json")
        return cad.call("check.regress", file="cases.json")

    for _ in range(2):
        res = check()
        assert res.verdict == "pass", (res.data, res.summary)
        assert _files(ws) == before
    _lid(7)
    row = check().data["cases"]["rows"][0]
    assert row[1] == "fail" and _files(ws) == before, row


def test_a_requirement_and_a_rule_write_no_file(ws: Workspace) -> None:
    """The export as a requirement of the part: its file goes elsewhere as well."""
    _lid(5)
    call("io.write", model="lid", path="lid.stl")
    asked = {"op": "io.write", "with": {"path": "lid.stl"}, "assert": ["tris == 12"]}
    _lid(9)
    call("model.intent", model="lid", kind="assert", targets=[], params=asked)
    before = _files(ws)
    assert call("check.intent", model="lid").verdict == "pass"
    assert call("report.card", model="lid", process="cnc").data["groups"]
    assert _files(ws) == before


def test_a_script_reads_the_file_that_it_wrote(ws: Workspace) -> None:
    """A design script that exports its part and loads the file again, as a case: 10 x 10 x 5 mm, and not the 100 mm3 of
    the file that the project has under that name."""
    source = """
import cad_for_ai as cad

def build():
    box = cad.call("mesh.primitive", shape="box", size_mm=[10, 10, 5], feature="b")
    cad.call("io.write", model=box.models["out"], path="body.stl").unwrap()
    again = cad.load("body.stl")
    assert abs(again.volume_mm3() - 500) < 0.01, again.volume_mm3()
    return again
"""
    call("mesh.primitive", shape="box", size_mm=[10, 10, 1], feature="b", save_as="body")
    call("io.write", model="body", path="body.stl")
    steps = {
        "make": {"op": "model.script", "with": {"source": source}},
        "size": {"op": "measure.volume", "with": {"model": "body.stl"}, "needs": ["make"]},
    }
    recipe = {"cadforai": 1, "name": "s", "steps": steps, "outputs": {"volume_mm3": "$size.data.volume_mm3"}}
    case = {"id": "R-1", "op": "design.run", "with": {"pipeline": recipe}, "assert": ["outputs.volume_mm3 > 499"]}
    (Path(ws.root) / "cases.json").write_text(json.dumps({"cadforai": 1, "cases": [case]}), "utf-8")
    before = _files(ws)
    for _ in range(2):
        res = call("check.regress", file="cases.json")
        assert res.verdict == "pass", res.data
        assert _files(ws) == before


def test_a_file_outside_the_project_is_refused_as_ever(ws: Workspace) -> None:
    call("mesh.primitive", shape="box", size_mm=_BOX, feature="b", save_as="part")
    asked = {"model": "part", "path": "../part.stl"}
    case = {"id": "R-1", "op": "io.write", "with": asked, "assert": ["error.code == 'E_PATH_OUTSIDE'"]}
    (Path(ws.root) / "cases.json").write_text(json.dumps({"cadforai": 1, "cases": [case]}), "utf-8")
    assert call("check.regress", file="cases.json").verdict == "pass"
    assert not (Path(ws.root).parent / "part.stl").exists()


def test_the_files_of_old_checks_are_cleared_away(ws: Workspace) -> None:
    """The place for the files of a check is the same as long as the part is the same, and one that has not been used for
    a day goes when the next file is written."""
    _lid(5)
    case = {"id": "R-1", "op": "io.write", "with": {"model": "lid", "path": "lid.stl"}, "assert": ["ok"]}
    (Path(ws.root) / "cases.json").write_text(json.dumps({"cadforai": 1, "cases": [case]}), "utf-8")

    def places() -> list[Path]:
        return sorted(path.parent for path in (ws.state / "out").rglob("lid.stl"))

    for _ in range(2):
        assert call("check.regress", file="cases.json").verdict == "pass"
        (first,) = places()
    _lid(7)
    assert call("check.regress", file="cases.json").verdict == "pass"
    assert len(places()) == 2
    long_ago = time.time() - 25 * 3600
    os.utime(first, (long_ago, long_ago))
    _lid(9)
    assert call("check.regress", file="cases.json").verdict == "pass"
    assert len(places()) == 2 and first not in places()


def test_the_clean_up_cannot_be_locked_in(ws: Workspace) -> None:
    """ws.gc deletes old versions for good. Locking its result would run it once more."""
    for z_mm in range(1, 5):
        _lid(z_mm)
    cleaned = envelope("ws.gc", keep_versions=3)
    assert cleaned["ok"], cleaned
    for z_mm in range(5, 9):
        _lid(z_mm)
    before = _names(ws)
    env = envelope("report.regress", from_result=cleaned["id"], asserts=["freed_mb >= 0"], title="tidy")
    assert not env["ok"] and env["error"]["code"] == "E_PARAM_CONFLICT", env
    assert _names(ws) == before
