"""Exercise the local viewer over an actual loopback socket."""

import http.client
import json
import threading
import time
from urllib.parse import parse_qs, urlsplit

import pytest

from cad_for_ai.viewer.server import Server


@pytest.fixture
def service(ws, tmp_path):
    static = tmp_path / "site"
    static.mkdir()
    (static / "index.html").write_text("<h1>Viewer</h1>", encoding="utf-8")
    with Server(ws.root, static=static) as server:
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
