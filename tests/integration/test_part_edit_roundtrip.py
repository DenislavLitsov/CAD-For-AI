"""An agent can make, review and reopen a blind threaded bore without disturbing its neighbour."""

from __future__ import annotations

import json
import os
import sysconfig
from pathlib import Path

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp, pytest.mark.brep]
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")


def test_review_complete_and_reopen_over_mcp(ws):
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    async def workflow():
        server = StdioServerParameters(command=str(CLI), args=["serve", "mcp"], cwd=str(ws.root), env=dict(os.environ))
        async with stdio_client(server) as channels, ClientSession(*channels) as client:
            await client.initialize()

            async def tool(op, *, ok=True, **params):
                reply = await client.call_tool("cad_call", {"op": op, "params": params, "detail": "full", "wait_s": 90})
                record = json.loads(reply.content[0].text)
                assert record["ok"] is ok, (op, record.get("error"))
                return record

            plate = await tool("part.primitive", shape="box", size_mm=[40, 20, 12], feature="blk", save_as="plate")
            holes = await tool(
                "part.hole",
                model=plate["models"]["out"],
                face="blk.bottom",
                kind="tapped",
                spec="M6",
                depth_mm=8,
                at_mm=[[-10, 0], [10, 0]],
                feature="mount",
                save_as="plate",
            )
            source = holes["models"]["out"]
            refusal = await tool("part.defeature", model=source, faces="mount.tip[0]", save_as="plate", ok=False)
            assert refusal["error"]["code"] == "E_PARAM_CONFLICT"
            assert "mount.wall[0]" in str(refusal["error"]["candidates"])
            assert ws.resolve("plate").version == 2
            removed = await tool(
                "part.defeature", model=source, faces="mount.wall[0]", hole_policy="complete", save_as="plate"
            )
            assert removed["data"]["added_refs"] == ["mount.tip[0]"]
            assert removed["data"]["volume_change_mm3"] > 0
            assert removed["models"]["out"] == "plate@v3"
            thread = await tool(
                "part.thread", model="plate@v3", face="mount.wall[1]", spec="M6", modelled=True, save_as="plate"
            )
            values = thread["data"]
            assert values["start_mm"] == [10, 0, -6] and values["direction"] == [0, 0, 1]
            assert values["volume_removed_mm3"] > 0 and values["end_mm"][2] < 2
            assert thread["models"]["out"] == "plate@v4"
            await tool("io.write", model="plate@v4", path="thread.step", sidecar=False)
            reopened = await tool("io.read", path="thread.step", save_as="reopened")
            for ref in ["plate@v2", "plate@v3", "plate@v4", reopened["models"]["out"]]:
                result = await tool("measure.summary", model=ref)
                data = ws.result(result["id"])["data"]
                assert data["watertight"] and data["bodies"] == 1
                assert data["size_mm"] == pytest.approx([40, 20, 12], abs=1e-4)
            measured = ws.result(thread["id"])["data"]["volume_removed_mm3"]
            after = ws.result(removed["id"])["data"]["volume_mm3"] - measured
            assert data["volume_mm3"] == pytest.approx(after, rel=1e-5)

    anyio.run(workflow)
