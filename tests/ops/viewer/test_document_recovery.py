"""Crash recovery and non-cooperating writers in disposable local projects."""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from cad_for_ai import call
from cad_for_ai.core import workspace
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.lib.viewer import focus, store, views
from cad_for_ai.testing import fixture_model


@pytest.fixture
def block(ws: Workspace) -> dict:
    saved = ws.save(fixture_model("cube")[0], "block", op="test", result=None)
    return {"model": "block", "v": 1, "hash": saved.hash}


def _change(ws: Workspace, block: dict, kind: str) -> Callable[[], dict]:
    if kind == "selection":
        pick = {"kind": "face", "ref": "cube.top", "at_mm": [0, 0, 10]}
        store.write_selection(ws, {**block, "items": [pick]}, base_rev=0)
        return lambda: store.write_selection(ws, {"active": False}, base_rev=1)
    if kind == "views":
        saved = views.change(
            ws,
            "save",
            {
                **block,
                "label": "Before",
                "camera": {
                    "eye_mm": [50, -30, 50],
                    "target_mm": [0, 0, 0],
                    "up": [0, 0, 1],
                    "ortho": True,
                    "fov_deg": 30,
                    "zoom": 1,
                },
                "flags": {
                    "xray": False,
                    "edges": True,
                    "grid": True,
                    "section": False,
                    "axis": "z",
                    "flip": False,
                    "level": 0.6,
                },
                "hidden": [],
                "explode": 0,
                "pose": {},
            },
            base_rev=0,
        )
        return lambda: views.change(ws, "delete", {"id": saved["views"][0]["id"]}, base_rev=1)
    row = store.update_notes(ws, "add", {**block, "text": "Question", "ref": "cube.top"}, base_rev=0)
    note = row["notes"][0]["id"]
    if kind == "answer":
        return lambda: store.answer_notes(ws, [note], "A reply", False, base_rev=1)
    return lambda: store.update_notes(ws, "edit", {"id": note, "text": "My edit"}, base_rev=1)


@pytest.mark.parametrize("kind", ["notes", "answer", "selection", "views"])
def test_synchronized_replacement_during_retry_is_preserved(ws, block, kind, monkeypatch):
    edit = _change(ws, block, kind)
    path = ws.state / "viewer" / (("notes" if kind == "answer" else kind) + ".json")
    # Two offline writers can have the very same revision, length and modification time.
    before = path.read_bytes()
    incoming = ws.root / "incoming.json"
    changed = before.replace(b"Question", b"My input").replace(b"Before", b"Remote").replace(b"cube.top", b"cube.bot")
    assert len(changed) == len(before) and changed != before
    assert json.loads(changed)["rev"] == 1
    incoming.write_bytes(changed)
    stamp = path.stat().st_mtime_ns
    os.utime(incoming, ns=(stamp, stamp))
    replace = workspace._replace

    def sync(src, dst):
        if dst == path and incoming.exists():
            incoming.replace(path)
            raise PermissionError("Temporary lock during sync")
        replace(src, dst)

    monkeypatch.setattr(workspace, "_replace", sync)
    with pytest.raises(CadError, match="E_VIEW_STALE_REV"):
        edit()
    assert path.read_bytes() == changed and not list(path.parent.glob("*.tmp"))


@pytest.mark.parametrize("kind", ["notes", "answer", "selection", "views"])
def test_disk_full_does_not_consume_a_revision_or_lose_the_document(ws, block, kind, monkeypatch):
    edit = _change(ws, block, kind)
    path = ws.state / "viewer" / (("notes" if kind == "answer" else kind) + ".json")
    before = path.read_bytes()
    replace = workspace._replace

    def full(src, dst):
        if dst == path:
            raise OSError(errno.ENOSPC, "Disk full")
        replace(src, dst)

    with monkeypatch.context() as patch:
        patch.setattr(workspace, "_replace", full)
        with pytest.raises(OSError) as exc:
            edit()
        assert exc.value.errno == errno.ENOSPC
    assert path.read_bytes() == before and not list(path.parent.glob("*.tmp"))
    assert edit()["rev"] == 2


def test_newer_focus_survives_a_delayed_dismissal(ws, block, monkeypatch):
    assert call("viewer.focus", target="block", text="First").ok
    path = ws.state / "viewer" / "focus.json"
    first = path.read_bytes()
    old = focus.current(ws)
    assert call("viewer.focus", target="block", text="Second").ok
    incoming = ws.root / "incoming.json"
    path.replace(incoming)
    path.write_bytes(first)
    replace = workspace._replace

    def sync(src, dst):
        if dst == path and incoming.exists():
            incoming.replace(path)
            raise PermissionError("Temporary lock during sync")
        replace(src, dst)

    monkeypatch.setattr(workspace, "_replace", sync)
    assert not focus.dismiss(ws, old["id"])["dismissed"]
    assert focus.current(ws)["text"] == "Second"


@pytest.mark.parametrize("initial", [True, False])
def test_sync_creating_or_removing_a_document_during_signing(ws, block, monkeypatch, initial):
    path = ws.state / "viewer" / "notes.json"
    payload = {**block, "ref": "cube.top", "text": "A note"}
    if not initial:
        store.update_notes(ws, "add", payload, base_rev=0)
    sign = store.link.sign

    def synchronized(item):
        if initial:
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(b'{"cadforai":1,"rev":0,"notes":[],"next_no":4}')
        else:
            path.unlink()
        return sign(item)

    monkeypatch.setattr(store.link, "sign", synchronized)
    with pytest.raises(CadError, match="E_VIEW_STALE_REV"):
        store.update_notes(ws, "add", payload, base_rev=int(not initial))
    assert path.exists() is initial
    if initial:
        assert json.loads(path.read_bytes())["next_no"] == 4
    assert not list(path.parent.glob("*.tmp"))


_ABORT_SAVE = """
import os
import sys
from cad_for_ai.core import workspace
from cad_for_ai.lib.viewer import store
ws = workspace.Workspace(sys.argv[1])
replace = workspace._replace
def interrupt(src, dst):
    if dst.name == 'notes.json':
        if sys.argv[2] == 'after':
            replace(src, dst)
        # Stop inside the real writer while it holds workspace.lock. No cleanup handlers run.
        os._exit(72)
    replace(src, dst)
workspace._replace = interrupt
store.update_notes(ws, 'add', {'model':'block','text':'Incoming','ref':'cube.top'}, base_rev=1)
"""


@pytest.mark.parametrize("when", ["before", "after"])
def test_reopen_after_abrupt_exit_keeps_the_last_committed_revision(ws: Workspace, block: dict, when: str):
    store.update_notes(ws, "add", {**block, "text": "Previous", "ref": "cube.top"}, base_rev=0)
    folder: Path = ws.state / "viewer"
    unrelated = [folder / ".notes.json.user.tmp", folder / ".other.json.cfa-0000000000000000.tmp"]
    for path in unrelated:
        path.write_bytes(b"user data")
    child = subprocess.run([sys.executable, "-c", _ABORT_SAVE, str(ws.root), when], timeout=60, check=False)
    assert child.returncode == 72
    assert bool(list(folder.glob(".notes.json.cfa-*.tmp"))) == (when == "before")
    reopened = Workspace(ws.root)
    reopened.ensure()
    assert not list(folder.glob(".notes.json.cfa-*.tmp"))
    assert all(path.read_bytes() == b"user data" for path in unrelated)
    expected = ["Previous"] if when == "before" else ["Previous", "Incoming"]
    state = store.read_notes(reopened)
    assert [row["text"] for row in state["notes"]] == expected
    assert state["rev"] == len(expected)
    result = store.update_notes(reopened, "add", {**block, "text": "Retry", "ref": "cube.top"}, base_rev=state["rev"])
    assert [row["no"] for row in result["notes"]] == list(range(1, len(expected) + 2))
    assert result["rev"] == len(expected) + 1
