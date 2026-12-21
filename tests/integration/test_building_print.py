"""An agent can make and reopen a scale model of an architectural assembly."""

from pathlib import Path

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


@pytest.mark.brep
def test_architectural_print(ws, mcp_workflow):
    async def workflow(tool):
        wall = await tool(
            "arch.wall", path_mm=[[0, 0], [3000, 0], [3000, 3000]], height_mm=2500, thickness_mm=200, save_as="walls"
        )
        door = await tool(
            "arch.opening", wall=wall["models"]["out"], at_mm=[-1500, 0], width_mm=900, height_mm=2100, save_as="walls"
        )
        window = await tool(
            "arch.opening",
            wall=door["models"]["out"],
            at_mm=[1500, 700],
            width_mm=1100,
            height_mm=1400,
            save_as="walls",
        )
        assert window["models"]["out"] == "walls@v3"
        floor = await tool(
            "arch.slab",
            outline_mm=[[0, -150], [3150, -150], [3150, 3000], [0, 3000]],
            thickness_mm=100,
            save_as="floor",
        )
        room = await tool(
            "asm.create", parts={"walls": window["models"]["out"], "floor": floor["models"]["out"]}, save_as="room"
        )
        print_model = await tool(
            "arch.scale_for_print", model=room["models"]["out"], scale_ratio=0.01, min_wall_mm=2.4, save_as="room_print"
        )
        assert print_model["data"]["min_wall_mm"] == pytest.approx(2.4)
        assert print_model["data"]["thickened_walls"] == 3
        target = print_model["models"]["out"]
        await tool("io.write", model=target, path="out/room.stl", sidecar=False)
        read = await tool("io.read", path="out/room.stl", save_as="check_room")
        stats = await tool("measure.summary", model=read["models"]["out"])
        assert stats["data"]["watertight"] and stats["data"]["bodies"] == 1
        assert stats["data"]["size_mm"] == pytest.approx([31.5, 31.5, 27.4])
        mesh = ws.load(read["models"]["out"])
        assert mesh.section(10).area() == pytest.approx((60 - 9 - 11) * 2.4, rel=1e-5)
        assert mesh.section(23).area() == pytest.approx(60 * 2.4, rel=1e-5)
        stair = await tool(
            "arch.stair", total_rise_mm=2800, max_riser_mm=180, tread_mm=280, width_mm=1000, save_as="stairs"
        )
        assert stair["data"]["risers"] == 16

    mcp_workflow(workflow)


def test_import_and_scale(ws, mcp_workflow):
    pytest.importorskip("ifcopenshell")
    (ws.root / "model.ifc").write_bytes((Path(__file__).parents[1] / "data/io/ifc_wall.ifc").read_bytes())

    async def workflow(tool):
        read = await tool("io.ifc", path="model.ifc", save_as="building")
        assert read["data"]["elements"] == 1
        ref = read["models"]["out"]
        assert (await tool("measure.summary", model=ref))["data"]["size_mm"] == [1000, 200, 2500]
        bom = await tool("asm.bom", asm=ref, material="material:steel_generic")
        assert len(bom["data"]["rows"]["rows"]) == 1
        r = await tool("arch.scale_for_print", model=ref, scale_ratio=0.01, min_wall_mm=2.4)
        assert r["data"]["volume_mm3"] == 600

    mcp_workflow(workflow)
