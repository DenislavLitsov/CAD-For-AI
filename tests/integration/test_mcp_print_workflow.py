"""Exercise a client's complete local export and G-code review through the real stdio server."""

import json
import os
import sysconfig
from pathlib import Path

import pytest

from cad_for_ai.viewer.slicing import available_slicers

pytestmark = [pytest.mark.integration, pytest.mark.mcp, pytest.mark.slicer]
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")


def test_agent_exports_reopens_slices_and_checks_gcode(ws, tmp_path):
    pytest.importorskip("mcp")
    if not any(row["id"] == "orca" and row["available"] for row in available_slicers()):
        pytest.skip("Install OrcaSlicer in a standard application directory")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "USERPROFILE": str(tmp_path),
        "CADFORAI_WORKSPACE": str(ws.root),
        "CADFORAI_DAEMON": "off",
        "CADFORAI_ALLOW_PLUGINS": "0",
        "CADFORAI_ALLOW_SCRIPTS": "0",
    }
    server = StdioServerParameters(command=str(CLI), args=["serve", "mcp"], env=env, cwd=str(ws.root))

    async def workflow():
        async with stdio_client(server) as streams, ClientSession(*streams) as client:
            await client.initialize()

            async def cad(op, **params):
                reply = await client.call_tool("cad_call", {"op": op, "params": params, "wait_s": 600})
                result = json.loads(reply.content[0].text.splitlines()[-1])
                assert result.get("ok"), result
                return result

            made = await cad("mesh.primitive", shape="box", size_mm=[10, 10, 10], center=False, save_as="cube")
            model = made["models"]["out"]
            exported = await cad("io.write", model=model, path="out/cube.stl", units="mm", sidecar=False)
            stl = exported["files"]["out"]
            assert stl == "out/cube.stl" and (ws.root / stl).stat().st_size == exported["data"]["bytes"]
            assert exported["data"]["units"] == "mm" and exported["data"]["tris"] == 12
            opened = await cad("io.read", path=stl, units="mm", save_as="reopened")
            assert opened["data"]["watertight"]
            assert opened["data"]["volume_mm3"] == pytest.approx(1000)
            source = opened["models"]["out"]
            sliced = await cad(
                "slice.run", model=source, slicer="orca", compare_to="none", min_fill_ratio=0.95, min_fill_layers=1
            )
            assert sliced["verdict"] == "pass"
            assert (ws.root / sliced["files"]["per_layer"]).is_file()
            path = sliced["files"]["gcode"]
            assert (ws.root / path).stat().st_size > 0
            assert (ws.root / sliced["files"]["project_3mf"]).stat().st_size > 0
            assert sliced["data"]["layers"] == 50 and sliced["data"]["filament_g"] > 0
            read = await cad("gcode.read", path=path)
            assert read["data"]["layers"] == 50 and read["data"]["moves"] > 0
            assert read["data"]["slicer_version"] == sliced["data"]["slicer_version"]
            assert read["data"]["extruded_mm3"] == pytest.approx(sliced["data"]["filament_mm3"], rel=0.001)
            assert read["data"]["bounds_min_mm"] == pytest.approx([105, 105, 0], abs=0.1)
            assert read["data"]["bounds_max_mm"] == pytest.approx([115, 115, 10], abs=0.1)
            stats = await cad("gcode.stats", toolpath=read["models"]["out"])
            assert stats["data"]["travel_m"] > 0 and stats["data"]["time_s"] > 0
            # Use slice.run's toolpath for comparisons to the original mesh. Its
            # stored model-to-plate transform includes the centering translation.
            fill = await cad("gcode.fill", model=source, toolpath=sliced["models"]["toolpath"])
            assert fill["verdict"] == "pass" and fill["data"]["min_ratio"] >= 0.95
            assert 0 < fill["data"]["layers_compared"] <= read["data"]["layers"]
            data = fill["data"]
            for name in ("layers_in_minimum", "layers_compared", "missing_layers", "layers_excluded"):
                assert sliced["data"]["fill_" + name] == data[name]
            assert sliced["data"]["fill_min_ratio"] == pytest.approx(data["min_ratio"], abs=0.001)
            assert 0 < data["layers_in_minimum"] < data["layers_compared"]
            assert data["layers_total"] == data["layers_compared"] + data["layers_excluded"]
            assert data["missing_layers"] == 0
            assert ["exception", "first_layer", 1] in data["layer_reasons"]["rows"]
            assert (ws.root / fill["files"]["per_layer"]).is_file()

    anyio.run(workflow)
