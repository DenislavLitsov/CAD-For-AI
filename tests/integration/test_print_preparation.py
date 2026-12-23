"""Print-sized pieces and real local slicer checks. No machine is contacted."""

import pytest

pytestmark = pytest.mark.integration


@pytest.mark.slicer
@pytest.mark.parametrize("slicer", ["orca", "prusa"])
def test_blocker_suppresses_support_extrusion(ws, slicer):
    """Compare support extrusion under a T overhang with the same model and profile."""
    import manifold3d

    from cad_for_ai.core.registry import requirement_missing
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.lib.slicers.project3mf import read_project_3mf
    from cad_for_ai.testing import call

    if missing := requirement_missing("tool:" + slicer):
        pytest.skip(str(missing))
    stem = manifold3d.Manifold.cube((10, 12, 12)).translate((16, 0, 0))
    head = manifold3d.Manifold.cube((42, 12, 4)).translate((0, 0, 12))
    parent = MeshModel.from_manifold(stem + head, feature="tee")
    blocker = call("print.support_blocker", model=parent, region="all").models["zone_1"]
    overrides = {"enable_support": "1"} if slicer == "orca" else {"support_material": "1"}

    def run(zones):
        r = call(
            "slice.run", model=parent, slicer=slicer, support_blockers=zones, compare_to="none", overrides=overrides
        )
        project = read_project_3mf(ws.root / r.files["project_3mf"])
        types = [p["subtype"] for p in project.objects[0]["parts"]]
        assert types == (["normal_part", "support_blocker"] if zones else ["normal_part"])
        if zones:
            thermal = call("gcode.thermal_history", toolpath=r.models["toolpath"], voxel_mm=0.6)
            assert 0 < thermal.data["layer_time_min_s"] <= thermal.data["layer_time_max_s"]
            assert len(thermal.data["layers"]["rows"]) == r.data["layers"]
            assert thermal.data["voxels"] > 0
        features = call("gcode.stats", toolpath=r.models["toolpath"]).data["features"]["rows"]
        return {name: vol for name, vol, *_ in features}

    before = run([])
    after = run([blocker])
    assert before.get("support", 0) > 0, before
    assert after.get("support", 0) < 0.05 * before["support"], (before, after)
    assert after["outer_wall"] == pytest.approx(before["outer_wall"], rel=0.1)


@pytest.mark.slicer
@pytest.mark.parametrize("slicer", ["orca", "prusa"])
def test_blocker_for_a_whole_slot_stops_its_support(ws, slicer):
    """A slot 40 mm wide through a block: its roof gets support, and none with a blocker for all faces of the slot. The
    slicer cuts the first layer of the roof above the roof, where a box that ended at it blocked nothing."""
    import manifold3d

    from cad_for_ai.core.registry import requirement_missing
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.testing import call

    if missing := requirement_missing("tool:" + slicer):
        pytest.skip(str(missing))
    block = MeshModel.from_manifold(manifold3d.Manifold.cube((60, 40, 30), True), feature="block")
    slot = MeshModel.from_manifold(manifold3d.Manifold.cube((40, 60, 10), True), feature="slot")
    part = block.boolean(slot, "cut", feature="cut")
    zones = list(call("print.support_blocker", model=part, region="faces(of=slot)").models.values())
    overrides = {"enable_support": "1"} if slicer == "orca" else {"support_material": "1"}

    def support(blockers):
        r = call(
            "slice.run", model=part, slicer=slicer, support_blockers=blockers, compare_to="none", overrides=overrides
        )
        features = call("gcode.stats", toolpath=r.models["toolpath"]).data["features"]["rows"]
        return sum(vol for name, vol, *_ in features if name.startswith("support"))

    assert support([]) > 1000
    assert support(zones) == pytest.approx(0, abs=1)


@pytest.mark.mcp
def test_split_place_and_reopen_export(mcp_workflow):
    async def workflow(tool):
        result = await tool("print.split_for_bed", model="fixture:box:x_mm=400,y_mm=40,z_mm=10", joint="dowel")
        parts = result["models"]
        assert set(parts) == {"part1", "part2", "pin1", "pin2"}
        for name, ref in parts.items():
            placed = await tool("print.place", model=ref)
            assert placed["data"]["fits_bed"]
            await tool("io.write", model=placed["models"]["out"], path=name + ".stl")
            loaded = await tool("io.read", path=name + ".stl")
            summary = await tool("measure.summary", model=loaded["models"]["out"])
            assert summary["data"]["watertight"]
        zones = await tool("print.support_blocker", model=parts["part1"], region="all")
        assert zones["data"]["zones"] == 1 and "zone_1" in zones["models"]

    mcp_workflow(workflow)
