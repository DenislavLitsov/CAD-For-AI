"""Cross-check real local slicers, placements, modifiers, exclusions and a deliberately dropped test layer.

The tests never send commands to a printer. Modified toolpaths are evaluated in memory only.
"""

from __future__ import annotations

import csv
import re

import pytest

from cad_for_ai import call
from cad_for_ai.core.config import overlay
from cad_for_ai.core.execute import in_process
from cad_for_ai.viewer.slicing import _installed

pytestmark = [pytest.mark.integration, pytest.mark.slicer]


@pytest.fixture(params=["prusa", "orca"])
def installed(request):
    name = request.param
    executable = _installed(name)
    if not executable:
        pytest.skip(f"No {name} installation")
    with in_process(), overlay({"tools": {name: {"exe": str(executable), "args": []}}}):
        yield name


@pytest.mark.parametrize("nozzle", ["0.4", "0.6"])
def test_solid_zone_reinforces_a_narrow_core(ws, installed, nozzle, neck_volume, sparse_core):
    """Measure 30 layers at 0.2 mm or 20 at 0.3 mm in the same 6 mm tall cylindrical region."""
    tagged = call(
        "model.intent",
        model="fixture:neck",
        kind="solid_zone",
        targets=["neck.wall"],
        params={"direction": [0, 0, 1]},
        id="neck_solid",
        save_as="bottleneck",
    )
    assert tagged.ok
    model = tagged.models["out"]
    overrides = dict(sparse_core)
    if installed == "prusa":
        overrides["solid_infill_below_area"] = overrides.pop("minimum_sparse_infill_area")
    ratios = {}
    volumes = {}
    for zones in ("none", "intents"):
        sliced = call(
            "slice.run",
            model=model,
            slicer=installed,
            printer="printer:fdm_generic_" + nozzle,
            zones=zones,
            compare_to="none",
            overrides=overrides,
        )
        assert sliced.ok, sliced.error
        assert sliced.data["layers"] == (96 if nozzle == "0.4" else 64)
        assert not any(w["code"] == "W_SLICE_SETTINGS_IGNORED" for w in sliced.warn)
        if sliced.data["slicer_version"] == {"prusa": "2.9.8", "orca": "2.4.2"}[installed]:
            assert not any(w["code"] == "W_SLICER_UNTESTED" for w in sliced.warn)
        volumes[zones] = sliced.data["filament_mm3"]
        check = call("gcode.coverage", toolpath=sliced.models["toolpath"], model=model, zones=[neck_volume])
        assert check.ok, check.error
        ratios[zones] = check.data["fill_min_ratio"]
        assert check.data["zones"]["rows"][0][-1] == (30 if nozzle == "0.4" else 20)
    assert 0.4 < ratios["none"] < 0.9
    assert 0.9 <= ratios["intents"] <= 1
    assert volumes["intents"] > volumes["none"]


def _bridge():
    import manifold3d as m

    from cad_for_ai.kernel.mesh import MeshModel

    # 18 mm free span between the two 4 x 8 x 8 pillars under a 26 x 8 x 2 roof.
    pillars = [m.Manifold.cube((4, 8, 8)).translate((x, 0, 0)) for x in (0, 22)]
    roof = m.Manifold.cube((26, 8, 2)).translate((0, 0, 8))
    return MeshModel.from_manifold(m.Manifold.batch_boolean([*pillars, roof], m.OpType.Add), feature="bridge")


def _omit_extrusion(text: str, layer: int) -> str:
    """Remove only XY extrusion from one layer of the slicers' relative-E output."""
    sections = text.split(";LAYER_CHANGE")
    assert re.search(r"^M83\b", sections[0], re.MULTILINE)
    assert not re.search(r"^M82\b", "".join(sections[: layer + 2]), re.MULTILINE)
    changed, count = re.subn(
        r"^(G[123] +(?=[^;\n]*[XY])[^;\n]*?) E\+?(?:\d+(?:\.\d*)?|\.\d+)(?=\s|;|$)",
        r"\1",
        sections[layer + 1],
        flags=re.MULTILINE,
    )
    assert count > 0
    sections[layer + 1] = changed
    return ";LAYER_CHANGE".join(sections)


@pytest.mark.parametrize("nozzle", ["0.4", "0.6"])
def test_bridge_and_missing_material(ws, installed, nozzle):
    """One lost solid layer must fail, even though sparse and bridge layers are excluded."""
    model = _bridge()
    sliced = call(
        "slice.run",
        model=model,
        slicer=installed,
        printer="printer:fdm_generic_" + nozzle,
        compare_to="none",
        at_mm=[90, 70],
    )
    assert sliced.ok, sliced.error
    count, top = (50, 10.0) if nozzle == "0.4" else (33, 9.9)
    assert sliced.data["layers"] == count
    assert sliced.data["objects"]["rows"][0][1:] == pytest.approx([90, 70, 0, 928])
    path = ws.root / sliced.files["gcode"]
    read = call("gcode.read", path=sliced.files["gcode"])
    assert read.ok, read.error
    assert read.data["bounds_min_mm"] == pytest.approx([77, 66, 0], abs=0.1)
    assert read.data["bounds_max_mm"] == pytest.approx([103, 74, top], abs=0.1)
    result = call("gcode.fill", toolpath=read.models["out"], model=model)
    assert result.ok and result.verdict == "pass", (result.error, result.data)
    data = result.data
    assert data["missing_layers"] == 0
    for metric in (
        "layers_total",
        "layers_compared",
        "layers_in_minimum",
        "layers_excluded",
        "missing_layers",
        "min_ratio",
    ):
        assert sliced.data["fill_" + metric] == pytest.approx(data[metric])
    assert sliced.data["fill_layer_reasons"] == data["layer_reasons"]
    assert data["layers_total"] == count == data["layers_compared"] + data["layers_excluded"]
    assert 0 < data["layers_in_minimum"] < data["layers_compared"]
    with (ws.root / result.files["per_layer"]).open(encoding="ascii", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == count
    excluded = [row for row in rows if row["judged"] == "0"]
    assert len(excluded) == data["layers_excluded"]
    for feature in ["bridge", "sparse_infill"]:
        assert any(feature in row["reason"] for row in excluded)
    usable = [row for row in rows if row["judged"] == "1" and not row["reason"]]
    assert len(usable) == data["layers_in_minimum"]
    target = usable[len(usable) // 2]
    damaged = _omit_extrusion(path.read_text(encoding="utf-8"), int(target["layer"]))
    parsed = call("gcode.read", content=damaged)
    assert parsed.ok, parsed.error
    lost = call("gcode.fill", toolpath=parsed.models["out"], model=model)
    assert lost.ok and lost.verdict == "fail", (lost.error, lost.data)
    assert lost.data["missing_layers"] == 1
    assert lost.data["min_ratio"] == 0
    assert any(
        z == pytest.approx(float(target["z_mm"])) and deposited == 0 and not reason
        for z, deposited, _, _, reason in lost.data["low_layers"]["rows"]
    )
