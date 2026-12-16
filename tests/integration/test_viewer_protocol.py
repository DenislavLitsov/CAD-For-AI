"""Check the viewer protocol against the real loopback server and geometry workers."""

from __future__ import annotations

import base64
import http.client
import io
import json
import runpy
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from cad_for_ai import call
from cad_for_ai.core.execute import in_process
from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer.server import SCHEMA_FILES, Server

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]
SCHEMAS = ROOT / "viewer/schemas"
DOC = json.loads((SCHEMAS / "viewer-api-1.json").read_text("utf8"))
TYPES = DOC["components"]["schemas"]


def check(schema, value):
    validator = pytest.importorskip("jsonschema").Draft202012Validator
    if schema.get("$ref", "").startswith("./"):
        name = schema["$ref"][2:]
        assert name in SCHEMA_FILES
        schema = json.loads((SCHEMAS / name).read_text("utf8"))
    instance = validator({"components": DOC["components"], **schema})
    errors = list(instance.iter_errors(value))
    if errors:
        # Never put session secrets, user file names or backup contents into test output.
        details = [(".".join(map(str, e.absolute_path)), e.validator, str(e.validator_value)[:160]) for e in errors[:5]]
        pytest.fail(f"Invalid viewer payload: {details}")


def test_contract_is_current_local_and_complete():
    generator = runpy.run_path(str(ROOT / "tools/gen_viewer_api.py"))
    assert DOC == generator["document"]()
    assert DOC["servers"] == [{"url": "/api/v1"}]
    assert DOC["security"] == [{"ViewerSession": []}]
    assert DOC["components"]["securitySchemes"]["ViewerSession"]["name"] == "X-CadForAI-Session"
    validator = pytest.importorskip("jsonschema").Draft202012Validator
    for schema in TYPES.values():
        validator.check_schema(schema)
    names = set()
    for path, routes in DOC["paths"].items():
        for method, operation in routes.items():
            assert operation["operationId"] not in names
            names.add(operation["operationId"])
            if path == "/session":
                assert operation["security"] == []
            else:
                assert "security" not in operation
            if method != "get":
                assert {"$ref": "#/components/parameters/Origin"} in operation["parameters"]
            assert operation["responses"]["default"] == {"$ref": "#/components/responses/Failure"}
            for section in [operation.get("requestBody", {}), operation["responses"]["200"]]:
                for item in section.get("content", {}).values():
                    validator.check_schema(item["schema"])
    assert len(names) >= 60

    def refs(value):
        if isinstance(value, dict):
            if "$ref" in value:
                key = value["$ref"]
                if key.startswith("./"):
                    assert key[2:] in SCHEMA_FILES
                else:
                    assert key.startswith("#/components/")
                    found = DOC
                    for part in key[2:].split("/"):
                        found = found[part]
                    assert found
            for item in value.values():
                refs(item)
        elif isinstance(value, list):
            for item in value:
                refs(item)

    refs(DOC)


class Client:
    def __init__(self, server):
        self.server = server
        self.origin = f"http://127.0.0.1:{server.server_port}"
        self.secret = ""

    def request(self, route, payload=None, *, status=200, method=None, action=None, raw=None, auth=True):
        name = action or route.split("?", 1)[0]
        verb = method or ("post" if payload is not None or raw is not None else "get")
        endpoint = DOC["paths"]["/" + name][verb]
        headers = {"Origin": self.origin}
        if auth and self.secret:
            headers["X-CadForAI-Session"] = self.secret
        if payload is not None:
            if status == 200:
                check(endpoint["requestBody"]["content"]["application/json"]["schema"], payload)
            raw = json.dumps(payload, ensure_ascii=True).encode()
            headers["Content-Type"] = "application/json"
        elif raw:
            headers["Content-Type"] = "application/octet-stream" if name == "upload" else "application/json"
        conn = http.client.HTTPConnection(*self.server.server_address, timeout=100)
        try:
            conn.request(verb.upper(), "/api/v1/" + route, raw, headers)
            res = conn.getresponse()
            assert res.status == status, (name, res.status, status)
            assert res.headers["Cache-Control"] == "no-store"
            mime = res.headers.get_content_type()
            if mime == "text/event-stream":
                event = {}
                while line := res.readline().decode().strip():
                    key, _, value = line.partition(": ")
                    event[key] = value
                message = json.loads(event["data"])
                check(endpoint["x-event-schema"], message)
                assert event["event"] == message["ev"] and event["id"].partition(":")[2].isdigit()
                return message
            body = res.read()
            assert int(res.headers["Content-Length"]) == len(body)
            if status != 200:
                error = json.loads(body)
                check(TYPES["Error"], error)
                return error["error"]["code"]
            response = endpoint["responses"]["200"]
            schema = response["content"][mime]["schema"]
            if mime == "application/json":
                data = json.loads(body)
                check(schema, data)
                return data
            if mime == "text/plain":
                check(schema, body.decode())
            if "headers" in response:
                report = json.loads(res.headers["X-CadForAI-Report"])
                check(response["headers"]["X-CadForAI-Report"]["content"]["application/json"]["schema"], report)
                assert res.headers["Content-Disposition"] == "attachment"
                if "bytes" in report:
                    assert report["bytes"] == len(body)
                return body, report
            return body
        finally:
            conn.close()

    def login(self):
        code = parse_qs(urlsplit(self.server.issue_url()).query)["t"][0]
        self.secret = self.request("session", {"code": code})["secret"]
        return code


@pytest.fixture
def local(ws, tmp_path, monkeypatch):
    home = tmp_path / "local protocol"
    for key in (
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "XDG_STATE_HOME",
        "XDG_CONFIG_HOME",
        "COPILOT_HOME",
        "CODEX_HOME",
    ):
        monkeypatch.setenv(key, str(home / key))
    with Server(ws.root, projects_dir=home / "projects") as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield Client(server)
        finally:
            server.shutdown()
            thread.join(5)


def test_instance_listing_and_stop_respect_the_reviewed_connection(local):
    from cad_for_ai.viewer.instances import Controller

    server = local.server
    server.controller = Controller(server, None)
    assert local.request("instances", status=401) == "E_VIEW_SESSION"
    local.login()
    listing = local.request("instances")
    current = listing["current"]
    assert current == server.project.inst
    assert len(listing["viewers"]) == 1
    assert {"port", "pid", "key", "secret", "path"}.isdisjoint(listing["viewers"][0])
    assert not listing["viewers"][0]["busy"]
    payload = {"ids": [current], "idleOnly": False}
    for data in ({"ids": []}, {"ids": [current] * 2, "idleOnly": False}, dict(payload, idleOnly=True)):
        assert local.request("instances", data, status=400) == "E_VIEW_INPUT"
    old = "a" * 16
    assert local.request("instances", dict(payload, ids=[old]))["results"] == [{"id": old, "status": "changed"}]
    with server.request_project(local.secret, stream=False):
        assert local.request("instances", payload, status=409) == "E_VIEW_BUSY"
    with server.request_project(local.secret, stream=True):
        local.login()
        assert local.request("instances", payload, status=409) == "E_VIEW_BUSY"
        assert not server.stopping.is_set()
    assert local.request("instances", payload)["results"] == [{"id": current, "status": "stopping"}]
    assert server.stopping.is_set()


def test_session_schema_state_events_and_faults(local):
    get = local.request
    assert get("state", status=401) == "E_VIEW_SESSION"
    code = local.login()
    assert get("session", {"code": code}, status=401) == "E_VIEW_SESSION"
    for name in SCHEMA_FILES:
        route = "schemas/" + name
        assert get(route, action="schemas/{name}", auth=False, status=401) == "E_VIEW_SESSION"
        assert get(route, action="schemas/{name}") == json.loads((SCHEMAS / name).read_text("utf8"))
    assert get("schemas/unknown.json", action="schemas/{name}", status=404) == "E_REF_NOT_FOUND"
    assert get("hello")["protocol"] == 1
    state = get("state")
    assert state["folder"]["writable"] and state["models"] == []
    assert get("events?after=other:0") == {"ev": "reset"}
    assert get("events?after=" + state["inst"] + ":999999999")["ev"] == "reset"
    state = get("state")
    local.server.project.post({"ev": "sessions"})
    assert get("events?after=" + state["inst"] + ":" + str(state["seq"]))["ev"] == "sessions"
    assert not get("focus/dismiss", {"id": "0" * 24})["dismissed"]
    assert get("ai-folder", {"move": False})["active"]
    for action in ("alive", "focus", "bye"):
        assert get(action, {}) == {"ok": True}
    assert get("prefs")["theme"] in ("system", "light", "dark")
    assert get("prefs", {"mouse": "pan"}, method="put")["mouse"] == "pan"
    assert b"protocol=1" in get("diagnostics")
    assert get("explain?op=asm.pose")["op"] == "asm.pose"
    for body in [
        b'{"active":true,"active":false,"base_rev":0}',
        b'{"active":false,"base_rev":0,"item":{"a":1,"a":2}}',
        b'{"active":false,"base_rev":0,"extra":NaN}',
        b'{"active":false,"base_rev":0,"extra":1e999}',
        b'{"active":false,"base_rev":0,"extra":-Infinity}',
        b'{"active":false,"base_rev":0,"bad":"\xff"}',
        b'{"active":false,"base_rev":0,"bad":' + b"[" * 65 + b"]" * 65 + b"}",
        b'{"active":false,"base_rev":0,"bad":' + b"[" * 2000 + b"]" * 2000 + b"}",
    ]:
        assert get("selection", method="put", raw=body, status=400) == "E_VIEW_INPUT"
    assert get("history?model=a&model=b", status=400) == "E_VIEW_INPUT"
    assert get("state")["selection"]["rev"] == 0
    assert get("connect")["canManage"]
    assert get("connect/codex", {"action": "preview"}, action="connect/{client}")["client"] == "codex"
    assert get("connect/codex", {"action": "backups"}, action="connect/{client}")["backups"] == []
    old = local.secret
    active = get("project", {"new": "Second folder"})
    assert active["secret"] != old
    assert get("state", status=401) == "E_VIEW_SESSION"
    local.secret = active["secret"]
    assert get("state")["inst"] != state["inst"]


def test_local_history_and_thumbnail_contract(local, ws):
    from PIL import Image

    get = local.request
    local.login()
    listing = get("fs?" + urlencode({"path": str(ws.root)}))
    assert listing["path"] == ws.root.as_posix()
    buffer = io.BytesIO()
    Image.new("RGB", (320, 200)).save(buffer, format="PNG")
    url = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
    assert get("thumbnail", {"image": url}, method="put")["ok"]
    row = get("recent")["items"][0]
    assert row["thumbnail"] == url
    assert get("recent", {"id": row["id"], "pinned": True})["items"][0]["pinned"]
    assert get("recent/" + row["id"], method="delete", action="recent/{id}")["items"] == []
    assert ws.root.is_dir()


@pytest.mark.brep
def test_first_enclosure_notification_already_exposes_the_complete_assembly(local, ws, monkeypatch):
    """Make the viewer read at the first event, before the writer can notify the other roles."""
    from cad_for_ai.core.workspace import Workspace

    local.login()
    received = []
    notify = Workspace._model_event

    def observe(self, name, entries, **kwargs):
        notify(self, name, entries, **kwargs)
        if name.startswith("sliding") and not received:
            received.append(local.request("state")["models"])

    monkeypatch.setattr(Workspace, "_model_event", observe)
    with in_process():
        made = call("gen.enclosure", inner_mm=[50, 30, 20], lid="slide", save_as="sliding", workspace=ws.root)
    assert made.ok, made.error
    (snapshot,) = received
    visible = {m["name"]: m["versions"][-1] for m in snapshot if not m["versions"][-1].get("intermediate")}
    assert set(visible) == {"sliding", "sliding-lid", "sliding-base"}
    assert {row["result"] for row in visible.values()} == {made.id}
    assert visible["sliding"]["kind"] == "asm"
    capture = local.request("view", {"model": "sliding", "v": visible["sliding"]["v"]})
    assert capture["hash"] == visible["sliding"]["hash"]
    table = local.request(capture["index"].removeprefix("/api/v1/"), action="blob/{name}")["joints"]
    (joint,) = [dict(zip(table["cols"], row, strict=True)) for row in table["rows"]]
    assert joint["name"] == "lid_slide" and joint["range"] == [0, 52]


def test_display_selection_notes_and_pose_contract(local, ws):
    get = local.request
    local.login()
    h = ws.save(fixture_model("cube")[0], "sample", op="test", result=None)
    src = {"model": "sample", "v": 1}
    current = {**src, "hash": h.hash}
    visible = get("view", src)
    assert visible["hash"] == h.hash and not visible["preview"]
    index = get(visible["index"].removeprefix("/api/v1/"), action="blob/{name}")
    assert index["q"] == visible["q"] and index["hash"] == h.hash
    assert get(visible["glb"].removeprefix("/api/v1/"), action="blob/{name}").startswith(b"glTF")
    assert get("history?model=sample")[0]["hash"] == h.hash
    assert get("props", {**src, "refs": ["cube.top"]})["items"][0]["area_mm2"] == pytest.approx(100)
    assert get("props?model=sample@v1&refs=cube.top")["items"][0]["area_mm2"] == pytest.approx(100)
    assert get("measure", {**src, "refs": ["cube.top", "cube.bottom"]})["distance_mm"] == pytest.approx(10)
    assert get("section", {**src, "axis": "z", "level_mm": 4})["area_mm2"] == pytest.approx(100)
    with in_process():
        report = call("check.fdm", model="sample@v1", workspace=ws.root)
    assert report.ok
    overlay = get("overlay?result=" + report.id)
    assert overlay["result"] == report.id and overlay["model"] == "sample@v1"
    with in_process():
        length = call("measure.distance", a="sample::cube.top", b="sample::cube.bottom", workspace=ws.root)
        assert length.ok and call("viewer.focus", result=length.id, workspace=ws.root).ok
    dimension = get("overlay?result=" + length.id)
    assert dimension["model"] == "sample@v1"
    assert dimension["dimension"]["distance_mm"] == pytest.approx(10)
    assert get("state")["focus"]["dimension"] == dimension["dimension"]
    mapped = get("surface-map", {**src, "expected": h.hash, "mode": "thickness", "limit_mm": 1.0, "samples": 2000})
    assert mapped["hash"] == h.hash and mapped["data"]["sampled"] > 0
    draft = get("surface-map", {**src, "expected": h.hash, "mode": "draft", "pull": "-z", "min_draft_deg": 2})
    assert draft["data"]["area_below_mm2"] == pytest.approx(400)
    assert draft["data"]["negative_area_mm2"] == pytest.approx(100)
    assert len(draft["data"]["faces"]) == 6
    selected = {"base_rev": 0, **current, "items": [{"kind": "face", "ref": "cube.top", "at_mm": [0, 0, 10]}]}
    assert get("selection", selected, method="put")["verified"]
    assert get("selection", selected, method="put", status=409)
    assert not get("selection", {"base_rev": 1, "active": False}, method="put")["active"]
    record = get("notes", {"action": "add", "base_rev": 0, **current, "at_mm": [0, 0, 10], "text": "Keep top"})
    nid = record["notes"][0]["id"]
    for change in (
        {"action": "edit", "text": "Check top"},
        {"action": "comment", "text": "Confirm the width too"},
        {"action": "done"},
        {"action": "reopen"},
        {"action": "delete"},
    ):
        record = get("notes", {**change, "base_rev": record["rev"], "id": nid})
    revived = get("notes", {"action": "undo-delete", "base_rev": record["rev"], "token": record["undo"]["token"]})
    assert revived["notes"][0]["id"] == nid
    assert revived["notes"][0]["thread"][0]["text"] == "Confirm the width too"
    bookmark = {
        **current,
        "action": "save",
        "base_rev": 0,
        "label": "Interior",
        "appearance": {"mode": "studio", "angle": -45, "stripes": 12, "ambient": True},
        "camera": {
            "eye_mm": [120, -160, 80],
            "target_mm": [0, 0, 2],
            "up": [0, 0, 1],
            "ortho": False,
            "fov_deg": 30,
            "zoom": 1,
        },
        "hidden": [],
        "explode": 0,
        "pose": {},
        "flags": {
            "xray": False,
            "edges": True,
            "grid": True,
            "section": True,
            "flip": False,
            "axis": "z",
            "level": 0.5,
            "box": [0.1] * 3 + [0.9] * 3,
        },
    }
    view = get("views", bookmark)["views"][0]
    assert view["appearance"] == bookmark["appearance"]
    assert get("views?id=" + view["id"]) == view
    assert get("views", {"action": "delete", "id": view["id"], "base_rev": 1})["views"] == []
    assert get("state")["notes"] == revived
    saved = ws.save(fixture_model("asm_hinge")[0], "hinge", op="test", result=None)
    hinge = {"model": "hinge", "v": 1}
    assert len(get("pose", {**hinge, "pose": {"hinge": 30}})["parts"]) == 2
    motion = get("motion", {**hinge, "joint": "hinge", "from": 0, "to": 35, "n": 3})
    assert motion["values"] == [0, 17.5, 35]
    assert get("pose?model=hinge@v1")["parts"] == ["base", "lid"]
    assert get("motion?model=hinge@v1&joint=hinge&from=0&to=35&n=3")["values"] == motion["values"]
    removed = get("remove-part", {"name": "hinge", "v": 1, "expected": saved.hash, "part": "lid"})
    assert removed["v"] == 2 and removed["removedJoints"] == ["hinge"]


def test_solver_fields_preserve_real_nodes_and_reject_other_revisions(local, ws):
    import numpy as np

    local.login()
    with in_process():
        source = call("mesh.primitive", shape="box", size_mm=[40, 8, 6], feature="beam", save_as="beam")
        assert source.ok
        solve = call(
            "fe.voxel_static",
            model="beam",
            voxel_mm=2,
            material="material:pla",
            fixtures=["beam.side[-x]"],
            loads=[{"at": "beam.side[+x]", "force_n": [0, 0, -12]}],
        )
        assert solve.ok
        changed = call("mesh.primitive", shape="box", size_mm=[55, 8, 6], feature="beam", save_as="beam")
        assert changed.ok
    original = ws.resolve("beam@v1")
    payload = {"result": solve.id, "model": "beam", "v": 1, "expected": original.hash}
    assert local.request("field", payload, auth=False, status=401) == "E_VIEW_SESSION"
    assert local.request("field", {**payload, "path": "other"}, status=400) == "E_VIEW_INPUT"
    assert local.request("field", {**payload, "result": "unavailable"}, status=400) == "E_VIEW_INPUT"
    assert local.request("field", {**payload, "result": source.id}, status=422) == "E_MODEL_INVALID"
    assert local.request("field", {**payload, "v": 2}, status=409) == "E_VIEW_STALE_REV"
    assert (
        local.request("field", {**payload, "v": 2, "expected": ws.resolve("beam@v2").hash}, status=409)
        == "E_VIEW_STALE_REV"
    )
    report = ws.result(solve.id)
    data = local.request("field", payload)
    assert data["hash"] == original.hash and data["model"] == "beam@v1" and data["part"] is None
    assert data["nodes"] == len(data["rows"]) == 420 and data["mode"] == "model"
    assert data["voxel_mm"] == 2 and data["verdict"] == report["verdict"]
    assert data["accuracy"]["stress_rel"] == report["accuracy"]["stress_rel"]
    assert "W_LOW_RESOLUTION" in data["warnings"]
    rows = np.asarray(data["rows"])
    assert np.array_equal(rows[:, 0], np.arange(420))
    with np.load(ws.root / report["files"]["field"], allow_pickle=False) as archive:
        np.testing.assert_allclose(rows[:, 1:4], archive["node_xyz"], atol=1e-6)
        np.testing.assert_allclose(rows[:, 4], archive["von_mises_mpa"], rtol=1e-6)
        np.testing.assert_allclose(rows[:, 5], np.linalg.norm(archive["u_mm"], axis=1), rtol=1e-6)
    assert rows[:, 4].max() == pytest.approx(8.91055782, rel=1e-4)
    assert rows[:, 5].max() == pytest.approx(0.50596935, rel=1e-4)
    assert not ({"inputs", "files", "params", "path", "key"} & data.keys())
    # The viewer needs only the bounded numerical table. Removing the full
    # audit archive from this temporary fixture cannot change its display.
    (ws.root / report["files"]["field"]).unlink()
    assert local.request("field", payload) == data
    table = ws.root / report["files"]["field_samples"]
    saved = table.read_bytes()
    table.write_bytes(saved.replace(b'"nodes":420', b'"nodes":421'))
    assert local.request("field", payload, status=422) == "E_MODEL_INVALID"
    table.unlink()
    assert local.request("field", payload, status=404) == "E_REF_NOT_FOUND"


@pytest.mark.parametrize("kernel", [pytest.param("brep", marks=pytest.mark.brep), "mesh"])
def test_field_origin_and_ranges_on_pinned_geometry(local, ws, kernel):
    import numpy as np

    local.login()
    with in_process():
        source = call(
            "part.primitive" if kernel == "brep" else "mesh.primitive",
            shape="box",
            size_mm=[18, 10, 8],
            feature="testpad",
            save_as="testpad",
        )
        ref = source.models["out"]
        target = call("model.transform", model=ref, translate_mm=[121, -52, 36], save_as="moved").models["out"]
        applied = call(
            "fe.voxel_static",
            model=target,
            voxel_mm=2,
            material="material:pla",
            fixtures=["testpad.side[-x]"],
            loads=[{"at": "testpad.side[+x]", "force_n": [0, 0, -0.5]}],
        )
        assert applied.ok
    handle = ws.resolve(target)
    assert handle.kind == kernel
    payload = {"result": applied.id, "model": "moved", "v": 1, "expected": handle.hash}
    field = local.request("field", payload)
    points = np.array(field["rows"])
    assert np.mean(points[:, 1:3], axis=0) == pytest.approx([121, -52], abs=1e-5)
    assert points[:, 4].max() == ws.result(applied.id)["data"]["max_von_mises_mpa"]
    assert points[:, 5].max() == ws.result(applied.id)["data"]["max_disp_mm"]


@pytest.mark.parametrize("width", [4, 6])
def test_printed_field_replays_registered_voxels_on_the_saved_model(local, ws, width):
    import numpy as np

    local.login()
    model = ws.save(fixture_model("box", x_mm=width, y_mm=width, z_mm=2)[0], "coupon", op="test", result=None)
    with in_process():
        outcome = call(
            "fe.voxel_static",
            model=str(model),
            mode="printed",
            toolpath=f"fixture:gcode_box:x_mm={width},y_mm={width},z_mm=2",
            material="material:pla",
            voxel_mm=0.2,
            fixtures=["box.bottom"],
            loads=[{"at": "box.top", "force_n": [0, 0, 1]}],
        )
    assert outcome.ok, outcome.error
    result = local.request("field", {"model": "coupon", "v": 1, "expected": model.hash, "result": outcome.id})
    assert result["mode"] == "printed" and result["part"] is None
    nodes = np.array(result["rows"])
    expected_nodes = (5 * width + 1) ** 2 * 11
    assert result["nodes"] == expected_nodes
    if width == 4:
        assert len(nodes) == 4851
    else:
        assert 8188 <= len(nodes) <= 8192 < expected_nodes
    with np.load(ws.root / ws.result(outcome.id)["files"]["field"], allow_pickle=False) as archive:
        ids = nodes[:, 0].astype(int)
        np.testing.assert_allclose(nodes[:, 1:4], archive["node_xyz"][ids], atol=1e-6)
        np.testing.assert_allclose(nodes[:, 4], archive["von_mises_mpa"][ids], rtol=1e-6)
        assert np.min(nodes[:, 1:4], axis=0) == pytest.approx([-width / 2, -width / 2, 0], abs=0.201)
        assert np.max(nodes[:, 1:4], axis=0) == pytest.approx([width / 2, width / 2, 2], abs=0.201)


def test_plates_downloads_and_history_contract(local, ws):
    get = local.request
    local.login()
    shape = fixture_model("cube")[0]
    h = ws.save(shape, "block", op="test", result=None)
    pin = {"model": "block", "v": 1, "expected": h.hash}
    action = {"name": "block", "v": 1, "expected": h.hash}
    for ext in ("stl", "3mf"):
        data, report = get("export", {**pin, "format": ext})
        assert report["hash"] == h.hash and report["units"] == "mm"
        if ext == "stl":
            assert len(data) == 84 + 50 * report["tris"]
        else:
            assert data.startswith(b"PK")
        imported = get("upload?name=cube." + ext, raw=data)
        display = get("view", {"file": imported["file"]})
        source = {"file": imported["file"], "expected": display["hash"], "name": "imported_" + ext}
        assert get("import", source)["hash"] == display["hash"]
    assert get("export", {**pin, "expected": "0" * 64, "format": "stl"}, status=409) == "E_VIEW_STALE_REV"
    assert get("slicers")["slicers"]
    machine = {"id": "bed_local", "bed_mm": [180, 190, 200], "nozzle_mm": 0.4}
    assert get("printers", machine)["id"] == machine["id"]
    assert any(p["id"] == machine["id"] for p in get("slice-profiles")["printers"])
    plate = {"items": [{"id": "block", "source": pin}], "bed_mm": [180, 190, 200], "edge_mm": 4, "gap_mm": 5}
    layout = get("plate/check", plate)
    assert layout["ready"] and layout["min_gap_mm"] is None
    saved = get("plate/save", {**plate, "name": "bed", "reviewed": layout["hash"]})
    assert get("plate/open", {"model": "bed", "v": 1, "expected": saved["hash"]}) == layout
    assert get("trash", action)["trashed"]
    assert not get("untrash", action)["trashed"]
    next_version = ws.save(fixture_model("box")[0], "block", op="test", result=None)
    assert get("compare", {"model": "block", "v": 2, "against": 1})["current"] == next_version.hash
    assert get("restore", {**action, "latest": 2})["v"] == 3
    assert get("state")["folder"]["writable"]


@pytest.mark.slicer
@pytest.mark.parametrize("slicer", ["orca", "prusa"])
def test_real_slicer_report_and_review_contract(local, ws, slicer):
    get = local.request
    local.login()
    if not any(row["id"] == slicer and row["available"] for row in get("slicers")["slicers"]):
        pytest.skip(f"{slicer} not installed")
    saved = ws.save(fixture_model("cube")[0], "part", op="test", result=None)
    body, report = get("slice", {"model": "part", "v": 1, "expected": saved.hash, "slicer": slicer})
    assert report["layers"] == 50 and b"G1 " in body
    review = report["review"]
    info = get("slice-review/" + review, action="slice-review/{id}")
    assert len(info["layers"]) == 50 and info["saved"] is None
    path = get("slice-review/" + review + "/0", action="slice-review/{id}/{index}")
    assert path and len(path) == 24 * info["layers"][0]["moves"]
    assert get("slice-review/save", {"id": review})["folder"]
