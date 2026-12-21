"""An agent can audit a solved cantilever with its saved field and project result alone."""

from __future__ import annotations

import json
import os
import subprocess
import sysconfig
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.integration
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")
BEAM = {
    "model": "fixture:box:x_mm=100,y_mm=10,z_mm=10",
    "voxel_mm": 2.5,
    "material": "material:pla",
    "fixtures": ["box.side[-x]"],
    "loads": [{"at": "box.side[+x]", "force_n": [0, 0, -10]}],
}


def audit(ws, result):
    assert result["ok"] and result["data"]["converged"]
    record = ws.result(result["id"])
    exact = record["data"]
    assert result["files"]["field_samples"] == record["files"]["field_samples"]
    samples = json.loads((ws.root / result["files"]["field_samples"]).read_bytes())
    assert samples["result"] == result["id"] and samples["cadforai_field"] == 1
    table = np.asarray(samples["rows"])
    assert table[:, 4].max() == exact["max_von_mises_mpa"]
    assert table[:, 5].max() == exact["max_disp_mm"]
    path = (ws.root / record["files"]["field"]).resolve()
    assert path.is_relative_to(ws.root.resolve())
    with np.load(path, allow_pickle=False) as archive:
        chosen = table[:, 0].astype(int)
        np.testing.assert_allclose(table[:, 1:4], archive["node_xyz"][chosen], atol=1e-6)
        np.testing.assert_allclose(table[:, 4], archive["von_mises_mpa"][chosen], rtol=1e-6)
        np.testing.assert_allclose(table[:, 5], np.linalg.norm(archive["u_mm"][chosen], axis=1), rtol=1e-6, atol=1e-13)
        ids = archive["boundary_nodes"]
        coords = archive["boundary_xyz_mm"]
        assert len(ids) < len(archive["node_xyz"])
        assert np.all(np.diff(ids) > 0)
        np.testing.assert_allclose(coords, archive["node_xyz"][ids])
        forces = archive["applied_n"]
        reactions = archive["reactions_n"]
        held = archive["fixed_dofs"]
        assert np.count_nonzero(reactions[~held]) == 0
        assert np.count_nonzero(archive["boundary_u_mm"][held]) == 0
        assert exact["strain_energy_nmm"] == pytest.approx(0.5 * np.sum(forces * archive["boundary_u_mm"]), abs=1e-10)
        assert np.linalg.norm((forces + reactions).sum(axis=0)) < 1e-5
        for array, key in [(forces, "applied"), (reactions, "reaction")]:
            vector = np.cross(coords - exact["balance_origin_mm"], array).sum(axis=0)
            np.testing.assert_allclose(vector, exact[key + "_moment_nmm"], atol=1e-9)
            np.testing.assert_allclose(array.sum(axis=0), exact[key + "_force_n"], atol=1e-9)
            table = exact["fixture_reactions" if key == "reaction" else "load_resultants"]
            rows = [dict(zip(table["cols"], row, strict=True)) for row in table["rows"]]
            np.testing.assert_allclose(np.sum([r["moment_nmm"] for r in rows], axis=0), vector, atol=1e-9)
            np.testing.assert_allclose(np.sum([r["force_n"] for r in rows], axis=0), array.sum(axis=0), atol=1e-9)
        assert exact["moment_balance_ratio"] < 1e-6
        assert exact["reaction_balance_ratio"] < 1e-6
        assert exact["elements"] == len(archive["conn"])
    return exact


def test_cantilever_field_cli(ws):
    command = [str(CLI), "fe.voxel_static", "--json", "-", "--detail", "full"]
    out = subprocess.run(
        command, cwd=ws.root, input=json.dumps(BEAM), text=True, capture_output=True, timeout=100, check=True
    )
    data = audit(ws, json.loads(out.stdout))
    assert data["applied_moment_nmm"] == pytest.approx([0, 500, 0], abs=1e-9)
    assert data["reaction_moment_nmm"] == pytest.approx([0, -500, 0], abs=1e-6)
    assert data["strain_energy_nmm"] == pytest.approx(5.67876, rel=1e-4)
    path = "data.fixture_reactions.rows.0.moment_nmm.1"
    subset = subprocess.run(
        [*command[:-2], "--fields", f"{path},reaction_force_n.2"],
        cwd=ws.root,
        input=json.dumps(BEAM),
        text=True,
        capture_output=True,
        timeout=100,
        check=True,
    )
    selected = json.loads(subset.stdout)
    assert selected["data"] == {
        "fixture_reactions": {"rows": {"0": {"moment_nmm": {"1": -500}}}},
        "reaction_force_n": {"2": 10},
    }
    drill = subprocess.run(
        [str(CLI), "show", selected["id"], path], cwd=ws.root, text=True, capture_output=True, timeout=100, check=True
    )
    assert json.loads(json.loads(drill.stdout)["text"]) == data["fixture_reactions"]["rows"][0][6][1]


@pytest.mark.mcp
def test_couple_field_mcp(ws):
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    server = StdioServerParameters(command=str(CLI), args=["serve", "mcp"], cwd=str(ws.root), env=dict(os.environ))

    async def workflow():
        async with stdio_client(server) as streams, ClientSession(*streams) as client:
            await client.initialize()
            spec = await client.call_tool(
                "cad_describe",
                {"op": "fe.voxel_static", "format": "json", "schema": True, "examples": True},
            )
            desc = json.loads(spec.content[0].text)
            assert "files.field_samples" in desc["returns"]["max_von_mises_mpa"]["doc"]
            assert "files.field" in desc["returns"]["max_disp_mm"]["doc"]
            assert "undeformed node" in desc["examples"][0]["note"]
            params = {
                **BEAM,
                "compare_voxel_mm": 5,
                "grid_tolerance_ratio": 0.1,
                "loads": [{"at": "box.top", "force_n": [10, 0, 0]}, {"at": "box.bottom", "force_n": [-10, 0, 0]}],
            }
            reply = await client.call_tool(
                "cad_call", {"op": "fe.voxel_static", "params": params, "detail": "full", "wait_s": 90}
            )
            result = json.loads(reply.content[0].text)
            data = audit(ws, result)
            assert data["applied_force_n"] == pytest.approx([0, 0, 0], abs=1e-10)
            assert data["applied_moment_nmm"] == pytest.approx([0, 100, 0], abs=1e-9)
            assert data["reaction_moment_nmm"] == pytest.approx([0, -100, 0], abs=1e-6)
            assert data.get("stiffness_n_per_mm") is None
            assert data["strain_energy_nmm"] > 0
            assert data["comparison_voxel_mm"] == 5
            assert data["comparison_dofs"] < data["dofs"]
            assert data["grid_within_tolerance"] == (data["max_grid_change_ratio"] <= 0.1)
            for table in ("fixture_reactions", "load_resultants", "grid_comparison"):
                shown = await client.call_tool("cad_show", {"ref": result["id"], "path": "data." + table})
                page = json.loads(shown.content[0].text)
                assert page["page"] == 0 and page["pages"] == 1
                assert json.loads(page["text"]) == data[table]
            component = "data.fixture_reactions.rows.0.6.1"
            shown = await client.call_tool("cad_show", {"ref": result["id"], "path": component})
            assert json.loads(json.loads(shown.content[0].text)["text"]) == data["fixture_reactions"]["rows"][0][6][1]
            named = component.replace(".6.", ".moment_nmm.")
            by_name = await client.call_tool("cad_show", {"ref": result["id"], "path": named})
            assert json.loads(by_name.content[0].text)["text"] == json.loads(shown.content[0].text)["text"]
            selection = await client.call_tool(
                "cad_call",
                {"op": "fe.voxel_static", "params": params, "fields": [named, "applied_moment_nmm.1"], "wait_s": 90},
            )
            assert json.loads(selection.content[0].text)["data"] == {
                "fixture_reactions": {"rows": {"0": {"moment_nmm": {"1": -100}}}},
                "applied_moment_nmm": {"1": 100},
            }
            sources = data["load_resultants"]
            force = sources["cols"].index("force_n")
            assert [r[force] for r in sources["rows"]] == [[10, 0, 0], [-10, 0, 0]]
            point = {**BEAM, "loads": [{"at": "point(450,0,10)", "force_n": [0, 0, -10]}]}
            rejected = await client.call_tool("cad_call", {"op": "fe.voxel_static", "params": point, "wait_s": 90})
            error = json.loads(rejected.content[0].text)
            assert not error["ok"] and error["error"]["code"] == "E_REF_NOT_FOUND"
            assert error["error"]["param"] == "loads"

    anyio.run(workflow)
