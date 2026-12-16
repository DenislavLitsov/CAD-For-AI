"""Round-trip a signed pick and pin across the HTTP engine, its worker and the installed MCP stdio server."""

from __future__ import annotations

import json
import os
import sysconfig
import threading
import time
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from cad_for_ai.core.workspace import Workspace
from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer.server import PREFIX, Server

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


def test_engine_to_mcp_and_back(ws: Workspace) -> None:
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    ws.save(fixture_model("cube")[0], "block", op="test", result=None)
    executable = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")
    mcp = StdioServerParameters(command=str(executable), args=["serve", "mcp"], env=dict(os.environ), cwd=str(ws.root))
    with Server(ws.root) as http:
        server = threading.Thread(target=http.serve_forever, daemon=True)
        server.start()
        headers = {"Origin": f"http://127.0.0.1:{http.server_port}", "Content-Type": "application/json"}

        def send(method: str, route: str, payload: dict | None = None, expected: int = 200) -> dict:
            conn = HTTPConnection("127.0.0.1", http.server_port, timeout=90)
            try:
                conn.request(method, PREFIX + route, json.dumps(payload).encode() if payload else None, headers=headers)
                response = conn.getresponse()
                obj = json.loads(response.read())
                assert response.status == expected, obj
                return obj
            finally:
                conn.close()

        try:
            code = parse_qs(urlsplit(http.issue_url()).query)["t"][0]
            headers["X-CadForAI-Session"] = send("POST", "session", {"code": code})["secret"]
            base = {"base_rev": 0, "model": "block", "v": 1}
            target = {"ref": "cube.top", "at_mm": [0, 0, 10]}
            selected = send("PUT", "selection", {**base, "items": [{"kind": "face", **target}]})
            assert selected["verified"] and selected["active"]
            added = send("POST", "notes", {**base, **target, "action": "add", "text": "Measure this area"})
            nid = added["notes"][0]["id"]
            stale = send("POST", "notes", {"action": "done", "id": nid, "base_rev": 0}, expected=409)
            assert stale["error"]["code"] == "E_VIEW_STALE_REV"
            initial = send("GET", "state")
            assert initial["notes"]["rev"] == 1

            async def answer() -> None:
                async with stdio_client(mcp) as channels, ClientSession(*channels) as client:
                    await client.initialize()

                    async def envelope(op: str, **params) -> dict:
                        reply = await client.call_tool("cad_call", {"op": op, "params": params, "wait_s": 60})
                        env = json.loads(reply.content[0].text)
                        assert env["ok"], env
                        return env

                    async def call(op: str, **params) -> dict:
                        return (await envelope(op, **params))["data"]

                    pick = await call("viewer.selection")
                    assert pick["verified"] and pick["viewer"] == "open"
                    row = pick["items"]["rows"][0]
                    assert row[1] == "block@v1::cube.top" and row[4] == 100
                    distance = await envelope("measure.distance", a=row[1], b="block@v1::cube.bottom")
                    assert distance["data"]["distance_mm"] == pytest.approx(10)
                    issued = await call("viewer.focus", result=distance["id"], text="Height of the selected block")
                    assert issued["queued"] and issued["model"] == "block@v1"
                    item = send("GET", "state")["focus"]
                    assert item["dimension"]["distance_mm"] == pytest.approx(10)
                    assert send("GET", "overlay?result=" + distance["id"])["dimension"] == item["dimension"]
                    assert (await call("viewer.selection"))["items"]["rows"] == pick["items"]["rows"]
                    assert send("POST", "focus/dismiss", {"id": item["id"]})["dismissed"]
                    pins = await call("viewer.notes")
                    assert pins["notes"]["rows"][0][0] == nid
                    edited = await call(
                        "viewer.notes",
                        answer=[nid],
                        reply=f"The area is {row[4]} mm2.",
                        done=False,
                        base_rev=pins["rev"],
                    )
                    assert edited["open_count"] == 0
                    saved = send("GET", "state")["notes"]["notes"][0]
                    assert saved["verified"] and saved["status"] == "answered"
                    assert saved["reply"] == "The area is 100 mm2."
                    question = "Which version did you measure?"
                    send(
                        "POST",
                        "notes",
                        {"id": nid, "text": question, "action": "comment", "base_rev": edited["rev"]},
                    )
                    delayed = await client.call_tool(
                        "cad_call",
                        {"op": "viewer.notes", "params": {"answer": [nid], "reply": "Done", "base_rev": edited["rev"]}},
                    )
                    assert json.loads(delayed.content[0].text)["error"]["code"] == "E_VIEW_STALE_REV"
                    fresh = await call("viewer.notes", ids=[nid])
                    assert fresh["open_count"] == 1 and fresh["messages"]["rows"][1][4] == question
                    closed = await call("viewer.notes", answer=[nid], base_rev=fresh["rev"], reply=row[1])
                    assert closed["open_count"] == 0 and closed["rev"] == 4

            anyio.run(answer)
            after = send("GET", "state")
            saved = after["notes"]["notes"][0]
            assert saved["id"] == nid and saved["verified"] and saved["status"] == "done"
            assert saved["reply"] == "block@v1::cube.top"
            assert [message["role"] for message in saved["thread"]] == ["agent", "user", "agent"]
            cursor = f"{initial['inst']}:{initial['seq']}"
            stream = HTTPConnection("127.0.0.1", http.server_port, timeout=10)
            try:
                stream.request("GET", PREFIX + "events", headers={**headers, "Last-Event-ID": cursor})
                with stream.getresponse() as events:
                    assert events.status == 200
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        line = events.readline()
                        if line.startswith(b"data: "):
                            event = json.loads(line[6:])
                            if event["ev"] == "notes" and event.get("rev") == 2:
                                assert event["by"]["via"] == "mcp"
                                break
                    else:
                        pytest.fail("the engine did not stream the MCP note reply")
            finally:
                stream.close()
        finally:
            http.shutdown()
            server.join(timeout=3)
