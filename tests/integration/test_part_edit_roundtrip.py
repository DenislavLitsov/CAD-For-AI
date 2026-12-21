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


def test_surface_to_solid_and_direct_edit_revisions(ws, mcp_workflow):
    async def workflow(tool):
        patch = await tool(
            "part.surface_fill", boundary="fixture:part_rect:w_mm=24,h_mm=9,z_mm=5::all", save_as="patch"
        )
        assert patch["data"] == {"area_mm2": 216, "bodies": 0, "open_edges": 4}
        wall = await tool("part.thicken", model=patch["models"]["out"], thickness_mm=4, both=True, save_as="wall")
        assert wall["data"]["volume_mm3"] == pytest.approx(864)
        assert (await tool("check.solid", model=wall["models"]["out"]))["verdict"] == "pass"

        plate = await tool(
            "part.move_face", model="fixture:part_plate", face="plate.end", distance_mm=2, save_as="plate"
        )
        assert plate["data"]["volume_mm3"] == pytest.approx(24000)
        ref = plate["models"]["out"]
        await tool("part.move_face", model=ref, face="plate.end", distance_mm=-11, save_as="plate", ok=False)
        assert ws.resolve("plate").version == 1
        rounded = await tool(
            "part.variable_fillet", model=ref, edge="plate.side[e]^plate.side[n]", radii_mm=[1, 2, 1], save_as="plate"
        )
        assert rounded["models"]["out"] == "plate@v2"
        assert 23990 < rounded["data"]["volume_mm3"] < 24000
        await tool("io.write", model="plate@v2", path="rounded.step", sidecar=False)
        loaded = await tool("io.read", path="rounded.step", save_as="roundtrip")
        summary = await tool("measure.summary", model=loaded["models"]["out"])
        data = ws.result(summary["id"])["data"]
        assert data["watertight"] and data["bodies"] == 1
        assert data["size_mm"] == pytest.approx([60, 40, 10], abs=1e-4)
        assert data["volume_mm3"] == pytest.approx(ws.result(rounded["id"])["data"]["volume_mm3"], rel=1e-5)
        original = await tool("measure.summary", model=ref)
        assert original["data"]["volume_mm3"] == pytest.approx(24000)

    mcp_workflow(workflow)
