"""`cadforai serve jsonl` (section 5.4): one request per line, one response per line, every command, errors as
envelopes, 100 calls served by one process, and a stdout that prints of ops cannot corrupt."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from cad_for_ai.serve.jsonl import serve
from cad_for_ai.serve.session import AgentSession
from cad_for_ai.testing import stub_op


def _serve(ws: Any, requests: list[Any]) -> list[dict]:
    session = AgentSession(workspace=ws.root, transport="jsonl")
    session.start()
    out = io.StringIO()
    lines = [r if isinstance(r, str) else json.dumps(r) for r in requests]
    assert serve(lines, out, session=session) == 0
    return [json.loads(line) for line in out.getvalue().splitlines()]


def test_every_command(ws: Any) -> None:
    """call, find, describe, show, run (design.run stubbed), job, session; an unknown cmd and a line that is not JSON
    are answered with error envelopes; the first answer states the workspace."""
    requests = [
        {"id": 1, "cmd": "call", "op": "meta.units", "params": {"value": "0.25 in"}},
        {"id": 2, "cmd": "find", "query": "units"},
        {"id": 3, "cmd": "describe", "op": "ws.gc"},
        {"id": 4, "cmd": "show", "ref": "ws"},
        {"id": 5, "cmd": "run", "steps": {"a": {"op": "meta.units"}}},
        {"id": 6, "cmd": "job", "action": "list"},
        {"id": 7, "cmd": "session", "defaults": {"to": "cm"}},
        {"id": 8, "cmd": "call", "op": "meta.units", "params": {"value": "1 in"}, "detail": "summary"},
        {"id": 9, "cmd": "teleport"},
        "not json",
    ]
    with stub_op("design.run", returns={"run": "r:00000003"}):
        answers = _serve(ws, requests)
    by_id = {a["id"]: a["out"] for a in answers}
    assert answers[0]["workspace"] == Path(ws.root).as_posix() and "workspace" not in answers[1]
    assert by_id[1]["data"]["canonical_value"] == 6.35 and by_id[1]["meta"]["workspace"]
    assert "meta.units(" in by_id[2]
    assert by_id[3].startswith("ws.gc@1.0.0")
    assert json.loads(by_id[4]["text"])["root"] == Path(ws.root).as_posix()
    assert by_id[5]["ok"]
    assert by_id[6]["cols"][0] == "job"
    assert by_id[7]["defaults"] == {"to": "cm"}
    assert by_id[8]["summary"] == "1 in = 2.54 cm (length)" and "data" not in by_id[8]
    assert by_id[9]["error"]["code"] == "E_PARAM_RANGE" and "call" in by_id[9]["error"]["allowed"]
    assert by_id[None]["error"]["code"] == "E_PARAM_TYPE"


def test_wait_s_and_job_wait(ws: Any) -> None:
    """A call with wait_s answers a job handle while it runs; the job command then waits for its envelope (50
    steps)."""
    from cad_for_ai.serve.jsonl import handle

    session = AgentSession(workspace=ws.root, transport="jsonl")
    session.start()
    try:
        first = handle(session, {"id": 1, "op": "x.servetest.slow", "params": {"steps": 50}, "wait_s": 0.05})
        jid = first["out"]["job"]
        assert jid.startswith("j:") and first["out"]["state"] == "running"
        final = handle(session, {"id": 2, "cmd": "job", "job": jid, "action": "wait", "timeout_s": 60})
        assert final["id"] == 2 and final["out"]["ok"] and final["out"]["data"]["steps"] == 50
    finally:
        session.close()


def test_hundred_calls_in_one_process(ws: Any, noisy_plugin_text: str) -> None:
    """A real `python -m cad_for_ai serve jsonl` process answers 100 call lines (plus calls of an op that prints to
    stdout and to descriptor 1) with 102 valid JSON lines, ids in order."""
    root = Path(ws.root)
    (root / "cadforai_plugins").mkdir()
    (root / "cadforai_plugins" / "loud.py").write_text(noisy_plugin_text, encoding="utf-8")
    lines = [json.dumps({"id": i, "op": "meta.units", "params": {"value": f"{i} cm"}}) for i in range(100)]
    lines.insert(50, json.dumps({"id": "loud1", "op": "x.loud.speak"}))
    lines.append(json.dumps({"id": "loud2", "op": "x.loud.speak", "params": {"lines": 3}}))
    env = dict(os.environ)
    env["CADFORAI_WORKSPACE"] = root.as_posix()
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, "-m", "cad_for_ai", "serve", "jsonl"],
        input="\n".join(lines) + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=root,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    answers = [json.loads(line) for line in proc.stdout.splitlines()]
    assert len(answers) == 102
    ids = [a["id"] for a in answers]
    assert ids == [json.loads(line)["id"] for line in lines]
    values = {a["id"]: a["out"]["data"]["canonical_value"] for a in answers if isinstance(a["id"], int)}
    assert values[0] == 0 and values[99] == 990  # 99 cm = 990 mm
    assert all(values[i] == 10 * i for i in range(100))
    loud = {a["id"]: a["out"] for a in answers if isinstance(a["id"], str)}
    assert loud["loud1"]["data"]["lines"] == 2 and loud["loud2"]["data"]["lines"] == 3
    assert "noise" in proc.stderr


def test_malformed_wait_s_starts_nothing(ws: Any) -> None:
    """wait_s is read before the call starts: "abc" answers E_PARAM_TYPE and leaves no call running without a job id
    (no running call, no server job)."""
    from cad_for_ai.serve.jsonl import handle

    session = AgentSession(workspace=ws.root, transport="jsonl")
    session.start()
    try:
        answer = handle(session, {"id": 1, "op": "x.servetest.slow", "params": {"steps": 50}, "wait_s": "abc"})
        assert answer["out"]["error"]["code"] == "E_PARAM_TYPE"
        assert session.runner.running() == [] and session.jobs.all() == []
    finally:
        session.close()
