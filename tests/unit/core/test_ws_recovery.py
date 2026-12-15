"""Persistence failures and process death in isolated project directories."""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core import workspace
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.kernel import guards
from cad_for_ai.kernel.stl import write_stl
from cad_for_ai.testing import fixture_model


def _cube(size: int) -> Any:
    return fixture_model("cube", size_mm=size)[0]


def _save(ws: Workspace, size: int) -> str:
    return str(ws.save(_cube(size), "block", op="test.save", result=None))


def test_moved_project_cannot_be_recreated_by_a_stale_writer(ws: Workspace) -> None:
    _save(ws, 10)
    moved = ws.root.rename(ws.root.with_name("moved"))
    with pytest.raises(CadError, match="E_WS_GONE"):
        _save(ws, 20)
    assert not ws.root.exists()
    replacement = Workspace(ws.root)
    _save(replacement, 30)
    with pytest.raises(CadError, match="E_WS_GONE"):
        _save(ws, 20)
    assert replacement.load("block").version_hash() == _cube(30).version_hash()
    reopened = Workspace(moved)
    assert _save(reopened, 20) == "block@v2"
    assert reopened.load("block@v1").version_hash() == _cube(10).version_hash()


@pytest.mark.parametrize("target", ["names.json", ".npz", ".meta.json"])
def test_full_disk_at_flush_preserves_history(ws: Workspace, monkeypatch: pytest.MonkeyPatch, target: str) -> None:
    _save(ws, 10)
    history = (ws.state / "names.json").read_bytes()

    @contextmanager
    def full(path: Path, mode: str) -> Iterator[Any]:
        with open(path, mode) as stream:
            yield stream
            if target + ".cfa-" in path.name:
                # Buffered writes can first fail when the file is flushed at close.
                raise OSError(errno.ENOSPC, "disk full")

    with monkeypatch.context() as patch:
        patch.setattr(workspace, "open", full, raising=False)
        with pytest.raises(OSError) as exc:
            _save(ws, 20)
        assert exc.value.errno == errno.ENOSPC
    assert not list(ws.state.rglob("*.tmp"))
    assert (ws.state / "names.json").read_bytes() == history
    reopened = Workspace(ws.root)
    assert _save(reopened, 20) == "block@v2"
    assert reopened.load("block@v1").version_hash() == _cube(10).version_hash()


def test_history_stat_failure_is_not_an_empty_project(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    _save(ws, 10)
    path = ws.state / "names.json"
    prior = path.read_bytes()
    real_stat = Path.stat

    def denied(self: Path, **kwargs: Any) -> os.stat_result:
        if self == path:
            raise PermissionError(errno.EACCES, "permission denied")
        return real_stat(self, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "stat", denied)
        with pytest.raises(PermissionError):
            _save(ws, 20)
    assert path.read_bytes() == prior
    saved = path.rename(path.with_suffix(".backup"))
    with pytest.raises(CadError, match="history disappeared"):
        _save(ws, 20)
    assert not path.exists()
    saved.rename(path)
    assert _save(ws, 20) == "block@v2"


def test_external_sync_during_a_retry_preserves_other_history(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    _save(ws, 10)
    path = ws.state / "names.json"
    other = dict(ws.names(), second=ws.names()["block"])
    remote = ws.root / "incoming.json"
    remote.write_text(json.dumps(other), encoding="utf-8")
    real_replace = workspace._replace

    def synced(src: Path, dst: Path) -> None:
        if dst == path and remote.exists():
            remote.replace(path)
            raise PermissionError("sync client held the file")
        real_replace(src, dst)

    monkeypatch.setattr(workspace, "_replace", synced)
    with pytest.raises(CadError, match="history changed outside"):
        _save(ws, 20)
    assert not list(ws.state.rglob("*.tmp"))
    assert ws.names() == other
    assert _save(ws, 20) == "block@v2"
    assert ws.resolve("second").hash == ws.resolve("block@v1").hash


def test_source_swapped_between_digest_and_read_is_not_cached(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    source = ws.root / "input.stl"
    incoming = ws.root / "incoming.stl"
    write_stl(_cube(10), source)
    write_stl(_cube(20), incoming)
    replacement = incoming.read_bytes()

    def sync(path: Path) -> None:
        incoming.replace(path)

    monkeypatch.setattr(workspace, "_reader_for", sync)
    with pytest.raises(CadError, match="changed during import"):
        ws.import_file(source)
    assert source.read_bytes() == replacement
    assert not (ws.state / "index" / "imports.json").exists()
    monkeypatch.setattr(workspace, "_reader_for", lambda path: None)
    with guards.collect_warnings():
        imported = ws.import_file(source)
    assert imported.bbox()[1][0] == pytest.approx(10.0)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows denies replacement of open files")
def test_windows_sharing_denial(ws: Workspace) -> None:
    _save(ws, 10)
    history = ws.state / "names.json"
    with history.open("rb") as locked, pytest.raises(PermissionError):
        _save(ws, 20)
    assert locked.closed
    assert not list(ws.state.rglob("*.tmp"))
    assert str(Workspace(ws.root).resolve("block")) == "block@v1"
    assert _save(ws, 20) == "block@v2"


_INTERRUPT = """
import sys, time
from pathlib import Path
from cad_for_ai.core import workspace
from cad_for_ai.core.workspace import Workspace
root, target = Path(sys.argv[1]), sys.argv[2]
ws = Workspace(root)
publish = workspace._replace
def pause(src, dst):
    if dst.name == target:
        (root / 'ready').touch()
        time.sleep(120)
    publish(src, dst)
workspace._replace = pause
model = ws.import_file(root / 'input.stl')
ws.save(model, 'block', op='test.import', result=None)
"""


@pytest.mark.parametrize("target", ["imports.json", "names.json"])
def test_process_death_before_publish_and_restart(ws: Workspace, target: str) -> None:
    """Kill a real importer after it closed the staging file and before it committed the index or model."""
    _save(ws, 10)
    source = ws.root / "input.stl"
    write_stl(_cube(20), source)
    original = source.read_bytes()
    unrelated = ws.state / ".names.json.user.tmp"
    unrelated.write_bytes(b"keep")
    with subprocess.Popen([sys.executable, "-c", _INTERRUPT, str(ws.root), target]) as child:
        try:
            deadline = time.monotonic() + 60
            while not (ws.root / "ready").exists():
                assert child.poll() is None and time.monotonic() < deadline
                time.sleep(0.02)
        finally:
            child.kill()
            child.wait(timeout=10)
    assert list(ws.state.rglob(f".{target}.cfa-*.tmp"))
    reopened = Workspace(ws.root)
    reopened.ensure()
    assert not list(ws.state.rglob("*.cfa-*.tmp"))
    assert unrelated.read_bytes() == b"keep"
    assert str(reopened.resolve("block")) == "block@v1"
    assert reopened.load("block@v1").version_hash() == _cube(10).version_hash()
    if target == "imports.json":
        assert not (ws.state / "index" / "imports.json").exists()
    with guards.collect_warnings():
        model = reopened.import_file(source)
    assert str(reopened.save(model, "block", op="test.import", result=None)) == "block@v2"
    assert Workspace(ws.root).load("block").version_hash() == model.version_hash()
    assert source.read_bytes() == original
