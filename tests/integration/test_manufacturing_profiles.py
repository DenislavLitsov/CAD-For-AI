"""An MCP client can verify six manufacturing processes against project-local profiles."""

from __future__ import annotations

import json
import os
import sysconfig
from pathlib import Path

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp, pytest.mark.brep]
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")


def test_machine_limits_and_evidence_over_stdio(ws):
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    def profile(kind, base, **fields):
        name = "inspect_" + base
        target = ws.root / "cadforai_profiles" / kind / (name + ".json")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({"id": name, "kind": kind, "inherits": base, **fields}), encoding="utf-8")
        return kind + ":" + name

    resin = profile("printer", "sla_generic_msla", bed_mm=[14, 20, 10])
    powder = profile("printer", "sls_generic_pa12", min_clearance_mm=15)
    mill = profile("machine", "cnc_3axis_generic", travel_mm=[16, 12, 10])
    laser = profile("cut2d", "co2_60w_generic", bed_mm=[24, 45], max_thickness_mm=2)
    mold = profile("molding", "generic_abs", nominal_wall_mm=1.5, min_draft_deg=0, max_wall_mm=8)
    steel = profile("sheet", "steel_2mm", min_flange_mm=16.5)

    async def workflow():
        server = StdioServerParameters(command=str(CLI), args=["serve", "mcp"], cwd=str(ws.root), env=dict(os.environ))
        async with stdio_client(server) as channels, ClientSession(*channels) as client:
            await client.initialize()

            async def check(process, verdict, **params):
                reply = await client.call_tool(
                    "cad_call", {"op": "check." + process, "params": params, "detail": "full", "wait_s": 90}
                )
                record = json.loads(reply.content[0].text)
                assert record["ok"] and record["verdict"] == verdict, (
                    process,
                    record.get("error"),
                    record.get("summary"),
                )
                return record["data"]

            block = "fixture:box:x_mm=16,y_mm=12,z_mm=10"
            report = await check("sla", "fail", model=block, printer=resin)
            assert report["printer"] == resin and report["fits_bed_rotated_deg"] == 90
            report = await check("sls", "fail", model="fixture:two_boxes:gap_mm=12", printer=powder)
            assert report["min_clearance_mm"] == 12
            report = await check("cnc", "fail", model=block, setups=["-z", "+x"], machine=mill)
            assert not report["fits_travel"]
            assert [r[-1] for r in report["setup_travel"]["rows"]] == [True, False]
            report = await check(
                "laser", "fail", target="fixture:part_rect:w_mm=40,h_mm=20", cut2d=laser, thickness_mm=2
            )
            assert report["bed_excess_mm"] == 16 and report["fits_bed_rotated_deg"] == 90
            report = await check("laser", "incomplete", target="fixture:part_rect:w_mm=20,h_mm=40", cut2d=laser)
            assert report["stock_thickness_mm"] is None
            report = await check(
                "laser", "pass", target="fixture:part_rect:w_mm=20,h_mm=40", cut2d=laser, thickness_mm=2
            )
            assert report["fits_bed"]
            report = await check(
                "molding", "warn", model="fixture:cube:size_mm=4", molding=mold, min_draft_deg=0, wall_basis="profile"
            )
            assert report["nominal_wall_mm"] == 1.5 and report["thick_zones"] == 1
            report = await check("sheet", "fail", model="fixture:part_sheet_l", sheet=steel)
            assert report["min_flange_mm"] == 16
            assert any(row[:4] == ["min_flange_mm", 16, 16.5, -0.5] for row in report["measurements"]["rows"])

    anyio.run(workflow)
