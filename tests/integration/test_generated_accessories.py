"""Run registered generators through a client, persist their parts and check reopened geometry."""

import pytest

pytestmark = pytest.mark.integration


@pytest.mark.mcp
def test_assembly_reopens(ws, mcp_workflow):
    async def workflow(tool):
        made = await tool("gen.hinge_box", inner_mm=[50, 30, 20], save_as="case", feature="shell")
        assert "intent lost" not in made["summary"]
        details = ws.result(made["id"])
        losses = [warning for warning in details["warn"] if warning["code"] == "W_INTENT_LOST"]
        assert losses and all("models.out" in warning["resolved"] for warning in losses)
        refs = made["models"]
        assert refs["assembly"] == "case-assembly@v1"
        assert refs["out"] == "case@v1"
        assert {i.kind for i in ws.load(refs["out"]).intents} == {"clearance", "z_gap_layers", "solid_zone"}
        assert {i.kind for i in ws.load(refs["base"]).intents} == {"solid_zone"}
        assert not ws.load(refs["lid"]).intents
        rig = ws.load(refs["assembly"])
        assert rig.joint_values() == {"lid_open": 0}
        for target in ("out", "assembly"):
            checked = await tool("check.intent", model=refs[target], kinds=["clearance"])
            assert checked["data"]["passed"] == 1, checked
        check = await tool("check.intent", model=refs["out"], kinds=["z_gap_layers"])
        assert check["data"]["passed"] == 1
        zone = await tool("print.zones", model=refs["out"])
        assert len(zone["data"]["zones"]["rows"]) == 1
        sweep = await tool("asm.sweep", asm=refs["assembly"], joint="lid_open", step_deg=15, refine=False)
        details = ws.result(sweep["id"])["data"]
        assert details["max_overlap_mm3"] == 0 and details["min_gap_mm"] >= made["data"]["pin_gap_mm"] - 0.01
        assert details["unresolved_intervals"] == 0
        opened = await tool("asm.pose", asm=refs["assembly"], pose={"lid_open": 180}, save_as="open_case")
        assert ws.load(opened["models"]["out"]).joint_values() == {"lid_open": 180}
        assert ws.load(refs["assembly"]).joint_values() == {"lid_open": 0}
        await tool("io.write", model=refs["out"], path="case.3mf")
        loaded = await tool("io.read", path="case.3mf", save_as="checked")
        measured = await tool("measure.summary", model=loaded["models"]["out"])
        shape = ws.result(measured["id"])["data"]
        assert shape["bodies"] == 2 and shape["watertight"]
        assert shape["volume_mm3"] == pytest.approx(ws.result(made["id"])["data"]["volume_mm3"], rel=1e-5)

    mcp_workflow(workflow)


@pytest.mark.mcp
def test_small_parts_assemble_a_plate(ws, mcp_workflow):
    async def workflow(tool):
        clip = await tool("gen.cable_clip", cable_d_mm=6, save_as="wire")
        bin_ = await tool("gen.grid_bin", units_x=2, units_y=1, units_z=3, save_as="tray")
        knob = await tool("gen.knob", d_mm=20, h_mm=10, shaft_d_mm=6, grip="knurl", save_as="dial")
        pieces = {"wire": clip["models"]["out"], "tray": bin_["models"]["out"], "dial": knob["models"]["out"]}
        for ref in pieces.values():
            assert (await tool("check.solid", model=ref))["verdict"] == "pass"
        plate = await tool("print.plate", models=pieces, save_as="layout")
        assert plate["data"]["ready"]
        await tool("io.write", model=plate["models"]["out"], path="layout.stl")
        loaded = await tool("io.read", path="layout.stl", save_as="recheck")
        measured = await tool("measure.summary", model=loaded["models"]["out"])
        assert measured["data"]["bodies"] == 3 and measured["data"]["watertight"]

    mcp_workflow(workflow)


@pytest.mark.slicer
def test_print_in_place_box_slices(ws):
    import cad_for_ai as cad
    from cad_for_ai.core.registry import requirement_missing
    from cad_for_ai.testing import call

    if missing := requirement_missing("tool:orca"):
        pytest.skip(str(missing))
    made = call("gen.hinge_box", inner_mm=[34, 24, 16], wall_mm=2)
    ref = cad.save(made.models["out"], "box_to_slice")
    sliced = call("slice.run", model=ref, zones="intents", slicer="orca", compare_to="none")
    assert sliced.data["layers"] > 50 and sliced.data["fill_missing_layers"] == 0
    assert sliced.data["filament_mm3"] > 0
    checked = call("check.intent", model=ref, gcode=sliced.models["toolpath"])
    coverage = call("gcode.coverage", model=ref, toolpath=sliced.models["toolpath"])
    assert coverage.data["fill_min_ratio"] >= 0.9
    assert coverage.data["along_min_ratio"] is not None
    statuses = {r[1]: r[2] for r in checked.data["intents"]["rows"]}
    assert statuses["z_gap_layers"] == "pass" and statuses["clearance"] == "pass"
    assert statuses["solid_zone"] in ("pass", "near", "fail"), checked.data
    if coverage.data["along_min_ratio"] < 0.7 - coverage.accuracy["abs_ratio"]:
        assert statuses["solid_zone"] == "fail"
        row = next(row for row in checked.data["intents"]["rows"] if row[1] == "solid_zone")
        assert row[3] == pytest.approx(coverage.data["along_min_ratio"])
