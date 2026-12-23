"""The opt-in daemon (section 5.4): it starts detached and warm, forwards CLI calls (in-process client and a real
`cadforai` process, stdin included), rejects a wrong authkey and keeps serving, is ignored by a client of another
cad_for_ai version or with CADFORAI_DAEMON=off, stops on request and when idle, and keeps its key file owner-only in
the per-user state directory, never in the workspace. Every daemon started here is stopped (or killed) at the end.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.paths import state_dir
from cad_for_ai.serve import client, daemon, keyfile


def _alive(pid: int) -> bool:
    from cad_for_ai.runner.cpu import pid_alive

    return bool(pid_alive(pid))


def _end(root: Path, pid: int | None) -> None:
    """Stop the daemon of root; kill it when it is still alive."""
    daemon.stop(root, wait_s=10.0)
    if pid is not None and _alive(pid):
        from cad_for_ai.runner.cpu import kill_tree

        kill_tree(pid)


@pytest.fixture
def running(ws: Any) -> Iterator[dict[str, Any]]:
    """A daemon of the test workspace (idle limit 600 s), started detached; stopped afterwards."""
    root = Path(ws.root)
    info = daemon.start(root, idle_s=600)
    try:
        yield info
    finally:
        _end(root, info.get("pid"))


def _cli(root: Path, *args: str, stdin: str | None = None, **env: str) -> subprocess.CompletedProcess[str]:
    """`python -m cad_for_ai <args>` in the workspace directory (the console script's code path)."""
    full = dict(os.environ)
    full.update(env)
    full["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "cad_for_ai", *args],
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=root,
        env=full,
        timeout=300,
        check=False,
    )


def _served(root: Path) -> int:
    return int(daemon.status(root)["served"])


def test_start_file_forward_and_stop(ws: Any, running: dict[str, Any]) -> None:
    """The daemon runs (same version), its file is <state dir>/daemons/<sha256(normcase(realpath(root)))[:16]>.json
    with pid, port, authkey (32 bytes hex), version and workspace, owner-only, and no workspace file holds the key;
    a forwarded meta.units value='2 in' answers the line the CLI prints (2 x 25.4 = 50.8 mm) and counts as served;
    stop ends the process and removes the file."""
    import hashlib

    root = Path(ws.root)
    assert running["running"] and running["same_version"] and running["started_now"]
    path = daemon.daemon_file(root)
    key = hashlib.sha256(os.path.normcase(os.path.realpath(root)).encode("utf-8")).hexdigest()[:16]
    assert path == state_dir() / "daemons" / f"{key}.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    assert {"pid", "port", "authkey", "version", "workspace", "started"} <= set(record)
    assert len(bytes.fromhex(record["authkey"])) == 32
    assert keyfile.owner_only(path)
    answer = client.forward(["meta.units", "value=2 in"], cwd=root.as_posix())
    assert answer is not None
    code, line = answer
    env = json.loads(line)
    assert code == 0 and env["ok"] and env["data"]["canonical_value"] == 50.8
    assert _served(root) == 1
    for item in root.rglob("*"):
        if item.is_file():
            assert record["authkey"] not in item.read_text(encoding="utf-8", errors="replace"), item
    pid = int(record["pid"])
    assert daemon.stop(root)["stopped"]
    assert not path.exists() and not _alive(pid)
    assert daemon.status(root)["running"] is False


def test_cli_process_forwards_with_cwd_and_stdin(ws: Any, running: dict[str, Any]) -> None:
    """A real CLI process in the workspace is served by the daemon (served count +1 each) with its exit code and
    one JSON line: k=v parameters and `--json -` read from the client's stdin (3 x 25.4 = 76.2; 0.5 x 25.4 = 12.7)."""
    root = Path(ws.root)
    first = _cli(root, "meta.units", "value=3 in")
    assert first.returncode == 0, first.stderr[-2000:]
    assert json.loads(first.stdout)["data"]["canonical_value"] == 76.2
    assert _served(root) == 1
    second = _cli(root, "meta.units", "--json", "-", stdin='{"value": "0.5 in"}')
    assert second.returncode == 0, second.stderr[-2000:]
    assert json.loads(second.stdout)["data"]["canonical_value"] == 12.7
    assert _served(root) == 2
    off = _cli(root, "meta.units", "value=1 in", CADFORAI_DAEMON="off")
    assert off.returncode == 0 and json.loads(off.stdout)["data"]["canonical_value"] == 25.4
    assert _served(root) == 2  # run in-process: not forwarded


def test_forwarded_calls_use_and_name_the_same_folder(ws: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The daemon of the viewer's project serves a client that starts elsewhere and skips its start folder. Each command
    line is a program of its own to its user: every one names the folder, and none makes the start folder a project."""
    from cad_for_ai.core import link

    root = Path(ws.root)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    info = daemon.start(root, idle_s=600)
    try:
        monkeypatch.delenv("CADFORAI_WORKSPACE")
        monkeypatch.setenv("CADFORAI_START_DIR", "-")
        assert link.write_active(root, pid=1, inst="a", app="test", version="1", take=True)
        for _ in range(2):
            answer = client.forward(["meta.units", "value=1 in"], cwd=elsewhere.as_posix())
            assert answer is not None
            reply = json.loads(answer[1])
            assert reply["meta"]["workspace"] == root.as_posix()
            assert [w["code"] for w in reply["warn"]] == ["W_FOLDER_ASSUMED"] and "--ws DIR" in reply["warn"][0]["msg"]
        assert _served(root) == 2 and not (elsewhere / ".cadforai").exists()
        monkeypatch.setenv("CADFORAI_START_DIR", "env:MY_CAD_START")
        monkeypatch.setenv("MY_CAD_START", str(root))
        answer = client.forward(["meta.units", "value=1 in"], cwd=elsewhere.as_posix())
        assert json.loads(answer[1])["meta"]["workspace"] == root.as_posix()
        assert not (elsewhere / ".cadforai").exists()
        monkeypatch.setenv("CADFORAI_WORKSPACE", str(root))
        for handed_on in (True, False):  # a program of a design script, whose folder nobody named, and a user's own
            if handed_on:
                monkeypatch.setenv("CADFORAI_WORKSPACE_ASSUMED", str(root))
            else:
                monkeypatch.delenv("CADFORAI_WORKSPACE_ASSUMED")
            reply = json.loads(client.forward(["ws.gc"], cwd=elsewhere.as_posix())[1])
            assert reply["ok"] is not handed_on and ("E_WS_NOT_NAMED" in json.dumps(reply)) is handed_on
    finally:
        _end(root, info.get("pid"))


def test_wrong_authkey_and_other_version(ws: Any, running: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """A connection with a wrong authkey is refused (AuthenticationError) and the daemon goes on serving; a client
    whose cad_for_ai version differs ignores the daemon (forward returns None, so the CLI runs in-process), and so
    does a client with plugin files off (CADFORAI_ALLOW_PLUGINS=0: the daemon loaded the workspace's plugin files
    when it warmed up)."""
    from multiprocessing import AuthenticationError
    from multiprocessing.connection import Client

    root = Path(ws.root)
    with pytest.raises(AuthenticationError):
        Client(("127.0.0.1", int(running["port"])), authkey=os.urandom(32))
    assert daemon.status(root)["running"]
    assert client.forward(["meta.units", "value=1 in"], cwd=root.as_posix()) is not None
    with monkeypatch.context() as patched:  # never monkeypatch.undo(): it would undo the conftest's isolation too
        patched.setattr(daemon, "_version", lambda: "999.0.0")
        assert client.forward(["meta.units", "value=1 in"], cwd=root.as_posix()) is None
        assert daemon.status(root)["same_version"] is False
    with monkeypatch.context() as patched:
        patched.setenv("CADFORAI_ALLOW_PLUGINS", "0")
        assert client.forward(["meta.units", "value=1 in"], cwd=root.as_posix()) is None
    assert _served(root) == 1


def test_daemon_command_without_a_daemon(ws: Any) -> None:
    """`cadforai daemon status` and `daemon stop` with no daemon print one JSON line each and exit 0."""
    root = Path(ws.root)
    status = _cli(root, "daemon", "status")
    assert status.returncode == 0, status.stderr[-2000:]
    assert json.loads(status.stdout)["running"] is False
    stopped = _cli(root, "daemon", "stop")
    assert stopped.returncode == 0 and json.loads(stopped.stdout) == {"stopped": False, "running": False}


def test_idle_daemon_shuts_down(ws: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Started with a 1 s idle limit (checked every second), the daemon exits by itself and removes its file."""
    root = Path(ws.root)
    from cad_for_ai.runner import cpu

    wait = cpu.reap_detached
    children = []

    def observe(proc):
        children.append(proc)
        wait(proc)

    monkeypatch.setattr(cpu, "reap_detached", observe)
    info = daemon.start(root, idle_s=1)
    pid = info.get("pid")
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and (daemon.daemon_file(root).exists() or (pid and _alive(pid))):
            time.sleep(0.25)
        assert not daemon.daemon_file(root).exists()
        assert pid is None or not _alive(pid)
        assert daemon.status(root)["running"] is False
        (child,) = children
        while child.returncode is None and time.monotonic() < deadline:
            time.sleep(0.05)
        assert child.returncode == 0
    finally:
        _end(root, pid)
