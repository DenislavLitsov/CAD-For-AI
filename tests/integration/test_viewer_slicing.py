"""Use the real viewer worker, the selected installed slicer and the engine's toolpath checks."""

import hashlib
import json

import pytest

from cad_for_ai.lib.slicers.base import gcode_stats
from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer.project import Project
from cad_for_ai.viewer.slicing import available_slicers

pytestmark = [pytest.mark.integration, pytest.mark.slicer]


@pytest.mark.parametrize("slicer", ["orca", "prusa"])
def test_installed_slicer_receives_only_generated_geometry(ws, slicer):
    if not any(row["id"] == slicer and row["available"] for row in available_slicers()):
        pytest.skip(f"{slicer} is not installed in a standard location")
    model, _ = fixture_model("cube", size_mm=10)
    saved = ws.save(model, "cube", op="test", result=None)
    # An untrusted project cannot select the program, add args or change the reviewed layer height.
    config = {"cadforai": 1, "tools": {slicer: {"exe": "does-not-exist", "args": ["--invalid"]}}}
    (ws.root / "cadforai.json").write_text(json.dumps(config), encoding="utf-8")
    printer = ws.root / "cadforai_profiles/printer/fdm_generic_0.4.json"
    printer.parent.mkdir(parents=True)
    printer.write_text("invalid printer profile", encoding="utf-8")
    project = Project(ws.root)
    try:
        request = {"model": "cube", "v": 1, "expected": saved.hash, "slicer": slicer}
        with project.download("slice", request) as (path, report):
            assert path.suffix == ".gcode" and path.is_file()
            assert report["slicer"] == slicer and report["layers"] == 50
            assert "W_UNITS_ASSUMED" not in report["warnings"]
            assert report["filament_g"] > 0
            assert report["time_s"] is None or report["time_s"] > 0
            trace = gcode_stats(path)
            assert report["version"] == trace["version"]
            effective = trace["config"]
            assert effective["filament_type"] == "PLA"
            assert float(effective["layer_height"]) == 0.2
            assert float(effective["nozzle_diameter"]) == 0.4
            density = "sparse_infill_density" if slicer == "orca" else "fill_density"
            assert effective[density] == "15%"
            bed = "printable_area" if slicer == "orca" else "bed_shape"
            assert effective[bed] == "0x0,220x0,220x220,0x220"
            height = "printable_height" if slicer == "orca" else "max_print_height"
            assert float(effective[height]) == 250
            json.dumps(report, allow_nan=False)
        assert not path.exists()
        assert ws.resolve("cube").hash == saved.hash
        assert list(ws.names()) == ["cube"]
        assert not list(ws.root.rglob("*.gcode"))
        token = report["review"]
        preview = project.reviews.summary(token)
        assert preview["saved"] is None
        assert len(preview["layers"]) == 50
        assert preview["fill"]["compared"] > 0 and preview["fill"]["missing"] == 0
        assert preview["fill"]["verdict"] == "pass"
        assert 0 < sum(bool(row.get("judged")) for row in preview["layers"]) < 50
        for i in (0, 24, 49):
            assert len(project.reviews.layer(token, i)) == preview["layers"][i]["moves"] * 24
        folder = ws.root / project.reviews.save(project, token)["folder"]
        manifest = json.loads((folder / "report.json").read_text("utf8"))
        assert manifest["source"] == {"model": "cube", "v": 1, "expected": saved.hash}
        assert manifest["output"]["config_hash"] == report["config_hash"]
        for file in ("source.stl", "preview.gcode", "layers.csv"):
            assert hashlib.sha256((folder / file).read_bytes()).hexdigest() == manifest["sha256"][file]
        assert project.reviews.save(project, token) == {"folder": folder.name}
        assert project.reviews.summary(token)["saved"] == folder.name
    finally:
        project.close()


@pytest.mark.parametrize("slicer", ["orca", "prusa"])
def test_selected_viewer_settings_reach_the_gcode(ws, slicer):
    if not any(row["id"] == slicer and row["available"] for row in available_slicers()):
        pytest.skip(f"{slicer} is not installed in a standard location")
    model, _ = fixture_model("cube", size_mm=10)
    saved = ws.save(model, "cube", op="test", result=None)
    profile = {
        "printer": "fdm_generic_0.6",
        "material": "petg",
        "process": "strong",
        "infill_pct": 33,
        "walls": 3,
        "supports": True,
        "brim_mm": 3,
        "top_layers": 5,
        "bottom_layers": 4,
    }
    project = Project(ws.root)
    try:
        request = {"model": "cube", "v": 1, "expected": saved.hash, "slicer": slicer, "profile": profile}
        with project.download("slice", request) as (path, report):
            cfg = gcode_stats(path)["config"]
            orca = slicer == "orca"
            assert report["layers"] == 33 and report["config_hash"]
            assert "W_SLICE_SETTINGS_IGNORED" not in report["warnings"]
            assert report["profile"] == {**profile, "layer_mm": 0.3, "pattern": "gyroid"}
            assert float(cfg["nozzle_diameter"]) == 0.6 and cfg["filament_type"] == "PETG"
            assert float(cfg["layer_height"]) == 0.3
            assert float(cfg["nozzle_temperature" if orca else "temperature"]) == 240
            assert float(cfg["hot_plate_temp" if orca else "bed_temperature"]) == 80
            assert cfg["brim_type"] == "outer_only" and float(cfg["brim_width"]) == 3
            assert cfg["sparse_infill_density" if orca else "fill_density"] == "33%"
            assert cfg["sparse_infill_pattern" if orca else "fill_pattern"] == "gyroid"
            assert int(cfg["enable_support" if orca else "support_material"]) == 1
            assert int(cfg["wall_loops" if orca else "perimeters"]) == 3
            assert int(cfg["top_shell_layers" if orca else "top_solid_layers"]) == 5
            assert int(cfg["bottom_shell_layers" if orca else "bottom_solid_layers"]) == 4
        assert not path.exists()
    finally:
        project.close()
