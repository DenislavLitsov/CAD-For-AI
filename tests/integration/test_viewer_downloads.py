"""Exercise the authenticated export route, including the actual geometry child process."""

import http.client
import json
import threading
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pytest

from cad_for_ai import call
from cad_for_ai.core.execute import in_process
from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer.samples import _gearbox
from cad_for_ai.viewer.server import Server

pytestmark = pytest.mark.integration


@contextmanager
def _client(path):
    with Server(path) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        secret = None

        def request(route, payload=None, *, status=200, auth=True):
            conn = http.client.HTTPConnection(*server.server_address, timeout=150)
            headers = {"Origin": f"http://127.0.0.1:{server.server_port}", "Content-Type": "application/json"}
            if auth and secret:
                headers["X-CadForAI-Session"] = secret
            try:
                method = "POST" if payload is not None else "GET"
                body = json.dumps(payload) if payload is not None else None
                conn.request(method, "/api/v1/" + route, body, headers)
                response = conn.getresponse()
                raw = response.read()
                assert response.status == status, (route, response.status, raw[:400])
                assert int(response.headers["Content-Length"]) == len(raw)
                assert response.headers["Cache-Control"] == "no-store"
                if route == "export" and status == 200:
                    fmt = payload["format"]
                    assert response.headers["Content-Type"] == "model/" + fmt
                    assert response.headers["Content-Disposition"] == "attachment"
                    assert response.headers["X-Content-Type-Options"] == "nosniff"
                    report = json.loads(response.headers["X-CadForAI-Report"])
                    assert report["hash"] == payload["expected"]
                    assert report["format"] == fmt and report["units"] == "mm"
                    assert report["bytes"] == len(raw) and "path" not in report
                    if fmt == "stl":
                        assert len(raw) == 84 + 50 * report["tris"]
                        assert int.from_bytes(raw[80:84], "little") == report["tris"]
                    else:
                        assert raw.startswith(b"PK\x03\x04")
                    return raw, report
                assert response.headers.get_content_type() == "application/json"
                assert not response.headers.get("X-CadForAI-Report")
                return json.loads(raw)
            finally:
                conn.close()

        try:
            code = parse_qs(urlsplit(server.issue_url()).query)["t"][0]
            secret = request("session", {"code": code})["secret"]
            yield request
        finally:
            server.shutdown()
            thread.join(3)


def test_download_posed_sample_and_single_part(ws, tmp_path):
    with in_process():
        assembly = _gearbox(tmp_path / "build")
    saved = ws.save(assembly, "gearbox", op="test", result=None)
    versions = ws.names()
    pose = {"hinge": 35, "input": 61}
    params = {"model": "gearbox", "v": saved.version, "expected": saved.hash, "format": "3mf", "pose": pose}
    with _client(ws.root) as request:
        request("export", params, auth=False, status=401)
        request("export", status=404)
        request("export/file", params, status=404)
        for invalid in (
            {"format": "step"},
            {"format": "../../unsafe.stl"},
            {"path": "gearbox.3mf"},
            {"file": "gearbox.stl"},
            {"sidecar": True},
            {"v": True},
        ):
            request("export", {**params, **invalid}, status=400)
        stale = request("export", {**params, "expected": "0" * 64}, status=409)
        assert stale["error"]["code"] == "E_VIEW_STALE_REV"
        request("export", {**params, "part": "absent"}, status=422)
        request("export", {**params, "pose": {"hinge": 120}}, status=422)
        body, report = request("export", params)
        assert report["entities"] == 5
        (tmp_path / "assembly.3mf").write_bytes(body)
        lid, _ = request("export", {**params, "format": "stl", "part": "lid"})
        (tmp_path / "lid.stl").write_bytes(lid)
    assert ws.names() == versions
    assert not list(ws.root.glob("*.stl")) and not list(ws.root.glob("*.3mf"))
    with in_process():
        restored = call("io.read", path="assembly.3mf", workspace=tmp_path, cache=False).unwrap().models["out"]
        single = call("io.read", path="lid.stl", workspace=tmp_path, cache=False).unwrap().models["out"]
    assert set(restored.parts) == set(assembly.parts)
    for name, placement in assembly.pose(pose).items():
        np.testing.assert_allclose(restored.placements[name], placement, atol=1e-6)
    # Compare against every original vertex. A rotated bounding box would give a looser bound.
    frame = assembly.pose(pose)["lid"]
    points = assembly.part_model("lid").arrays()[0] @ frame[:3, :3].T + frame[:3, 3]
    np.testing.assert_allclose(single.bbox(), [points.min(axis=0), points.max(axis=0)], atol=1e-5)


def test_download_standalone_preview_tracks_reviewed_file(tmp_path):
    from cad_for_ai.kernel.stl import write_stl

    original = tmp_path / "review part.stl"
    write_stl(fixture_model("box")[0], original)
    contents = original.read_bytes()
    with _client(original) as request:
        source = {"file": original.name}
        assert not request("state")["folder"]["writable"]
        index = request("view", source)
        params = {**source, "format": "3mf", "expected": index["hash"]}
        blob, report = request("export", params)
        assert report["entities"] == 1 and report["tris"] == 12
        assert "W_UNITS_ASSUMED" in report["warnings"]
        assert original.read_bytes() == contents
        assert not (tmp_path / ".cadforai").exists()
        write_stl(fixture_model("cube")[0], original)
        stale = request("export", params, status=409)
        assert stale["error"]["code"] == "E_VIEW_STALE_REV"
    (tmp_path / "box.3mf").write_bytes(blob)
    with in_process():
        output = call("io.read", path="box.3mf", workspace=tmp_path, cache=False).unwrap()
    assert output.data["volume_mm3"] == pytest.approx(6000)
