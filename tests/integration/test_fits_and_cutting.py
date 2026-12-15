"""Exercise tolerance, fit and cut checks through installed CLI processes and live MCP."""

from __future__ import annotations

import asyncio
import json
import math
import os
import subprocess
import sysconfig
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.integration
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")


@pytest.mark.parametrize("ext", ["stl", "3mf", pytest.param("step", marks=pytest.mark.brep)])
def test_fit_reopens_named_surfaces_and_measures_the_actual_file(ws, ext: str) -> None:
    from cad_for_ai import call
    from cad_for_ai.core.execute import in_process

    refs = {}
    with in_process():
        for key, source, face in [
            ("hole", "tube:id_mm=10.008", "tube.inner"),
            ("shaft", "cylinder:r_mm=4.995", "cylinder.wall"),
        ]:
            model = "fixture:" + source + (",kernel=brep" if ext == "step" else ",segments=256")
            tag = call("model.tag", model=model, name="gauge", select=face, save_as="named_" + key, workspace=ws.root)
            assert tag.ok
            path = key + "." + ext
            written = call("io.write", model=tag.models["out"], path=path, workspace=ws.root)
            assert written.ok
            loaded = call("io.read", path=path, save_as="from_file_" + key, workspace=ws.root)
            assert loaded.ok and not any(w["code"] == "W_UNITS_ASSUMED" for w in loaded.warn)
            refs[key] = loaded.models["out"] + "::gauge"
        result = call(
            "fit.check",
            **refs,
            nominal_mm=10,
            basis="surface",
            hole_variation_mm="3 um",
            shaft_variation_mm="2 um",
            workspace=ws.root,
        )
    assert result.ok and result.verdict == "pass"
    ratio = 1 if ext == "step" else math.cos(math.pi / 256)
    # STL stores float32 vertices. The 3MF and STEP references retain tighter bounds.
    expected = [10.008 * ratio - 9.99 - 0.005, 10.008 - 9.99 * ratio + 0.005]
    assert result.unwrap().data["clearance_range_mm"] == pytest.approx(expected, abs=1e-6 if ext == "stl" else 1e-8)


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
    assert any(row["code"] == "W_ESTIMATE" for row in fit_result["warn"])
    reviewed = await call(
        "fit.check",
        hole="fixture:tube:id_mm=10.008,segments=256::tube.inner",
        shaft="fixture:cylinder:r_mm=4.995,segments=256::cylinder.wall",
        nominal_mm=10,
        basis="surface",
        hole_variation_mm="3 um",
        shaft_variation_mm="2 um",
    )
    assert reviewed["verdict"] == "pass"
    lo, hi = reviewed["data"]["clearance_range_mm"]
    assert lo == pytest.approx(0.0122464, abs=0.00051) and hi == pytest.approx(0.0237522, abs=0.00051)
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
