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


@pytest.mark.mcp
def test_bearing_catalogue_and_joint_screens(ws, mcp_workflow):
    async def workflow(tool):
        part = await tool("std.bearing", designation="608", kernel="mesh")
        rating = ws.result(part["id"])["data"]["cr_n"]
        life = await tool("calc.bearing_life", c_n=rating, p_n=rating / 5, speed_rpm=1000, required_life_h=2000)
        assert life["verdict"] == "pass"
        assert ws.result(life["id"])["data"]["l10_rev"] == pytest.approx(125_000_000)
        pin = await tool("calc.pin", d_mm=5, load_n=100, shear_planes=2, material="material:al6061")
        assert pin["data"]["material_profile"] == "material:al6061"
        assert ws.result(pin["id"])["data"]["bearing_stress_mpa"] is None
        weld = await tool("calc.weld", kind="fillet", leg_mm=5, length_mm=100, load_n="10 kN", allowable_mpa=25)
        assert weld["verdict"] == "fail" and weld["data"]["utilisation_ratio"] > 1
        fatigue = await tool(
            "calc.fatigue", sigma_a_mpa=100, sigma_m_mpa=100, se_mpa=200, uts_mpa=400, required_factor=1.5
        )
        assert fatigue["verdict"] == "fail"

    mcp_workflow(workflow)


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
    assert drill["data"]["proof_margin_n"] > 3300
    for selected, stress in (("auto", 16.68), ("table", 16.29)):
        plate = json.loads(
            _cli(
                ws.root,
                "calc.plate",
                "case=ss_rect_uniform",
                "a_mm=100",
                "b_mm=240",
                "pressure_mpa=0.01",
                "t_mm=2",
                "e_mpa=70000",
                f"solver={selected}",
            )
        )
        assert plate["ok"] and plate["data"]["max_stress_mpa"] == pytest.approx(stress, abs=0.01)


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
            gears = await call("calc.gear_pair", module_mm=2, teeth_1=20, teeth_2=30, width_mm=10, torque_nmm=1000)
            assert gears["ok"] and gears["data"]["tangential_force_n"] == 50
            assert max(gears["data"]["gear_stresses_mpa"]) == gears["data"]["lewis_stress_mpa"]
            latch = await call(
                "calc.snap_fit", length_mm=10, thickness_mm=1, width_mm=5, e_mpa=2000, strain_limit_pct=2
            )
            assert latch["ok"] and latch["data"]["release_locked"] and not latch["data"]["entry_locked"]
            plate = await call(
                "calc.plate", case="ss_rect_uniform", a_mm=100, b_mm=240, t_mm=2, pressure_mpa=0.01, e_mpa=70000
            )
            assert plate["ok"] and plate["data"]["solution"] == "levy"

    anyio.run(main)
