"""Real isolated launcher lifetimes. No desktop app, personal settings or user engine required."""

from __future__ import annotations

import http.client
import json
import os
import queue
import subprocess
import sysconfig
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from cad_for_ai.core import link
from cad_for_ai.viewer import instances

pytestmark = pytest.mark.integration
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")


def cli(*args, expected=0):
    proc = subprocess.run([CLI, "view", "--json", *args], input=b"", capture_output=True, timeout=30, check=False)
    assert proc.returncode == expected, proc.stderr
    return json.loads(proc.stdout)


@contextmanager
def viewer(*args, lifeline=True):
    command = [CLI, "view", "--json", *(["--lifeline"] if lifeline else []), *args]
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as proc:
        lines = queue.Queue()
        threading.Thread(target=lambda: lines.put(proc.stdout.readline()), daemon=True).start()
        try:
            line = lines.get(timeout=45)
            assert line, proc.stderr.read(1800)
            yield proc, json.loads(line)
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                pytest.fail("Test viewer did not stop")
            assert proc.returncode == 0, proc.stderr.read(1800)


def post(info, route, data, secret=None, status=200):
    port = info["port"]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"Origin": f"http://127.0.0.1:{port}"}
    if secret:
        headers["X-CadForAI-Session"] = secret
    try:
        conn.request("POST", "/api/v1/" + route, json.dumps(data), headers)
        res = conn.getresponse()
        assert res.status == status
        return json.loads(res.read())
    finally:
        conn.close()


def login(info):
    token = parse_qs(urlsplit(info["url"]).query)["t"][0]
    return post(info, "session", {"code": token})["secret"]


def test_reuse_switch_and_stop_by_reviewed_instance(ws, tmp_path):
    other = tmp_path / "another" / ws.root.name
    other.mkdir(parents=True)
    with viewer(ws.root) as (proc, first):
        listing = cli("--list")
        assert len(listing["viewers"]) == 1
        row = listing["viewers"][0]
        assert row["id"] == first["id"] and row["ai_folder"]
        assert row["kind"] == "project" and Path(row["path"]) == ws.root
        assert {"key", "mint", "secret", "url", "nonce", "mac"}.isdisjoint(row)
        assert cli("--stop", row["id"])["viewers"][0]["status"] == "would_stop"
        assert not instances.reuse(other, 0)
        second = cli("--reuse", ws.root)
        assert second["reused"] and second["pid"] == first["pid"] and second["url"] != first["url"]
        secret = login(second)
        post(first, "control", {"action": "stop", "expected": row["id"]}, secret, 401)
        old_peers = instances.discover()
        post(first, "project", {"path": str(other)}, secret)
        assert instances.stop(old_peers, {row["id"]}, apply=True)[0]["status"] == "changed"
        current = cli("--list")["viewers"][0]
        assert current["id"] != row["id"] and Path(current["path"]) == other
        assert proc.poll() is None
        assert cli("--stop", current["id"], "--yes")["viewers"][0]["status"] == "stopping"
        assert proc.wait(timeout=15) == 0
    assert not instances.discover() and link.viewer_active() is None
    assert not list(instances._directory().glob("*.json"))


def test_group_stop_excludes_desktop_and_separates_home_and_file(ws, tmp_path):
    path = tmp_path / "read only.stl"
    path.touch()
    with (
        viewer("--home") as (home, home_info),
        viewer(path) as (file, file_info),
        viewer("--app", "desktop", ws.root) as (desktop, desktop_info),
    ):
        assert cli("--reuse", path)["id"] == file_info["id"]
        assert cli("--reuse", "--home")["id"] == home_info["id"]
        assert {r["kind"] for r in cli("--list")["viewers"]} == {"home", "file", "project"}
        assert all(r["status"] in {"recent", "desktop"} for r in cli("--stop-idle", "--yes")["viewers"])
        preview = cli("--stop-all")
        assert preview["preview"] and all(p.poll() is None for p in (home, file, desktop))
        statuses = {r["id"]: r["status"] for r in cli("--stop-all", "--yes")["viewers"]}
        assert statuses == {home_info["id"]: "stopping", file_info["id"]: "stopping", desktop_info["id"]: "desktop"}
        assert home.wait(timeout=15) == file.wait(timeout=15) == 0
        assert desktop.poll() is None
    assert path.is_file() and not instances.discover()


def test_native_trust_is_reviewed_for_one_project_over_the_lifeline(ws, tmp_path):
    import secrets

    with viewer("--app", "desktop", ws.root) as (proc, info):
        assert info["folderReview"] == 1

        def command(action, **kw):
            request = secrets.token_hex(16)
            proc.stdin.write((json.dumps({"action": action, "request": request, **kw}) + "\n").encode())
            proc.stdin.flush()
            responses = queue.Queue()
            threading.Thread(target=lambda: responses.put(proc.stdout.readline()), daemon=True).start()
            result = json.loads(responses.get(timeout=12))
            assert result["request"] == request
            return result

        first = command("review")
        assert first["ok"] and not first["trusted"] and Path(first["path"]) == ws.root
        assert not command("apply", approval=first["approval"], trust=True, path=str(tmp_path))["ok"]
        assert not link.trusted(ws.root)
        prior = command("review")
        folder = ws.root / "cadforai_plugins"
        folder.mkdir()
        (folder / "test_provider_ignored.py").write_text("raise AssertionError()")
        (folder / "new_implementation.py").write_text("raise AssertionError()")
        assert not command("apply", approval=prior["approval"], trust=True)["ok"]
        previous = command("review")
        (folder / "new_implementation.py").rename(folder / "different.py")
        assert not command("apply", approval=previous["approval"], trust=True)["ok"]
        trusted = command("review")
        assert trusted["settings"] == 1
        assert command("apply", approval=trusted["approval"], trust=True)["trusted"]
        assert link.trusted(ws.root)
        assert not command("apply", approval=trusted["approval"], trust=False)["ok"]
        assert not command("apply", approval="invalid", trust=False)["ok"]
        removed = command("apply", approval=command("review")["approval"], trust=False)
        assert removed["ok"] and not removed["trusted"] and not link.trusted(ws.root)


def test_ambiguous_reuse_requires_port(ws):
    with viewer(ws.root) as (_, one), viewer(ws.root) as (_, two):
        conflict = cli("--reuse", ws.root, expected=2)
        assert conflict["error"]["code"] == "E_PARAM_CONFLICT"
        chosen = cli("--reuse", ws.root, "--port", str(two["port"]))
        assert chosen["pid"] == two["pid"] != one["pid"]


def test_idle_timeout_ignores_inventory_reads(ws):
    with viewer("--idle-seconds", "3", ws.root, lifeline=False) as (proc, _):
        assert len(instances.discover()) == 1
        assert proc.wait(timeout=12) == 0
    assert not instances.discover()


def test_unattended_launch_can_opt_into_reuse_and_expiry(ws):
    with viewer("--reuse", "--idle-seconds", "3", ws.root, lifeline=False) as (proc, first):
        assert first["reused"] is False
        again = instances.reuse(ws.root, 0)
        assert again["reused"] and first["id"] == again["id"]
        assert proc.wait(timeout=12) == 0


def test_two_simultaneous_reuse_launches_own_one_service(ws):
    with ThreadPoolExecutor(max_workers=2) as pool:

        def start():
            with viewer("--reuse", "--idle-seconds", "6", ws.root, lifeline=False) as (_, info):
                return info

        calls = [pool.submit(start) for _ in range(2)]
        replies = [future.result(timeout=30) for future in calls]
    assert {row["reused"] for row in replies} == {True, False}
    assert len({row["id"] for row in replies}) == 1
    assert len({row["pid"] for row in replies}) == 1
    assert not instances.discover()
