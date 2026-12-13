"""The streamable-http transport end to end (section 6 "Transport and safety"): `cadforai serve mcp --transport
streamable-http --port N` serves http://127.0.0.1:N/mcp; a URL client lists the seven tools, a call answers its
envelope, and cad_session reports the transport with scripts off (no --allow-scripts). The server process is killed
at the end."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.mcp


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_listening(port: int, proc: subprocess.Popen[bytes], timeout_s: float = 120.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise AssertionError(f"the server exited with {proc.returncode}")
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.2)
    raise AssertionError("the server did not listen in time")


def test_streamable_http_serves_the_tools(needs_mcp: None, ws: Any, tmp_path: Path) -> None:
    """Seven tools over HTTP; meta.units value='2 in' = 2 x 25.4 = 50.8 mm; cad_session: transport streamable-http,
    scripts false."""
    import anyio
    from mcp import Client

    port = _free_port()
    env = dict(os.environ)
    env["CADFORAI_WORKSPACE"] = Path(ws.root).as_posix()
    env["PYTHONIOENCODING"] = "utf-8"
    log = tmp_path / "server.log"
    with open(log, "wb") as out:
        proc = subprocess.Popen(
            [sys.executable, "-m", "cad_for_ai", "serve", "mcp", "--transport", "streamable-http", "--port", str(port)],
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=out,
            env=env,
            cwd=ws.root,
        )
    try:
        _wait_listening(port, proc)

        async def main() -> tuple[list[str], str, str]:
            async with Client(f"http://127.0.0.1:{port}/mcp") as client:
                names = [t.name for t in (await client.list_tools()).tools]
                called = await client.call_tool("cad_call", {"op": "meta.units", "params": {"value": "2 in"}})
                state = await client.call_tool("cad_session", {})
                return names, called.content[0].text, state.content[0].text

        names, called, state = anyio.run(main)
    finally:
        from cad_for_ai.runner.cpu import kill_tree

        kill_tree(proc.pid, proc=proc)
        proc.wait(timeout=30)
    assert sorted(names) == sorted(
        ["cad_find", "cad_describe", "cad_call", "cad_run", "cad_job", "cad_show", "cad_session"]
    ), log.read_text(encoding="utf-8", errors="replace")[-2000:]
    assert json.loads(called)["data"]["canonical_value"] == 50.8
    session = json.loads(state)
    assert session["transport"] == "streamable-http" and session["scripts"] is False
