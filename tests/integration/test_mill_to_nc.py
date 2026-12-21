"""An external agent can plan, post, re-import and price a CNC path in a local workspace."""

import numpy as np
import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


def test_nc_round_trip(ws, mcp_workflow):
    async def workflow(tool):
        block = await tool("mesh.primitive", shape="box", size_mm=[50, 30, 10], feature="blank", save_as="stock")
        base = {"model": block["models"]["out"], "tool": "tool:endmill_6", "depth_mm": 2}
        for op, params in [
            ("face", {**base, "stepover_mm": 4}),
            ("pocket", {**base, "stepover_mm": 3, "face": "blank.top"}),
            ("contour", {**base, "side": "outside"}),
            ("drill", {"model": "fixture:drill_plate", "holes": "faces(type=cyl)", "tool": "tool:drill_5"}),
        ]:
            preview = await tool("cam." + op, **params, save_as=op + "_path")
            ref = preview["models"]["out"]
            before = ws.load(ref)
            assert before.process == "cnc"
            for dialect in ("grbl", "linuxcnc", "fanuc"):
                filename = f"out/{op}_{dialect}.nc"
                posted = await tool("cam.post", toolpath=ref, controller=dialect, path=filename)
                assert posted["data"]["readback_max_error_mm"] < 1e-5
                read = await tool("cam.read", path=filename, save_as=op + "_" + dialect)
                after = ws.load(read["models"]["out"])
                assert after.process == "cnc" and after.header["dialect"] == dialect
                assert len(after) == len(before)
                assert np.array_equal(after.cols["kind"], before.cols["kind"])
                for key in ["x1_mm", "y1_mm", "z1_mm", "feed_mm_s"]:
                    assert after.cols[key] == pytest.approx(before.cols[key], abs=1e-6)
            data = ws.result(read["id"])["data"]
            assert data["time_s"] > 0
            price = await tool(
                "cost.cnc",
                model=params["model"],
                machine="machine:cnc_3axis_generic",
                setup_money=10,
                rate_money_per_h=60,
                time_h=f"{data['time_s']} s",
            )
            assert ws.result(price["id"])["data"]["cost_money"] == pytest.approx(10 + 60 * data["time_s"] / 3600)
        denied = await tool("cam.read", path="missing.nc", ok=False)
        assert denied["error"]["code"] == "E_REF_NOT_FOUND"
        bad = await tool("cam.post", toolpath=ref, controller="grbl", path="../outside.nc", ok=False)
        assert bad["error"]["code"] == "E_PATH_OUTSIDE"

    mcp_workflow(workflow)
