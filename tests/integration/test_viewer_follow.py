"""Follow explicit viewer changes over the installed MCP stdio and JSON-lines commands."""

from __future__ import annotations

import json
import os
import subprocess
import sysconfig
import time
from pathlib import Path

import pytest

from cad_for_ai.core import link

pytestmark = pytest.mark.integration
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")
CALL = {"op": "meta.units", "params": {"value": "1 in"}}


def _active(path):
    assert link.write_active(path, pid=1, inst="test", app="test", version="1", take=True)


@pytest.fixture
def projects(tmp_path, monkeypatch):
    monkeypatch.delenv("CADFORAI_WORKSPACE", raising=False)
    monkeypatch.setenv("CADFORAI_START_DIR", "-")
    monkeypatch.setenv("CADFORAI_CLIENT", "integration")
    monkeypatch.setenv("CADFORAI_ALLOW_SCRIPTS", "0")
    monkeypatch.setenv("CADFORAI_DAEMON", "off")
    a, b = tmp_path / "A", tmp_path / "B"
    a.mkdir()
    b.mkdir()
    _active(a)
    return a, b


def _check_server(via, workspace):
    (record,) = link.sessions()
    assert record["via"] == via and record["client"] == "integration"
    assert record["workspace"] == workspace.as_posix() and record["mode"] == "follow"
    assert record["last_call"] and record["following"]
    assert not record["scripts"] and not record["plugins"]
    return record


def test_cli_and_jsonl_process(projects):
    a, b = projects
    proc = subprocess.run([str(CLI), "meta.units", "value=1 in"], cwd=a, check=True, capture_output=True, timeout=90)
    assert json.loads(proc.stdout)["ok"] and not link.sessions()
    with subprocess.Popen(
        [str(CLI), "serve", "jsonl"], cwd=a, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"
    ) as server:
        try:

            def call():
                server.stdin.write(json.dumps(CALL) + "\n")
                server.stdin.flush()
                return json.loads(server.stdout.readline())

            first = call()
            assert first["out"]["ok"] and first["workspace"] == a.as_posix()
            _check_server("jsonl", a)
            _active(b)
            second = call()
            assert second["out"]["warn"][0]["code"] == "W_FOLDER_CHANGED"
            assert second["workspace"] == b.as_posix()
            _check_server("jsonl", b)
        finally:
            server.stdin.close()
            server.wait(timeout=30)
    assert not link.sessions()


@pytest.mark.mcp
def test_mcp_process(projects):
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    a, b = projects
    server = StdioServerParameters(command=str(CLI), args=["serve", "mcp"], env=dict(os.environ), cwd=str(a))

    async def run():
        async with stdio_client(server) as channels, ClientSession(*channels) as client:
            await client.initialize()

            async def tool(name, args):
                response = await client.call_tool(name, args)
                return json.loads(response.content[0].text)

            first = await tool("cad_call", CALL)
            assert first["meta"]["workspace"] == a.as_posix()
            assert _check_server("mcp", a)["client_info"]["name"]
            _active(b)
            second = await tool("cad_call", CALL)
            assert second["meta"]["workspace"] == b.as_posix()
            assert second["warn"][0]["code"] == "W_FOLDER_CHANGED"
            assert json.loads((await tool("cad_show", {"ref": "ws", "path": "root"}))["text"]) == b.as_posix()
            blocked = await tool("cad_session", {"workspace": str(a)})
            assert blocked["error"]["code"] == "E_PATH_OUTSIDE"
            _check_server("mcp", b)

    anyio.run(run)
    deadline = time.monotonic() + 5.0
    while link.sessions() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not link.sessions()
