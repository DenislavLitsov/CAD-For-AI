"""Plan a frame, pipe and drilled PCB with independent file readback over MCP."""

import math

import pytest

from cad_for_ai.plugins.contract import case_files_dir

pytestmark = [pytest.mark.integration, pytest.mark.mcp, pytest.mark.brep]


def test_exchange_products(ws, mcp_workflow):
    async def workflow(tool):
        frame = await tool(
            "frame.member",
            path_mm=[[0, 0, 0], [1000, 0, 0], [1000, 200, 0]],
            profile="square_tube_20x20x2",
            material="material:steel_generic",
            save_as="rail",
        )
        assert frame["data"]["cut_angles_deg"] == [0, 45, 45, 0]
        tube = await tool(
            "route.pipe",
            points_mm=[[0, 0, 0], [100, 0, 0], [100, 100, 0]],
            od_mm=10,
            bend_r_mm=20,
            wall_mm=1,
            save_as="tube",
        )
        assert tube["data"]["bends"] == 1
        board_file = "board_100x80.kicad_pcb"
        (ws.root / board_file).write_bytes((case_files_dir() / board_file).read_bytes())
        board = await tool("ecad.board_outline", path=board_file, save_as="profile")
        assert board["data"]["holes"] == 4
        pcb = await tool(
            "part.extrude", profile=board["models"]["out"], distance_mm=board["data"]["thickness_mm"], save_as="board"
        )
        for record, name, volume in [
            (frame, "rail.step", 144 * 1200),
            (tube, "tube.stl", 9 * math.pi * (160 + math.pi * 10)),
            (pcb, "board.step", (8000 - 4 * math.pi * 1.6**2) * 1.6),
        ]:
            await tool("io.write", model=record["models"]["out"], path=name, sidecar=False)
            check = await tool("io.read", path=name, save_as="recheck")
            target = check["models"]["out"]
            result = await tool("measure.summary", model=target)
            d = ws.result(result["id"])["data"]
            assert d["watertight"] and d["bodies"] == 1
            assert d["volume_mm3"] == pytest.approx(volume, rel=0.005 if name.endswith("stl") else 1e-6)
            if name == "board.step":
                holes = await tool("measure.features", model=target)
                assert holes["data"]["counts"]["holes"] == 4
            if name == "rail.step":
                mass = await tool("measure.mass", model=target, material="material:steel_generic")
                assert mass["data"]["mass_g"] == pytest.approx(1356.48, abs=0.01)

    mcp_workflow(workflow)
