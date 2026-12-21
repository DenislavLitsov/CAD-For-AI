"""Run the installed viewer as a child, through its actual loopback API and geometry workers."""

from __future__ import annotations

import http.client
import json
import os
import queue
import struct
import subprocess
import sysconfig
import threading
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import jsonschema
import pytest

from cad_for_ai import call
from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer.jobs import ViewerError, Worker

pytestmark = pytest.mark.integration
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")
SCHEMAS = Path(__file__).resolve().parents[2] / "viewer" / "schemas"


@lru_cache(maxsize=2)
def schema(name):
    contract = json.loads((SCHEMAS / f"viewer-{name}-1.json").read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(contract)
    return jsonschema.Draft202012Validator(contract)


class Viewer:
    def __init__(self, record):
        link = urlsplit(record["url"])
        assert link.scheme == "http" and link.hostname == "127.0.0.1" and link.port == record["port"]
        assert record["protocol"] == 1
        self.port = link.port
        payload = {"code": parse_qs(link.query)["t"][0]}
        self.secret = self.request("session", payload, auth=False)["secret"]
        self.request("session", payload, auth=False, status=401)
        assert self.request("hello")["ui"]

    def request(self, route, payload=None, *, auth=True, status=200):
        path = route if route.startswith("/") else "/api/v1/" + route
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=150)
        headers = {"Origin": f"http://127.0.0.1:{self.port}"}
        if auth:
            headers["X-CadForAI-Session"] = self.secret
        if payload is not None and not isinstance(payload, bytes):
            payload = json.dumps(payload).encode()
            headers["Content-Type"] = "application/json"
        try:
            conn.request("GET" if payload is None else "POST", path, body=payload, headers=headers)
            response = conn.getresponse()
            raw = response.read()
            assert response.status == status, (route, response.status, raw[:400])
            if status == 200 and response.headers.get_content_type() == "model/gltf-binary":
                return raw
            data = json.loads(raw)
            if status != 200:
                assert data["error"]["code"]
            return data
        finally:
            conn.close()

    def export(self, **target):
        record = self.request("view", target)
        assert record["status"] == "ready" and not record["preview"]
        assert self.request("view", target) == record
        stem = f"/api/v1/blob/{record['hash']}-{record['q']}"
        assert record["index"] == stem + ".json" and record["glb"] == stem + ".glb"
        for field in ("glb", "index"):
            self.request(record[field], auth=False, status=401)
        binary = self.request(record["glb"])
        assert struct.unpack_from("<4sII", binary) == (b"glTF", 2, len(binary))
        length, magic = struct.unpack_from("<I4s", binary, 12)
        assert magic == b"JSON"
        gltf = json.loads(binary[20 : 20 + length])
        index = self.request(record["index"])
        schema("index").validate(index)
        assert all(record[k] == index[k] for k in ("hash", "kind", "q"))
        assert record["tris"] == index["tess"]["tris"]
        # Every index range is local to one TRIANGLES primitive. Count shared assembly
        # instances separately, as the rendered triangle count does.
        total = 0
        for ordinal, node in enumerate(gltf["nodes"][1:]):
            mesh = gltf["meshes"][node["mesh"]]
            (triangle,) = [p for p in mesh["primitives"] if p["mode"] == 4]
            starts = [(start, count) for _, _, prim, start, count, *_ in index["faces"]["rows"] if prim == ordinal]
            end = 0
            for start, count in starts:
                assert start == end
                end += count
            assert end * 3 == gltf["accessors"][triangle["indices"]]["count"]
            total += end
        assert total == record["tris"] > 0
        return index


@contextmanager
def viewer(tmp_path, target):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<title>Viewer test</title>", encoding="utf-8")
    cmd = [str(CLI), "view", "--no-open", "--json", "--lifeline", "--static", str(static), str(target)]
    with (
        (tmp_path / "viewer.stderr").open("w+b") as errors,
        subprocess.Popen(
            cmd,
            cwd=tmp_path,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=errors,
            encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as process,
    ):
        lines = queue.Queue()
        threading.Thread(target=lambda: lines.put(process.stdout.readline()), daemon=True).start()
        try:
            try:
                line = lines.get(timeout=60)
            except queue.Empty:
                pytest.fail("No startup record within 60 s")
            if not line:
                errors.seek(0)
                pytest.fail(f"Viewer exited before startup: {errors.read(1000)!r}")
            yield Viewer(json.loads(line))
        finally:
            # Exercise the desktop lifeline, including cleanup of both geometry workers.
            process.stdin.close()
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                pytest.fail("Viewer did not exit on stdin EOF")
        errors.seek(0)
        assert process.returncode == 0, (process.stdout.read(1024), errors.read(1024))


def test_new_project_and_sample_startup(ws, tmp_path):
    parent = tmp_path / "Projects"

    def start(*args, expected=0):
        created = subprocess.run(
            [CLI, "view", "--projects-dir", parent, "--json", "--lifeline", *args],
            input=b"",
            capture_output=True,
            timeout=120,
            check=False,
        )
        assert created.returncode == expected, created.stderr
        return json.loads(created.stdout)

    assert Path(start("--new", "Desk hook")["project"]) == parent / "Desk hook"
    assert [p.name for p in (parent / "Desk hook").iterdir()] == ["cadforai.json"]
    assert json.loads((parent / "Desk hook" / "cadforai.json").read_bytes()) == {"cadforai": 1}
    recent = start("--recent")
    assert recent["projectsDir"] == parent.as_posix()
    assert len(recent["items"]) == 1 and "thumbnail" not in recent["items"][0]
    opening = start("--open-recent", recent["items"][0]["id"])
    assert Path(opening["project"]) == parent / "Desk hook"
    assert start("--home")["home"] is True
    assert start("--open-recent", "invalid", expected=2)["error"]["code"] == "E_PARAM_RANGE"
    assert start("--new", "Desk hook", expected=2)["error"]["code"] == "E_PARAM_RANGE"
    sample = start("--sample")
    assert Path(sample["project"]) == parent / "Gearbox"
    measured = call("asm.pose", asm="gearbox@v1", pose={"input": 90}, workspace=parent / "Gearbox").unwrap()
    assert len(measured.data["transforms"]["rows"]) == 5
    assert not ws.names()


def test_sample_has_saved_revisions_and_coupled_motion(ws, tmp_path):
    with viewer(tmp_path, ws.root) as api:
        result = api.request("project", {"sample": True})
        assert result["model"] == "gearbox" and result["v"] == 1
        gearbox = api.export(model="gearbox", v=1)
        assert {row[0] for row in gearbox["parts"]["rows"]} == {"base", "lid", "hinge_pin", "pinion", "wheel"}
        joints = {row[0]: row for row in gearbox["joints"]["rows"]}
        assert joints["pin_mount"][1:4] == ["fixed", "base", "hinge_pin"]
        assert joints["hinge"][1:4] == ["revolute", "base", "lid"]
        assert joints["hinge"][4:6] == joints["pin_mount"][4:6]
        assert len(api.request("history?model=plate")) == 2
        pose = api.request("pose", {"model": "gearbox", "v": 1, "pose": {"input": 90, "hinge": 0}})
        assert pose["values"]["output"] == -45
        assert [row[3] for row in pose["placements"]["lid"][:3]] == pytest.approx([0, 0, 9])
        opened = api.request("pose", {"model": "gearbox", "v": 1, "pose": {"hinge": 110}})
        assert opened["placements"]["hinge_pin"] == pose["placements"]["hinge_pin"]
        assert opened["placements"]["lid"] != pose["placements"]["lid"]
        assert api.request("pose?model=gearbox@v1")["values"]["hinge"] == 65
        api.request("project", {"sample": True}, status=422)
        api.request("project", {"sample": True, "path": "elsewhere"}, status=404)
    assert ws.resolve("gearbox@v1").hash == result["hash"]


def test_sample_3mf_preserves_gear_supports_bounds_and_motion(ws, tmp_path):
    with viewer(tmp_path, ws.root) as api:
        api.request("project", {"sample": True})

    def run(op, **params):
        return call(op, workspace=ws.root, **params).unwrap()

    original = "gearbox@v1"
    home = run("measure.summary", model=original).data
    run("io.write", model=original, path="gears.3mf")
    read = run("io.read", path="gears.3mf", save_as="reopened").data
    assert read["kind"] == "asm" and read["restored"] == "embedded"
    assert read["bodies"] == 5
    assert read["volume_mm3"] == pytest.approx(home["volume_mm3"], rel=1e-6)
    assert read["bbox_min_mm"] == pytest.approx(home["bbox_min_mm"], abs=1e-5)
    assert read["bbox_max_mm"] == pytest.approx(home["bbox_max_mm"], abs=1e-5)
    model = "reopened@v1"
    assert run("measure.summary", model=model).data["watertight"]
    for part, x in (("pinion", -18), ("wheel", 9)):
        ref = f"base/{part}_axle.post"
        face = run("model.faces", model=model, select=ref).data
        assert face["n"] == 1
        row = face["faces"]["rows"][0]
        assert row[0] == ref and row[3][:2] == pytest.approx([x, 0], abs=1e-5)
    for hinge, drive in ((0, 0), (65, 90), (110, -175)):
        check = run("asm.interference", asm=model, pose={"hinge": hinge, "input": drive}).data
        assert check["max_overlap_mm3"] == pytest.approx(0, abs=1e-7)
        assert check["min_gap_mm"] > 0
        gaps = {(a, b): gap for a, b, gap, _ in check["pairs"]["rows"]}
        for part in ("pinion", "wheel"):
            assert gaps["base", part] == pytest.approx(0.25, abs=1e-5)


def test_local_diagnostics_and_noninteractive_trust(ws, tmp_path):
    from cad_for_ai.core import link

    probe = subprocess.run(
        [CLI, "view", "--self-test", "--static", tmp_path], capture_output=True, timeout=30, check=False
    )
    assert probe.returncode == 4 and not json.loads(probe.stdout)["ok"]
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "ui.js").touch()
    (tmp_path / "index.html").write_text('<script src="/assets/ui.js"></script>', encoding="utf-8")
    probe = subprocess.run(
        [CLI, "view", "--self-test", "--static", tmp_path], capture_output=True, timeout=60, check=False
    )
    assert probe.returncode == 0, probe.stdout
    assert json.loads(probe.stdout)["tris"] > 0
    assert not link.viewer_active() and not link.last_ai()
    trust = subprocess.run(
        [CLI, "view", "--trust", ws.root], input=b"TRUST\n", capture_output=True, timeout=15, check=False
    )
    assert trust.returncode and not link.trusted(ws.root)


def test_pinned_versions_and_malformed_requests(ws, tmp_path):
    def save(height):
        call("mesh.primitive", shape="box", size_mm=[10, 20, height], feature="box", save_as="part").unwrap()

    save(30)
    with viewer(tmp_path, ws.root) as api:
        old = api.export(model="part", v=1)
        save(40)
        current = api.export(model="part", v=2)
        assert old != current and api.export(model="part", v=1) == old
        versions = api.request("state")["models"][0]["versions"]
        assert [(v["v"], v["hash"]) for v in versions] == [(1, old["hash"]), (2, current["hash"])]
        assert {row["v"] for row in api.request("history?model=part")} == {1, 2}
        assert old["bbox_mm"] == [-5, -10, -15, 5, 10, 15]
        assert current["bbox_mm"] == [-5, -10, -20, 5, 10, 20]
        diff = api.request("compare", {"model": "part", "v": 2, "against": 1})
        assert (diff["earlier"], diff["current"]) == (old["hash"], current["hash"])
        assert diff["data"]["d_bbox_mm"] == [0, 0, 10]
        assert diff["data"]["d_volume_mm3"] == pytest.approx(2000)
        assert len(diff["data"]["faces_moved"]["rows"]) == 2
        assert len(diff["data"]["faces_changed"]["rows"]) == 4
        assert diff["method"] == "exact_mesh"
        target = {"model": "part", "v": 2}
        section = api.request("section", {**target, "axis": "z", "level_mm": 4.0})
        assert section["area_mm2"] == pytest.approx(200)
        assert section["perimeter_mm"] == pytest.approx(60)
        assert section["centroid_mm"] == pytest.approx([0, 0, 4])
        assert len(section["loops_mm"]) == 1
        measurement = api.request("measure", {**target, "refs": ["box.top", "box.bottom"]})
        assert measurement["distance_mm"] == pytest.approx(40)
        assert measurement["items"][0]["area_mm2"] == pytest.approx(200)
        api.request("measure", {**target, "refs": ["part@v1::box.top"]}, status=422)
        api.request("section", {**target, "axis": "x", "level_mm": False}, status=422)
        api.request("compare", {"model": "part", "v": 2, "against": -1}, status=400)
        restore = {"name": "part", "v": 1, "expected": old["hash"], "latest": 2}
        restored = api.request("restore", restore)
        assert restored["v"] == 3 and restored["hash"] == old["hash"]
        api.request("restore", restore, status=409)
        assert api.export(model="part", v=2)["hash"] == current["hash"]
        for bad in (b"{", [], {"model": "part", "v": True}, {"model": "part", "v": -1}):
            api.request("view", bad, status=400)
        api.request("view", {"model": "part", "v": 8}, status=422)
        api.request("view", {"file": "../part.stl"}, status=404)
        api.request("blob/missing.glb", status=404)
        api.request("upload?name=bogus.txt", b"x", status=400)
        api.request("upload?name=empty.stl", b"", status=400)
        damaged = api.request("upload?name=damaged.stl", b"broken")
        api.request("view", {"file": damaged["file"]}, status=422)
        api.request("overlay?result=r:bad", status=404)
        assert not schema("index").is_valid({**current, "q": "hello"})
        current["faces"]["rows"][0][3] = -1
        assert not schema("index").is_valid(current)


def test_finding_location_stays_on_checked_version(ws, tmp_path):
    for angle in (40, 50):
        body, _ = fixture_model("chamfer_block", angle_deg=angle, segments=64)
        ws.save(body, "part", op="test", result=None)
    review = call("check.fdm", model="part@v1")
    review.unwrap()
    with viewer(tmp_path, ws.root) as api:
        index = api.export(model="part", v=1)
        overlay = api.request("overlay?result=" + review.id)
        schema("overlay").validate(overlay)
        assert overlay["model"] == "part@v1" and overlay["findings"] == review.full["findings"]
        (overhang,) = [f for f in overlay["findings"] if f["code"] == "FDM_OVERHANG"]
        assert overhang["ref"] in {row[0] for row in index["faces"]["rows"]}
        assert len(overhang["at"]) == 3
        overhang["at"].pop()
        assert not schema("overlay").is_valid(overlay)


def test_import_requires_matching_preview_and_a_new_name(ws, tmp_path):
    source = ws.root / "example.stl"
    call("io.write", path=source.name, model="fixture:cube", sidecar=False).unwrap()
    before = source.read_bytes()
    with viewer(tmp_path, ws.root) as api:
        body = {"file": source.name, "name": "saved", "expected": "0" * 64}
        api.request("import", body, status=409)
        opened = api.export(file=source.name)
        body["expected"] = opened["hash"]
        api.request("import", {**body, "name": "../x"}, status=400)
        result = api.request("import", body)
        assert result["v"] == 1 and result["hash"] == opened["hash"]
        api.request("import", body, status=409)
        assert api.export(model="saved", v=1)["hash"] == opened["hash"]
        source.write_bytes(b"changed")
        api.request("import", {**body, "name": "other"}, status=409)
        source.write_bytes(before)
    assert ws.resolve("saved@v1").hash == result["hash"]
    assert list(ws.names()) == ["saved"]


@pytest.mark.parametrize(
    ("extension", "model", "kind"),
    [
        ("stl", "fixture:box", "mesh"),
        ("obj", "fixture:box", "mesh"),
        ("glb", "fixture:box", "mesh"),
        pytest.param("step", "fixture:box:kernel=brep", "brep", marks=pytest.mark.brep),
    ],
)
def test_local_file_and_temporary_upload(ws, tmp_path, extension, model, kind):
    target = ws.root / ("part with space." + extension)
    call("io.write", path=str(target), model=model, sidecar=False).unwrap()
    binary = target.read_bytes()
    before = set(ws.root.iterdir())
    with viewer(tmp_path, ws.root) as api:
        assert target.name in {f["path"] for f in api.request("state")["files"]}
        local = api.export(file=target.name)
        assert local["kind"] == kind
        token = api.request(f"upload?name=uploaded.{extension}", binary)
        assert token["name"] == "uploaded." + extension and token["file"] != token["name"]
        assert api.export(file=token["file"]) == local
        assert token["name"] not in {f["path"] for f in api.request("state")["files"]}
        assert api.request("state")["models"] == []
    assert set(ws.root.iterdir()) == before and target.read_bytes() == binary


def test_standalone_resources_are_not_loaded(tmp_path):
    from cad_for_ai.viewer.worker import _standalone_copy

    entry = tmp_path / "example.gltf"
    for i, uri in enumerate(("../other.bin", "https://example.org/asset", "file:///unrelated", "C:/users/asset")):
        entry.write_text(json.dumps({"asset": {"version": "2.0"}, "buffers": [{"uri": uri}]}))
        with pytest.raises(ValueError, match="self-contained"):
            _standalone_copy(entry, tmp_path / f"part-{i}.gltf")
    entry.write_text(json.dumps({"buffers": [{"uri": "data:application/octet-stream;base64,AAAA"}]}))
    assert not _standalone_copy(entry, tmp_path / "embedded.gltf")
    obj = tmp_path / "example.obj"
    obj.write_bytes(b" mtllib ../other.mtl\nv 0 0 0\n")
    assert _standalone_copy(obj, tmp_path / "part.obj")
    assert (tmp_path / "part.obj").read_bytes() == b"v 0 0 0\n"


def test_standalone_view_is_read_only(ws, tmp_path):
    folder = tmp_path / "standalone"
    folder.mkdir()
    call("io.write", path="part.stl", model="fixture:cube", sidecar=False).unwrap()
    target = folder / "part.stl"
    target.write_bytes((ws.root / target.name).read_bytes())
    with viewer(tmp_path, target) as api:
        state = api.request("state")
        assert not state["folder"]["writable"] and state["folder"]["file"] == target.name
        assert api.export(file=target.name)["tess"]["tris"] == 12
        error = api.request("notes", {"action": "add", "base_rev": 0}, status=403)["error"]
        assert error["code"] == "E_VIEW_LOOK_ONLY"
    assert list(folder.iterdir()) == [target]


def assembly():
    call(
        "asm.create",
        parts={"base": "fixture:cube", "slide": "fixture:cube"},
        placements={"slide": [[1, 0, 0, 12], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]},
        joints=[
            {
                "name": "travel",
                "kind": "prismatic",
                "parent": "base",
                "child": "slide",
                "axis": "+x",
                "range_mm": [0, 4],
            }
        ],
        save_as="assembly",
    ).unwrap()


def test_large_assembly_progressive_view_refines_and_reuses_the_final_display(ws, tmp_path):
    call("asm.create", parts={f"block{i}": "fixture:cube" for i in range(24)}, save_as="array").unwrap()
    target = {"model": "array", "v": 1}
    with viewer(tmp_path, ws.root) as api:
        api.request("view", {**target, "progressive": "yes"}, status=400)
        first = api.request("view", {**target, "progressive": True})
        assert first["preview"] and first["tris"] == 24 * 12
        index = api.request(first["index"])
        schema("index").validate(index)
        assert index["tess"]["preview"] and index["hash"] == first["hash"]
        assert api.request("view", {**target, "progressive": True}) == first
        final = api.export(**target)
        assert final["hash"] == first["hash"] and final["q"] != first["q"]
        assert not final["tess"]["preview"]
        again = api.request("view", {**target, "progressive": True})
        assert again["q"] == final["q"] and not again["preview"]
        assert api.request(first["index"]) == index


def test_sweep_overlay_exposes_numeric_review_poses_for_the_checked_pair(ws, tmp_path):
    ws.save(fixture_model("asm_hinge")[0], "rig", op="test", result=None)
    sweep = call("asm.sweep", asm="rig@v1", joint="hinge", range_deg=[0, 90])
    assert sweep.ok and sweep.verdict == "incomplete"
    with viewer(tmp_path, ws.root) as api:
        overlay = api.request("overlay?result=" + sweep.id)
        contract = schema("overlay")
        contract.validate(overlay)
        assert overlay["first_contact_pose"] == {"hinge": 0}
        assert overlay["first_contact_pair"] == ["base/all", "lid/all"]
        assert overlay["max_step_deg"] == pytest.approx(0.625)
        assert overlay["unresolved_intervals"] == overlay["poses"] - 1
        interval = overlay["review_interval"]
        assert interval["pair"] == overlay["first_contact_pair"]
        assert interval["travel_mm"] == pytest.approx(overlay["max_relative_travel_mm"])
        for key, angle in (("from_pose", 0), ("to_pose", 0.625)):
            pose = interval[key]
            assert pose == {"hinge": pytest.approx(angle)}
            result = api.request("pose", {"model": "rig", "v": 1, "pose": pose})
            assert result["values"]["hinge"] == pytest.approx(angle)
        assert not contract.is_valid({**overlay, "first_contact_pose": {"hinge": True}})
        assert not contract.is_valid({**overlay, "review_interval": {**interval, "from_pose": {"hinge": "bad"}}})


def test_motion_report_replays_first_overlap_after_contact(ws, tmp_path):
    from cad_for_ai.viewer.project import _motion_metrics

    def at(x):
        return [[1, 0, 0, x], [0, 1, 0, 0], [0, 0, 1, 10], [0, 0, 0, 1]]

    call(
        "asm.create",
        parts=dict.fromkeys(("rail", "slide", "stop"), "fixture:cube"),
        placements={"slide": at(0), "stop": at(12)},
        joints=[
            {
                "name": "travel",
                "parent": "rail",
                "child": "slide",
                "kind": "prismatic",
                "axis": "+x",
                "range_mm": [0, 4],
            }
        ],
        save_as="guide",
    ).unwrap()
    run = call("asm.sweep", asm="guide@v1", joint="travel", refine=False)
    assert run.verdict == "fail"
    with viewer(tmp_path, ws.root) as api:
        report = api.request("overlay?result=" + run.id)
        contract = schema("overlay")
        contract.validate(report)
        assert report["first_contact_pair"] == ["rail/all", "slide/all"]
        assert report["first_contact_pose"] == {"travel": 0}
        assert report["first_overlap_pair"] == ["slide/all", "stop/all"]
        pose = report["first_overlap_pose"]
        assert 2 < pose["travel"] < 4
        assert report["first_overlap_path_ratio"] == pytest.approx(pose["travel"] / 4)
        assert report["first_overlap_mm3"] == pytest.approx(100 * (pose["travel"] - 2))
        placed = api.request("pose", {"model": "guide", "v": 1, "pose": pose})
        assert placed["values"]["travel"] == pose["travel"]
        witness = call("asm.interference", asm="guide@v1", pose=pose).unwrap()
        assert witness.data["max_overlap_mm3"] == pytest.approx(report["first_overlap_mm3"])
        for key, bad in (
            ("first_overlap_pose", {"travel": False}),
            ("first_overlap_pair", ["slide/all"]),
            ("first_overlap_mm3", 0),
            ("first_overlap_path_ratio", 1.01),
        ):
            invalid = {**report, key: bad}
            assert not contract.is_valid(invalid)
            assert "first_overlap_pose" not in _motion_metrics(invalid)


def test_pose_overlay_and_annotations(ws, tmp_path):
    assembly()
    model = "assembly@v1"
    target = {"model": "assembly", "v": 1}
    sweep = call("asm.sweep", asm=model, joint="travel", range_mm=[1, 4], min_gap_mm=4)
    sweep.unwrap()
    with viewer(tmp_path, ws.root) as api:
        index = api.export(**target)
        assert len(index["parts"]["rows"]) == 2 and index["tess"]["tris"] == 24
        assert index["joints"]["rows"][0][:4] == ["travel", "prismatic", "base", "slide"]
        overlay = api.request("overlay?result=" + sweep.id)
        schema("overlay").validate(overlay)
        assert overlay["result"] == sweep.id and overlay["model"] == model
        assert overlay["op"] == sweep.op and overlay["verdict"] == "fail"
        assert overlay["pair"] == ["base/all", "slide/all"]
        assert overlay["min_gap_mm"] == pytest.approx(3)
        assert overlay["min_gap_lower_mm"] == pytest.approx(3)
        assert overlay["max_step_mm"] <= 1
        assert overlay["max_relative_travel_mm"] == pytest.approx(overlay["max_step_mm"])
        assert overlay["unresolved_intervals"] == 0
        assert "first_contact_pose" not in overlay and "review_interval" not in overlay
        assert overlay["max_overlap_mm3"] == 0 and overlay["poses"] >= 2
        assert overlay["checks"] == sweep.full["checks"]
        assert not schema("overlay").is_valid({**overlay, "pose": {"travel": True}})
        pose = overlay["pose"]
        assert pose == {"travel": 1}
        unitful = call("asm.interference", asm=model, pose={"travel": "0.2 cm"})
        unitful.unwrap()
        assert unitful.full["inputs"]["pose"]["travel"] == "0.2 cm"
        normalized = api.request("overlay?result=" + unitful.id)
        schema("overlay").validate(normalized)
        assert normalized["model"] == model and normalized["pose"] == {"travel": 2}
        assert normalized["pair"] == ["base/all", "slide/all"] and normalized["min_gap_mm"] == pytest.approx(4)
        engine = call("asm.pose", asm=model, pose=pose).unwrap().data["transforms"]["rows"]
        actual = api.request("pose", {**target, "pose": pose})
        for name, translation, rotation in engine:
            assert [r[3] for r in actual["placements"][name][:3]] == translation
            assert rotation == [0, 0, 0]
        assert actual["values"] == pose
        compact = api.request("pose?model=assembly@v1&pose=%7B%22travel%22%3A1%7D")
        assert compact == actual
        assert compact["matrices"][compact["parts"].index("slide")][12:15] == [13, 0, 0]
        motion = api.request("motion?model=assembly@v1&joint=travel&from=0&to=0.4cm&n=5")
        assert motion["values"] == [0, 1, 2, 3, 4] and motion["unit"] == "mm"
        assert motion["frames"][1] == compact["matrices"]
        assert [row[motion["parts"].index("slide")][12] for row in motion["frames"]] == [12, 13, 14, 15, 16]
        for n in (False, 1, 722):
            api.request("motion", {**target, "joint": "travel", "from": 0, "to": 4, "n": n}, status=422)
        api.request("pose", {**target, "pose": {"travel": 5}}, status=422)
        api.request("pose", {**target, "pose": {"unknown": 0}}, status=422)
        ref = "slide/cube.top"
        props = api.request("props", {**target, "pose": pose, "refs": [ref]})["items"][0]
        assert props["area_mm2"] == 100 and props["centroid_mm"] == [13, 0, 10]
        note = {
            **target,
            "pose": pose,
            "action": "add",
            "base_rev": 0,
            "ref": ref,
            "text": "Check this face",
            "at_mm": props["centroid_mm"],
        }
        created = api.request("notes", note)
        pin = created["notes"][0]
        assert created["rev"] == 1 and pin["verified"] and "sig" not in pin
        assert pin["hash"] == index["hash"] and pin["pose"] == pose
        assert api.request("notes", note, status=409)["error"]["code"] == "E_VIEW_STALE_REV"
        rows = call("viewer.notes").unwrap().data["notes"]["rows"]
        assert rows[0][:6] == [pin["id"], 1, model + "::" + ref, note["at_mm"], pose, note["text"]]
        call("viewer.notes", answer=[pin["id"]], reply="Checked", done=False).unwrap()
        updated = api.request("state")["notes"]
        assert updated["rev"] == 2 and updated["notes"][0]["reply"] == "Checked"
        final = api.request("notes", {"action": "done", "base_rev": 2, "id": pin["id"]})
        assert final["rev"] == 3 and final["notes"][0]["status"] == "done"
    assert call("viewer.notes").unwrap().data["open_count"] == 0


def test_timed_out_worker_can_restart(ws, tmp_path):
    assembly()
    args = {"root": str(ws.root), "hash": ws.resolve("assembly@v1").hash, "args": {"pose": {"travel": 2}}}
    # A fresh Python worker must import the CAD kernel before processing its first job.
    worker = Worker(tmp_path, timeout=0.001)
    try:
        with pytest.raises(ViewerError) as err:
            worker.submit("pose", **args)
        assert err.value.status == 503 and err.value.error["code"] == "E_VIEW_WORKER"
        worker.timeout = 90
        assert worker.submit("pose", **args)["values"] == {"travel": 2}
    finally:
        worker.close()
    with pytest.raises(ViewerError, match="closed"):
        worker.submit("pose", **args)
