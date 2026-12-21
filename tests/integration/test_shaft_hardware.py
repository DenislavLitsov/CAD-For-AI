"""An external client selects dimensions, exports hardware and checks independent measurements."""

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


def test_catalogue_and_measured_sections(mcp_workflow, ws):
    async def workflow(tool):
        for op, params in [
            ("std.key", {"shaft_d_mm": 20}),
            ("std.pin", {"d_mm": 4}),
            ("std.retaining_ring", {"d_mm": 10}),
            ("std.extrusion", {"profile": "tube20x2", "material": "material:al6061"}),
        ]:
            name = op.split(".")[1]
            made = await tool(op, save_as=name, **params)
            ref = made["models"]["out"]
            expected = ws.result(made["id"])["data"]
            await tool("io.write", model=ref, path=name + ".stl")
            read = await tool("io.read", path=name + ".stl", save_as="checked_" + name)
            report = await tool("measure.summary", model=read["models"]["out"])
            values = ws.result(report["id"])["data"]
            assert values["bodies"] == 1 and values["watertight"]
            assert values["volume_mm3"] == pytest.approx(expected["volume_mm3"], rel=2e-4)
        ring = await tool("std.lookup", table="din471", key="10")
        assert ring["data"]["row"]["groove_d_mm"] == 9.6
        seal = await tool("std.oring_groove", id_mm=20, cs_mm=2, depth_mm=2.1)
        assert seal["verdict"] == "fail" and seal["data"]["squeeze_pct"] < 0

    mcp_workflow(workflow)


@pytest.mark.brep
@pytest.mark.parametrize(("op", "spec"), [("std.unc", {"size": "5/16-18"}), ("std.trapezoidal", {"spec": "Tr12x3"})])
def test_screw_step(ws, mcp_workflow, op, spec):
    async def workflow(tool):
        made = await tool(op, **spec, length_mm=6, kernel="brep", save_as="lead")
        original = await tool("measure.summary", model=made["models"]["out"])
        await tool("io.write", model=made["models"]["out"], path="lead.step", sidecar=False)
        read = await tool("io.read", path="lead.step", save_as="recheck")
        result = await tool("measure.summary", model=read["models"]["out"])
        before, after = (ws.result(r["id"])["data"] for r in (original, result))
        assert after["bodies"] == 1 and after["watertight"]
        assert after["size_mm"][2] == pytest.approx(6, abs=0.001)
        assert after["volume_mm3"] == pytest.approx(before["volume_mm3"], rel=1e-4)

    mcp_workflow(workflow)
