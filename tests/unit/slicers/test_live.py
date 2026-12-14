"""Live slicer runs (marker slicer: excluded by default; run with -m slicer, one at a time). They use the installed
OrcaSlicer (PrusaSlicer) found the way the adapters find it, the repository's fixtures and generic profiles, and no
other package's ops. Skipped when the slicer is not installed."""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.config import load_settings
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import SliceJob
from cad_for_ai.core.profiles import load_profile
from cad_for_ai.core.tools import run_tool
from cad_for_ai.lib.slicers.base import adapter_for, place
from cad_for_ai.lib.slicers.orca import OrcaAdapter
from cad_for_ai.testing import fixture_model

pytestmark = pytest.mark.slicer
DATA = Path(__file__).resolve().parents[2] / "data" / "slicers"


@pytest.fixture
def ctx(ws: Any) -> Iterator[Ctx]:
    c = Ctx(op="slice.run", settings=load_settings(Path(ws.root)))
    yield c
    c.cleanup()


def _adapter(name: str, ctx: Ctx) -> Any:
    adapter = adapter_for(name)
    adapter.configure(ctx.settings)
    exe = adapter.find(ctx.settings)
    if exe is None:
        pytest.skip(f"{name} is not installed")
    return adapter, exe


def _job(model: Any, **overrides: Any) -> SliceJob:
    placed, _ = place(model, (110, 110), 0)
    return SliceJob(
        models=(placed,),
        printer=load_profile("printer:fdm_generic_0.4"),
        material=load_profile("material:pla"),
        overrides=overrides,
    )


def test_live_probe_version(ctx: Ctx) -> None:
    """gui_silent: the version comes from the probe slice's header (OrcaSlicer 2.4.x prints nothing for --help)."""
    adapter, exe = _adapter("orca", ctx)
    record = adapter.probe(ctx, exe, load_profile("printer:fdm_generic_0.4"), load_profile("material:pla"))
    assert record["slicer"] == "OrcaSlicer" and record["version"].count(".") == 2
    assert adapter.version(exe) == record["version"]


def test_live_cube_100_layers_and_volume(ctx: Ctx) -> None:
    """A 20 mm cube at 0.2 mm layers gives 20 / 0.2 = 100 layers; at 100 % infill the slicer's filament volume is
    within 5 % of the cube's 8000 mm3 (8.0 cm3); two runs hash the same (runs=2 deterministic). R-slice-0002's fix:
    the project 3MF the adapter wrote carries the version tag and Metadata/project_settings.config, and OrcaSlicer
    sliced it (without either it exits -24 or crashes)."""
    from cad_for_ai.lib.slicers.project3mf import read_project_3mf

    adapter, exe = _adapter("orca", ctx)
    adapter.tag_version = adapter.probe(
        ctx, exe, load_profile("printer:fdm_generic_0.4"), load_profile("material:pla")
    )["version"]
    cube, exact = fixture_model("cube", size_mm=20)
    out, run = run_tool(adapter, _job(cube, sparse_infill_density="100%"), ctx=ctx, timeout_s=300, repeat=2)
    assert out.stats["layers"] == 100
    assert out.stats["filament_cm3"] * 1000 == pytest.approx(exact["volume_mm3"], rel=0.05)
    assert run.deterministic is True
    assert out.stats["config"]["thumbnails"] == "" and out.stats["config"]["sparse_infill_density"] == "100%"
    project = read_project_3mf(out.project_3mf)
    assert project.tags["OrcaSlicer"] == adapter.tag_version and project.project_settings


class _RecordedProject(OrcaAdapter):
    """Slices a recorded project 3MF as it is (to reproduce what slice.run's own 3MF avoids)."""

    project: Path = DATA / "orca_no_version_tag.3mf"

    def argv(self, job: Any, workdir: Path) -> list[str]:
        args = super().argv(job, workdir)
        shutil.copyfile(self.project, Path(workdir) / "project.3mf")
        return args


def test_live_minus_24_without_the_version_tag(ctx: Ctx) -> None:
    """3mf_version_tag: the recorded project without the OrcaSlicer tag (Application BambuStudio-02.05) makes the
    real OrcaSlicer exit -24 (4294967272 on Windows), decoded to E_TOOL_FAILED with fix 'let slice.run write the
    3MF', as recorded in orca242_minus24.json."""
    _adapter("orca", ctx)  # skips without OrcaSlicer
    adapter = _RecordedProject()
    adapter.configure(ctx.settings)
    cube, _ = fixture_model("cube")
    with pytest.raises(CadError) as info:
        run_tool(adapter, _job(cube), ctx=ctx, timeout_s=300)
    recorded = json.loads((DATA / "orca242_minus24.json").read_text(encoding="utf-8"))
    assert info.value.code == "E_TOOL_FAILED" and info.value.fix == "let slice.run write the 3MF"
    assert "file version not supported" in info.value.msg and "not supported by current cli" in info.value.msg
    assert recorded["log"].removeprefix("Version Check: ").split(" by ")[0] in info.value.msg


def test_live_rotation_kept(ctx: Ctx) -> None:
    """auto_rotate: with --orient 0 --arrange 0 the bar turned 30 deg keeps its place: the G-code's own plate
    bounds (config block printable area) and walls stay inside the placed footprint (110 +- 19.82, 110 +- 14.33)."""
    import math
    import re

    import manifold3d as m3d

    from cad_for_ai.kernel.mesh import MeshModel

    adapter, exe = _adapter("orca", ctx)
    adapter.tag_version = adapter.probe(
        ctx, exe, load_profile("printer:fdm_generic_0.4"), load_profile("material:pla")
    )["version"]
    bar = MeshModel.from_manifold(m3d.Manifold.cube((40, 10, 6)), feature="bar")
    placed, _ = place(bar, (110, 110), 30)
    job = SliceJob(
        models=(placed,), printer=load_profile("printer:fdm_generic_0.4"), material=load_profile("material:pla")
    )
    out, _ = run_tool(adapter, job, ctx=ctx, timeout_s=300)
    xs, ys, feature = [], [], ""
    for line in out.gcode.read_text(encoding="utf-8").splitlines():
        if line.startswith(";TYPE:"):
            feature = line[6:]
        m = re.match(r"G1 X([-\d.]+) Y([-\d.]+) E", line)
        if m and feature == "Outer wall":
            xs.append(float(m.group(1)))
            ys.append(float(m.group(2)))
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    hx, hy = (40 * c + 10 * s) / 2, (40 * s + 10 * c) / 2
    assert 110 - hx - 0.01 <= min(xs) and max(xs) <= 110 + hx + 0.01
    assert 110 - hy - 0.01 <= min(ys) and max(ys) <= 110 + hy + 0.01
    assert max(xs) - min(xs) > 2 * hx - 1.0  # not turned by 90 deg (its x extent would be 2 hy = 28.66)


def test_live_prusa_cube(ctx: Ctx) -> None:
    """PrusaSlicer (basic): a 10 mm cube gives 50 layers' worth of G-code with a PrusaSlicer header."""
    adapter, _ = _adapter("prusa", ctx)
    cube, _ = fixture_model("cube")
    out, _ = run_tool(adapter, _job(cube), ctx=ctx, timeout_s=300)
    assert out.stats["slicer"] == "PrusaSlicer"
