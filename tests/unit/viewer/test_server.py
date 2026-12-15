"""Exercise the local viewer over an actual loopback socket."""

import errno
import http.client
import json
import threading
import time
from contextlib import closing
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from cad_for_ai.viewer.server import Server


@pytest.fixture
def service(ws, tmp_path, monkeypatch):
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "CODEX_HOME", "COPILOT_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(key, str(tmp_path / key))
    static = tmp_path / "site"
    static.mkdir()
    (static / "index.html").write_text("<h1>Viewer</h1>", encoding="utf-8")
    with Server(ws.root, static=static, projects_dir=tmp_path / "Projects") as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(3)


def request(server, method, path, code=None, payload=None, **headers):
    with_conn = http.client.HTTPConnection(*server.server_address, timeout=60)
    try:
        if code:
            headers["X-CadForAI-Session"] = code
        if method != "GET":
            headers.setdefault("Origin", f"http://127.0.0.1:{server.server_port}")
        with_conn.request(method, path, body=json.dumps(payload) if payload else None, headers=headers)
        resp = with_conn.getresponse()
        data = resp.read()
        if resp.headers["Content-Type"].startswith("application/json"):
            data = json.loads(data)
        return resp.status, data, resp.headers
    finally:
        with_conn.close()


def login(service):
    link = urlsplit(service.issue_url())
    code = parse_qs(link.query)["t"][0]
    response = request(service, "POST", "/api/v1/session", payload={"code": code})
    assert response[0] == 200
    return code, response[1]["secret"]


def test_saved_view_requests_are_private_versioned_and_read_only_when_appropriate(service, ws):
    from cad_for_ai.testing import fixture_model

    h = ws.save(fixture_model("cube")[0], "sample", op="test", result=None)
    _, secret = login(service)
    url = "/api/v1/views"
    assert request(service, "GET", url)[0] == 401
    response = request(service, "GET", url, secret)[1]
    assert response == {"views": [], "rev": 0, "ignored": 0}
    entry = {
        "action": "save",
        "base_rev": response["rev"],
        "model": "sample",
        "v": 1,
        "hash": h.hash,
        "label": "Home",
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
            "section": False,
            "level": 0.5,
            "axis": "z",
            "flip": False,
        },
    }
    assert request(service, "POST", url, payload=entry)[0] == 401
    status, stored, _ = request(service, "POST", url, secret, entry)
    assert status == 200 and stored["rev"] == 1
    view = stored["views"][0]
    assert view["available"] and view["hash"] == h.hash and "sig" not in view
    assert request(service, "POST", url, secret, entry)[0] == 409
    query = url + "?" + urlencode({"id": view["id"]})
    assert request(service, "GET", query, secret)[1] == view
    deletion = {"action": "delete", "id": view["id"], "base_rev": 1}
    service.project.read_only = True
    assert request(service, "POST", url, secret, deletion)[0] == 403
    assert request(service, "GET", query, secret)[1] == view
    service.project.read_only = False
    assert request(service, "POST", url, secret, deletion)[1]["views"] == []
    assert request(service, "GET", query, secret)[1]["error"]["code"] == "E_REF_NOT_FOUND"


def test_comparison_does_not_block_replacement_geometry(service, ws, monkeypatch):
    from cad_for_ai.testing import fixture_model

    _, secret = login(service)
    first, second = [ws.save(fixture_model("cube", size_mm=n)[0], "block", op="test", result=None) for n in (10, 12)]
    calls = []

    def inspect(job, **kwargs):
        calls.append((job, kwargs["earlier"], kwargs["hash"]))
        return {"ok": True}

    monkeypatch.setattr(service.project.quick, "submit", inspect)
    monkeypatch.setattr(
        service.project.bulk, "submit", lambda *a, **kw: pytest.fail("comparison occupied the display worker")
    )
    assert request(service, "POST", "/api/v1/compare", secret, {"model": "block", "v": 2, "against": 1})[0] == 200
    assert calls == [("compare", first.hash, second.hash)]


def test_plate_http_review_before_save(service, ws):
    from cad_for_ai.testing import fixture_model

    h = ws.save(fixture_model("cube")[0], "part", op="test", result=None)
    _, secret = login(service)
    row = {"id": "part", "source": {"model": "part", "v": 1, "expected": h.hash}}
    data = {"bed_mm": [220, 220, 250], "gap_mm": 5, "edge_mm": 2.5, "items": [row]}
    base = "/api/v1/plate/"
    assert request(service, "POST", base + "check", payload=data)[0] == 401
    status, preview, _ = request(service, "POST", base + "check", secret, data)
    assert status == 200 and preview["items"]["part"]["at_mm"] == [110, 110]
    submit = {**data, "reviewed": preview["hash"], "name": "bed"}
    assert request(service, "POST", base + "save", secret, {**submit, "edge_mm": 4})[0] == 409
    status, stored, _ = request(service, "POST", base + "save", secret, submit)
    assert status == 200 and stored["hash"] == preview["hash"]
    assert request(service, "POST", base + "save", secret, submit)[0] == 409
    assert (
        request(service, "POST", base + "open", secret, {"model": "bed", "v": 1, "expected": stored["hash"]})[1]
        == preview
    )


def test_review_routes_require_local_session_and_issued_token(service):
    _, secret = login(service)
    base = "/api/v1/slice-review/"
    profiles = "/api/v1/slice-profiles"
    token = "b" * 32
    for path in (profiles, base + token, base + token + "/0"):
        assert request(service, "GET", path)[0] == 401
    status, data, _ = request(service, "GET", profiles, secret)
    assert status == 200 and len(data["printers"]) == 2
    assert request(service, "GET", base + token, secret)[0] == 404
    assert request(service, "GET", base + token + "/0", secret)[0] == 404
    assert request(service, "POST", base + "save", secret, {"id": token})[0] == 404
    assert request(service, "POST", base + "save", secret, {"id": token, "path": "target"})[0] >= 400


def test_project_printer_requires_permission_and_never_replaces_files(service):
    _, secret = login(service)
    url = "/api/v1/printers"
    data = {"id": "bed_local", "bed_mm": [200, 230, 260], "nozzle_mm": 0.4}
    assert request(service, "POST", url, payload=data)[0] == 401
    assert request(service, "POST", url, secret, {**data, "path": "other.json"})[0] == 400
    status, saved, _ = request(service, "POST", url, secret, data)
    assert status == 200 and saved["id"] == "bed_local"
    assert request(service, "POST", url, secret, data)[0] == 409
    catalog = request(service, "GET", "/api/v1/slice-profiles", secret)[1]
    assert catalog["printers"][-1] == saved
    service.project.read_only = True
    assert request(service, "POST", url, secret, {**data, "id": "bed_new"})[0] == 403


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        (OSError(errno.ENOSPC, "disk full"), 507, "E_VIEW_STORAGE_FULL"),
        (PermissionError("locked"), 403, "E_VIEW_ACCESS"),
        (OSError(errno.EIO, "unavailable"), 422, "E_VIEW_STORAGE"),
    ],
)
def test_storage_errors_have_recovery_actions_without_paths(service, monkeypatch, failure, status, code):
    _, secret = login(service)
    failure.filename = "private-file"

    def fail(*args):
        raise failure

    monkeypatch.setattr(service.project.reviews, "save", fail)
    result, body, _ = request(service, "POST", "/api/v1/slice-review/save", secret, {"id": "0" * 32})
    assert result == status and body["error"]["code"] == code
    assert "private-file" not in str(body) and body["error"]["fix"]


def test_invalid_activity_does_not_hide_later_events(tmp_path):
    from cad_for_ai.viewer.project import _events

    log = tmp_path / "events.jsonl"
    valid = {"ev": "trash", "name": "foot", "v": 2, "trashed": True}
    log.write_text(
        "[" * 1100 + "]" * 1100 + '\n{"ev":"result","time":1e999}\n' + json.dumps(valid) + "\n",
        encoding="utf-8",
    )
    assert _events(log) == (log.stat().st_size, [valid])


def test_private_session(service):
    status, html, headers = request(service, "GET", "/")
    assert status == 200 and b"Viewer" in html
    assert headers["Referrer-Policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
    assert request(service, "GET", "/api/v1/state")[0] == 401
    first, secret = login(service)
    assert first != secret
    assert request(service, "POST", "/api/v1/session", payload={"code": first})[0] == 401
    assert request(service, "GET", "/api/v1/state", first)[0] == 401
    assert request(service, "GET", "/api/v1/hello", secret)[1]["protocol"] == 1
    assert request(service, "POST", "/api/v1/alive", secret, Origin="https://example.org")[0] == 403
    assert request(service, "GET", "/api/v1/state", secret, Host="example.org")[0] == 421
    assert request(service, "GET", "/api/v1/state", secret, **{"Sec-Fetch-Site": "cross-site"})[0] == 403
    assert request(service, "POST", "/api/v1/view", secret, payload={"file": "../part.stl"})[0] == 404
    assert request(service, "GET", "/assets/../index.html")[0] == 404
    assert request(service, "GET", "/api/v1/blob/unknown.json", secret)[0] == 404
    assert request(service, "POST", "/api/v1/notes", secret, **{"Content-Length": "2000000"})[0] == 413


def test_slicing_requires_a_private_session_and_fixed_server_side_paths(service, ws, tmp_path, monkeypatch):
    from pathlib import Path

    from cad_for_ai.testing import fixture_model
    from cad_for_ai.viewer.slicing import available_slicers

    model, _ = fixture_model("cube", size_mm=10)
    cube = ws.save(model, "cube", op="test", result=None)
    payload = {"model": "cube", "v": 1, "expected": cube.hash, "slicer": "orca"}
    route = "/api/v1/slice"
    outputs = []

    def fake(job, *, output, args, **_):
        assert job == "slice" and args == {"slicer": "orca", "expected": cube.hash}
        path = Path(output)
        assert path.is_relative_to(service.project.temp) and path.suffix == ".gcode"
        outputs.append(path)
        path.write_bytes(b";preview\n")
        return {"slicer": "orca", "layers": 50}

    monkeypatch.setattr(service.project.print_worker, "submit", fake)
    assert request(service, "GET", "/api/v1/slicers")[0] == 401
    assert request(service, "POST", route, payload=payload)[0] == 401
    _, secret = login(service)
    status, data, _ = request(service, "GET", "/api/v1/slicers", secret)
    assert status == 200 and data == {"slicers": available_slicers()}
    assert all(set(row) == {"id", "name", "available"} for row in data["slicers"])
    assert request(service, "POST", route, secret, payload, Origin="https://example.org")[0] == 403
    assert request(service, "POST", route, secret, {**payload, "expected": "0" * 64})[0] == 409
    assert request(service, "POST", route, secret, {k: v for k, v in payload.items() if k != "slicer"})[0] == 400
    outside = tmp_path / "outside.gcode"
    for extra in (
        {"slicer": "../other"},
        {"slicer": ["orca"]},
        {"exe": "custom"},
        {"args": ["--load", "custom"]},
        {"output": str(outside)},
        {"process": "slicer:custom"},
        {"overrides": {"post_process": "custom"}},
    ):
        assert request(service, "POST", route, secret, {**payload, **extra})[0] == 400
    assert not outputs and not outside.exists()
    status, body, headers = request(service, "POST", route, secret, payload)
    assert status == 200 and body == b";preview\n"
    assert headers["Content-Disposition"] == "attachment"
    assert json.loads(headers["X-CadForAI-Report"]) == {"slicer": "orca", "layers": 50}
    assert len(outputs) == 1


def test_home_does_not_claim_an_ai_folder(tmp_path):
    from cad_for_ai.core import link
    from cad_for_ai.viewer import home

    parent = tmp_path / "Projects"
    with Server(None, projects_dir=parent) as service:
        thread = threading.Thread(target=service.serve_forever, daemon=True)
        thread.start()
        try:
            _, secret = login(service)
            status, state, _ = request(service, "GET", "/api/v1/state", secret)
            assert status == 200 and state["home"] and state["projectsEnabled"]
            assert state["folder"]["root"] == "" and not state["folder"]["writable"]
            assert not state["models"] and not state["files"]
            assert not home.recent() and not link.viewer_active() and not link.last_ai()
            assert not link.viewers() and not parent.exists()
            assert request(service, "POST", "/api/v1/project", secret, {"sample": True})[0] == 403
            status, reply, _ = request(service, "POST", "/api/v1/project", secret, {"new": "Mount"})
            assert status == 200 and link.viewer_active().workspace == parent / "Mount"
            state = request(service, "GET", "/api/v1/state", reply["secret"])[1]
            assert not state["home"] and state["folder"]["name"] == "Mount"
        finally:
            service.shutdown()
            thread.join(3)


def test_local_picker_shows_only_directories_and_viewable_files(service, tmp_path):
    folder = tmp_path / "Wheel & box"
    folder.mkdir()
    (folder / "Drawing").mkdir()
    (folder / ".cadforai").mkdir()
    (folder / ".private.stl").write_bytes(b"hidden")
    (folder / "part.stl").write_bytes(b"model data")
    (folder / "key.txt").write_bytes(b"do not list")
    query = "/api/v1/fs?" + urlencode({"path": str(folder)})
    _, secret = login(service)
    assert request(service, "GET", query)[0] == 401
    status, data, _ = request(service, "GET", query, secret)
    assert status == 200 and data["path"] == folder.as_posix()
    assert data["canOpen"] and data["folders"] == [{"path": (folder / "Drawing").as_posix(), "name": "Drawing"}]
    assert data["files"] == [{"path": (folder / "part.stl").as_posix(), "name": "part.stl", "bytes": 10}]
    for path in ("../", "not/absolute", str(folder / "Drawing" / ".."), str(folder / "key.txt")):
        assert request(service, "GET", "/api/v1/fs?" + urlencode({"path": path}), secret)[0] == 400
    for path in (folder / "key.txt", folder / "Drawing"):
        assert request(service, "POST", "/api/v1/project", secret, {"file": str(path)})[0] == 400
    status, reply, _ = request(service, "POST", "/api/v1/project", secret, {"file": str(folder / "part.stl")})
    assert status == 200
    state = request(service, "GET", "/api/v1/state", reply["secret"])[1]
    assert state["folder"]["file"] == "part.stl" and not state["folder"]["writable"]
    assert len(state["files"]) == 1
    data = {"copy": "part.stl", "new": "Unreviewed", "expected": "0" * 64}
    assert request(service, "POST", "/api/v1/project", reply["secret"], data)[0] == 409
    assert not service.projects_dir.exists()


@pytest.mark.parametrize(
    ("record", "content"),
    [
        ("viewer/notes.json", "{"),
        ("names.json", '{"damaged":[{}]}'),
        ("names.json", '{"damaged":[]}'),
        ("names.json", '{"test":[{"v":1,"kind":"mesh","hash":"' + "a" * 64 + '","time":1e999}]}'),
        ("names.json", '{"test":[{"v":1,"kind":"mesh","hash":"' + "a" * 64 + '","trashed":"false"}]}'),
        ("names.json", json.dumps({"test": [{"v": 1, "kind": "mesh", "hash": "a" * 64}] * 2})),
        ("viewer/selection.json", "[]"),
        ("viewer/selection.json", '{"cadforai":1,"rev":2,"items":[],"extra":NaN}'),
    ],
)
def test_damaged_records_preserve_current_project_and_allow_read_only_recovery(service, tmp_path, record, content):
    from cad_for_ai.core import link

    original = service.project
    _, secret = login(service)
    damaged = tmp_path / "Unreadable"
    path = damaged / ".cadforai" / record
    path.parent.mkdir(parents=True)
    path.write_text(content, encoding="utf-8")
    (damaged / "spare.stl").write_bytes(b"preview")
    status, _, _ = request(service, "POST", "/api/v1/project", secret, {"path": str(damaged)})
    assert status == 422 and service.project is original
    state = request(service, "GET", "/api/v1/state", secret)[1]
    assert not state["problem"] and state["folder"]["writable"]
    with Server(damaged, projects_dir=service.projects_dir) as recovery:
        state = recovery.project.snapshot()
        assert state["problem"] and not state["folder"]["writable"]
        assert [f["path"] for f in state["files"]] == ["spare.stl"]
        assert link.viewer_active().workspace == original.root
    assert path.read_text(encoding="utf-8") == content


def test_stale_session_with_separate_body_packet_returns_auth_error(service):
    with closing(http.client.HTTPConnection(*service.server_address, timeout=3)) as conn:
        body = b'{"new":"Stale"}'
        conn.putrequest("POST", "/api/v1/project")
        conn.putheader("Origin", f"http://127.0.0.1:{service.server_port}")
        conn.putheader("X-CadForAI-Session", "expired")
        conn.putheader("Content-Length", str(len(body)))
        conn.endheaders()
        conn.send(body)
        response = conn.getresponse()
        assert response.status == 401
        assert json.loads(response.read())["error"]["code"] == "E_VIEW_SESSION"
    assert not (service.projects_dir / "Stale").exists()


def test_current_event_stream_flushes_before_the_first_change(service):
    """Some fetch clients expose response headers only after the first body bytes."""
    _, secret = login(service)
    with closing(http.client.HTTPConnection(*service.server_address, timeout=4)) as stream:
        project = service.project
        cursor = f"{project.inst}:{project.seq}"
        stream.request("GET", "/api/v1/events", headers={"X-CadForAI-Session": secret, "Last-Event-ID": cursor})
        response = stream.getresponse()
        assert response.status == 200 and response.headers.get_content_type() == "text/event-stream"
        line = response.readline()
        if line.startswith(b"id:"):
            # A real event may have arrived between taking the cursor and opening the socket.
            assert int(line.split(b":")[-1]) > int(cursor.split(":")[-1])
        else:
            assert line == b": connected\n" and response.readline() == b"\n"
            project.post({"ev": "sessions"})
            while line := response.readline():
                if line.startswith(b"id:"):
                    break
            assert line.startswith(b"id:") and response.readline().strip() == b"event: sessions"


def test_switch_separates_windows_streams_and_project_data(service):
    from cad_for_ai.core import link

    original = service.project
    _, first = login(service)
    _, other_tab = login(service)
    unused = parse_qs(urlsplit(service.issue_url()).query)["t"][0]
    stream = http.client.HTTPConnection(*service.server_address, timeout=5)
    stream.request("GET", "/api/v1/events", headers={"X-CadForAI-Session": other_tab})
    result = stream.getresponse()
    assert result.status == 200 and result.readline().startswith(b"id:")
    status, reply, _ = request(service, "POST", "/api/v1/project", first, {"new": "New plate"})
    assert status == 200, reply
    assert original.stopped.is_set() and not original.temp.exists()
    result.read()  # The old event stream must end without receiving any new workspace events.
    stream.close()
    assert request(service, "POST", "/api/v1/session", payload={"code": unused})[0] == 401
    for stale in (first, other_tab):
        assert request(service, "GET", "/api/v1/state", stale)[0] == 401
        assert request(service, "POST", "/api/v1/notes", stale, {"action": "add"})[0] == 401
        assert request(service, "POST", "/api/v1/project", stale, {"new": "Stale"})[0] == 401
    assert not (service.projects_dir / "Stale").exists()
    secret = reply["secret"]
    new = service.projects_dir / "New plate"
    assert link.viewer_active().workspace == new
    status, state, _ = request(service, "GET", "/api/v1/state", secret)
    assert status == 200 and state["projectsEnabled"] and state["folder"]["root"] == new.as_posix()
    assert state["inst"] != original.inst and state["models"] == [] and state["notes"]["notes"] == []
    assert not (new / ".cadforai").exists()
    rows = request(service, "GET", "/api/v1/recent", secret)[1]["items"]
    assert [r["path"] for r in rows] == [new.as_posix(), original.root.as_posix()]
    back = {"recent": rows[1]["id"]}
    assert request(service, "POST", "/api/v1/project", secret, back)[0] == 200
    assert link.viewer_active().workspace == original.root


def test_project_switch_refuses_inflight_writes_and_broken_paths(service, tmp_path):
    _, secret = login(service)
    original = service.project
    marker = tmp_path / "not_a_folder.stl"
    marker.write_bytes(b"test")
    for data in (
        {"new": "../outside"},
        {"new": False},
        {"path": "relative"},
        {"path": str(marker)},
        {"recent": "../test"},
        {"new": "No", "path": str(tmp_path)},
        {"newSample": 1},
    ):
        assert request(service, "POST", "/api/v1/project", secret, data)[0] == 400
    with service.request_project(secret, stream=False):
        assert request(service, "POST", "/api/v1/project", secret, {"new": "Busy"})[0] == 409
    assert not service.projects_dir.exists()
    assert service.project is original and not original.stopped.is_set()
    assert request(service, "GET", "/api/v1/state", secret)[0] == 200
    original.root.rename(original.root.with_name("relocated"))
    assert request(service, "GET", "/api/v1/state", secret)[0] == 410
    assert request(service, "GET", "/api/v1/recent", secret)[1]["items"][0]["available"] is False
    other = tmp_path / "Other"
    other.mkdir()
    assert request(service, "POST", "/api/v1/project", secret, {"path": str(other)})[0] == 200
    assert service.project.root == other and not original.root.exists()


def test_switch_preserves_busy_ai_choice(service, monkeypatch):
    from cad_for_ai.core import link

    original = service.project.root
    session = {"workspace": str(original), "following": True, "last_call": time.time(), "client": "Test"}
    monkeypatch.setattr(link, "sessions", lambda: [session])
    _, secret = login(service)
    status, reply, _ = request(service, "POST", "/api/v1/project", secret, {"new": "Second"})
    assert status == 200
    secret = reply["secret"]
    assert link.last_ai() == original
    assert not service.project.ai_state()["active"]
    assert request(service, "POST", "/api/v1/ai-folder", secret, {"move": False})[0] == 409
    assert request(service, "POST", "/api/v1/ai-folder", secret, {"move": True})[0] == 200
    assert link.viewer_active().workspace == service.project.root


def test_recent_and_prefs_are_local_authenticated_and_removable(service):
    _, secret = login(service)
    assert request(service, "GET", "/api/v1/recent")[0] == 401
    assert request(service, "GET", "/api/v1/prefs")[0] == 401
    update = {"theme": "dark", "shortcuts": False}
    assert request(service, "PUT", "/api/v1/prefs", secret, update, Origin="https://example.org")[0] == 403
    assert request(service, "PUT", "/api/v1/prefs", secret, {"allow_scripts": True})[0] == 400
    assert request(service, "PUT", "/api/v1/prefs", secret, update)[1] == update
    assert request(service, "GET", "/api/v1/prefs", secret)[1] == update
    resp = request(service, "GET", "/api/v1/recent", secret)[1]
    assert resp["prefs"] == update and resp["projectsDir"] == service.projects_dir.as_posix()
    uid = resp["items"][0]["id"]
    pinned = request(service, "POST", "/api/v1/recent", secret, {"id": uid, "pinned": True})
    assert pinned[1]["items"][0]["pinned"]
    assert request(service, "PUT", "/api/v1/thumbnail", secret, {"image": "bad"})[0] == 400
    assert request(service, "POST", "/api/v1/recent", secret, {"remove": uid})[1]["items"] == []
    assert service.project.root.exists() and service.project.available()


@pytest.mark.parametrize("file_only", [True, False])
def test_standalone_file_and_desktop_cannot_browse_history(ws, tmp_path, file_only):
    from cad_for_ai.viewer import home

    path = ws.root
    if file_only:
        path = tmp_path / "preview.stl"
        path.write_bytes(b"test")
    with Server(path, app="browser" if file_only else "desktop", projects_dir=tmp_path / "Projects") as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            _, secret = login(server)
            assert request(server, "GET", "/api/v1/state", secret)[1]["projectsEnabled"] is False
            assert request(server, "GET", "/api/v1/connect", secret)[1]["canManage"] is not file_only
            if file_only:
                for payload in (
                    {"action": "backups"},
                    {"action": "plan", "change": "restore", "backup": "ignored"},
                    {"action": "restore", "backup": "ignored", "revision": "a" * 64},
                ):
                    assert request(server, "POST", "/api/v1/connect/codex", secret, payload)[0] == 404
            assert request(server, "POST", "/api/v1/project", secret, {"new": "No"})[0] == 403
            assert request(server, "GET", "/api/v1/recent", secret)[0] == 404
            assert request(server, "GET", "/api/v1/fs", secret)[0] == 404
            assert request(server, "PUT", "/api/v1/prefs", secret, {"theme": "dark"})[0] == 404
            assert request(server, "PUT", "/api/v1/prefs", secret, {"mouse": "pan"})[0] == (404 if file_only else 200)
            assert not server.projects_dir.exists()
            assert [item["path"] for item in home.recent()] == ([] if file_only else [ws.root.as_posix()])
        finally:
            server.shutdown()
            thread.join(3)


def test_diagnostics_and_client_previews_are_local_and_read_only(service):
    _, secret = login(service)
    assert request(service, "GET", "/api/v1/connect")[0] == 401
    targets = request(service, "GET", "/api/v1/connect", secret)[1]["targets"]
    assert "codex" in {row["id"] for row in targets}
    path = "/api/v1/connect/codex"
    response = request(service, "POST", path, secret, {"action": "preview"})
    assert response[0] == 200 and "mcp_servers." in response[1]["settings"]
    assert request(service, "POST", path, secret, {"action": "add"})[0] == 404
    _, body, _ = request(service, "GET", "/api/v1/diagnostics", secret)
    assert b"protocol=1" in body
    assert secret.encode() not in body and service.project.root.as_posix().encode() not in body


def test_browser_changes_require_a_reviewed_client_and_exact_payload(service, monkeypatch):
    from cad_for_ai.viewer import connect

    calls = []
    revision = "f" * 64
    monkeypatch.setattr(connect, "detect", lambda: [{"id": "codex", "installed": True}])
    monkeypatch.setattr(connect, "preview", lambda name, action: {"client": name, "revision": revision})
    monkeypatch.setattr(connect, "reviewed", lambda *args: calls.append(args) or {"changed": True})
    _, secret = login(service)
    state = request(service, "GET", "/api/v1/connect", secret)[1]
    assert state["canManage"] and state["apps"][0]["installed"]
    path = "/api/v1/connect/codex"
    plan = request(service, "POST", path, secret, {"action": "plan", "change": "add"})
    assert plan[1]["revision"] == revision
    payload = {"action": "add", "revision": revision}
    for unsupported in ({"path": "/tmp"}, {"allow_scripts": True}, {"action": "restore"}, {"command": "custom"}):
        assert request(service, "POST", path, secret, {**payload, **unsupported})[0] == 404
    assert request(service, "POST", path, secret, payload, Origin="https://example.org")[0] == 403
    assert not calls
    assert request(service, "POST", path, secret, payload)[1]["changed"]
    assert calls == [("codex", "add", revision)]


def test_entry_restore_route_accepts_only_reviewed_local_ids(service, tmp_path, monkeypatch):
    from cad_for_ai.viewer import connect

    home = tmp_path / "recovery"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / "state"))
    file = home / ".cursor" / "mcp.json"
    file.parent.mkdir(parents=True)
    file.write_bytes(b'{"mcpServers":{"other":{"token":"confidential-test-value"}}}')
    assert connect.target("cursor").path == file
    _, secret = login(service)
    route = "/api/v1/connect/cursor"
    history = {"action": "backups"}
    assert request(service, "POST", route, payload=history)[0] == 401
    assert request(service, "POST", route, secret, history, Origin="https://example.org")[0] == 403
    connect.apply("cursor", "add")
    saved = connect.apply("cursor", "remove")["backup"]
    prior = file.read_bytes()
    _, data, _ = request(service, "POST", route, secret, history)
    assert data["client"] == "cursor" and data["backups"][0]["backup"] == saved
    assert set(data["backups"][0]) == {"backup", "action", "time", "created_file"}
    review = {"action": "plan", "change": "restore", "backup": saved}
    _, plan, _ = request(service, "POST", route, secret, review)
    assert plan["web_allowed"] and plan["change"] == "add"
    assert "confidential-test-value" not in json.dumps([data, plan])
    change = {"action": "restore", "revision": plan["revision"], "backup": saved}
    for fields in (
        {"action": "restore-file"},
        {"backup": ""},
        {"backup": "../config.json"},
        {"backup": None},
        {"backup": []},
        {"command": "ignored"},
        {"yes": True},
        {"allow_scripts": True},
        {"revision": "deadbeef"},
    ):
        assert request(service, "POST", route, secret, {**change, **fields})[0] in (400, 404, 422)
        assert file.read_bytes() == prior
    assert request(service, "POST", route, secret, change)[1]["changed"]
    assert "confidential-test-value" in file.read_text("utf8")
    assert request(service, "POST", route, secret, change)[0] == 422


def test_local_activity_descriptions_and_session_expiry(service, monkeypatch):
    from cad_for_ai.core import link

    _, secret = login(service)
    assert request(service, "GET", "/api/v1/explain?op=asm.pose")[0] == 401
    status, info, _ = request(service, "GET", "/api/v1/explain?op=asm.pose", secret)
    assert status == 200 and "assembly" in info["doc"].lower()
    assert request(service, "GET", "/api/v1/explain?op=invalid", secret)[0] == 404
    assert request(service, "GET", "/api/v1/explain?code=E_PARAM_RANGE", secret)[1]["code"] == "E_PARAM_RANGE"
    prior = service.project.last_focus
    assert request(service, "POST", "/api/v1/focus", secret, {})[0] == 200
    assert service.project.last_focus >= prior
    call = {"ev": "start", "op": "asm.pose", "call": "unit-1", "by": {"via": "mcp", "pid": 77}}
    monkeypatch.setattr(link, "sessions", lambda: [{"pid": 77}])
    service.project.post(call)
    service.project._expire_calls(time.monotonic() + 300)
    assert "unit-1" in service.project.running
    monkeypatch.setattr(link, "sessions", list)
    service.project._expire_calls(time.monotonic() + 300)
    assert not service.project.running
    assert any(event.get("error") == "Client disconnected" for _, event in service.project.events)
    uid = request(service, "GET", "/api/v1/recent", secret)[1]["items"][0]["id"]
    assert request(service, "DELETE", "/api/v1/recent/" + uid, secret)[1]["items"] == []
    assert service.project.root.is_dir()


def test_instance_reviews_do_not_refresh_idle_time_or_stop_busy_work(service):
    from cad_for_ai.viewer import instances

    _, secret = login(service)
    control = service.controller = instances.Controller(service, 30)
    service.last_seen -= 120
    before = service.last_seen
    peers = instances.discover()
    assert len(peers) == 1
    peer, row = peers[0]
    assert service.last_seen == before
    assert instances.stop(peers, {row["id"]}, apply=True, idle=1800)[0]["status"] == "recent"
    assert not service.stopping.is_set()
    with service.request_project(secret, stream=False):
        assert instances.stop(peers, {row["id"]}, apply=True)[0]["status"] == "busy"
        service.last_seen -= 60
        assert not control.expire()
    with service.request_project(secret, stream=True):
        assert peer.request("stop", expected=row["id"])["status"] == "connected"
        existing = instances.reuse(service.project.root, 0, open_browser=True)
        assert existing["status"] == "attached" and "url" not in existing
        service.last_seen -= 60
        assert not control.expire()
    assert not service.stopping.is_set()
    service.project.post({"ev": "start", "call": "pending"})
    assert not control.expire()
    service.project.post({"ev": "end", "call": "pending"})
    assert control.expire() and service.stopping.is_set()


def test_instance_directory_and_local_control_channel(service, monkeypatch):
    import os

    from cad_for_ai.viewer import instances

    control = service.controller = instances.Controller(service, None)
    _, secret = login(service)
    assert not control.expire()
    path = control.file
    assert set(json.loads(path.read_bytes())) == {"key", "port"}
    assert str(service.project.root).encode() not in path.read_bytes()
    stamp = time.time() - 600
    os.utime(path, (stamp, stamp))
    assert instances.discover() == []
    control.renew_at = 0
    control.renew()
    assert len(instances.discover()) == 1
    with monkeypatch.context() as m:
        m.setattr(instances, "owner_only", lambda _: False)
        assert instances.discover() == []
    fake = {"action": "stop", "nonce": "0" * 32, "time": int(time.time()), "expected": service.project.inst, "idle": 0}
    bad = {**fake, "mac": instances._mac(b"wrong", fake)}
    assert request(service, "POST", "/api/v1/control", secret, bad)[0] == 401
    info = {**fake, "action": "status"}
    signed = {**info, "mac": instances._mac(control.key, info)}
    assert request(service, "POST", "/api/v1/control", payload=signed)[0] == 200
    assert request(service, "POST", "/api/v1/control", payload=signed)[0] == 409
    assert not service.stopping.is_set()
    path.write_text('{"port":99999,"key":0}', encoding="utf-8")
    assert not instances.discover()


def test_isolated_preview_cannot_browse_or_stop_other_sessions(tmp_path):
    from cad_for_ai.viewer import instances

    path = tmp_path / "read only.stl"
    path.touch()
    with Server(path) as server:
        server.controller = instances.Controller(server, None)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            _, secret = login(server)
            assert request(server, "GET", "/api/v1/instances", secret)[0] == 403
            data = {"ids": ["a" * 16], "idleOnly": False}
            assert request(server, "POST", "/api/v1/instances", secret, data)[0] == 403
        finally:
            server.shutdown()
            thread.join(3)


def test_fresh_link_requires_a_local_owner_record(service):
    from cad_for_ai.core import link
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.viewer.diagnostics import fresh_link

    assert "mint" not in link.viewers()[0]
    assert request(service, "POST", "/api/v1/code", payload={"mint": "wrong"})[0] == 401
    with pytest.raises(CadError):
        fresh_link(service.project.root.parent)
    record = fresh_link(service.project.root)
    assert record["port"] == service.server_port
    code = parse_qs(urlsplit(record["url"]).query)["t"][0]
    assert request(service, "POST", "/api/v1/session", payload={"code": code})[0] == 200
    assert request(service, "POST", "/api/v1/session", payload={"code": code})[0] == 401


def test_busy_ai_requires_a_deliberate_switch(service, tmp_path, monkeypatch):
    from cad_for_ai.core import link

    original = link.viewer_active()
    assert original and original.workspace == service.project.root
    _, secret = login(service)
    other = tmp_path / "Elsewhere"
    other.mkdir()
    assert link.write_active(other, pid=1, inst="second", app="browser", version="1", take=True)
    session = {"workspace": str(other), "following": True, "last_call": time.time(), "client": "Test"}
    monkeypatch.setattr(link, "sessions", lambda: [session])
    service.project._active(take=False)
    assert service.project.take_folder(opening=True)["busy"][0]["folder"] == "Elsewhere"
    assert request(service, "POST", "/api/v1/ai-folder", secret, {"move": "yes"})[0] == 409
    assert link.viewer_active().workspace == other
    status, state, _ = request(service, "POST", "/api/v1/ai-folder", secret, {"move": True})
    assert status == 200 and state["active"]
    assert link.viewer_active().workspace == service.project.root


def test_missing_project_is_never_recreated_by_a_stale_page(service):
    from cad_for_ai.core import link

    _, secret = login(service)
    root = service.project.root
    root.rename(root.with_name("relocated"))
    assert request(service, "PUT", "/api/v1/selection", secret, {"base_rev": 0, "active": False})[0] == 410
    assert not root.exists()
    assert link.viewer_active() is None


def test_workspace_live_pick(service, ws):
    from cad_for_ai import call

    _, secret = login(service)
    status, state, _ = request(service, "GET", "/api/v1/state", secret)
    assert status == 200 and state["models"] == []
    call("mesh.primitive", shape="box", size_mm=[10, 20, 30], feature="box", save_as="part", workspace=ws.root).unwrap()
    data = request(service, "GET", "/api/v1/state", secret)[1]
    model = data["models"][0]
    assert model["name"] == "part" and len(model["versions"]) == 1
    assert request(service, "GET", "/api/v1/history?model=part", secret)[1][0]["v"] == 1
    payload = {
        "model": "part",
        "v": 1,
        "items": [{"kind": "face", "ref": "box.top", "at_mm": [0, 0, 15]}],
        "base_rev": 0,
    }
    status, result, _ = request(service, "PUT", "/api/v1/selection", secret, payload)
    assert status == 200 and result["verified"], result
    assert request(service, "PUT", "/api/v1/selection", secret, payload)[0] == 409
    props = request(service, "GET", "/api/v1/props?model=part@v1&refs=box.top", secret)
    assert props[0] == 200 and props[1]["items"][0]["area_mm2"] == pytest.approx(200), props[1]
    status, note, _ = request(
        service,
        "POST",
        "/api/v1/notes",
        secret,
        {
            "action": "add",
            "model": "part",
            "v": 1,
            "ref": "box.top",
            "at_mm": [0, 0, 15],
            "base_rev": 0,
            "text": "Round the corners",
        },
    )
    assert status == 200 and note["notes"][0]["verified"], note
    assert request(service, "GET", "/api/v1/state", secret)[1]["selection"]["rev"] == 1


def test_restore_trashed_assembly_then_remove_and_restore_a_part(service, ws):
    from cad_for_ai.testing import fixture_model

    _, secret = login(service)
    model = fixture_model("asm_hinge")[0]
    saved = ws.save(model, "rig", op="test", result=None)
    target = {"name": "rig", "v": 1, "expected": saved.hash}
    part = model.joints[0].child
    edit = {**target, "part": part}
    for action, payload in (("trash", target), ("untrash", target), ("remove-part", edit)):
        assert request(service, "POST", "/api/v1/" + action, payload=payload)[0] == 401
    assert request(service, "POST", "/api/v1/trash", secret, target)[0] == 200
    state = request(service, "GET", "/api/v1/state", secret)[1]
    assert not state["models"]
    assert state["trash"] == [{"name": "rig", "v": 1, "kind": "asm", "hash": saved.hash}]
    assert request(service, "POST", "/api/v1/trash", secret, target)[0] == 409
    assert request(service, "POST", "/api/v1/remove-part", secret, edit)[0] == 409
    assert request(service, "POST", "/api/v1/untrash", secret, target)[0] == 200
    assert request(service, "POST", "/api/v1/untrash", secret, target)[0] == 409
    status, removed, _ = request(service, "POST", "/api/v1/remove-part", secret, edit)
    assert status == 200 and removed["v"] == 2 and removed["removedJoints"] == ["hinge"], removed
    assert part not in ws.load("rig").parts and part in ws.load("rig@v1").parts
    assert request(service, "POST", "/api/v1/remove-part", secret, edit)[0] == 409
    assert request(service, "POST", "/api/v1/trash", secret, target)[0] == 409
    status, restored, _ = request(service, "POST", "/api/v1/restore", secret, {**target, "latest": 2})
    assert status == 200 and restored["v"] == 3 and restored["hash"] == saved.hash, restored
    assert part in ws.load("rig").parts
    state = request(service, "GET", "/api/v1/state", secret)[1]
    assert not state["trash"] and len(state["models"][0]["versions"]) == 3


def test_read_only_projects_cannot_change_trash_or_parts(service):
    _, secret = login(service)
    service.project.read_only = True
    for action in ("trash", "untrash", "remove-part"):
        assert request(service, "POST", "/api/v1/" + action, secret, {"name": "rig"})[0] == 403
