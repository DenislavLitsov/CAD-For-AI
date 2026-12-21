"""An agent can re-use a baked texture and verify an independent self-contained GLB."""

import numpy as np
import pytest
from PIL import Image

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


def test_asset_roundtrip(ws, mcp_workflow):
    async def workflow(tool):
        source = await tool("mesh.primitive", shape="box", size_mm=[10, 10, 10], feature="tile", save_as="tile")
        ref = source["models"]["out"]
        painted = await tool(
            "asset.materials", model=ref, assign={"tile.top": "paint_red", "tile.bottom": "blue"}, save_as="painted"
        )
        target = await tool("asset.uv_unwrap", model=ref, save_as="uv")
        assert target["data"]["islands"] == 6
        uv = target["models"]["out"]
        baked = await tool("asset.texture_bake", model=uv, source=painted["models"]["out"], size_px=128)
        assert baked["data"]["colors"] == 3 and baked["data"]["overlapping_texels"] == 0
        filename = baked["files"]["texture"]
        mat = await tool(
            "asset.materials",
            model=uv,
            assign={"all": "finish"},
            palette={"finish": {"texture": filename, "roughness": 0.25}},
            save_as="finished",
        )
        ready = mat["models"]["out"]
        await tool("io.write", model=ready, path="out/finished.glb", sidecar=False)
        assert not (ws.root / "out/finished.glb.cadforai.json").exists()
        # The file contains the image. Remove the caller's loose artifact.
        expected = np.asarray(Image.open(ws.root / filename)).copy()
        (ws.root / filename).unlink()
        loaded = await tool("io.read", path="out/finished.glb", as_kind="surface", save_as="restored")
        check = loaded["models"]["out"]
        m = ws.load(check)
        assert m.materials[0].texture and m.materials[0].texture == ws.load(ready).materials[0].texture
        assert m.materials[0].roughness == pytest.approx(0.25)
        assert "uv" in m.attrs and m.to_mesh().volume_mm3() == pytest.approx(1000)
        again = await tool("asset.texture_bake", model=uv, source=check, size_px=128)
        assert np.array_equal(expected, np.asarray(Image.open(ws.root / again["files"]["texture"])))
        lod = await tool("asset.lod", model="fixture:icosphere:k=2", ratios=[1, 0.5], save_as="detail")
        assert set(lod["models"]) == {"lod0", "lod1"}
        assert [len(ws.load(lod["models"][key]).tris) for key in ("lod0", "lod1")] == [320, 160]

    mcp_workflow(workflow)
