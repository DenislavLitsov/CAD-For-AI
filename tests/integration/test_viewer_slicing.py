"""Use the real viewer worker, the selected installed slicer and the engine's toolpath checks."""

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
    finally:
        project.close()
