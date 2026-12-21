"""An external client can fit a profile, cut and rebuild a mesh, then reuse a rounded revision."""

import math

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


@pytest.mark.brep
def test_spline_to_brep_and_step(ws, mcp_workflow):
    async def workflow(tool):
        points = [[10 * math.cos(i * math.tau / 32), 10 * math.sin(i * math.tau / 32)] for i in range(32)]
        curve = await tool("sketch.spline_fit", points_mm=points, closed=True, save_as="profile")
        assert curve["data"]["max_dev_mm"] <= 0.01
        part = await tool("part.extrude", profile=curve["models"]["out"], distance_mm=4, save_as="pad")
        await tool("io.write", model=part["models"]["out"], path="pad.step", sidecar=False)
        loaded = await tool("io.read", path="pad.step", save_as="reloaded")
        measured = await tool("measure.summary", model=loaded["models"]["out"])
        data = ws.result(measured["id"])["data"]
        assert data["watertight"] and data["volume_mm3"] == pytest.approx(400 * math.pi, rel=0.001)

    mcp_workflow(workflow)


def test_clip_rebuild_sculpt_and_export(ws, mcp_workflow):
    async def workflow(tool):
        clipped = await tool(
            "mesh.boolean_exact", a="fixture:cube", b="fixture:mesh_cube_shifted:dx_mm=5", op="cut", save_as="cut"
        )
        ref = clipped["models"]["out"]
        assert clipped["data"]["volume_mm3"] == 500
        result = await tool("mesh.retopology", model=ref, edge_mm=1, save_as="retopo")
        assert result["data"]["quads"] > 0
        path = ws.root / result["files"]["topology"]
        assert any(row.startswith("f ") and len(row.split()) == 5 for row in path.read_text("ascii").splitlines())
        rounded = await tool(
            "sdf.from_mesh_blend", model=result["models"]["out"], blend_mm=1, voxel_mm=0.3, save_as="round"
        )
        assert 400 < rounded["data"]["volume_mm3"] < 500
        source = rounded["models"]["out"]
        sculpt = await tool(
            "sdf.sculpt",
            meshes=[source],
            parts=[
                {"shape": "mesh", "index": 0},
                {"shape": "sphere", "center_mm": [-2.5, 0, 10], "r_mm": 2, "blend_mm": 0.5},
            ],
            voxel_mm=0.3,
            save_as="sculpt",
        )
        assert sculpt["data"]["volume_mm3"] > rounded["data"]["volume_mm3"]
        await tool("io.write", model=sculpt["models"]["out"], path="sculpt.stl")
        read = await tool("io.read", path="sculpt.stl", save_as="loaded")
        checked = await tool("measure.summary", model=read["models"]["out"])
        data = ws.result(checked["id"])["data"]
        assert data["watertight"] and data["bodies"] == 1
        assert data["volume_mm3"] == pytest.approx(ws.result(sculpt["id"])["data"]["volume_mm3"], rel=1e-5)

    mcp_workflow(workflow)
