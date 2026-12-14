"""The OrcaSlicer adapter (lib/slicers/orca.py) run through the core's run_tool against the fake slicer
(tests/data/slicers/fake_slicer.py): argument list, isolated data dir, presets, project 3MF, collection of recorded
output, exit decoding, the version probe and determinism."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import manifold3d as m3d
import pytest

from cad_for_ai.core.config import load_settings
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import SliceJob, Zone
from cad_for_ai.core.profiles import load_profile
from cad_for_ai.core.tools import run_tool
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.slicers.base import place
from cad_for_ai.lib.slicers.orca import MACHINE_NAME, OrcaAdapter, solid_zone_settings
from cad_for_ai.lib.slicers.project3mf import read_project_3mf

DATA = Path(__file__).resolve().parents[2] / "data" / "slicers"


@pytest.fixture
def ctx(ws: Any, fake_slicer: Callable[..., Path]) -> Iterator[Ctx]:
    c = Ctx(op="slice.run", settings=load_settings(Path(ws.root)))
    yield c
    c.cleanup()


def _adapter(ctx: Ctx, version: str = "2.4.2") -> OrcaAdapter:
    adapter = OrcaAdapter()
    adapter.configure(ctx.settings)
    adapter.tag_version = version
    return adapter


def _job(zones: tuple[Zone, ...] = ()) -> SliceJob:
    bar = MeshModel.from_manifold(m3d.Manifold.cube((40, 10, 6)), feature="bar", roles_by_normal=True)
    placed, _ = place(bar, (110, 110), 0)
    return SliceJob(
        models=(placed,),
        printer=load_profile("printer:fdm_generic_0.4"),
        material=load_profile("material:pla"),
        zones=zones,
    )


def test_argv_is_a_list_with_isolated_datadir(ctx: Ctx, fake_slicer: Callable[..., Path], tmp_path: Path) -> None:
    """argv is an argument list (no shell) with the private data dir inside the run's work dir and
    --orient 0 --arrange 0; it never asks for a 3MF export (whose cover image needs OpenGL) or thumbnails."""
    fake_slicer(record=str(tmp_path / "rec"))
    adapter = _adapter(ctx)
    out, run = run_tool(adapter, _job(), ctx=ctx, timeout_s=60)
    argv = json.loads((tmp_path / "rec" / "argv0.json").read_text(encoding="utf-8"))
    assert argv == [
        "--datadir", "_datadir", "--load-settings", "machine.json;process.json", "--load-filaments",
        "filament.json", "--orient", "0", "--arrange", "0", "--slice", "0", "--outputdir", "out", "project.3mf",
    ]  # fmt: skip
    assert (Path(run.workdir) / "_datadir").is_dir()
    assert not any("thumb" in a.lower() or "export-3mf" in a for a in argv)
    assert out.gcode.name == "plate_1.gcode" and out.stats["version"] == "2.4.2"


def test_presets_and_project(ctx: Ctx, fake_slicer: Callable[..., Path], tmp_path: Path) -> None:
    """The presets are system presets (from "system", no inherits) whose process and filament name the machine in
    compatible_printers (else exit -17), thumbnails empty; the project 3MF has the version tag, the zone as a
    modifier part with its solid settings, and the whole configuration in project_settings.config."""
    fake_slicer(record=str(tmp_path / "rec"))
    zone_mesh = MeshModel.from_manifold(m3d.Manifold.cube((10, 12, 8)).translate((105, 104, -1)), feature="z")
    zone = Zone(mesh=zone_mesh, role="solid", direction_deg=120.0, walls=1, name="neck")
    run_tool(_adapter(ctx), _job((zone,)), ctx=ctx, timeout_s=60)
    rec = tmp_path / "rec"
    machine = json.loads((rec / "run0-machine.json").read_text(encoding="utf-8"))
    process = json.loads((rec / "run0-process.json").read_text(encoding="utf-8"))
    filament = json.loads((rec / "run0-filament.json").read_text(encoding="utf-8"))
    assert machine["from"] == "system" and machine["inherits"] == "" and machine["name"] == MACHINE_NAME
    assert process["compatible_printers"] == [MACHINE_NAME] == filament["compatible_printers"]
    assert machine["thumbnails"] == "" and machine["printable_area"] == ["0x0", "220x0", "220x220", "0x220"]
    info = read_project_3mf(rec / "run0-project.3mf")
    assert info.tags["OrcaSlicer"] == "2.4.2" and not info.thumbnails
    parts = info.objects[0]["parts"]
    assert [p["subtype"] for p in parts] == ["normal_part", "modifier_part"]
    assert parts[1]["settings"] == solid_zone_settings(120.0, 1)
    assert parts[1]["settings"]["solid_infill_direction"] == "120"
    assert info.project_settings["layer_height"] == "0.2"
    assert info.project_settings["printer_settings_id"] == MACHINE_NAME


def test_recorded_output_collected(ctx: Ctx, fake_slicer: Callable[..., Path]) -> None:
    """The recorded OrcaSlicer 2.4.2 slice of the 10 mm cube is collected without a slicer: 50 layers (10 / 0.2),
    361 s (6m 1s), 0.53 cm3 and 222.13 mm of filament, version 2.4.2, its config block parsed."""
    fake_slicer(gcode=str(DATA / "orca242_cube10.gcode"))
    out, _ = run_tool(_adapter(ctx), _job(), ctx=ctx, timeout_s=60)
    s = out.stats
    assert (s["slicer"], s["version"], s["layers"]) == ("OrcaSlicer", "2.4.2", 50)
    assert s["time_s"] == 361 and s["filament_cm3"] == 0.53 and s["filament_mm"] == 222.13
    assert s["config"]["layer_height"] == "0.2" and s["config"]["thumbnails"] == ""
    assert out.project_3mf is not None and out.project_3mf.name == "project.3mf"


def test_minus_24_decoded_in_a_run(ctx: Ctx, fake_slicer: Callable[..., Path]) -> None:
    """A run exiting -24 with OrcaSlicer's recorded log line is E_TOOL_FAILED with fix 'let slice.run write the
    3MF', the meaning from data/quirks/orca-2.4.json and the slicer's own reason."""
    record = json.loads((DATA / "orca242_minus24.json").read_text(encoding="utf-8"))
    fake_slicer(exit=-24, no_output=True, log=record["log"])
    with pytest.raises(CadError) as info:
        run_tool(_adapter(ctx), _job(), ctx=ctx, timeout_s=60)
    err = info.value
    assert err.code == "E_TOOL_FAILED" and err.fix == "let slice.run write the 3MF"
    assert "file version not supported" in err.msg and "2.5.0.0 not supported" in err.msg
    assert err.log


def test_no_output_and_crash(ctx: Ctx, fake_slicer: Callable[..., Path]) -> None:
    """Exit 0 without G-code is E_TOOL_NO_OUTPUT; a crash (0xC0000005) is E_TOOL_FAILED naming the access
    violation on Windows."""
    fake_slicer(no_output=True)
    with pytest.raises(CadError) as info:
        run_tool(_adapter(ctx), _job(), ctx=ctx, timeout_s=60)
    assert info.value.code == "E_TOOL_NO_OUTPUT" and "no G-code" in info.value.msg
    fake_slicer(exit=-1073741819, no_output=True)
    with pytest.raises(CadError) as info:
        run_tool(_adapter(ctx), _job(), ctx=ctx, timeout_s=60)
    assert info.value.code == "E_TOOL_FAILED"
    if sys.platform == "win32":
        assert "access violation" in info.value.msg


def test_other_header_is_suspect(ctx: Ctx, fake_slicer: Callable[..., Path]) -> None:
    """G-code that does not say '; generated by OrcaSlicer' is E_TOOL_SUSPECT (the configured program is not
    OrcaSlicer)."""
    fake_slicer(slicer_name="SomeOtherSlicer")
    with pytest.raises(CadError) as info:
        run_tool(_adapter(ctx), _job(), ctx=ctx, timeout_s=60)
    assert info.value.code == "E_TOOL_SUSPECT"


def test_probe_reads_the_header_once(ctx: Ctx, fake_slicer: Callable[..., Path], tmp_path: Path) -> None:
    """gui_silent: version() never runs the slicer ("unknown" before a probe); probe() slices once (probe.stl) and
    reads "2.4.2" from the recorded header; later probes and version() come from the cache."""
    fake_slicer(record=str(tmp_path / "rec"), probe_gcode=str(DATA / "orca242_cube10.gcode"))
    adapter = _adapter(ctx, version="")
    exe = adapter.find(ctx.settings)
    assert exe is not None
    assert adapter.version(exe) == "unknown" and not (tmp_path / "rec").exists()
    printer, material = load_profile("printer:fdm_generic_0.4"), load_profile("material:pla")
    record = adapter.probe(ctx, exe, printer, material)
    assert record["version"] == "2.4.2" and record["slicer"] == "OrcaSlicer"
    argv = json.loads((tmp_path / "rec" / "argv0.json").read_text(encoding="utf-8"))
    assert argv[-1] == "probe.stl" and "--help" not in argv
    assert adapter.probe(ctx, exe, printer, material)["version"] == "2.4.2"
    assert adapter.version(exe) == "2.4.2"
    assert len(list((tmp_path / "rec").glob("argv*.json"))) == 1


def test_runs_hash_determinism(ctx: Ctx, fake_slicer: Callable[..., Path], tmp_path: Path) -> None:
    """runs >= 2 hashes the normalised G-code: identical runs are deterministic; runs that differ in a G-code line
    are not (W_NONDETERMINISTIC)."""
    fake_slicer()
    _, run = run_tool(_adapter(ctx), _job(), ctx=ctx, timeout_s=60, repeat=2)
    assert run.deterministic is True
    fake_slicer(counter=str(tmp_path / "count.txt"))
    _, run = run_tool(_adapter(ctx), _job(), ctx=ctx, timeout_s=60, repeat=2)
    assert run.deterministic is False
    assert any(w["code"] == "W_NONDETERMINISTIC" for w in ctx.warnings)


def test_tools_args_prefix_and_lookup(ws: Any) -> None:
    """tools.orca.args are placed before the slicer's own arguments; a configured exe that does not exist is not
    found; args that are not a list of strings are E_SCHEMA_INVALID."""
    root = Path(ws.root)
    root.mkdir(parents=True, exist_ok=True)
    conf = {"exe": "cadforai-no-such-slicer", "args": ["run", "org.example.Slicer"]}
    (root / "cadforai.json").write_text(json.dumps({"cadforai": 1, "tools": {"orca": conf}}), encoding="utf-8")
    settings = load_settings(root)
    adapter = OrcaAdapter()
    adapter.configure(settings)
    assert adapter.prefix == ["run", "org.example.Slicer"]
    assert adapter.find(settings) is None
    workdir = root / "w"
    workdir.mkdir()
    assert adapter.argv(_job(), workdir)[:2] == ["run", "org.example.Slicer"]
    bad = type("S", (), {"tools": {"orca": {"args": "run"}}})()
    with pytest.raises(CadError) as info:
        adapter.configure(bad)
    assert info.value.code == "E_SCHEMA_INVALID"


def test_only_the_gcode_counts_for_determinism() -> None:
    """8.12 compares hashes of the normalised G-code: other outputs (the slicer's own log, result.json) hash as
    empty, and the G-code loses its time stamp."""
    adapter = OrcaAdapter()
    assert adapter.normalize("00000.log", b"run at 12:00") == b"" == adapter.normalize("out/result.json", b"{}")
    a = adapter.normalize("out/plate_1.gcode", b"; generated by OrcaSlicer 2.4.2 on 2026-01-01 at 10:00:00\nG1 X1\n")
    b = adapter.normalize("out/plate_1.gcode", b"; generated by OrcaSlicer 2.4.2 on 2026-02-02 at 11:11:11\nG1 X1\n")
    assert a == b == b"; generated by OrcaSlicer 2.4.2\nG1 X1\n"
