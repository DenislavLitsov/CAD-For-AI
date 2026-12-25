"""Code and settings for preview slicing come from the engine and the reviewed package defaults."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from cad_for_ai.core.config import load_settings
from cad_for_ai.core.errors import CadError, ErrorInfo
from cad_for_ai.core.paths import config_dir
from cad_for_ai.core.result import Envelope, Finding, Result
from cad_for_ai.core.workspace import PROFILES_DIR
from cad_for_ai.viewer import slicing
from cad_for_ai.viewer.print_profiles import native_settings


@pytest.fixture(autouse=True)
def _standard_installations(monkeypatch):
    for key in (*slicing.SLICER_ENV.values(), *slicing.SLICER_DIGEST.values()):
        monkeypatch.delenv(key, raising=False)


@pytest.mark.parametrize("slicer", ["orca", "prusa"])
def test_reviewed_executable_must_still_match_when_probed_or_used(tmp_path, monkeypatch, slicer):
    name = "orca-slicer" if slicer == "orca" else "prusa-slicer-console"
    exe = tmp_path.resolve() / (name + (".exe" if os.name == "nt" else ""))
    exe.write_bytes(b"fixture")
    exe.chmod(0o700)
    key = slicing.SLICER_ENV[slicer]
    required = slicing.SLICER_DIGEST[slicer]
    monkeypatch.setenv(key, str(exe))
    with pytest.raises(CadError, match="verified local slicer"):
        slicing.probe_portable(slicer)
    for invalid in ("", "incorrect", "0" * 64):
        monkeypatch.setenv(required, invalid)
        assert slicing._installed(slicer) is None
    expected = hashlib.sha256(exe.read_bytes()).hexdigest()
    monkeypatch.setenv(required, expected)
    assert slicing._installed(slicer) == exe

    def fake(op, workspace, cache, **kw):
        assert op == "slice.detect" and not cache and kw == {"slicer": slicer}
        assert workspace != tmp_path and (workspace / PROFILES_DIR / "printer/fdm_generic_0.4.json").is_file()
        return Envelope(
            ok=True, op=op, id="r:abc", result=Result(data={"slicers": {"rows": [[slicer, str(exe), "2.4.2", []]]}})
        )

    monkeypatch.setattr(slicing, "call", fake)
    assert slicing.probe_portable(slicer) == {"ok": True, "version": "2.4.2", "slicer": slicer, "warnings": []}

    def changed(*args, **kwargs):
        result = fake(*args, **kwargs)
        exe.write_bytes(b"changed")
        return result

    monkeypatch.setattr(slicing, "call", changed)
    with pytest.raises(CadError, match="confirm a version"):
        slicing.probe_portable(slicer)
    assert slicing._installed(slicer) is None
    monkeypatch.delenv(key)
    assert slicing._installed(slicer) is None


def test_preview_profiles_are_closed_and_every_combination_works():
    catalog = slicing.slice_profiles()
    assert json.loads(json.dumps(catalog)) == catalog
    assert {p["nozzle_mm"] for p in catalog["printers"]} == {0.4, 0.6}
    assert {m["id"] for m in catalog["materials"]} == {"pla", "petg", "abs", "asa"}
    for engine in ("orca", "prusa"):
        for printer in catalog["printers"]:
            for material in catalog["materials"]:
                for process, defaults in printer["presets"].items():
                    options = {"printer": printer["id"], "material": material["id"], "process": process}
                    settings = slicing.validate_profile(engine, options)
                    assert settings == {**options, **defaults}
                    assert settings["layer_mm"] in printer["layer_heights"]
                    assert bool(native_settings(engine, settings)) == (process != "standard")
    assert slicing.validate_profile("orca", {"infill_pct": 100})["pattern"] == "rectilinear"
    assert slicing.validate_profile("prusa", {"infill_pct": 0})["infill_pct"] == 0


@pytest.mark.parametrize(
    "bad",
    [
        "../profile",
        [],
        {"printer": "fdm_generic_0.4/../../cmd"},
        {"material": "pla.json"},
        {"material": ["pla"]},
        {"process": "orca_base"},
        {"process": {"id": "strong"}},
        {"process": "../custom"},
        {"infill_pct": "20%"},
        {"infill_pct": 100, "pattern": "cubic"},
        {"infill_pct": -1},
        {"infill_pct": 101},
        {"walls": True},
        {"walls": 0},
        {"walls": 2.5},
        {"top_layers": 21},
        {"bottom_layers": -1},
        {"supports": "True"},
        {"brim_mm": 16},
        {"brim_mm": 0.5},
        {"layer_mm": "0.2"},
        {"layer_mm": float("inf")},
        {"layer_mm": float("nan")},
        {"layer_mm": 0.4},
        {"printer": "fdm_generic_0.6", "layer_mm": 0.12},
        {"pattern": "grid\npost_process = x"},
        {"post_process": "abc"},
        {"start_gcode": "hi"},
        {"overrides": {}},
        {"args": ["--load"]},
    ],
)
def test_invalid_profile_cannot_change_commands_or_reach_a_slicer(tmp_path, monkeypatch, bad):
    monkeypatch.setattr(slicing, "_installed", lambda _: pytest.fail("unvalidated options reached discovery"))
    with pytest.raises(ValueError):
        slicing.slice_stl(tmp_path / "mesh.stl", tmp_path / "job.gcode", "orca", bad)


@pytest.mark.parametrize("slicer", ["orca", "prusa"])
def test_require_reviewed_native_values_and_no_custom_content(tmp_path, monkeypatch, slicer):
    src, dst = tmp_path / "mesh.stl", tmp_path / "job.gcode"
    src.write_bytes(b"preview")
    monkeypatch.setattr(slicing, "_installed", lambda _: tmp_path / "tool")
    settings = {
        "printer": "fdm_generic_0.6",
        "process": "strong",
        "material": "petg",
        "infill_pct": 33,
        "walls": 3,
        "top_layers": 5,
        "bottom_layers": 4,
        "supports": True,
        "brim_mm": 3,
        "layer_mm": 0.36,
    }

    def fake(op, *, workspace, **args):
        if op == "io.read":
            return Envelope(ok=True, op=op, id="r:abc", models={"out": "part@v1"})
        assert op == "slice.run"
        assert args["printer"] == "printer:fdm_generic_0.6" and args["material"] == "material:petg"
        presets = workspace / PROFILES_DIR
        assert (presets / "printer/fdm_generic_0.6.json").is_file()
        assert (presets / "printer/fdm_generic_0.4.json").is_file()
        assert (presets / "material/petg.json").is_file()
        orca = slicer == "orca"
        assert args["overrides"] == {
            "layer_height": 0.36,
            ("wall_loops" if orca else "perimeters"): 3,
            ("top_shell_layers" if orca else "top_solid_layers"): 5,
            ("bottom_shell_layers" if orca else "bottom_solid_layers"): 4,
            ("sparse_infill_density" if orca else "fill_density"): "33%",
            ("sparse_infill_pattern" if orca else "fill_pattern"): "gyroid",
            ("enable_support" if orca else "support_material"): 1,
            "brim_type": "outer_only",
            "brim_width": 3,
        }
        (workspace / "out.gcode").write_bytes(b"preview")
        return Envelope(
            ok=True, op=op, id="r:abc", result=Result(files={"gcode": "out.gcode"}, data={"config_hash": "verified"})
        )

    monkeypatch.setattr(slicing, "call", fake)
    report = slicing.slice_stl(src, dst, slicer, settings)
    assert report["profile"] == {**settings, "pattern": "gyroid"} and report["config_hash"] == "verified"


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


@pytest.mark.parametrize("slicer", ["orca", "prusa"])
def test_portable_installs_are_explicit_local_paths_only(tmp_path, monkeypatch, slicer):
    folder = tmp_path.resolve() / "Portable apps"
    folder.mkdir()
    name = "orca-slicer" if slicer == "orca" else "prusa-slicer-console"
    exe = folder / (name + ".exe" if os.name == "nt" else name)
    exe.write_bytes(b"test file only")
    exe.chmod(0o700)
    other = tmp_path / "unrelated.exe"
    other.write_bytes(b"not the requested tool")
    other.chmod(0o700)
    adapter = slicing.OrcaAdapter if slicer == "orca" else slicing.PrusaAdapter
    monkeypatch.setattr(adapter, "install_paths", (str(other),))
    monkeypatch.chdir(folder)
    monkeypatch.setenv("PATH", str(folder))
    key = slicing.SLICER_ENV[slicer]
    monkeypatch.setenv(key, str(exe))
    assert slicing._installed(slicer) == exe
    listing = next(row for row in slicing.available_slicers() if row["id"] == slicer)
    assert listing == {"id": slicer, "name": "OrcaSlicer" if slicer == "orca" else "PrusaSlicer", "available": True}
    for invalid in (
        "",
        exe.name,
        str(other),
        str(folder / ".." / folder.name / exe.name),
        str(folder / "missing" / exe.name),
        str(exe) + " --load profile",
        str(folder / "%APPDATA%" / exe.name),
        str(folder / "$HOME" / exe.name),
        "https://example.invalid/" + exe.name,
        "//network.invalid/downloads/" + exe.name,
        "\n" + str(exe),
    ):
        monkeypatch.setenv(key, invalid)
        assert slicing._installed(slicer) is None
    src = tmp_path / "model.stl"
    src.write_bytes(b"model")
    with pytest.raises(CadError) as err:
        slicing.slice_stl(src, tmp_path / "output.gcode", slicer)
    assert err.value.code == "E_TOOL_MISSING" and key in err.value.fix
    assert str(exe) not in err.value.msg
    monkeypatch.delenv(key)
    assert slicing._installed(slicer) == other


def test_reject_remote_drive_or_non_executable_and_links(tmp_path, monkeypatch):
    path = tmp_path.resolve() / ("orca-slicer.exe" if os.name == "nt" else "orca-slicer")
    monkeypatch.setenv(slicing.SLICER_ENV["orca"], str(path))
    path.touch(mode=0o600)
    if os.name == "nt":
        import ctypes

        with monkeypatch.context() as patch:
            patch.setattr(ctypes.windll.kernel32, "GetDriveTypeW", lambda _: 4)
            assert slicing._installed("orca") is None
        # Windows symlink creation can require admin rights. Exercise the
        # same check without requesting privileges or accessing a remote drive.
        monkeypatch.setattr(Path, "is_symlink", lambda p: p == path)
    else:
        assert slicing._installed("orca") is None
        binary = path.rename(tmp_path / "other")
        binary.chmod(0o700)
        path.symlink_to(binary)
    assert slicing._installed("orca") is None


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
            verdict="warn",
            findings=[Finding("GCODE_LOW_FILL", "warn", size=2.1), Finding("GCODE_LOW_FILL", "warn", size=1.4)],
            warn=[{"code": "W_SLICER_UNTESTED", "msg": "not tested"}],
        )

    monkeypatch.setattr(slicing, "call", fake)
    report = slicing.slice_stl(src, dst, slicer)
    assert report == {
        "slicer": slicer,
        "version": "2.0",
        "profile": slicing.validate_profile(slicer, {}),
        "config_hash": None,
        "layers": 32,
        "time_s": None,
        "filament_g": None,
        "warnings": ["W_SLICER_UNTESTED", "GCODE_LOW_FILL"],
    }
    assert dst.read_bytes() == b";preview\n"
    assert not roots[0].exists()


@pytest.mark.parametrize(
    ("issue", "code"),
    [
        ("fail", "E_TOOL_SUSPECT"),
        ("thin", "E_TOOL_SUSPECT"),
        ("incomplete", "E_TOOL_SUSPECT"),
        ("hollow", "E_SLICE_FILL_GUARD"),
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
        if issue == "hollow":
            error = ErrorInfo(code, "Low fill in G-code .cadforai/out/temporary.gcode")
            return Envelope(ok=False, op=op, id="r:abc", error=error)
        path = "../model.stl" if issue == "outside" else "part.gcode"
        if issue != "outside":
            (workspace / path).write_bytes(b"large" if issue == "large" else b"")
        verdict = {"fail": "fail", "thin": "fail", "incomplete": "incomplete"}.get(issue)
        data = {"unprinted_mm3": 28.08 if issue == "thin" else 0.0}
        hint = "0.3 mm thick, under two 0.42 mm lines: make it 0.84 mm"
        lost = [Finding("SLICE_NOT_PRINTED", "fail", at=(4.12, 5.5, 5.9), size=28.08, hint=hint)]
        return Envelope(
            ok=True,
            op=op,
            id="r:abc",
            verdict=verdict,
            findings=lost if issue == "thin" else [],
            result=Result(data=data, files={"gcode": path}),
        )

    monkeypatch.setattr(slicing, "call", fake)
    with pytest.raises(CadError) as err:
        slicing.slice_stl(src, dst, "orca", {"infill_pct": 0} if issue == "hollow" else {})
    assert err.value.code == code
    if issue == "hollow":
        assert "withheld" in err.value.msg and "temporary.gcode" not in err.value.msg
    if issue == "thin":
        assert "left out 28.1 mm3" in err.value.msg and "withheld" in err.value.msg
        # the preview always slices with the generator of its profile, so only the model can be changed
        assert "x 4.1, y 5.5, z 5.9 mm" in err.value.msg and "make it 0.84 mm" in err.value.msg
        assert "Arachne" not in err.value.msg + err.value.fix
    assert list(tmp_path.iterdir()) == [src]
