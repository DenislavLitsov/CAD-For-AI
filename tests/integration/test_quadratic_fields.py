"""An external client gets a reproducible field for one saved revision."""

from __future__ import annotations

import importlib.util
import math

import numpy as np
import pytest

from cad_for_ai.viewer.field import read_field
from cad_for_ai.viewer.jobs import ViewerError

pytestmark = [pytest.mark.integration, pytest.mark.mcp]


def test_fields_on_pinned_bar(ws, mcp_workflow):
    async def workflow(tool):
        def bar(height):
            return tool("mesh.primitive", shape="box", size_mm=[40, 8, height], save_as="beam", feature="bar")

        model = (await bar(6))["models"]["out"]
        common = {"model": model, "material": "material:al6061", "size_mm": 3}
        support = {"fixtures": ["bar.side[-x]"]}
        for op, params in [
            ("fe.thermal", {"temps": {"bar.side[-x]": -40, "bar.side[+x]": -5}}),
            ("fe.tet_static", {**support, "loads": [{"at": "bar.side[+x]", "force_n": [0, 0, -12]}]}),
            ("fe.modal", {**support, "n": 3}),
            ("fe.buckling", {**support, "loads": [{"at": "bar.side[+x]", "force_n": [-100, 0, 0]}], "n": 2}),
        ]:
            result = await tool(op, **common, **params)
            saved = ws.result(result["id"])
            original = ws.resolve(model)
            field = read_field(ws, result["id"], model, original.hash, original.kind)
            assert field["operation"] == op
            assert field["nodes"] == saved["data"]["nodes"]
            assert sum(len(f["rows"]) for f in field["fields"]) <= 8192
            with np.load(ws.root / result["files"]["field"], allow_pickle=False) as arrays:
                assert arrays["cells"].shape[1] == 10
                if op == "fe.thermal":
                    assert saved["data"]["heat_flow_w"] == pytest.approx(0.167 * 8 * 6 * 35 / 40)
                elif op == "fe.tet_static":
                    gp = field["fields"][0]
                    assert gp["count"] == len(arrays["cells"]) * 4
                    assert max(r[4] for r in gp["rows"]) == pytest.approx(arrays["von_mises_mpa"].max())
                else:
                    assert len(field["fields"]) == len(arrays["modes"]) == params["n"]
            newer = (await bar(8))["models"]["out"]
            with pytest.raises(ViewerError) as err:
                read_field(ws, result["id"], newer, ws.resolve(newer).hash, original.kind)
            assert err.value.status == 409

    mcp_workflow(workflow)


@pytest.mark.brep
@pytest.mark.skipif(importlib.util.find_spec("netgen") is None, reason="install the tetra extra")
def test_step_volume_and_pressure_through_isolated_mesher(ws, mcp_workflow):
    async def workflow(tool):
        body = await tool("part.primitive", shape="cone", r_mm=10, r2_mm=6, h_mm=30, feature="frustum", save_as="taper")
        result = await tool(
            "fe.tet_static",
            model=body["models"]["out"],
            material="material:steel_generic",
            fixtures=["frustum.bottom"],
            loads=[{"at": "frustum.top", "pressure_mpa": 1}],
            size_mm=4,
        )
        d = ws.result(result["id"])["data"]
        assert d["mesh_method"] == "netgen"
        assert d["mesh_volume_mm3"] == pytest.approx(math.pi * 10 * (100 + 60 + 36), rel=0.01)
        assert d["reaction_force_n"][2] == pytest.approx(math.pi * 36, rel=0.01)
        assert d["max_disp_mm"] > 0 and d["balance_error_ratio"] < 1e-6

    mcp_workflow(workflow)
