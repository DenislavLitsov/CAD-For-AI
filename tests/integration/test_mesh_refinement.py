"""An agent can refine a configuration-space shape and recover both pieces after printing export."""

from __future__ import annotations

import json
import os
import sysconfig
from pathlib import Path

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp]
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")


def test_sum_refine_and_reopen_over_stdio(ws):
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    async def workflow():
        server = StdioServerParameters(command=str(CLI), args=["serve", "mcp"], cwd=str(ws.root), env=dict(os.environ))
        async with stdio_client(server) as channels, ClientSession(*channels) as client:
            await client.initialize()

            async def call(op, **params):
                reply = await client.call_tool(
                    "cad_call", {"op": op, "params": params, "wait_s": 0 if op == "mesh.minkowski" else 60}
                )
                result = json.loads(reply.content[0].text)
                if "job" in result:
                    reply = await client.call_tool("cad_job", {"action": "wait", "job": result["job"], "timeout_s": 90})
                    result = json.loads(reply.content[0].text)
                assert result["ok"], result.get("error")
                return result

            summed = await call(
                "mesh.minkowski", a="fixture:two_boxes:gap_mm=3", b="fixture:cube:size_mm=1", save_as="grown"
            )
            assert summed["data"]["volume_mm3"] == 2662 and summed["data"]["bodies"] == 2
            assert any(row["code"] == "W_NAMES_RESET" for row in summed["warn"])
            refined = await call("mesh.remesh", model=summed["models"]["out"], edge_mm=2, save_as="fine")
            assert refined["data"]["tris"] > refined["data"]["tris_before"]
            assert refined["data"]["max_edge_mm"] <= 2
            assert abs(refined["data"]["volume_delta_mm3"]) < 1e-6
            await call("io.write", model=refined["models"]["out"], path="grown.stl", sidecar=False)
            reloaded = await call("io.read", path="grown.stl", units="mm", save_as="reloaded")
            data = (await call("measure.summary", model=reloaded["models"]["out"]))["data"]
            assert data["watertight"] and data["bodies"] == 2
            assert data["volume_mm3"] == pytest.approx(2662) and data["size_mm"] == [24, 11, 11]

    anyio.run(workflow)
