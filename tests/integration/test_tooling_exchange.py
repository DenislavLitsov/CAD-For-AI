"""An external client exports a layout and both mold halves without sidecars."""

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


def test_nest_and_split(ws, mcp_workflow):
    async def workflow(tool):
        parts = ["fixture:right_wedge"] * 8
        common = {"parts": parts, "sheet_mm": [120, 120], "gap_mm": 2}
        boxes = await tool("nest.rect", **common, save_as="boxes")
        actual = await tool("nest.true_shape", **common, save_as="contours")
        assert boxes["data"]["sheets"] == 2 and actual["data"]["sheets"] == 1
        await tool("io.write", model=actual["models"]["out"], path="sheet.dxf", sidecar=False)
        read = await tool("io.read", path="sheet.dxf", as_kind="flat", save_as="readback")
        area = ws.load(read["models"]["out"]).regions("SHEET_1")
        assert area.area == pytest.approx(10000) and len(area.geoms) == 8
        model = await tool("mesh.primitive", shape="box", size_mm=[22, 16, 10], save_as="part")
        result = await tool("mold.split", model=model["models"]["out"], pull="+z", margin_mm=4, save_as="tool")
        assert result["verdict"] == "pass"
        block = 30 * 24 * 18
        for half in ("core", "cavity"):
            path = half + ".stl"
            await tool("io.write", model=result["models"][half], path=path, sidecar=False)
            check = await tool("io.read", path=path, save_as=half + "check")
            stats = await tool("measure.summary", model=check["models"]["out"])
            assert stats["data"]["watertight"]
            block -= ws.result(stats["id"])["data"]["volume_mm3"]
        assert block == pytest.approx(22 * 16 * 10)
        stuck = await tool("mold.split", model="fixture:sphere:r_mm=10", parting_mm=5)
        assert stuck["verdict"] == "fail" and stuck["data"]["peak_overlap_mm3"] > 0

    mcp_workflow(workflow)
