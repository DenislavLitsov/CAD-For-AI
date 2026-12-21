"""Shared models for cross-package tests."""

import pytest


@pytest.fixture
def mcp_workflow(ws):
    """Run a coroutine against the installed stdio server with this test's disposable project."""
    import json
    import os
    import sysconfig
    from pathlib import Path

    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    cli = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")

    async def session(actions):
        server = StdioServerParameters(command=str(cli), args=["serve", "mcp"], cwd=str(ws.root), env=dict(os.environ))
        async with stdio_client(server) as channels, ClientSession(*channels) as client:
            await client.initialize()

            async def tool(operation, *, ok=True, **params):
                reply = await client.call_tool(
                    "cad_call", {"op": operation, "params": params, "detail": "full", "wait_s": 90}
                )
                record = json.loads(reply.content[0].text)
                if record.get("job"):
                    reply = await client.call_tool(
                        "cad_job", {"job": record["job"], "action": "wait", "timeout_s": 180}
                    )
                    record = json.loads(reply.content[0].text)
                assert record["ok"] is ok, (operation, record.get("error"))
                return record

            await actions(tool)

    return lambda actions: anyio.run(session, actions)


@pytest.fixture
def sparse_core() -> dict[str, str]:
    """Isolate check.fdm's two-wall plus sparse-core model.

    The generic Orca preset turns cores below 15 mm² solid and anchors grid lines to the wall.
    Neither extra deposition is part of the analytic prediction.
    """
    return {"minimum_sparse_infill_area": "0", "infill_anchor": "0", "infill_anchor_max": "0"}


@pytest.fixture
def neck_volume(ws: object) -> str:
    """The straight section of fixture:neck, matching the 64-gon used in check.fdm's prediction.

    A face zone on neck.wall includes material within 4 mm of the wall in every direction.
    That is the intended modifier, but its worst layer can be in the base or the head.
    """
    from cad_for_ai.testing import envelope

    zone = envelope("model.transform", model="fixture:cylinder:r_mm=2.8,h_mm=6,segments=64", translate_mm=[0, 0, 4])
    assert zone["ok"], zone.get("error")
    return zone["models"]["out"]
