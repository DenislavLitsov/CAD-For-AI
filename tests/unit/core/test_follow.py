"""Implicit workspace discovery, active holder, folder trust, and session heartbeat lifecycle."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from cad_for_ai.core import link, paths
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.workspace import Workspace, discover


def _active(path: Path, pid: int = 1, take: bool = True) -> bool:
    return link.write_active(path, pid=pid, inst=str(pid), app="desktop", version="1", take=take)


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    monkeypatch.delenv("CADFORAI_WORKSPACE", raising=False)
    monkeypatch.setenv("CADFORAI_START_DIR", "-")
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir()
    b.mkdir()
    yield a, b
    link.session_stop()


@pytest.mark.parametrize("start", ["unset", "absolute", "env", "-"])
@pytest.mark.parametrize("cwd", ["plain", "marked", "home"])
@pytest.mark.parametrize("live", [True, False])
def test_precedence_matrix(dirs, tmp_path, monkeypatch, start, cwd, live):
    a, b = dirs
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    (a / "part").mkdir()
    if cwd == "marked":
        (a / "cadforai.json").write_text("{}")
    monkeypatch.chdir(home if cwd == "home" else a / "part")
    if start == "unset":
        monkeypatch.delenv("CADFORAI_START_DIR")
    elif start == "absolute":
        monkeypatch.setenv("CADFORAI_START_DIR", str(a))
    elif start == "env":
        monkeypatch.setenv("CADFORAI_START_DIR", "env:MY_CAD_ROOT")
        monkeypatch.setenv("MY_CAD_ROOT", a.as_posix())
    if live:
        _active(b)
    result = discover()
    if start in ("absolute", "env") or start == "unset" and cwd == "marked":
        assert (result.workspace.root, result.mode) == (a, "pinned")
    elif start == "unset" and cwd == "plain":
        assert (result.workspace.root, result.mode) == (a / "part", "pinned")
    elif live:
        assert (result.workspace.root, result.mode) == (b, "follow")
    else:
        assert (result.workspace.root, result.mode) == (paths.data_dir() / "workspace", "default")
    assert Workspace.find() == result.workspace
    assert discover(following=True).mode == ("follow" if live else "default")
    monkeypatch.setenv("CADFORAI_WORKSPACE", str(a))
    assert discover(following=True).workspace.root == a


@pytest.mark.parametrize("raw", ["", "relative", "${workspaceFolder}", "env:CADFORAI_TEST_UNSET"])
def test_unresolved_start(dirs, monkeypatch, raw):
    a, _ = dirs
    monkeypatch.chdir(a)
    monkeypatch.setenv("CADFORAI_START_DIR", raw)
    assert discover().workspace.root == a


def test_private_appdata_is_unsuitable(dirs, monkeypatch):
    a, b = dirs
    monkeypatch.setenv("LOCALAPPDATA", str(b))
    monkeypatch.setenv("HOME", str(a))
    monkeypatch.setenv("USERPROFILE", str(a))
    for root in (b, a / "Library", a / ".local", a / ".cache", a / ".config"):
        assert discover(root / "app").mode == "default"
    for sync in ("CloudStorage", "Mobile Documents"):
        assert discover(a / "Library" / sync / "part").mode == "pinned"


def test_owner_heartbeat_and_staleness(dirs, monkeypatch):
    a, b = dirs
    now = time.time()
    monkeypatch.setattr(link.time, "time", lambda: now)
    assert _active(a)
    assert _active(b, 2)
    for _ in range(6):
        now += 10
        assert not _active(a, take=False)
        assert _active(b, 2, take=False)
        link.clear_active(1, "1")
        assert link.viewer_active().workspace == b
    now += 31
    assert link.viewer_active() is None
    assert link.last_ai() == b
    assert discover().source == "last_ai"
    link.clear_active(2, "2")
    assert not _active(b, 2, take=False)
    assert discover().source == "process"


def test_invalid_active_and_last(dirs):
    a, b = dirs
    assert _active(a)
    active = paths.state_dir() / "viewer" / "active.json"
    assert link.viewer_active()
    for part in ["{", "{}", "[]", '{"cadforai":1,"updated":NaN}']:
        active.write_text(part)
        assert link.viewer_active() is None
    assert _active(b / "missing")
    assert discover().mode == "default"
    assert _active(Path.home())
    assert discover().mode == "default"


def test_disappeared_folder_while_an_engine_lives(dirs):
    a, b = dirs
    _active(a)
    link.session_start("jsonl")
    link.clear_active(1, "1")
    assert discover().mode == "sticky"
    a.rmdir()
    link.publish_viewer({"folder": b.as_posix(), "inst": "2"})
    with pytest.raises(CadError) as failed:
        discover()
    assert failed.value.code == "E_WS_GONE"
    link.session_stop()
    assert discover().mode == "default"


def test_trust_parent_and_revoke(dirs):
    a, b = dirs
    child = a / "child"
    child.mkdir()
    assert not link.trusted(child)
    link.set_trusted(a, True)
    assert link.trust_mtime() and link.trusted(child) and not link.trusted(b)
    assert link.same_folder(a, child / "..")
    if os.name == "nt":
        assert link.same_folder(a, a.with_name("a"))
    link.set_trusted(a, False)
    assert not link.trusted(child)


def test_trust_does_not_cross_symlink(dirs):
    a, b = dirs
    try:
        (a / "alias").symlink_to(b, target_is_directory=True)
    except OSError:
        pytest.skip("symlink permission unavailable")
    link.set_trusted(a, True)
    assert not link.trusted(a / "alias")


def test_session_heartbeat_guard_and_expiry(dirs, monkeypatch):
    a, b = dirs
    monkeypatch.setattr(link, "SESSION_HEARTBEAT_S", 0.02)
    monkeypatch.setenv("CADFORAI_CLIENT", "test client")
    monkeypatch.setenv("CADFORAI_VIA", "jsonl")
    link.session_start("jsonl", pin=a)
    (first,) = link.sessions()
    assert first["pin"] == a.as_posix() and first["client"] == "test client"
    link.note_client("test", "1")
    link.session_update(scripts=False, plugins=True, following=True)
    link.session_touch(b, "follow")
    (second,) = link.sessions()
    assert second["client_info"] == {"name": "test", "version": "1"}
    assert second["following"] and second["plugins"] and second["mode"] == "follow"
    assert not second["scripts"] and second["last_call"] >= first["started"]
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and link.sessions()[0]["heartbeat"] <= second["heartbeat"]:
        time.sleep(0.01)
    assert link.sessions()[0]["heartbeat"] > second["heartbeat"]
    assert link.check_call(a.parent, "chosen") is None
    _active(b)
    assert link.check_call(a.parent, "chosen").code == "E_PATH_OUTSIDE"
    for target in (a, a / "child", b):
        assert link.check_call(target, "chosen") is None
    for mode in ("pinned", "follow", "sticky"):
        assert link.check_call(a.parent, mode) is None
    link.session_stop()
    assert not link.sessions()
    killed = paths.state_dir() / "mcp" / "sessions" / "12345.json"
    killed.write_text(json.dumps({**second, "pid": 12345, "heartbeat": time.time() - 91}))
    assert not link.sessions()


def test_same_size_same_timestamp_cannot_restore_an_old_heartbeat(dirs):
    a, b = dirs
    assert _active(a)
    record = paths.state_dir() / "viewer" / "active.json"
    initial = record.stat()
    assert link.viewer_active().workspace == a
    data = json.loads(record.read_bytes())
    data["workspace"] = b.as_posix()
    record.write_bytes(json.dumps(data, separators=(",", ":")).encode())
    os.utime(record, ns=(initial.st_atime_ns, initial.st_mtime_ns))
    assert initial.st_size == record.stat().st_size
    assert link.viewer_active().workspace == b


def test_hint_once_signed_active_counts_only(dirs):
    a, _ = dirs
    data = a / ".cadforai" / "viewer"
    data.mkdir(parents=True)
    selection = {"active": True, "rev": 1, "items": [{"kind": "face"}], "t": time.time() - 12}
    selection["sig"] = link.sign(selection)
    (data / "selection.json").write_text(json.dumps(selection))
    note = {"status": "open", "text": "never include me"}
    signed = {**note, "sig": link.sign(note)}
    (data / "notes.json").write_text(json.dumps({"rev": 2, "notes": [note, signed]}))
    assert link.viewer_hint(a, None) == (None, None)
    link.publish_viewer({"folder": str(a), "inst": "x"})
    line, pair = link.viewer_hint(a, None)
    assert pair == (1, 2) and "1 face selected" in line and "1 open note" in line and "never include" not in line
    assert link.viewer_hint(a, pair) == (None, pair)
    (data / "notes.json").write_text(json.dumps({"rev": 3, "notes": [note]}))
    selection["t"] -= 610
    selection["sig"] = link.sign(selection)
    (data / "selection.json").write_text(json.dumps(selection))
    assert link.viewer_hint(a, pair) == (None, (1, 3))
