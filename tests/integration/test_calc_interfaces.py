"""Discover a calculator and pass its values between operations on real CLI and stdio transports."""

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


def _cli(root: Path, *args: str, params: dict | None = None) -> str:
    proc = subprocess.run(
        [str(CLI), *args],
        cwd=root,
        input=json.dumps(params) if params else None,
        encoding="utf-8",
        capture_output=True,
        timeout=90,
        check=False,
    )
    assert proc.returncode == 0, (args, proc.stdout, proc.stderr)
    return proc.stdout


def test_calculators_cli(ws: Any) -> None:
    assert "max_deflection_mm" in _cli(ws.root, "describe", "calc.beam")
    section = json.loads(
        _cli(ws.root, "calc.section", "--json", "-", params={"shape": "rect", "dims": {"b_mm": 10, "h_mm": 10}})
    )
    beam = json.loads(
        _cli(
            ws.root,
            "calc.beam",
            "--json",
            "-",
            params={
                "case": "cantilever_end",
                "length_mm": "10 cm",
                "load_n": 10,
                "e_mpa": "2 GPa",
                "i_mm4": section["data"]["ixx_mm4"],
                "c_mm": 5,
            },
        )
    )
    assert beam["ok"] and beam["data"]["max_deflection_mm"] == 2
    assert beam["data"]["max_stress_mpa"] == 6
    drill = json.loads(_cli(ws.root, "calc.bolt", "size=M6", "torque_nmm=10000"))
    assert drill["ok"] and drill["data"]["preload_n"] == pytest.approx(8333.333, abs=0.01)


@pytest.mark.mcp
def test_calculators_mcp(ws: Any) -> None:
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    server = StdioServerParameters(command=str(CLI), args=["serve", "mcp"], env=dict(os.environ), cwd=str(ws.root))

    async def main() -> None:
        async with stdio_client(server) as channels, ClientSession(*channels) as client:
            await client.initialize()

            async def call(op: str, **params: Any) -> dict:
                reply = await client.call_tool("cad_call", {"op": op, "params": params, "wait_s": 60})
                return json.loads(reply.content[0].text)

            bad = await call("calc.beam", case="cantilever_end", length_mm=100, load_n=10, w_n_per_mm=1)
            assert not bad["ok"] and bad["error"]["code"] == "E_PARAM_CONFLICT"
            beam = await call(
                "calc.beam",
                case="cantilever_end",
                length_mm=100,
                load_n=10,
                e_mpa=2000,
                section={"shape": "rect", "dims": {"b_mm": 10, "h_mm": 10}},
            )
            assert beam["ok"] and beam["data"]["max_deflection_mm"] == 2
            check = await call("calc.expr", expr="vars.beam.max_stress_mpa <= 7MPa", vars={"beam": beam["data"]})
            assert check["ok"] and check["data"]["value"] is True
            increase = await call(
                "calc.thermal_expansion", length_mm=100, delta_c=50, material="material:steel_generic"
            )
            assert increase["ok"] and increase["data"]["delta_mm"] == pytest.approx(0.06)

    anyio.run(main)
