"""Look up a profile, generate a part, measure it, and reload the exported STL using public interfaces."""

from __future__ import annotations

import json
import os
import subprocess
import sysconfig
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.integration
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")


def test_unquoted_part_codes(ws: Any) -> None:
    process = subprocess.run(
        [str(CLI), "call", "std.bearing,std.lookup", "designation=608", "kernel=mesh", "table=bolt_grades", "key=8.8"],
        cwd=ws.root,
        capture_output=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert process.returncode == 0, (process.stdout, process.stderr)
    bearing, grade = json.loads(process.stdout)
    assert bearing["data"]["d_mm"] == 8
    assert grade["data"]["row"]["proof_mpa"] == 580


def test_screw_to_stl(ws: Any) -> None:
    def call(op: str, **params: Any) -> dict:
        run = subprocess.run(
            [str(CLI), op, "--json", "-"],
            input=json.dumps(params),
            cwd=ws.root,
            capture_output=True,
            encoding="utf-8",
            timeout=120,
            check=False,
        )
        assert run.returncode == 0, (op, run.stdout, run.stderr)
        env = json.loads(run.stdout)
        assert env["ok"], env
        return env

    # A data-only standard in the workspace changes geometry. Editing it must also invalidate cached calls.
    folder = ws.root / "cadforai_profiles" / "std"
    folder.mkdir(parents=True, exist_ok=True)
    table = folder / "x_acme_screws.json"
    for diameter in (8, 10):
        row = {"head_d_mm": diameter, "head_h_mm": 4, "drive_s_mm": 3}
        table.write_text(json.dumps({"M4": row}), encoding="utf-8")
        env = call("std.screw", size="M4", length_mm=16, kernel="mesh", standard="x_acme_screws")
        assert env["data"]["head_d_mm"] == diameter
    call("io.write", model=env["models"]["out"], path="screw.stl")
    assert (ws.root / "screw.stl").stat().st_size > 100
    stl = call("io.read", path="screw.stl", units="mm")
    measured = call("measure.bbox", model=stl["models"]["out"])
    assert measured["data"]["size_mm"] == [10, 10, 20]


@pytest.mark.mcp
def test_bearing_over_stdio(ws: Any) -> None:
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

            catalog = await call("std.lookup", table="bearings_ball", key="608")
            row = catalog["data"]["row"]
            bearing = await call("std.bearing", designation=row["designation"], kernel="mesh")
            measured = await call("measure.bbox", model=bearing["models"]["out"])
            assert measured["data"]["size_mm"] == [row["outer_d_mm"], row["outer_d_mm"], row["width_mm"]]
            assert bearing["data"]["mass_g"] == row["mass_g"]
            for op, params in [
                ("std.washer", {}),
                ("std.nut", {}),
                ("std.gear", {"kind": "rack", "teeth": 6}),
                ("std.spring", {"wire_d_mm": 1, "mean_d_mm": 10, "free_length_mm": 20, "active_coils": 5}),
            ]:
                item = await call(op, kernel="mesh", **params)
                solid = await call("check.solid", model=item["models"]["out"])
                assert solid["data"]["valid"], solid

    anyio.run(main)
