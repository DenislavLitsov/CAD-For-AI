"""An agent can distinguish a completed check from a favorable manufacturing verdict."""

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


def test_screen_process_options(ws, mcp_workflow):
    async def workflow(tool):
        block = await tool("mesh.primitive", shape="box", size_mm=[100, 100, 50], feature="base", save_as="tooling")
        ref = block["models"]["out"]
        turning = await tool("check.turning", model=ref)
        assert not turning["data"]["turnable"] and turning["verdict"] == "fail"
        first = await tool("check.cnc5", model="fixture:t_slot", machine="machine:cnc_5axis_generic", tilt_max_deg=0)
        second = await tool("check.cnc5", model="fixture:t_slot", machine="machine:cnc_5axis_generic", tilt_max_deg=90)
        assert first["verdict"] == "fail" and second["verdict"] == "pass"
        forming = await tool("check.thermoform", model=ref, sheet_mm=[100, 100])
        assert forming["data"]["draw_ratio"] == 3 and forming["verdict"] == "warn"
        hot = await tool("check.casting", model="fixture:cube_on_plate")
        assert hot["verdict"] == "fail" and hot["data"]["hot_spots"] == 1
        welds = [{"a": "base.top", "b": "web.bottom", "type": "fillet"}]
        joint = await tool("check.weld", model="fixture:t_joint", welds=welds)
        assert joint["verdict"] == "fail" and joint["data"]["access_ok"]
        sealed = await tool("check.mjf", model="fixture:hollow_sphere", printer="printer:mjf_generic_pa12")
        assert sealed["data"]["trapped_powder_volume_mm3"] > 2000 and sealed["verdict"] == "fail"
        fine = await tool(
            "check.dmls", model="fixture:chamfer_block:angle_deg=45,segments=24", printer="printer:dmls_generic"
        )
        assert fine["verdict"] == "pass" and fine["data"]["overhang_mm2"] == 0
        assert ws.resolve("tooling").version == 1

    mcp_workflow(workflow)
