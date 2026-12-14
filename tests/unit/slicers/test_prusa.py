"""The PrusaSlicer adapter (lib/slicers/prusa.py, basic): argument list, ini, project 3MF with modifier volumes, and
collection through the fake slicer. Live PrusaSlicer runs are in test_live.py (marker slicer; skipped without it)."""

from __future__ import annotations

import json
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
from cad_for_ai.lib.slicers.base import adapter_for, place
from cad_for_ai.lib.slicers.project3mf import read_project_3mf
from cad_for_ai.lib.slicers.prusa import PrusaAdapter, ini_text


@pytest.fixture
def ctx(ws: Any, fake_slicer: Callable[..., Path]) -> Iterator[Ctx]:
    c = Ctx(op="slice.run", settings=load_settings(Path(ws.root)))
    yield c
    c.cleanup()


def _job() -> SliceJob:
    cube = MeshModel.from_manifold(m3d.Manifold.cube((10, 10, 10)), feature="cube", roles_by_normal=True)
    placed, _ = place(cube, (110, 110), 0)
    zone = MeshModel.from_manifold(m3d.Manifold.cube((4, 4, 12)).translate((108, 108, -1)), feature="z")
    return SliceJob(
        models=(placed,),
        printer=load_profile("printer:fdm_generic_0.4"),
        material=load_profile("material:pla"),
        zones=(Zone(mesh=zone, role="solid", direction_deg=45.0, name="core"),),
    )


def test_argv_ini_and_project(ctx: Ctx, fake_slicer: Callable[..., Path], tmp_path: Path) -> None:
    """prusa-slicer-console gets an argument list with a private datadir, the ini, --dont-arrange and the output
    path; the ini forces thumbnails empty; the 3MF holds the zone as a modifier volume: fill_density 100 % at
    fill_angle 45."""
    fake_slicer(record=str(tmp_path / "rec"), slicer_name="PrusaSlicer", version="2.7.1")
    adapter = PrusaAdapter()
    adapter.configure(ctx.settings)
    adapter.tag_version = "2.7.1"
    out, _ = run_tool(adapter, _job(), ctx=ctx, timeout_s=60)
    argv = json.loads((tmp_path / "rec" / "argv0.json").read_text(encoding="utf-8"))
    assert argv == [
        "--datadir", "_datadir", "--load", "config.ini", "--dont-arrange", "--export-gcode", "--output",
        "out/plate_1.gcode", "project.3mf",
    ]  # fmt: skip
    ini = (tmp_path / "rec" / "run0-config.ini").read_text(encoding="utf-8")
    assert "thumbnails = \n" in ini and "bed_shape = 0x0,220x0,220x220,0x220\n" in ini
    info = read_project_3mf(tmp_path / "rec" / "run0-project.3mf")
    parts = info.objects[0]["parts"]
    assert [p["subtype"] for p in parts] == ["normal_part", "modifier_part"]
    assert parts[1]["settings"] == {"fill_angle": "45", "fill_density": "100%", "fill_pattern": "rectilinear"}
    assert out.stats["slicer"] == "PrusaSlicer" and out.stats["version"] == "2.7.1"


def test_wrong_header_and_failure(ctx: Ctx, fake_slicer: Callable[..., Path]) -> None:
    """OrcaSlicer G-code from the PrusaSlicer adapter is E_TOOL_SUSPECT; exit 1 without output decodes to
    E_TOOL_FAILED with the table's fix."""
    adapter = PrusaAdapter()
    adapter.configure(ctx.settings)
    with pytest.raises(CadError) as info:
        run_tool(adapter, _job(), ctx=ctx, timeout_s=60)
    assert info.value.code == "E_TOOL_SUSPECT"
    fake_slicer(exit=1, no_output=True, slicer_name="PrusaSlicer")
    with pytest.raises(CadError) as info:
        run_tool(adapter, _job(), ctx=ctx, timeout_s=60)
    assert info.value.code == "E_TOOL_FAILED" and "error line" in info.value.fix


def test_ini_text() -> None:
    """The ini has one sorted "key = value" line per key; G-code new lines are written as \\n."""
    cfg = adapter_for("prusa").config(
        SliceJob(models=(), printer=load_profile("printer:fdm_generic_0.4"), material=load_profile("material:pla"))
    )
    text = ini_text(cfg)
    lines = text.splitlines()
    assert lines == sorted(lines)
    start = next(line for line in lines if line.startswith("start_gcode = "))
    assert "\\n" in start and "\n" not in start
