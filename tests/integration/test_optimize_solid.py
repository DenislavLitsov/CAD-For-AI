"""An agent chooses a section, redistributes material and reopens its exported mesh."""

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


def test_optimize_and_export(ws, mcp_workflow):
    async def workflow(tool):
        pipeline = {
            "cadforai": 1,
            "name": "fit",
            "vars": {"thickness": 5},
            "steps": {"area": {"op": "calc.expr", "with": {"expr": "20*t", "vars": {"t": "$vars.thickness"}}}},
        }
        limits = {"pipeline": pipeline, "vars": {"thickness": [5, 15]}}
        goal = await tool("design.optimize", **limits, objective="area.value", constraints=["area.value>=200"])
        assert goal["data"]["best"] == {"thickness": 10}
        tune = await tool("opt.parameters", **limits, objective="(area.value-200)**2")
        assert tune["data"]["best"] == goal["data"]["best"]
        assert (ws.root / tune["files"]["history"]).is_file()
        no_solution = await tool("design.optimize", **limits, objective="area.value", constraints=["area.value>400"])
        assert no_solution["verdict"] == "incomplete" and no_solution["data"]["best"] is None
        block = await tool(
            "mesh.primitive",
            shape="box",
            size_mm=[100, 20, goal["data"]["best"]["thickness"]],
            feature="beam",
            save_as="stock",
        )
        support = {"fixtures": ["beam.side[-x]"], "material": "material:steel_generic", "voxel_mm": 5}
        part = await tool(
            "opt.topology",
            model=block["models"]["out"],
            **support,
            loads=[{"faces": "beam.side[+x]", "force_n": [0, 0, -100]}],
            volume_ratio=0.4,
            iterations=10,
            save_as="light",
        )
        ref = part["models"]["out"]
        again = await tool(
            "fe.voxel_static", model=ref, **support, loads=[{"at": "beam.side[+x]", "force_n": [0, 0, -100]}]
        )
        assert ws.result(again["id"])["data"]["strain_energy_nmm"] * 0.002 == pytest.approx(
            ws.result(part["id"])["data"]["compliance_j"], rel=1e-6
        )
        await tool("io.write", model=ref, path="light.stl", sidecar=False)
        back = (await tool("io.read", path="light.stl", save_as="reloaded"))["models"]["out"]
        assert (await tool("check.solid", model=back))["verdict"] == "pass"
        assert (await tool("measure.summary", model=back))["data"]["volume_mm3"] == pytest.approx(8000)

    mcp_workflow(workflow)
