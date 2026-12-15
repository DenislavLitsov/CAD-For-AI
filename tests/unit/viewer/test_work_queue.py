"""Verify resource ownership and cancellation without relying on machine speed."""

import contextlib
import hashlib
import io
import json
import os
import socket
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from cad_for_ai.viewer import jobs, project
from cad_for_ai.viewer.jobs import ViewerError, Worker
from cad_for_ai.viewer.project import Project


@pytest.fixture
def scene(ws, monkeypatch):
    for name in ("red", "green", "blue", "extra"):
        (ws.root / f"{name}.stl").write_text(name, encoding="ascii")

    def fake_export(kind, *, file, output, **params):
        assert kind == "export"
        # Two files may have the same object hash but different import warnings.
        original = Path(file).read_bytes()
        Path(output).with_suffix(".glb").write_bytes(b"012345")
        Path(output).with_suffix(".json").write_bytes(b"1234")
        return {"hash": hashlib.sha256(original).hexdigest(), "kind": "mesh", "tris": 1}

    with contextlib.closing(Project(ws.root)) as model:
        monkeypatch.setattr(model.bulk, "submit", fake_export)
        yield model


def test_preview_only_reuses_the_same_unchanged_source_once():
    from cad_for_ai.viewer.worker import _PreviewSource

    cache = _PreviewSource()
    source = object()
    cache.put("file1", source, ["warning"])
    assert cache.take("file2") is None
    assert cache.take("file1") is None
    cache.put("file1", source, ["warning"])
    assert cache.take("file1") == (source, ["warning"])
    assert cache.take("file1") is None


def test_annotation_worker_is_independent_of_inspections(scene, monkeypatch):
    calls = []

    def track(self, job, **params):
        calls.append((self, job, params))
        return {"rev": 1}

    monkeypatch.setattr(Worker, "submit", track)
    scene.inspect("pose", {"file": "red.stl"})
    scene.update("selection", {"base_rev": 0, "active": False})
    scene.update("notes", {"action": "edit", "base_rev": 0})
    assert [entry[:2] for entry in calls] == [
        (scene.quick, "pose"),
        (scene.annotations, "selection"),
        (scene.annotations, "notes"),
    ]
    assert scene.annotations not in (scene.quick, scene.bulk)
    assert all("connection" not in entry[2] for entry in calls[1:])


def test_annotation_requests_do_not_wait_for_compute_slots(monkeypatch):
    from cad_for_ai.core import stdio
    from cad_for_ai.runner import lease
    from cad_for_ai.viewer import worker

    @contextlib.contextmanager
    def one_slot(*, timeout_s):
        assert not active
        active.append(timeout_s)
        yield
        active.pop()

    active = []
    requests = ["selection", "notes", "measure", "section", "export"]
    stream = io.StringIO("".join(json.dumps({"job": name}) + "\n" for name in requests))
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdin", stream)
    monkeypatch.setattr(stdio, "protect_stdout", lambda: out)
    monkeypatch.setattr(lease, "hold", one_slot)
    monkeypatch.setattr(worker, "dispatch", lambda request: [request["job"], bool(active)])
    monkeypatch.setattr(os, "environ", os.environ.copy())
    worker.main()
    assert [json.loads(row)["out"] for row in out.getvalue().splitlines()] == [
        [job, job not in ("selection", "notes")] for job in requests
    ]


def test_busy_queue_and_aborted_waiter_do_not_start_jobs(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "_MAX_INSPECTIONS", 1)
    worker = Worker(tmp_path)
    client, server = socket.socketpair()
    with client, server, worker.queue.lock:
        with worker.queue._inspections, pytest.raises(ViewerError, match="pending inspections"):
            worker.submit("section", connection=server)
        client.close()
        with pytest.raises(ConnectionAbortedError):
            worker.submit("section", connection=server)
        assert worker.queue._inspections.acquire(blocking=False)
        worker.queue._inspections.release()
    assert worker.process is None


@pytest.mark.parametrize("kind", ["measure", "export"])
def test_active_inspection_stops_when_its_own_tab_disconnects(tmp_path, monkeypatch, kind):
    stopped = threading.Event()
    client, server = socket.socketpair()

    class Output(io.StringIO):
        def readline(self, limit):
            client.close()
            # A bounded deadlock guard, no latency assertion.
            assert stopped.wait(30)
            return ""

    worker = Worker(tmp_path)
    monkeypatch.setattr(worker, "_stop", lambda child: stopped.set())
    monkeypatch.setattr(worker, "_launch", lambda: SimpleNamespace(stdin=io.StringIO(), stdout=Output()))
    with client, server, pytest.raises(ConnectionAbortedError):
        worker.submit(kind, connection=server)
    assert stopped.is_set() and worker.process is None and not worker.queue.lock.locked()
    # A subsequent request still owns its own socket and gets a new process.
    client, server = socket.socketpair()
    response = io.StringIO('{"ok":true,"out":{"distance_mm":4}}\n')
    monkeypatch.setattr(worker, "_launch", lambda: SimpleNamespace(stdin=io.StringIO(), stdout=response))
    with client, server:
        client.sendall(b"next")
        assert worker.submit("measure", connection=server) == {"distance_mm": 4}
        assert server.recv(4) == b"next"


def test_disconnect_never_cancels_workspace_mutations(tmp_path, monkeypatch):
    worker = Worker(tmp_path)
    writes = ("selection", "notes", "import", "restore", "sample")
    response = io.StringIO('{"ok":true,"out":{"saved":true}}\n' * len(writes))
    child = SimpleNamespace(stdin=io.StringIO(), stdout=response, poll=lambda: None)
    monkeypatch.setattr(worker, "_launch", lambda: child)
    client, server = socket.socketpair()
    with client, server:
        client.close()
        for job in writes:
            assert worker.submit(job, connection=server) == {"saved": True}


def test_abandoned_view_does_not_block_cached_exports_or_mutate_a_pair(scene, monkeypatch):
    first = scene.view({"file": "red.stl"})
    before = set(scene.temp.iterdir())
    client, server = socket.socketpair()
    with client, server, scene.export_queue.lock:
        client.close()
        with pytest.raises(ConnectionAbortedError):
            scene.view({"file": "blue.stl"}, connection=server)
        assert scene.view({"file": "red.stl"}) == first

    def interrupted(kind, *, connection, output, **params):
        assert kind == "export" and connection is server
        Path(output).with_suffix(".glb").write_bytes(b"partial")
        Path(output).with_name(".display.json.42.8.tmp").write_bytes(b"pending")
        raise ConnectionAbortedError

    monkeypatch.setattr(scene.bulk, "submit", interrupted)
    client, server = socket.socketpair()
    with client, server, pytest.raises(ConnectionAbortedError):
        scene.view({"file": "blue.stl"}, connection=server)
    assert set(scene.temp.iterdir()) == before
    assert list(scene.cache.values()) == [first]


def test_oversized_worker_reply_is_discarded_before_parsing(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "_MAX_REPLY", 12)
    worker = Worker(tmp_path)
    child = SimpleNamespace(stdin=io.StringIO(), stdout=io.StringIO('{"ok": true, "out": {}}\n'), poll=lambda: 0)
    monkeypatch.setattr(worker, "_launch", lambda: child)
    with pytest.raises(ViewerError) as failure:
        worker.submit("measure")
    assert failure.value.status == 413
    assert worker.process is None and child.stdout.closed


def test_display_eviction_respects_streams_and_returns_both_files(scene, monkeypatch):
    monkeypatch.setattr(project, "_MAX_DISPLAYS", 1)
    monkeypatch.setattr(project, "_FETCH_GRACE", 0)
    original = scene.view({"file": "red.stl"})
    filenames = [original[field].split("/")[-1] for field in ("glb", "index")]
    paths = [scene.blobs[name] for name in filenames]
    with scene.blob(filenames[0]) as glb:
        with pytest.raises(ViewerError, match="still in use"):
            scene.view({"file": "green.stl"})
        assert glb.read_bytes() == b"012345"
        assert set(scene.temp.iterdir()) == set(paths)
        with scene.blob(filenames[1]) as index:
            assert index.read_bytes() == b"1234"
    scene.view({"file": "green.stl"})
    assert len(scene.cache) == 1 and len(scene.blobs) == 2
    for name, path in zip(filenames, paths):
        assert not path.exists()
        with pytest.raises(ViewerError) as failure, scene.blob(name):
            pytest.fail("Evicted blob served")
        assert failure.value.status == 404


def test_protect_pending_fetch_and_reclaim_failed_export(scene, monkeypatch):
    monkeypatch.setattr(project, "_MAX_DISPLAYS", 1)
    monkeypatch.setattr(project, "_FETCH_GRACE", float("inf"))
    scene.view({"file": "red.stl"})
    before = set(scene.temp.iterdir())
    with pytest.raises(ViewerError, match="still in use"):
        scene.view({"file": "green.stl"})

    def interrupted(*args, output, **kwargs):
        Path(output).with_suffix(".glb").write_bytes(b"incomplete")
        raise OSError("worker stopped")

    monkeypatch.setattr(scene.bulk, "submit", interrupted)
    with pytest.raises(OSError, match="worker stopped"):
        scene.view({"file": "blue.stl"})
    assert set(scene.temp.iterdir()) == before


def test_cache_lru_is_byte_bounded_and_touching_a_display_protects_it(scene, monkeypatch):
    monkeypatch.setattr(project, "_MAX_DISPLAY_BYTES", 29)
    monkeypatch.setattr(project, "_FETCH_GRACE", 0)
    red = scene.view({"file": "red.stl"})
    green = scene.view({"file": "green.stl"})
    assert scene.view({"file": "red.stl"}) == red
    blue = scene.view({"file": "blue.stl"})
    assert list(scene.cache.values()) == [red, blue]
    assert green["index"].split("/")[-1] not in scene.blobs
    assert sum(p.stat().st_size for p in scene.temp.iterdir()) == 20
    monkeypatch.setattr(project, "_MAX_DISPLAY_BYTES", 9)
    with pytest.raises(ViewerError) as failure:
        scene.view({"file": "extra.stl"})
    assert failure.value.status == 413 and list(scene.cache.values()) == [red, blue]


def test_identical_copies_share_the_same_display_with_bounded_aliases(scene, monkeypatch):
    monkeypatch.setattr(project, "_MAX_SOURCE_KEYS", 2)
    red = scene.view({"file": "red.stl"})
    paths = set(scene.blobs.values())
    for _ in range(4):
        token = scene.upload("copy.stl", io.BytesIO(b"red"), 3)
        assert scene.view(token) == red
        assert set(scene.blobs.values()) == paths
    assert len(scene.cache) == 2
    assert set(scene.temp.iterdir()) == set(scene.blobs.values()) | set(scene.uploads.values())
    monkeypatch.setattr(project, "_MAX_DISPLAYS", 1)
    for entry in scene._displays.values():
        entry.protected_until = 0
    scene.view({"file": "green.stl"})
    assert len(scene.cache) == 1
    assert all(not p.exists() for p in paths)


def test_equal_geometry_with_different_import_warnings_keeps_both_indexes(ws, monkeypatch):
    from cad_for_ai.testing import fixture_model
    from cad_for_ai.viewer import worker

    mesh, _ = fixture_model("cube")
    (ws.root / "plain.obj").touch()
    (ws.root / "material.obj").touch()
    monkeypatch.chdir(ws.root)

    def load(path, scratch):
        return mesh, ["W_VIEW_MATERIALS_SKIPPED"] if path.name == "material.obj" else []

    monkeypatch.setattr(worker, "_import", load)
    with contextlib.closing(Project(ws.root)) as scene:
        monkeypatch.setattr(scene.bulk, "submit", lambda kind, **data: worker.dispatch({"job": kind, **data}))
        first = scene.view({"file": "plain.obj"})
        second = scene.view({"file": "material.obj"})
        assert first["hash"] == second["hash"] and first["q"] != second["q"]
        for result, skipped in ((first, False), (second, True)):
            with scene.blob(result["index"].split("/")[-1]) as path:
                record = json.loads(path.read_bytes())
                assert result["q"] == record["q"]
                assert ("W_VIEW_MATERIALS_SKIPPED" in record["warn"]) is skipped


def test_incomplete_upload_releases_bytes_and_cannot_bypass_quota(scene, monkeypatch):
    monkeypatch.setattr(project, "_MAX_UPLOAD_BYTES", 6)

    class ConcurrentDrop(io.BytesIO):
        def read(self, size):
            with pytest.raises(ViewerError) as failure:
                scene.upload("second.stl", io.BytesIO(b"34"), 2)
            assert failure.value.status == 413
            return super().read(size)

    with pytest.raises(ValueError, match="interrupted"):
        scene.upload("first.stl", ConcurrentDrop(b"12"), 5)
    assert not list(scene.temp.iterdir())
    saved = scene.upload("retry.stl", io.BytesIO(b"123456"), 6)
    assert scene.uploads[saved["file"]].read_bytes() == b"123456"
    with pytest.raises(ViewerError):
        scene.upload("third.stl", io.BytesIO(b"7"), 1)
