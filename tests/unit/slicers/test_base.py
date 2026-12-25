"""Shared adapter helpers (lib/slicers/base.py): placement on the plate, durations, the G-code's own statistics,
index keys, the comparison summary, layer settings, the settings check and zone ownership."""

from __future__ import annotations

import math
from pathlib import Path

import manifold3d as m3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import SliceJob, Zone
from cad_for_ai.core.profiles import load_profile
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.lib.slicers.base import (
    adapter_for,
    compare_summary,
    gcode_stats,
    model_key,
    parse_duration,
    place,
    placement_matrix,
    require_fdm,
    settings_differences,
    slice_key,
)

DATA = Path(__file__).resolve().parents[2] / "data" / "slicers"


def _job(process: str | None = None, overrides: dict | None = None) -> SliceJob:
    return SliceJob(
        models=(),
        printer=load_profile("printer:fdm_generic_0.4"),
        material=load_profile("material:pla"),
        process=load_profile(process) if process else None,
        overrides=overrides or {},
    )


def test_placement_matrix_closed_form() -> None:
    """A 40 x 10 x 6 bar at x 0..40, y 0..10, z 2..8 turned 90 deg and its turned footprint centred on (110, 110):
    turned about the origin the bar spans x -10..0, y 0..40 (centre (-5, 20)), so the move is (115, 90, -2) and the
    corner (0, 0, 2) lands at (115, 90, 0); the placed bounds are x 105..115, y 90..130, z 0..6. Turned 30 deg the
    footprint is 40 cos 30 + 10 sin 30 by 40 sin 30 + 10 cos 30, centred on (110, 110)."""
    corners = np.array([[x, y, z] for x in (0, 40) for y in (0, 10) for z in (2, 8)], dtype=float)
    m = placement_matrix(corners, (110, 110), 90)
    assert m @ np.array([0, 0, 2, 1.0]) == pytest.approx([115, 90, 0, 1])
    bar = MeshModel.from_manifold(m3d.Manifold.cube((40, 10, 6)).translate((0, 0, 2)), feature="bar")
    placed, _ = place(bar, (110, 110), 90)
    (x0, y0, z0), (x1, y1, z1) = placed.bbox()
    assert (x0, y0, z0, x1, y1, z1) == pytest.approx((105, 90, 0, 115, 130, 6), abs=1e-9)
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    placed30, _ = place(bar, (110, 110), 30)
    (a0, b0, _), (a1, b1, _) = placed30.bbox()
    assert a1 - a0 == pytest.approx(40 * c + 10 * s) and b1 - b0 == pytest.approx(40 * s + 10 * c)
    assert ((a0 + a1) / 2, (b0 + b1) / 2) == pytest.approx((110, 110), abs=1e-9)


def test_turned_footprint_is_centred() -> None:
    """An L (legs 20 mm, 4 mm thick, 5 mm tall) turned 45 deg: its vertices (x, y) go to ((x - y)/sqrt 2,
    (x + y)/sqrt 2), so the turned footprint spans x -20/sqrt 2 .. 20/sqrt 2 and y 0 .. 24/sqrt 2. Its centre lands
    on at (110, 110): bounds 110 +- 14.142 by 110 +- 8.485 (turning about the unturned box centre (10, 10) would
    put the footprint centre at y = 110 - 8/sqrt 2 = 104.343)."""
    pts = [(0, 0), (20, 0), (20, 4), (4, 4), (4, 20), (0, 20)]
    ell = MeshModel.from_manifold(m3d.Manifold.extrude(m3d.CrossSection([pts]), 5), feature="ell")
    placed, _ = place(ell, (110, 110), 45)
    (x0, y0, z0), (x1, y1, _) = placed.bbox()
    half_x, half_y = 20 / math.sqrt(2), 12 / math.sqrt(2)
    assert (x0, x1, y0, y1, z0) == pytest.approx((110 - half_x, 110 + half_x, 110 - half_y, 110 + half_y, 0), abs=1e-9)


def test_parse_duration() -> None:
    """Slicer times: 31m 40s = 1900 s, 1d 2h 3m 4s = 93784 s, 2s; nonsense gives None."""
    assert parse_duration("31m 40s") == 1900 and parse_duration("2s") == 2
    assert parse_duration("1d 2h 3m 4s") == 86400 + 7200 + 180 + 4
    assert parse_duration("soon") is None and parse_duration("") is None


def test_gcode_stats_of_recorded_comb() -> None:
    """The recorded comb slice states 30 layers (6 mm / 0.2), 598 s (9m 58s), 0.92 cm3 and 380.56 mm of filament;
    its config block holds the settings slice.run passed (layer_height 0.2, skirt_loops 0, empty thumbnails)."""
    s = gcode_stats(DATA / "orca242_comb.gcode")
    assert (s["slicer"], s["version"], s["layers"], s["time_s"]) == ("OrcaSlicer", "2.4.2", 30, 598)
    assert s["filament_cm3"] == 0.92 and s["filament_mm"] == 380.56
    assert s["config"]["layer_height"] == "0.2" and s["config"]["skirt_loops"] == "0"
    assert s["config"]["thumbnails"] == "" and s["config"]["printable_area"] == "0x0,220x0,220x220,0x220"


def test_index_keys() -> None:
    """Index names drop versions (@v3, @<hash8>) and selectors but keep fixture refs and file paths (a path may hold
    '@'); a result ref is keyed by the workspace name of the model it holds; the key joins model, printer, material
    and slicer."""
    assert model_key("bracket@v3") == "bracket" and model_key("bracket::hole.wall") == "bracket"
    assert model_key("bracket@1a2b3c4d") == "bracket"
    assert model_key("fixture:cube:size_mm=20") == "fixture:cube:size_mm=20"
    assert model_key("user@host/part.stl") == "user@host/part.stl"
    assert model_key("r:91ab03c4.models.out") == "r:91ab03c4.models.out"
    assert model_key("r:91ab03c4.models.out", lambda ref: "bracket@v3") == "bracket"
    cube = MeshModel.from_manifold(m3d.Manifold.cube((1, 1, 1)), feature="c")
    assert model_key(cube) == f"model:{cube.version_hash()[:8]}"
    assert slice_key(["a@v1", "b"], "printer:p", "material:m", "orca") == "a+b|printer:p|material:m|orca"


def test_compare_summary() -> None:
    """Section 8.12's example: travel +50.2 m and 14 seams moved; lost solid fill and the time change join it; changes
    that round to zero (-0.04 m is 0.0 at one decimal) and non-finite values are left out. Missing, new and changed
    layers (compared by height, but not judged) come first."""
    assert compare_summary({"travel_delta_m": 50.2, "seams_moved": 14}) == "vs last: travel +50.2 m, 14 seams moved"
    text = compare_summary({"travel_delta_m": -1.0, "solid_fill_short_layers": 2, "time_delta_pct": 2.73})
    assert text == "vs last: travel -1 m, 2 layers short of plastic, time +2.7 %"
    assert compare_summary({}) == "vs last: no change"
    assert compare_summary({"travel_delta_m": -0.04, "seams_moved": 0, "time_delta_pct": 0.01}) == "vs last: no change"
    assert compare_summary({"travel_delta_m": float("nan")}) == "vs last: no change"
    layers = {"layers_compared": 50, "layers_judged": 45, "layers_added": 10, "layers_missing": 0}
    assert compare_summary({**layers, "travel_delta_m": 0.7}) == (
        "vs last: 10 layers added, 5 layers changed, travel +0.7 m"
    )
    layers = {"layers_compared": 60, "layers_judged": 60, "layers_added": 0, "layers_missing": 3}
    assert compare_summary(layers) == "vs last: 3 layers missing"
    assert compare_summary({"solid_fill_short_layers": 1}) == "vs last: 1 layer short of plastic"
    assert compare_summary({"settings_changed": []}) == "vs last: no change"
    assert compare_summary({"settings_changed": ["wall_loops"]}) == "vs last: wall_loops changed"
    names = ["wall_loops", "line_width", "infill_direction"]
    assert compare_summary({"settings_changed": names, "seams_moved": 3}) == (
        "vs last: wall_loops and 2 more changed, 3 seams moved"
    )


def test_layer_settings_and_adapter_lookup() -> None:
    """Layer settings come from the effective configuration (orca_fine: 0.12 mm layers over a 0.2 mm first layer, 6
    top and 5 bottom shells; the generic printer's 0.45 mm inner and 0.42 mm outer walls and 0.15 mm elephant-foot
    compensation); an unknown slicer name is E_PARAM_RANGE."""
    orca = adapter_for("orca")
    job = _job("slicer:orca_fine")
    layer = orca.layer_settings(orca.config(job), job.printer)
    assert layer == {
        "first_mm": 0.2,
        "layer_mm": 0.12,
        "width_mm": 0.45,
        "outer_mm": 0.42,
        "foot_mm": 0.15,
        "top": 6,
        "bottom": 5,
    }
    with pytest.raises(CadError) as info:
        adapter_for("cura")
    assert info.value.code == "E_PARAM_RANGE"


def test_percent_widths_are_resolved() -> None:
    """Percentages are read as each slicer reads them: OrcaSlicer line widths over the nozzle diameter (110 % of 0.4
    = 0.44 mm, 105 % = 0.42 mm); PrusaSlicer extrusion widths and the first layer height over the layer height
    (225 % of 0.2 = 0.45 mm, 75 % of 0.2 = 0.15 mm); an automatic width (0) falls back to the printer profile's."""
    orca = adapter_for("orca")
    job = _job(overrides={"inner_wall_line_width": "110%", "outer_wall_line_width": "105%"})
    layer = orca.layer_settings(orca.config(job), job.printer)
    assert layer["width_mm"] == pytest.approx(0.44) and layer["outer_mm"] == pytest.approx(0.42)
    prusa = adapter_for("prusa")
    job = _job(overrides={"first_layer_height": "75%", "perimeter_extrusion_width": "225%"})
    layer = prusa.layer_settings(prusa.config(job), job.printer)
    assert layer["first_mm"] == pytest.approx(0.15) and layer["width_mm"] == pytest.approx(0.45)
    job = _job(overrides={"external_perimeter_extrusion_width": 0, "extrusion_width": 0})
    assert prusa.layer_settings(prusa.config(job), job.printer)["outer_mm"] == 0.42


def test_settings_differences() -> None:
    """The settings check: a key the slicer's config block lacks is missing; a value it reads otherwise differs
    (0.4 passed for a percent key reads 0.4%); numbers compare as numbers (0.20 is 0.2) and G-code texts with
    their new lines written as \\n."""
    cfg = adapter_for("orca").config(_job(overrides={"sparse_infill_density": 0.4, "wall_count": 3}))
    dump = {key: (",".join(v) if isinstance(v, list) else str(v)).replace("\n", "\\n") for key, v in cfg.flat().items()}
    dump.pop("wall_count")
    dump["sparse_infill_density"] = "0.4%"
    dump["layer_height"] = "0.20"
    missing, differing = settings_differences(cfg, dump)
    assert missing == ["wall_count"]
    assert differing == [("sparse_infill_density", "0.4", "0.4%")]


def test_fdm_profiles_only() -> None:
    """A resin printer or a metal is not something a slicer prints: E_PARAM_RANGE on param printer / material with
    the default FDM profile as the retry."""
    pla, fdm = load_profile("material:pla"), load_profile("printer:fdm_generic_0.4")
    require_fdm("printer:fdm_generic_0.4", fdm, "material:pla", pla)
    with pytest.raises(CadError) as info:
        require_fdm("printer:sla_generic_msla", load_profile("printer:sla_generic_msla"), "material:pla", pla)
    assert info.value.param == "printer" and info.value.retry == {"printer": "printer:fdm_generic_0.4"}
    with pytest.raises(CadError) as info:
        require_fdm("printer:fdm_generic_0.4", fdm, "material:al6061", load_profile("material:al6061"))
    assert info.value.code == "E_PARAM_RANGE" and info.value.param == "material"


def test_zone_goes_to_the_object_holding_it() -> None:
    """With two placed models, a zone whose centre lies in the second footprint becomes a part of the second
    object; one outside both goes to the nearest."""
    a = MeshModel.from_manifold(m3d.Manifold.cube((10, 10, 10)).translate((50, 50, 0)), feature="a")
    b = MeshModel.from_manifold(m3d.Manifold.cube((10, 10, 10)).translate((150, 50, 0)), feature="b")
    inside = MeshModel.from_manifold(m3d.Manifold.cube((2, 2, 2)).translate((154, 54, 0)), feature="z")
    near = MeshModel.from_manifold(m3d.Manifold.cube((2, 2, 2)).translate((70, 54, 0)), feature="z")
    job = SliceJob(
        models=(a, b),
        printer=load_profile("printer:fdm_generic_0.4"),
        material=load_profile("material:pla"),
        zones=(Zone(mesh=inside, name="in_b"), Zone(mesh=near, name="near_a")),
    )
    objects = adapter_for("orca").objects(job)
    assert [[p.name for p in o.parts] for o in objects] == [["a", "near_a"], ["b", "in_b"]]
