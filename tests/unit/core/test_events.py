"""Workspace notifications, durable input identity and the independent writer lock."""

from __future__ import annotations

import json
import os
import shutil
import statistics
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai import call
from cad_for_ai.core import link
from cad_for_ai.core import workspace as storage
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.types import ModelRef
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.kernel import guards
from cad_for_ai.testing import fixture_model


def _events(ws: Workspace) -> list[dict]:
    return [json.loads(line) for line in (ws.state / "events.jsonl").read_text(encoding="ascii").splitlines()]


def _cube(size: int) -> Any:
    return fixture_model("cube", size_mm=size)[0]


def test_existing_workspace_gets_local_ignore_without_overwriting_custom_rules(ws: Workspace) -> None:
    ws.state.mkdir()
    (ws.state / "workspace.json").write_text("{}", encoding="ascii")
    ignore = ws.state / ".gitignore"
    ws.ensure()
    assert ignore.read_bytes() == b"*\n"
    ignore.write_bytes(b"*\n!custom.json\n")
    ws.ensure()
    assert ignore.read_bytes() == b"*\n!custom.json\n"


@pytest.mark.skipif(not shutil.which("git"), reason="Git unavailable")
def test_local_runtime_stays_out_of_git(ws: Workspace) -> None:
    subprocess.run(["git", "init", "-q"], cwd=ws.root, check=True)
    result = call("calc.expr", expr="100mm / 2")
    assert result.ok and ws.result_path(result.id).is_file()
    assert (ws.state / ".gitignore").read_bytes() == b"*\n"
    status = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"], cwd=ws.root, check=True, capture_output=True
    )
    assert b".cadforai/" not in status.stdout


def test_actor_and_ascii_snapshot(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CADFORAI_VIA", "viewer")
    monkeypatch.setenv("CADFORAI_CLIENT", "client Ω")
    event = {"ev": "start", "op": "calc.expr", "call": "10-1"}
    ws.append_event(event)
    assert "t" not in event and "by" not in event
    monkeypatch.delenv("CADFORAI_VIA")
    monkeypatch.delenv("CADFORAI_CLIENT")
    with link.via("mcp"):
        ws.append_event({"ev": "end", "call": "10-1", "t": 1.125})
    assert link.actor()["via"] == "python"
    start, end = _events(ws)
    assert start["by"] == {"via": "viewer", "client": "client Ω", "pid": os.getpid()}
    assert start["t"] == round(start["t"], 3)
    assert end["t"] == 1.125 and end["by"]["via"] == "mcp"
    assert end["by"]["client"] is None


def test_cut_and_torn_records(ws: Workspace) -> None:
    path = ws.ensure() / "events.jsonl"
    path.write_bytes(b'{"ev":"broken"')
    ws.append_event({"ev": "result", "call": "1-7", "op": "t", "id": "r:abcd1234", "inputs": {"x": "Z" * 5000}})
    ws.append_event({"ev": "gc", "dropped": [["X" * 5000, 1]]})
    torn, result, garbage = path.read_bytes().splitlines()
    assert torn == b'{"ev":"broken"'
    assert len(result) + 1 <= 4096 and len(garbage) + 1 <= 4096
    row = json.loads(result)
    assert row["cut"] and row["id"] == "r:abcd1234" and row["call"] == "1-7"
    assert "inputs" not in row
    assert json.loads(garbage)["cut"]


def test_rotation_when_busy(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(storage, "_EVENT_ROTATE", 1)
    ws.append_event({"ev": "one"})
    replace = os.replace
    tried = []

    def busy(src: Path, dst: Path) -> None:
        tried.append(dst)
        raise PermissionError("open by another process")

    monkeypatch.setattr(storage.os, "replace", busy)
    ws.append_event({"ev": "two"})
    assert tried == [ws.state / "events.1.jsonl"]
    assert [row["ev"] for row in _events(ws)] == ["one", "two"]
    monkeypatch.setattr(storage.os, "replace", replace)
    ws.append_event({"ev": "three"})
    older = (ws.state / "events.1.jsonl").read_bytes().splitlines()
    assert [json.loads(line)["ev"] for line in older] == ["one", "two"]
    assert [row["ev"] for row in _events(ws)] == ["three"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file sharing semantics")
def test_windows_open_reader_defers_rotation(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(storage, "_EVENT_ROTATE", 1)
    ws.append_event({"ev": "before"})
    with (ws.state / "events.jsonl").open("rb") as reader:
        ws.append_event({"ev": "during"})
        assert [json.loads(line)["ev"] for line in reader.read().splitlines()] == ["before", "during"]
    ws.append_event({"ev": "after"})
    assert len((ws.state / "events.1.jsonl").read_bytes().splitlines()) == 2
    assert _events(ws)[0]["ev"] == "after"


def test_model_identifiers_and_gc(ws: Workspace) -> None:
    first = ws.save(_cube(10), "block", op="test", result="r:00000001")
    assert ws.save(_cube(10), "block", op="test", result=None) == first
    ws.save(_cube(20), "block", op="test", result=None, parent=first.hash)
    with guards.collect_warnings() as warnings:
        ws.save(_cube(30), "block", op="test", result="r:00000003", parent=first.hash)
    assert any(w["code"] == "W_VERSION_RACE" for w in warnings)
    assert ws.renew_name("block@v1", result="r:00000001") == "block@v4"
    ws.gc(keep_versions=1, grace_s=0)
    a, b, c, d, removed = _events(ws)
    assert [r["ev"] for r in [a, b, c, d]] == ["model"] * 4
    assert [r["v"] for r in [a, b, c, d]] == [1, 2, 3, 4]
    assert [r["parent_v"] for r in [a, b, c]] == [None, 1, 1]
    assert not a["race"] and not b["race"] and c["race"]
    assert d["hash"] == a["hash"] == first.hash and d["result"] == "r:00000001"
    assert removed["ev"] == "gc" and removed["dropped"] == [["block", 2], ["block", 3]]


def test_events_are_optional_and_recover(ws: Workspace) -> None:
    path = ws.ensure() / "events.jsonl"
    path.mkdir()  # Even a privileged process cannot open this directory as an append stream.
    env = call("calc.expr", expr="5*2")
    assert env.ok and env.data["value"] == 10
    path.rmdir()
    Workspace(ws.root).append_event({"ev": "available"})
    assert _events(ws)[0]["lost"] == 3


def test_call_pair_cache_and_failure(ws: Workspace) -> None:
    ws.save(_cube(10), "shape", op="test", result=None)
    first = call("measure.bbox", model="shape")
    assert first.ok
    cached = call("measure.bbox", model="shape")
    assert cached.ok and cached.meta["cached"]
    bad = call("measure.bbox", model="missing")
    assert not bad.ok
    _, a, r, b, c, d, e, f = _events(ws)
    assert a["model"] == "shape" and a["call"] == r["call"] == b["call"]
    assert r["inputs"] == {"model": "shape@v1"} and r["id"] == first.id
    assert r["ok"] and r["findings"] == 0 and b["ms"] >= 0 and not b["cached"]
    assert c["call"] == d["call"] and c["call"] != a["call"] and d["cached"]
    assert b["result"] == d["result"] == first.id
    assert e["call"] == f["call"] and not f["ok"] and f["error"] == "E_REF_NOT_FOUND"
    assert all(row["ev"] == "start" for row in (a, c, e))
    assert all(row["ev"] == "end" for row in (b, d, f))
    assert link.call_id.get() is None


def test_stored_inputs_keep_versions_out_of_envelopes(ws: Workspace, tmp_path: Path) -> None:
    ws.save(_cube(10), "block", op="test", result=None)
    (ws.root / "part.stl").write_text("solid part\nendsolid part\n", encoding="ascii")
    with use_registry(Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")):

        @op("measure.eventref", version="1.0.0", returns={"count": Metric("count", "input count")})
        def refs(ctx: Ctx, model: ModelRef, inputs: list[ModelRef], label: str) -> dict:
            """Pin model references while a plain label is unchanged.

            Args:
                model: original model.
                inputs: additional models.
                label: text matching a model name.
            """
            return {"count": len(inputs) + 1}

        env = call(
            "measure.eventref", model="block", inputs=["part.stl", "block@latest", "fixture:cube"], label="block"
        )
    assert env.ok, env.error
    ws.save(_cube(11), "block", op="test", result=None)
    full = ws.result(env.id)
    assert full["inputs"] == {
        "model": "block@v1",
        "inputs": ["file:part.stl", "block@v1", "fixture:cube"],
        "label": "block",
    }
    assert full["params"]["model"] == "block" and full["params"]["inputs"][0] == "part.stl"
    assert all("inputs" not in json.loads(env.to_json(detail)) for detail in ("full", "normal", "summary"))
    event = next(e for e in _events(ws) if e["ev"] == "result")
    assert event["inputs"] == {
        "model": "block@v1",
        "inputs[0]": "file:part.stl",
        "inputs[1]": "block@v1",
        "inputs[2]": "fixture:cube",
    }


def test_in_memory_geometry_is_represented_by_content_identity(ws: Workspace) -> None:
    from cad_for_ai.core.execute import in_process

    block = _cube(10).evolve(meta={"source": "unrelated-private-source", "samples": list(range(10000))})
    # Populate the model's internal caches before it crosses the result boundary.
    block.arrays()
    with in_process():
        direct = call("measure.summary", model=block, cache=False)
        nested = call("asm.create", parts={"left": block, "right": _cube(12)}, cache=False)
    for env in (direct, nested):
        assert env.ok, env.error
        raw = ws.result_path(env.id).read_bytes()
        assert len(raw) < 16000
        assert b"unrelated-private-source" not in raw and b"_cache" not in raw
        stored = json.loads(raw)
        assert stored["inputs"] == stored["params"]
    assert direct.full["params"]["model"] == "model:" + block.version_hash()
    assert nested.full["params"]["parts"] == {
        "left": "model:" + block.version_hash(),
        "right": "model:" + _cube(12).version_hash(),
    }
    assembly = ws.load(nested.models["out"])
    assert assembly.part_model("left").version_hash() == block.version_hash()
    assert assembly.part_model("right").version_hash() == _cube(12).version_hash()


def test_only_model_refs_are_emitted(ws: Workspace) -> None:
    ws.save(_cube(10), "block", op="test", result=None)
    made = call("asm.create", parts={"base": "block", "lid": "fixture:cube"}, save_as="assembly")
    assert made.ok, made.error
    distance = call("measure.distance", a="block::all", b="fixture:cube::all")
    assert distance.ok, distance.error
    assert ws.result(distance.id)["inputs"]["a"] == "block@v1::all"
    secret = call(
        "calc.expr", expr="vars.plain", vars={"plain": 24, "model": "pretend@v1", "secret": "private-payload"}
    )
    assert secret.ok and ws.result(secret.id)["inputs"]["vars"]["secret"] == "private-payload"
    payload = (ws.state / "events.jsonl").read_text(encoding="ascii")
    assert "private-payload" not in payload and "pretend" not in payload and "vars.plain" not in payload
    results = {r["id"]: r["inputs"] for r in _events(ws) if r["ev"] == "result"}
    assert results[made.id] == {"parts.base": "block@v1", "parts.lid": "fixture:cube"}
    assert results[distance.id] == {"a": "block@v1", "b": "fixture:cube"}
    assert results[secret.id] == {}


def test_nested_calls_share_a_single_pair(ws: Workspace) -> None:
    env = call("asm.bom", asm="fixture:asm_hinge")
    assert env.ok, env.error
    rows = _events(ws)
    assert [r["ev"] for r in rows].count("start") == [r["ev"] for r in rows].count("end") == 1
    assert any(r["ev"] == "result" and r["op"].startswith("measure.mass@") for r in rows)
    assert all(r["call"] == rows[0]["call"] for r in rows if r["ev"] in ("start", "end", "result"))


def test_two_processes_append_complete_records(ws: Workspace) -> None:
    ws.ensure()
    writer = """
import sys
from cad_for_ai.core.workspace import Workspace
ws=Workspace(sys.argv[1])
for i in range(500):
    ws.append_event({"ev":"row","writer":sys.argv[2],"n":i})
"""
    workers = [subprocess.Popen([sys.executable, "-c", writer, str(ws.root), str(i)]) for i in range(2)]
    for process in workers:
        assert process.wait(timeout=45) == 0
    records = _events(ws)
    assert len(records) == 1000
    for i in range(2):
        assert [r["n"] for r in records if r["writer"] == str(i)] == list(range(500))


@pytest.mark.skipif(sys.platform != "win32", reason="Windows read-open latency")
def test_slow_log_reader_does_not_block_another_writer(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    other = Workspace(ws.root)
    other.append_event({"ev": "initial"})
    path = ws.state / "events.jsonl"
    started, resume = threading.Event(), threading.Event()
    original = Path.open

    def stall(file, mode="r", *args, **kwargs):
        if file == path and mode == "rb":
            started.set()
            assert resume.wait(10)
        return original(file, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", stall)
    with ThreadPoolExecutor(max_workers=1) as pool:
        waiting = pool.submit(ws.append_event, {"ev": "slow"})
        try:
            assert started.wait(5)
            other.append_event({"ev": "fast"})
            assert [row["ev"] for row in _events(ws)] == ["initial", "fast"]
        finally:
            resume.set()
        waiting.result(timeout=10)
    assert [row["ev"] for row in _events(ws)] == ["initial", "fast", "slow"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows read-open latency")
@pytest.mark.parametrize("change", ["torn", "rotate"])
def test_log_tail_is_rechecked_after_a_concurrent_change(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    path = ws.ensure() / "events.jsonl"
    path.write_bytes(b'{"ev":"initial"}\n')
    original = Path.open
    triggered = False

    def interrupt(file, mode="r", *args, **kwargs):
        nonlocal triggered
        if file == path and mode == "rb":
            triggered = True
            if change == "rotate":
                path.rename(ws.state / "events.1.jsonl")
            else:
                reader = original(file, mode, *args, **kwargs)
                with original(file, "ab") as writer:
                    writer.write(b'{"ev":"unfinished"')
                return reader
        return original(file, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", interrupt)
    ws.append_event({"ev": "next"})
    assert triggered
    data = path.read_text(encoding="ascii").splitlines()
    assert json.loads(data[-1])["ev"] == "next"
    if change == "torn":
        assert data[:2] == ['{"ev":"initial"}', '{"ev":"unfinished"']
    else:
        assert len(data) == 1
        assert (ws.state / "events.1.jsonl").read_bytes() == b'{"ev":"initial"}\n'


def test_lock_contention_is_bounded_and_reported(ws: Workspace) -> None:
    ws.ensure()
    holder = """
import sys
from pathlib import Path
from cad_for_ai.core.workspace import _os_lock
lock=_os_lock(Path(sys.argv[1]))
lock.acquire()
print("locked",flush=True)
input()
lock.release()
"""
    with subprocess.Popen(
        [sys.executable, "-c", holder, str(ws.state / "events.lock")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    ) as proc:
        assert proc.stdout.readline().strip() == "locked"
        start = time.monotonic()
        ws.append_event({"ev": "busy"})
        elapsed = time.monotonic() - start
        proc.communicate("\n", timeout=10)
        assert 0.04 <= elapsed < 0.5
    ws.append_event({"ev": "free"})
    assert _events(ws)[0]["lost"] == 1 and len(_events(ws)) == 1


@pytest.mark.slow
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux timing baseline")
def test_save_append_cost(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    durations = []
    original = ws.append_event

    def timed(record: dict) -> None:
        start = time.perf_counter()
        original(record)
        durations.append(time.perf_counter() - start)

    monkeypatch.setattr(ws, "append_event", timed)
    for i in range(100):
        ws.save(_cube(i + 1), "block", op="test", result=None)
    assert len(_events(ws)) == 100 and statistics.median(durations) < 0.001
