"""A background job is an untrusted status report. Only structured, local fields reach the activity panel."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from cad_for_ai.viewer.background import RecentJobs
from cad_for_ai.viewer.project import Project


def _write(directory: Path, number: int = 1, **fields) -> Path:
    folder = directory / "jobs" / f"j-{number:08x}"
    folder.mkdir(exist_ok=True, parents=True)
    file = folder / "status.json"
    values = {
        "id": f"j:{number:08x}",
        "state": "running",
        "updated": time.time(),
        "op": "measure.summary",
        "progress": 0.25,
        "current": "sensitive input",
        "pid": 42,
        "warn": [{"msg": "private path"}],
        **fields,
    }
    file.write_text(json.dumps(values), encoding="utf-8")
    return file


def test_progress_recovery_and_redaction(tmp_path):
    monitor = RecentJobs(tmp_path)
    assert not monitor.refresh()
    assert not (tmp_path / "jobs").exists()
    file = _write(tmp_path)
    assert monitor.refresh()
    assert monitor.rows[0]["progress"] == 0.25 and not monitor.rows[0]["stale"]
    assert set(monitor.rows[0]) == {"id", "op", "state", "progress", "error", "result", "updated", "stale"}
    assert not monitor.refresh()
    _write(tmp_path, updated=time.time() - 150)
    assert monitor.refresh() and monitor.rows[0]["stale"]
    _write(tmp_path, state="failed", error={"code": "E_LIMIT", "msg": "sensitive input"}, result="r:abc12345")
    assert monitor.refresh() and not monitor.rows[0]["stale"]
    assert monitor.rows[0]["result"] == "r:abc12345"
    assert monitor.rows[0]["error"] == "E_LIMIT"
    assert "sensitive" not in json.dumps(monitor.rows)
    file.unlink()
    assert monitor.refresh() and not monitor.rows
    _write(tmp_path, state="cancelled", error={"code": "private path"}, progress=float("nan"), result="../../file")
    assert monitor.refresh()
    assert monitor.rows[0]["error"] is monitor.rows[0]["progress"] is monitor.rows[0]["result"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"id": "j:23456789"},
        {"op": "../../command"},
        {"op": "missing"},
        {"op": "x." + "a" * 200},
        {"updated": True},
        {"updated": float("inf")},
        {"state": ["running"]},
        {"state": "starting"},
        {"current": "x" * 65537},
    ],
)
def test_invalid_reports_do_not_hide_other_jobs(tmp_path, change):
    _write(tmp_path, 1, **change)
    _write(tmp_path, 2, state="done", progress=1)
    monitor = RecentJobs(tmp_path)
    assert monitor.refresh()
    assert [row["id"] for row in monitor.rows] == ["j:00000002"]


def test_links_are_ignored_and_a_file_preview_has_no_workspace_jobs(ws, tmp_path):
    ws.ensure()
    file = _write(ws.state)
    link = tmp_path / "copy.json"
    os.link(file, link)
    monitor = RecentJobs(ws.state)
    assert not monitor.refresh()
    link.unlink()
    assert monitor.refresh()
    (ws.root / "sample.stl").write_text("solid sample\nendsolid sample\n", encoding="ascii")
    project = Project(ws.root / "sample.stl")
    try:
        assert project.snapshot()["background"] == []
    finally:
        project.close()


def test_only_latest_reports_are_shown(tmp_path):
    for i in range(24):
        file = _write(tmp_path, i, updated=1000000000 + i)
        os.utime(file.parent, (1000000000 + i,) * 2)
    jobs = RecentJobs(tmp_path)
    assert jobs.refresh()
    assert [row["id"] for row in jobs.rows] == [f"j:{i:08x}" for i in reversed(range(8, 24))]
    assert not jobs.refresh()
    before = jobs.directory.stat()
    _write(tmp_path, 99)
    os.utime(jobs.directory, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert jobs.refresh() and jobs.rows[0]["id"] == "j:00000063"
    # A previously old job can finish with the same parent directory timestamp.
    changed = _write(tmp_path, 1, state="done", progress=1.0, updated=time.time() + 1)
    os.utime(changed.parent, (time.time() + 1,) * 2)
    assert jobs.refresh() and jobs.rows[0]["id"] == "j:00000001"


def test_unchanged_finished_jobs_do_not_reopen_files_on_every_tick(tmp_path, monkeypatch):
    file = _write(tmp_path, state="done", progress=1.0, result="r:abcde012")
    monitor = RecentJobs(tmp_path)
    assert monitor.refresh()
    with monkeypatch.context() as same:
        same.setattr(Path, "open", lambda *args: pytest.fail("read unchanged status"))
        assert not monitor.refresh()
    file.write_bytes(b"bad")
    assert monitor.refresh() and not monitor.rows
    _write(tmp_path, state="cancelled")
    assert monitor.refresh() and monitor.rows[0]["state"] == "cancelled"
