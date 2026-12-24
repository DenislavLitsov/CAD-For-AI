"""Use the installed command and its MCP stdio server to move and inspect one assembly per workspace."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sysconfig
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.integration
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")


async def _exercise(call: Callable[..., Awaitable[dict]]) -> None:
    """Two 10 mm cubes start 12 mm apart centre to centre. Move one along x and check the gap and overlap."""
    created = await call(
        "asm.create",
        parts={"base": "fixture:cube", "block": "fixture:cube"},
        placements={"block": [[1, 0, 0, 12], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]},
        joints=[{"name": "slide", "kind": "prismatic", "parent": "base", "child": "block", "axis": "+x"}],
        materials={"base": "material:pla", "block": "material:petg"},
    )
    assert created["data"]["dof"] == 1
    assembly = created["models"]["out"]
    aligned = await call(
        "asm.mate",
        asm=assembly,
        a="base/cube.side[+x]",
        b=f"{assembly}::block/cube.side[-x]",
        kind="distance",
        value_mm="1.5mm",
    )
    assert aligned["data"]["moved"] == "block"
    new_gap = await call("asm.interference", asm=aligned["models"]["out"])
    assert new_gap["data"]["min_gap_mm"] == 1.5
    bill = await call("asm.bom", asm=assembly)
    assert bill["data"]["total_mass_g"] == pytest.approx(2.51)
    moved = await call("asm.pose", asm=assembly, pose={"slide": "3mm"})
    ref = moved["models"]["out"]
    measured = await call("measure.distance", a=f"{ref}::base/all", b=f"{ref}::block/all")
    clearance = await call("asm.interference", asm=ref)
    assert measured["data"]["distance_mm"] == clearance["data"]["min_gap_mm"] == 5
    clash = await call("asm.interference", asm=assembly, pose={"slide": -4})
    assert clash["data"]["max_overlap_mm3"] == 200
    motion = await call("asm.sweep", asm=assembly, joint="slide", range_mm=[-1.123789, 3], pairs=[["base", "block"]])
    assert motion["data"]["min_gap_mm"] == 0.8762  # 2 - 1.123789
    assert motion["data"]["at_pose"] == {"slide": -1.123789}
    replay = await call("asm.interference", asm=assembly, pose=motion["data"]["at_pose"])
    assert replay["data"]["min_gap_mm"] == motion["data"]["min_gap_mm"]
    hole = await call("std.hole_spec", size="M6", kind="tap")
    assert hole["data"]["tap_drill_mm"] == 5


async def _check_multi_output_replay(call: Callable[..., Awaitable[dict]]) -> None:
    """Restore both heads from cache and verify the old, intermediate and new pinned revisions."""
    params = {"model": "fixture:cube", "plane": "plane:z=4", "save_as": "sections"}
    first = await call("mesh.split", **params)
    changed = await call("mesh.split", **{**params, "plane": "plane:z=7"})
    replayed = await call("mesh.split", **params)
    assert replayed["meta"]["cached"] and replayed["id"] == first["id"]
    for role, original, edited in (("above", 600, 300), ("below", 400, 700)):
        for version, reply, volume in [(1, first, original), (2, changed, edited), (3, replayed, original)]:
            ref = reply["models"][role]
            assert ref == f"sections-{role}@v{version}"
            measured = await call("measure.mass", model=ref, material="material:pla")
            assert measured["data"]["volume_mm3"] == pytest.approx(volume)


def test_assembly_cli(ws: Any) -> None:
    """Each call starts a new process and reopens models saved by earlier calls."""

    async def call(op: str, **params: Any) -> dict:
        run = await asyncio.to_thread(
            subprocess.run,
            [str(CLI), op, "--json", "-"],
            cwd=ws.root,
            input=json.dumps(params),
            capture_output=True,
            encoding="utf-8",
            timeout=120,
            check=False,
        )
        assert run.returncode == 0, (op, run.stdout, run.stderr)
        env = json.loads(run.stdout)
        assert env["ok"], env
        return env

    asyncio.run(_exercise(call))
    asyncio.run(_check_multi_output_replay(call))


@pytest.mark.mcp
def test_assembly_mcp_stdio(ws: Any) -> None:
    """Use cad_call through a single live MCP server for all steps."""
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    server = StdioServerParameters(command=str(CLI), args=["serve", "mcp"], env=dict(os.environ), cwd=str(ws.root))

    async def main() -> None:
        async with stdio_client(server) as streams, ClientSession(*streams) as client:
            await client.initialize()

            async def call(op: str, **params: Any) -> dict:
                reply = await client.call_tool("cad_call", {"op": op, "params": params, "wait_s": 120})
                env = json.loads(reply.content[0].text)
                assert env["ok"], env
                return env

            await _exercise(call)
            await _check_multi_output_replay(call)

    anyio.run(main)


def test_sweep_replay_at_joint_limit(ws: Any) -> None:
    """Even a joint name ending in a unit suffix must not round a replay coordinate past a limit."""
    from cad_for_ai.testing import envelope

    created = envelope(
        "asm.create",
        parts={"a": "fixture:cube", "b": "fixture:cube"},
        placements={"b": [[1, 0, 0, 20], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]},
        joints=[
            {
                "name": "travel_mm",
                "kind": "prismatic",
                "parent": "a",
                "child": "b",
                "axis": "-x",
                "range_mm": [0, 5.1237],
            }
        ],
    )
    assert created["ok"], created
    asm = created["models"]["out"]
    for detail in ("normal", "full"):
        sweep = envelope("asm.sweep", asm=asm, joint="travel_mm", detail=detail)
        assert sweep["ok"], sweep
        replay = envelope("asm.interference", asm=asm, pose=sweep["data"]["at_pose"])
        assert replay["ok"], replay
        assert sweep["data"]["at_pose"] == {"travel_mm": 5.1237}
        assert replay["data"]["min_gap_mm"] == sweep["data"]["min_gap_mm"] == 4.876
