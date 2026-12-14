"""Check attribution and privacy at the actual CLI, MCP, JSONL, worker and job boundaries."""

from __future__ import annotations

import json
import os
import subprocess
import sysconfig
from pathlib import Path

import pytest

from cad_for_ai import call
from cad_for_ai.core.result import Envelope
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.serve.session import AgentSession

pytestmark = pytest.mark.integration


def _events(ws: Workspace) -> list[dict]:
    return [json.loads(line) for line in (ws.state / "events.jsonl").read_text(encoding="ascii").splitlines()]


def _one_pair(ws: Workspace, channel: str) -> tuple[dict, dict]:
    records = _events(ws)
    start, end = [r for r in records if r["ev"] in ("start", "end")]
    assert start["ev"] == "start" and end["ev"] == "end"
    assert start["by"]["via"] == end["by"]["via"] == channel
    assert start["call"] == end["call"]
    assert all(r["call"] == start["call"] for r in records if r["ev"] == "result")
    return start, end


@pytest.mark.mcp
def test_mcp_call(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("mcp")
    import anyio
    import mcp.types as mt
    from mcp import Client

    from cad_for_ai.mcp.server import build_server

    monkeypatch.setenv("CADFORAI_CLIENT", "event-test")
    agent = AgentSession(workspace=ws.root)
    agent.start()
    server = build_server(agent)

    async def run() -> dict:
        async with Client(server, client_info=mt.Implementation(name="event-test", version="1.0")) as client:
            response = await client.call_tool(
                "cad_call", {"op": "measure.bbox", "params": {"model": "fixture:cube"}, "wait_s": 60}
            )
            return json.loads(response.content[0].text)

    try:
        env = anyio.run(run)
        assert env["ok"] and "inputs" not in env
    finally:
        agent.close()
    start, end = _one_pair(ws, "mcp")
    assert start["by"]["client"] == "event-test"
    assert start["model"] == "fixture:cube" and end["result"] == env["id"]
    assert link_channel() == "python"


def link_channel() -> str:
    from cad_for_ai.core.link import actor

    return actor()["via"]


def test_jsonl_script_source_stays_out_of_event_log(ws: Workspace) -> None:
    agent = AgentSession(workspace=ws.root, transport="jsonl")
    agent.start()
    source = """import manifold3d as m
# private design contents
def build():
    return m.Manifold.cube((2,3,4))
"""
    try:
        record = agent.start_call("model.script", {"source": source})
        assert record.wait(90)
        env = json.loads(agent.result_text(record))
        assert env["ok"], env
    finally:
        agent.close()
    _one_pair(ws, "jsonl")
    emitted = (ws.state / "events.jsonl").read_text(encoding="ascii")
    assert "private design contents" not in emitted and "source" not in emitted
    result = next(row for row in _events(ws) if row["ev"] == "result" and row["id"] == env["id"])
    assert result["inputs"] == {}
    assert "inputs" not in env


def test_cli_reuses_cached_result(ws: Workspace) -> None:
    executable = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")
    for hit in (False, True):
        proc = subprocess.run(
            [str(executable), "measure.bbox", "model=fixture:cube"],
            cwd=ws.root,
            timeout=90,
            check=True,
            capture_output=True,
            encoding="utf-8",
        )
        env = json.loads(proc.stdout)
        assert env["ok"] and "inputs" not in env
        last = _events(ws)[-1]
        assert last["by"]["via"] == "cli" and last["ev"] == "end"
        assert last["cached"] is hit and last["result"] == env["id"]
    assert [r["ev"] for r in _events(ws)] == ["start", "result", "end", "start", "end"]


def test_pool_results_have_one_parent_call(ws: Workspace) -> None:
    env = call("mesh.minkowski", a="fixture:cube", b="fixture:cube:size_mm=2")
    assert env.ok, env.error
    start, end = _one_pair(ws, "python")
    assert start["model"] == "fixture:cube" and end["result"] == env.id
    result = next(r for r in _events(ws) if r["ev"] == "result")
    assert result["by"]["via"] == "worker" and result["by"]["pid"] != os.getpid()
    assert result["inputs"] == {"a": "fixture:cube", "b": "fixture:cube:size_mm=2"}


def test_job_results_have_one_parent_call(ws: Workspace) -> None:
    from cad_for_ai.runner import jobs

    job = call("measure.bbox", model="fixture:cube", job=True)
    assert job.ok, job.error
    env = jobs.wait(job.id, 90)
    assert isinstance(env, Envelope) and env.ok
    _, end = _one_pair(ws, "python")
    assert end["job"] == job.id and end["result"] is None
    result = next(row for row in _events(ws) if row["ev"] == "result")
    assert result["id"] == env.id and result["by"]["via"] == "job"
