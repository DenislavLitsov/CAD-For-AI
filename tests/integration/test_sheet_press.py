"""Press, offset, miter and unroll independent revisions via the stdio API."""

import math

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp, pytest.mark.brep]


def test_panel_fabrication(ws, mcp_workflow):
    async def workflow(tool):
        flat = "fixture:part_sheet_flat:w_mm=80,h_mm=32,t_mm=1"
        press = await tool(
            "sheet.form_tool",
            model=flat,
            face="base.face",
            tool="emboss",
            at_mm=[[-10, 0], [10, 0]],
            depth_mm=1.5,
            save_as="panel",
        )
        assert press["data"]["features"] == 2
        await tool("io.write", model=press["models"]["out"], path="panel.step", sidecar=False)
        back = (await tool("io.read", path="panel.step", save_as="back"))["models"]["out"]
        summary = await tool("measure.summary", model=back)
        assert summary["data"]["volume_mm3"] == pytest.approx(80 * 32)
        assert summary["data"]["size_mm"][2] == pytest.approx(2.5)
        step = await tool("sheet.jog", model=flat, edge="base.edge[e]", offset_mm=-8, angle_deg=60, save_as="offset")
        pattern = await tool("sheet.unfold", model=step["models"]["out"], save_as="cut")
        assert pattern["data"]["area_mm2"] == pytest.approx(80 * 32)
        miter = await tool(
            "sheet.miter",
            model="fixture:part_sheet_l:a_mm=30,b_mm=24,w_mm=30",
            vertices="fl.edge[tip]",
            angle_deg=45,
            save_as="corner",
        )
        assert miter["data"]["flange_area_mm2"] == 400
        unrolled = await tool(
            "flatten.surface",
            model="fixture:cylinder:r_mm=10,h_mm=20,kernel=brep",
            faces="cylinder.wall",
            save_as="sleeve",
        )
        for r, fn, layer, area in [(pattern, "jog", "CUT", 80 * 32), (unrolled, "wrap", "OUTLINE", 400 * math.pi)]:
            await tool("io.write", model=r["models"]["out"], path=fn + ".dxf", sidecar=False)
            check = await tool("io.read", path=fn + ".dxf", as_kind="flat", save_as=fn + "check")
            drawing = ws.load(check["models"]["out"])
            assert drawing.regions(layer).area == pytest.approx(area, rel=1e-6)
            if fn == "jog":
                assert len(drawing.layers["BEND_UP"]) == len(drawing.layers["BEND_DOWN"]) == 1

    mcp_workflow(workflow)
