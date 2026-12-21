"""An external client can price a slice or a part using the same quantity estimates."""

import math

import pytest

pytestmark = pytest.mark.integration

FDM = {
    "printer": "printer:fdm_generic_0.4",
    "material": "material:pla",
    "price_money_per_kg": 30,
    "rate_money_per_h": 4,
}


@pytest.mark.slicer
@pytest.mark.parametrize("slicer", ["orca", "prusa"])
def test_slicer_price(slicer):
    from cad_for_ai.core.registry import requirement_missing
    from cad_for_ai.testing import call

    if missing := requirement_missing("tool:" + slicer):
        pytest.skip(str(missing))
    cube = "fixture:box:x_mm=30,y_mm=20,z_mm=6"
    sliced = call("slice.run", model=cube, slicer=slicer, compare_to="none")
    tp = sliced.models["toolpath"]
    stats = call("gcode.stats", toolpath=tp).data
    volume = math.fsum(row[1] for row in stats["features"]["rows"])
    assert volume > 0 and stats["time_s"] > 0
    priced = call("cost.fdm", model=cube, toolpath=tp, **FDM)
    d = priced.data
    assert d["time_h"] == pytest.approx(stats["time_s"] / 3600)
    assert d["mass_g"] == pytest.approx(volume * 1.24 / 1000)
    assert d["cost_money"] == pytest.approx(volume * 1.24 * 30 / 1e6 + 4 * stats["time_s"] / 3600)
    assert d["layers"] == stats["layers"] and d["estimated"]


@pytest.mark.mcp
@pytest.mark.brep
def test_cost_through_server(ws, mcp_workflow):
    async def workflow(tool):
        model = (await tool("mesh.primitive", shape="box", size_mm=[10, 20, 10], save_as="block"))["models"]["out"]
        gcode = "; filament_diameter = 1.75\nM83\n;LAYER_CHANGE\nG1 Z0.2 F600\n;TYPE:Outer wall\nG1 X10 E0.5 F1200\nG1 Y10 E0.5 F1200\n"
        (ws.root / "probe.gcode").write_text(gcode, encoding="ascii")
        parsed = await tool("gcode.read", path="probe.gcode", save_as="job")
        priced = await tool("cost.fdm", model=model, toolpath=parsed["models"]["out"], **FDM)
        assert any(w["code"] == "W_ESTIMATE" for w in priced["warn"])
        full = ws.result(priced["id"])["data"]
        assert full["deposited_mm3"] == pytest.approx(math.pi * 0.875**2)
        assert full["mass_g"] == pytest.approx(math.pi * 0.875**2 * 1.24 / 1000)
        cnc = await tool(
            "cost.cnc",
            model=model,
            machine="machine:cnc_3axis_generic",
            setup_money=5,
            rate_money_per_h=60,
            time_h="90 min",
        )
        assert cnc["data"]["cost_money"] == 95 and cnc["data"]["estimated"] is False
        folded = await tool(
            "cost.sheet",
            model="fixture:part_sheet_l",
            sheet="sheet:al5052_2mm",
            price_money_per_kg=20,
            cut_money_per_m=2,
        )
        assert folded["data"]["estimated"] and folded["data"]["blank_area_mm2"] == pytest.approx(467.12389, abs=0.01)

    mcp_workflow(workflow)
