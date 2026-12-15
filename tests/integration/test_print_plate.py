"""An agent and a human can review the same saved plate through the normal workspace."""

from __future__ import annotations

import json
import os
import sysconfig
from pathlib import Path

import pytest

from cad_for_ai import call
from cad_for_ai.core.config import overlay
from cad_for_ai.core.execute import in_process
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.kernel.plate import inspect_plate
from cad_for_ai.viewer.slicing import _installed

pytestmark = pytest.mark.integration
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")
POSITIONS = {"left": {"at_mm": [30, 40]}, "right": {"at_mm": [61, 52], "rotate_deg": [0, 0, 90]}}
MODELS = {"left": "fixture:cube", "right": "fixture:box:x_mm=16,y_mm=12,z_mm=6"}


def test_plate_reopens_and_keeps_instances(ws):
    with in_process():
        result = call("print.plate", models=MODELS, placements=POSITIONS, save_as="layout")
        assert result.ok and result.verdict == "pass"
        reference = result.models["out"]
        assert reference == "layout@v1"
        second = call("print.plate", models=MODELS, save_as="layout")
        assert second.ok and second.models["out"] == "layout@v2"
        reopened = Workspace(ws.root).load(reference)
        layout = inspect_plate(reopened)
        assert layout.min_gap_mm == pytest.approx(20)
        assert layout.positions["right"]["at_mm"] == pytest.approx([61, 52])
        assert layout.positions["right"]["size_mm"] == pytest.approx([12, 16, 6])
        for fmt in ("3mf", "stl"):
            write = call("io.write", model=reference, path="plate." + fmt, sidecar=False)
            assert write.ok and write.data["tris"] == 24
            read = call("io.read", path=write.files["out"], units="mm", save_as="import_" + fmt)
            assert read.ok and read.data["bodies"] == 2
            assert read.data["kind"] == ("asm" if fmt == "3mf" else "mesh")
            assert read.data["bbox_min_mm"] == pytest.approx([25, 35, 0])
            assert read.data["bbox_max_mm"] == pytest.approx([67, 60, 10])
            assert read.data["volume_mm3"] == pytest.approx(2152)


@pytest.mark.mcp
def test_prepare_and_check_a_plate_over_mcp(ws, tmp_path):
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "USERPROFILE": str(tmp_path),
        "CADFORAI_WORKSPACE": str(ws.root),
        "CADFORAI_DAEMON": "off",
        "CADFORAI_ALLOW_PLUGINS": "0",
        "CADFORAI_ALLOW_SCRIPTS": "0",
    }
    server = StdioServerParameters(command=str(CLI), args=["serve", "mcp"], env=env, cwd=str(ws.root))

    async def workflow():
        async with stdio_client(server) as streams, ClientSession(*streams) as client:
            await client.initialize()
            found = await client.call_tool("cad_find", {"query": "prepare print bed", "limit": 3})
            assert "print.plate(" in found.content[0].text

            async def cad(op, **params):
                reply = await client.call_tool("cad_call", {"op": op, "params": params, "wait_s": 120})
                result = json.loads(reply.content[0].text.splitlines()[-1])
                assert result["ok"], result
                return result

            model = await cad("mesh.primitive", shape="box", size_mm=[22, 18, 8], save_as="foot")
            refs = {"one": model["models"]["out"], "two": model["models"]["out"]}
            manual = {"one": {"at_mm": [40, 60]}, "two": {"at_mm": [61, 60]}}
            conflict = await cad("print.plate", models=refs, placements=manual)
            assert conflict["verdict"] == "fail" and not conflict["data"]["ready"]
            manual["two"]["at_mm"] = [67, 60]
            ready = await cad("print.plate", models=refs, placements=manual, save_as="pair")
            assert ready["verdict"] == "pass" and ready["data"]["min_gap_mm"] == 5
            out = await cad("io.write", model=ready["models"]["out"], path="pair.3mf", sidecar=False)
            opened = await cad("io.read", path=out["files"]["out"])
            assert opened["data"]["bbox_min_mm"] == pytest.approx([29, 51, 0])
            assert opened["data"]["bbox_max_mm"] == pytest.approx([78, 69, 8])

    anyio.run(workflow)


@pytest.mark.slicer
@pytest.mark.parametrize("slicer", ["orca", "prusa"])
def test_gcode_preserves_manual_positions(ws, slicer):
    exe = _installed(slicer)
    if not exe:
        pytest.skip(f"No {slicer} installation")
    with in_process(), overlay({"tools": {slicer: {"exe": str(exe), "args": []}}}):
        plate = call("print.plate", models=MODELS, placements=POSITIONS, save_as="tray")
        assert plate.ok and plate.verdict == "pass"
        ref = plate.models["out"]
        result = call("slice.run", model=ref, slicer=slicer, compare_to="none")
        assert result.ok, result.error
        assert result.data["layers"] == 50
        assert [x[:3] for x in result.data["objects"]["rows"]] == [["left", 30, 40], ["right", 61, 52]]
        read = call("gcode.read", path=result.files["gcode"])
        assert read.data["bounds_min_mm"] == pytest.approx([25, 35, 0], abs=0.1)
        assert read.data["bounds_max_mm"] == pytest.approx([67, 60, 10], abs=0.1)
        for toolpath in [result.models["toolpath"], read.models["out"]]:
            check = call("gcode.fill", toolpath=toolpath, model=ref)
            assert check.ok and check.verdict == "pass", check.error
            assert check.data["layers_compared"] == 7
            assert check.data["min_ratio"] >= 0.95
            assert check.data["low_layers"]["rows"] == []


@pytest.mark.slicer
@pytest.mark.parametrize("slicer", ["orca", "prusa"])
def test_viewer_slices_same_layout_as_agent(ws, slicer):
    from cad_for_ai.viewer.project import Project

    if not _installed(slicer):
        pytest.skip(f"No {slicer} installation")
    with in_process():
        pinned = call("print.plate", models=MODELS, placements=POSITIONS, save_as="tray")
    project = Project(ws.root)
    try:
        target = {"model": "tray", "v": 1, "expected": ws.resolve(pinned.models["out"]).hash}
        opened = project.plate("plate/open", target)
        assert opened["items"]["right"]["rotate_deg"] == pytest.approx([0, 0, 90])
        assert opened["hash"] == target["expected"]
        with project.download("slice", {**target, "slicer": slicer}) as (_, report):
            assert report["plate_parts"] == 2
            assert report["layers"] == 50
        token = report["review"]
        saved = project.reviews.save(project, token)
        filepath = saved["folder"] + "/preview.gcode"
        with in_process():
            read = call("gcode.read", path=filepath)
            assert read.data["bounds_min_mm"] == pytest.approx([25, 35, 0], abs=0.1)
            assert read.data["bounds_max_mm"] == pytest.approx([67, 60, 10], abs=0.1)
            check = call("gcode.fill", toolpath=read.models["out"], model=pinned.models["out"])
            assert check.verdict == "pass"
        assert project.reviews.summary(token)["fill"]["verdict"] == "pass"
    finally:
        project.close()


@pytest.mark.slicer
@pytest.mark.parametrize("slicer", ["orca", "prusa"])
def test_same_named_printer_reaches_the_toolpath_from_agent_and_viewer(ws, slicer):
    from cad_for_ai.lib.slicers.base import gcode_stats
    from cad_for_ai.viewer import printers
    from cad_for_ai.viewer.project import Project

    exe = _installed(slicer)
    if not exe:
        pytest.skip(f"No {slicer} installation")
    preset = printers.save(ws, {"id": "bed_mini", "bed_mm": [180, 170, 165], "nozzle_mm": 0.6})
    project = Project(ws.root)
    try:
        with in_process(), overlay({"tools": {slicer: {"exe": str(exe), "args": []}}}):
            created = call("print.plate", models={"block": "fixture:cube"}, printer="printer:bed_mini", save_as="mini")
            assert created.ok and created.data["bed_mm"] == [180, 170, 165]
            assert created.data["placed"]["rows"][0][1] == [90, 85]
            ref = created.models["out"]
            sliced = call("slice.run", model=ref, printer="printer:bed_mini", slicer=slicer, compare_to="none")
            assert sliced.ok, sliced.error
            opts = {"printer": preset["id"], "printer_hash": preset["printer_hash"]}
            with project.download(
                "slice", {"model": "mini", "v": 1, "expected": ws.resolve(ref).hash, "slicer": slicer, "profile": opts}
            ) as (path, result):
                settings = gcode_stats(path)["config"]
                assert result["layers"] == sliced.data["layers"] == 33
                assert result["config_hash"] == sliced.data["config_hash"]
                assert settings["printable_area" if slicer == "orca" else "bed_shape"] == "0x0,180x0,180x170,0x170"
                assert float(settings["printable_height" if slicer == "orca" else "max_print_height"]) == 165
                assert float(settings["nozzle_diameter"]) == 0.6
                assert result["profile"]["printer_hash"] == preset["printer_hash"]
            mismatch = call("slice.run", model=ref, slicer=slicer)
            assert not mismatch.ok and mismatch.error.code == "E_PARAM_CONFLICT"
    finally:
        project.close()
