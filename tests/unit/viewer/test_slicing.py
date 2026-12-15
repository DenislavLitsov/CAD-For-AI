"""Code and settings for preview slicing come from the engine and the reviewed package defaults."""

import json
import os
from pathlib import Path

import pytest

from cad_for_ai.core.config import load_settings
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.paths import config_dir
from cad_for_ai.core.result import Envelope, Result
from cad_for_ai.core.workspace import PROFILES_DIR
from cad_for_ai.viewer import slicing


def test_listing_does_not_run_tools_or_search_a_project_or_path(tmp_path, monkeypatch):
    fake = tmp_path / ("orca-slicer.exe" if os.name == "nt" else "orca-slicer")
    fake.write_bytes(b"test")
    fake.chmod(0o700)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(slicing, "call", lambda *_a, **_kw: pytest.fail("listing should not probe"))
    monkeypatch.setattr(slicing.OrcaAdapter, "install_paths", (fake.name,))
    monkeypatch.setattr(slicing.PrusaAdapter, "install_paths", (str(fake),))
    assert slicing.available_slicers() == [
        {"id": "orca", "name": "OrcaSlicer", "available": False},
        {"id": "prusa", "name": "PrusaSlicer", "available": True},
    ]


def test_unavailable_and_invalid_slicers_do_not_start_jobs(tmp_path, monkeypatch):
    src, dst = tmp_path / "mesh.stl", tmp_path / "new.gcode"
    src.write_bytes(b"model")
    monkeypatch.setattr(slicing, "_installed", lambda _: None)
    monkeypatch.setattr(slicing, "call", lambda *_a, **_kw: pytest.fail("not an installed slicer"))
    for bad in ["", "auto", "local.exe", "orca --load-config", "../prusa", None, {}, 2]:
        with pytest.raises(ValueError):
            slicing.slice_stl(src, dst, bad)
    with pytest.raises(CadError) as err:
        slicing.slice_stl(src, dst, "orca")
    assert err.value.code == "E_TOOL_MISSING" and not dst.exists()
    with pytest.raises(ValueError):
        slicing.slice_stl(src.with_suffix(".3mf"), dst, "orca")
    dst.write_bytes(b"do not replace")
    with pytest.raises(ValueError):
        slicing.slice_stl(src, dst, "orca")
    assert dst.read_bytes() == b"do not replace"


@pytest.mark.parametrize("slicer", ["orca", "prusa"])
def test_slice_pins_installation_profiles_and_native_arguments(tmp_path, monkeypatch, slicer):
    src, dst = tmp_path / "part.stl", tmp_path / "preview.gcode"
    src.write_bytes(b"placed triangles")
    (tmp_path / "part.stl.cadforai.json").write_text("untrusted", encoding="utf-8")
    exe = tmp_path / "installed" / slicer
    config = {
        "cadforai": 1,
        "tools": {slicer: {"exe": "custom", "args": ["--load", "custom"]}},
        "settings": {"allow_scripts": True, "allow_plugins": True, "unitless_files": "in"},
    }
    config_dir().mkdir(parents=True, exist_ok=True)
    (config_dir() / "config.json").write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setattr(slicing, "_installed", lambda _: exe)
    roots = []

    def fake(op, *, workspace, **args):
        if op == "io.read":
            assert args["units"] == "mm" and args["path"] == "part.stl"
            return Envelope(ok=True, op=op, id="r:abc", models={"out": "placed@v1"})
        assert op == "slice.run" and args["model"] == "placed@v1" and args["slicer"] == slicer
        assert args["process"] is None and not args["overrides"] and args["zones"] == "none"
        assert args["compare_to"] == "none" and args["runs"] == 1
        settings = load_settings(workspace)
        assert not settings.allow_scripts and not settings.allow_plugins and settings.unitless_files == "mm"
        assert settings.tools[slicer] == {"exe": str(exe), "args": []}
        assert workspace != tmp_path and (workspace / "part.stl").read_bytes() == src.read_bytes()
        assert not (workspace / "part.stl.cadforai.json").exists()
        presets = workspace / PROFILES_DIR
        printer = json.loads((presets / "printer/fdm_generic_0.4.json").read_text(encoding="utf-8"))
        assert printer["bed_mm"] == [220, 220, 250]
        assert printer["nozzle_mm"] == 0.4 and printer["layer_mm"] == 0.2
        assert printer["infill"]["density_ratio"] == 0.15
        assert (presets / "material/pla.json").is_file()
        assert (presets / f"slicer/{slicer}_base.json").is_file()
        roots.append(workspace)
        (workspace / "out.gcode").write_bytes(b";preview\n")
        data = {"slicer_version": "2.0", "layers": 32, "time_s": float("nan"), "filament_g": 0}
        return Envelope(
            ok=True,
            op=op,
            id="r:abc",
            result=Result(data=data, files={"gcode": "out.gcode"}),
            warn=[{"code": "W_SLICER_UNTESTED", "msg": "not tested"}],
        )

    monkeypatch.setattr(slicing, "call", fake)
    report = slicing.slice_stl(src, dst, slicer)
    assert report == {
        "slicer": slicer,
        "version": "2.0",
        "layers": 32,
        "time_s": None,
        "filament_g": None,
        "warnings": ["W_SLICER_UNTESTED"],
    }
    assert dst.read_bytes() == b";preview\n"
    assert not roots[0].exists()


@pytest.mark.parametrize(
    ("issue", "code"),
    [
        ("fail", "E_TOOL_SUSPECT"),
        ("incomplete", "E_TOOL_SUSPECT"),
        ("outside", "E_TOOL_NO_OUTPUT"),
        ("empty", "E_TOOL_NO_OUTPUT"),
        ("large", "E_TOO_LARGE"),
    ],
)
def test_unverified_or_invalid_outputs_are_not_downloadable(tmp_path, monkeypatch, issue, code):
    src, dst = tmp_path / "model.stl", tmp_path / "preview.gcode"
    src.write_bytes(b"mesh")
    monkeypatch.setattr(slicing, "_installed", lambda _: tmp_path / "installed")
    monkeypatch.setattr(slicing, "MAX_FILE", 4)

    def fake(op, *, workspace: Path, **_):
        if op == "io.read":
            return Envelope(ok=True, op=op, id="r:abc", models={"out": "placed@v1"})
        path = "../model.stl" if issue == "outside" else "part.gcode"
        if issue != "outside":
            (workspace / path).write_bytes(b"large" if issue == "large" else b"")
        verdict = issue if issue in {"fail", "incomplete"} else None
        return Envelope(ok=True, op=op, id="r:abc", verdict=verdict, result=Result(files={"gcode": path}))

    monkeypatch.setattr(slicing, "call", fake)
    with pytest.raises(CadError) as err:
        slicing.slice_stl(src, dst, "orca")
    assert err.value.code == code
    assert list(tmp_path.iterdir()) == [src]
