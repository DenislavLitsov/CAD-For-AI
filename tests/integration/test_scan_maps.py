"""Reopen a stage and use the registered point cloud for independently measured residuals."""

from pathlib import Path

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


def test_align_and_review(ws, mcp_workflow):
    async def workflow(tool):
        base = (await tool("mesh.primitive", shape="box", size_mm=[20, 10, 5], feature="base", save_as="scan_target"))[
            "models"
        ]["out"]
        # The box fixture uses Z=0 at its base. Registration recovers a
        # translation to the centered mesh. Distances are invariant.
        pose = await tool(
            "scan.register", cloud="fixture:box_cloud:dx_mm=1,dy_mm=2,dz_mm=3,rz_deg=5", model=base, save_as="aligned"
        )
        assert pose["data"]["converged"] and pose["data"]["rms_mm"] < 1e-6
        aligned = pose["models"]["out"]
        deviation = await tool("measure.deviation", a=base, b=aligned, align="none")
        assert deviation["data"]["rms_mm"] < 1e-6
        picture = await tool("view.heatmap", model=base, metric=deviation["id"], view="front", width=36)
        data = ws.result(picture["id"])["data"]
        assert data["samples"] == pose["data"]["points"] and data["sample_max"] < 1e-6
        assert (ws.root / picture["files"]["grid"]).is_file()
        await tool("io.write", model=aligned, path="out/fit.xyz")
        back = await tool("io.read", path="out/fit.xyz", save_as="cloud_readback")
        assert len(ws.load(back["models"]["out"])) == pose["data"]["points"]
        newer = (await tool("mesh.primitive", shape="box", size_mm=[22, 10, 5], save_as="scan_target"))["models"]["out"]
        bad = await tool("view.heatmap", model=newer, metric=deviation["id"], ok=False)
        assert bad["error"]["code"] == "E_PARAM_CONFLICT"

    mcp_workflow(workflow)


def test_usd_to_glb(ws, mcp_workflow):
    pytest.importorskip("pxr")

    async def workflow(tool):
        example = Path(__file__).parents[1] / "data/io/usd_cube.usda"
        (ws.root / "model.usda").write_bytes(example.read_bytes())
        stage = await tool("io.usd", path="model.usda", save_as="stage")
        assert stage["data"]["volume_mm3"] == 1000
        await tool("io.write", model=stage["models"]["out"], path="out/view.glb", sidecar=False)
        reopen = await tool("io.read", path="out/view.glb", save_as="review")
        summary = await tool("measure.summary", model=reopen["models"]["out"])
        assert summary["data"]["volume_mm3"] == pytest.approx(1000)
        assert summary["data"]["size_mm"] == [10, 10, 10]

    mcp_workflow(workflow)
