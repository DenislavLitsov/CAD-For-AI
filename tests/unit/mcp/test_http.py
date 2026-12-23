"""The streamable-http transport end to end (section 6 "Transport and safety"): `cadforai serve mcp --transport
streamable-http --port N` serves http://127.0.0.1:N/mcp; a URL client lists the seven tools, a call answers its
envelope, and cad_session reports the transport with scripts off (no --allow-scripts); clients keep their folder and
defaults to themselves. The server process is killed at the end."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Iterator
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


@pytest.fixture
def http_port(needs_mcp: None, ws: Any, tmp_path: Path) -> Iterator[int]:
    """The port of a server for the test workspace; its output is shown when the test fails."""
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
        yield port
    finally:
        from cad_for_ai.runner.cpu import kill_tree

        kill_tree(proc.pid, proc=proc)
        proc.wait(timeout=30)
        print(log.read_text(encoding="utf-8", errors="replace")[-2000:])


def test_streamable_http_serves_the_tools(http_port: int, ws: Any) -> None:
    """Seven tools over HTTP; meta.units value='2 in' = 2 x 25.4 = 50.8 mm; cad_session: transport streamable-http,
    scripts false. This client speaks the protocol without session numbers: every reply names the folder, and a
    default is refused, because the next request from anybody would get it too."""
    import anyio
    from mcp import Client

    async def main() -> tuple[list[str], list[dict[str, Any]]]:
        async with Client(f"http://127.0.0.1:{http_port}/mcp") as client:
            names = [t.name for t in (await client.list_tools()).tools]
            replies = []
            for tool, arguments in (
                ("cad_call", {"op": "meta.units", "params": {"value": "2 in"}}),
                ("cad_session", {}),
                ("cad_session", {"defaults": {"material": "material:steel_generic"}}),
                ("cad_call", {"op": "measure.mass", "params": {"model": "fixture:cube"}}),
            ):
                replies.append(json.loads((await client.call_tool(tool, arguments)).content[0].text))
            return names, replies

    names, (called, session, refused, mass) = anyio.run(main)
    assert sorted(names) == sorted(
        ["cad_find", "cad_describe", "cad_call", "cad_run", "cad_job", "cad_show", "cad_session"]
    )
    assert called["data"]["canonical_value"] == 50.8
    assert session["transport"] == "streamable-http" and session["scripts"] is False
    assert refused["error"]["code"] == "E_PARAM_CONFLICT" and refused["error"]["param"] == "defaults"
    assert mass["data"]["mass_g"] == 1.24
    assert called["meta"]["workspace"] == mass["meta"]["workspace"] == Path(ws.root).as_posix()


class _HttpClient:
    """A client of the handshake protocol, whose requests carry the session number the server gave it."""

    def __init__(self, port: int, name: str) -> None:
        self.url, self.number, self.count = f"http://127.0.0.1:{port}/mcp", "", 0
        info = {"name": name, "version": "1"}
        self.post("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": info})

    def post(self, method: str, params: dict[str, Any]) -> Any:
        self.count += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self.count, "method": method, "params": params}).encode()
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.number:
            headers |= {"Mcp-Session-Id": self.number, "MCP-Protocol-Version": "2025-06-18"}
        with urllib.request.urlopen(urllib.request.Request(self.url, body, headers), timeout=100) as answer:
            self.number = answer.headers.get("Mcp-Session-Id") or self.number
            text = answer.read().decode()
        lines = [line[5:] for line in text.splitlines() if line.startswith("data:") and line[5:].strip()]
        return json.loads(lines[0] if lines else text)["result"]

    def tool(self, name: str, **arguments: Any) -> dict[str, Any]:
        return json.loads(self.post("tools/call", {"name": name, "arguments": arguments})["content"][0]["text"])

    def call(self, op: str, **params: Any) -> dict[str, Any]:
        return self.tool("cad_call", op=op, params=params)


def test_http_clients_do_not_change_each_others_results(http_port: int, ws: Any) -> None:
    """Alice sets steel as her default and moves to a subfolder. Bob's 11 mm cube is still weighed as PLA
    (1.331 cm3 x 1.24 g/cm3 = 1.65 g), his part is found and his next one saved where he works. Each of them can read
    the stored results of their own folder."""
    root = Path(ws.root)
    alice, bob = _HttpClient(http_port, "alice"), _HttpClient(http_port, "bob")
    box = {"shape": "box", "size_mm": [1, 2, 3]}
    assert bob.call("mesh.primitive", **box, save_as="early")["meta"]["workspace"] == root.as_posix()
    state = alice.tool("cad_session", defaults={"material": "material:steel_generic"}, workspace="sub")
    assert state["workspace"] == (root / "sub").as_posix() and state["client"]["name"] == "alice"
    hers = alice.call("measure.mass", model="fixture:cube:size_mm=11")
    assert hers["data"]["mass_g"] == 10.448
    his = bob.call("measure.mass", model="fixture:cube:size_mm=11")
    assert his["data"]["mass_g"] == 1.65 and "warn" not in his
    assert bob.call("measure.volume", model="early")["data"]["volume_mm3"] == 6
    assert bob.call("mesh.primitive", **box, save_as="late")["ok"]
    assert {row[0] for row in bob.call("ws.models")["data"]["rows"]["rows"]} == {"early", "late"}
    state = bob.tool("cad_session")
    assert (state["workspace"], state["defaults"], state["client"]["name"]) == (root.as_posix(), {}, "bob")
    for client, own, other in ((alice, hers, his), (bob, his, hers)):
        uri = "cadforai://ws/results/"
        stored = json.loads(client.post("resources/read", {"uri": uri + own["id"]})["contents"][0]["text"])
        assert stored["data"]["mass_g"] == pytest.approx(own["data"]["mass_g"], abs=1e-3)
        missing = json.loads(client.post("resources/read", {"uri": uri + other["id"]})["contents"][0]["text"])
        assert missing["error"]["code"] == "E_REF_NOT_FOUND"
