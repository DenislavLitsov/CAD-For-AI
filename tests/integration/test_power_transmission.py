"""Cross-check drive profiles over MCP in the formats a downstream client can reopen."""

import math

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


def test_drive_models_through_mcp(ws, mcp_workflow):
    async def workflow(tool):
        cases = [
            ("std.gear_bevel", {"module_mm": 2, "teeth": 20, "mate_teeth": 40, "bore_mm": 8}),
            ("std.gear_helical", {"module_mm": 1.5, "teeth": 22, "width_mm": 8, "helix_deg": -15, "bore_mm": 6}),
            ("std.pulley", {"profile": "3GT", "teeth": 28, "bore_mm": 8}),
            ("std.sprocket", {"chain": "08B", "teeth": 20, "bore_mm": 12}),
        ]
        for op, params in cases:
            name = op.split(".")[1]
            made = await tool(op, save_as=name, **params)
            ref = made["models"]["out"]
            expected = ws.result(made["id"])["data"]
            file = name + ".3mf"
            await tool("io.write", model=ref, path=file)
            read = await tool("io.read", path=file, save_as="recheck_" + name)
            report = await tool("measure.summary", model=read["models"]["out"])
            got = ws.result(report["id"])["data"]
            assert got["bodies"] == 1 and got["watertight"]
            assert got["volume_mm3"] == pytest.approx(expected["volume_mm3"], rel=1e-6)
        drive = await tool("std.worm", module_mm=1.5, d_mm=15, starts=2, wheel_teeth=48)
        assert drive["data"]["ratio"] == 24
        assert ws.result(drive["id"])["data"]["lead_mm"] == pytest.approx(3 * math.pi)

    mcp_workflow(workflow)


@pytest.mark.brep
def test_helical_step_roundtrip(ws, mcp_workflow):
    async def workflow(tool):
        gear = await tool(
            "std.gear_helical", kernel="brep", module_mm=2, teeth=20, helix_deg=-20, width_mm=10, bore_mm=6
        )
        await tool("io.write", model=gear["models"]["out"], path="helical.step", sidecar=False)
        read = await tool("io.read", path="helical.step", as_kind="brep")
        measured = await tool("measure.summary", model=read["models"]["out"])
        report = ws.result(measured["id"])["data"]
        assert report["watertight"] and report["bodies"] == 1
        assert report["size_mm"][2] == pytest.approx(10, abs=1e-4)
        assert report["volume_mm3"] == pytest.approx(ws.result(gear["id"])["data"]["volume_mm3"], rel=1e-4)

    mcp_workflow(workflow)
