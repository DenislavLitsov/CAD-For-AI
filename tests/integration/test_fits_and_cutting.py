"""Exercise tolerance, fit and cut checks through installed CLI processes and live MCP."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sysconfig
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.integration
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")


async def workflow(call: Any) -> None:
    options = await call("fit.suggest", nominal_mm=10, purpose="sliding")
    fit, low, high = options["data"]["rows"]["rows"][0]
    hole, shaft = fit.split("/")
    limits = await call("fit.iso286", nominal_mm=10, hole=hole, shaft=shaft)
    assert limits["data"]["clearance_min_mm"] == low == 0.005
    assert limits["data"]["clearance_max_mm"] == high == 0.029
    fit_result = await call(
        "fit.check",
        nominal_mm=10,
        hole="fixture:tube:id_mm=10::tube.inner",
        shaft="fixture:cylinder:r_mm=4.996::cylinder.wall",
        fit=fit,
    )
    assert fit_result["verdict"] == "pass"
    assert low <= fit_result["data"]["clearance_mm"] <= high
    clearance = await call("fit.print_clearance", joint="sliding")
    assert clearance["data"]["clearance_mm"] == 0.25
    part = await call(
        "model.intent",
        model="fixture:cylinder",
        kind="dimension",
        id="bore",
        targets=["cylinder.wall"],
        params={"plus_mm": "100 um", "minus_mm": "100 um"},
    )
    result = await call("fit.stackup", model=part["models"]["out"], intents=["bore"], method="worst")
    assert result["data"]["max_mm"] == 10.1
    result = await call("check.cut2d", target="fixture:box:x_mm=50,y_mm=50,z_mm=3", cut2d="cut2d:co2_60w_acrylic_3mm")
    assert result["verdict"] == "pass" and result["data"]["cut_length_mm"] == 200


def test_cli(ws: Any) -> None:
    async def call(op: str, **params: Any) -> dict:
        run = await asyncio.to_thread(
            subprocess.run,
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

    asyncio.run(workflow(call))


@pytest.mark.mcp
def test_mcp(ws: Any) -> None:
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    server = StdioServerParameters(command=str(CLI), args=["serve", "mcp"], cwd=str(ws.root), env=dict(os.environ))

    async def main() -> None:
        async with stdio_client(server) as streams, ClientSession(*streams) as client:
            await client.initialize()

            async def call(op: str, **params: Any) -> dict:
                reply = await client.call_tool("cad_call", {"op": op, "params": params, "wait_s": 120})
                env = json.loads(reply.content[0].text)
                assert env["ok"], env
                return env

            await workflow(call)

    anyio.run(main)


@pytest.mark.brep
def test_sheet_to_laser(ws: Any) -> None:
    def call(op: str, **params: Any) -> dict:
        env = json.loads(
            subprocess.check_output(
                [str(CLI), op, "--json", "-"], input=json.dumps(params), cwd=ws.root, encoding="utf-8", timeout=120
            )
        )
        assert env["ok"], env
        return env

    sheet = call("check.sheet", model="fixture:part_sheet_l")
    assert sheet["verdict"] == "pass" and sheet["data"]["bends"] == 1
    blank = call("sheet.unfold", model="fixture:part_sheet_l")
    report = call("check.laser", target=blank["models"]["out"])
    assert report["verdict"] == "pass" and report["data"]["pierces"] == 1
    assert report["data"]["cut_length_mm"] == pytest.approx(113.425, abs=0.001)
