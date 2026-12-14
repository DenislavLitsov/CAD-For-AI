"""The effective slicer configuration (lib/slicers/effective.py and the adapters' layers): inherits chains, a
source per value, the flow product, the plate offset, the config hash and the keys changed from the vendor."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import SliceJob
from cad_for_ai.core.profiles import load_profile
from cad_for_ai.lib.slicers import effective as eff
from cad_for_ai.lib.slicers.base import adapter_for
from cad_for_ai.testing import profile

DATA = Path(__file__).resolve().parents[2] / "data" / "slicers"


def _job(process: str | None = None, overrides: dict | None = None) -> SliceJob:
    return SliceJob(
        models=(),
        printer=load_profile("printer:fdm_generic_0.4"),
        material=load_profile("material:pla"),
        process=load_profile(process) if process else None,
        overrides=overrides or {},
    )


def test_build_sources_and_vendor() -> None:
    """A later layer that changes a value takes its source; one restating it does not; the first layer is the
    vendor preset, and keys it lacks or values it differs on are changed_from_vendor."""
    layers = [
        eff.Layer("slicer:base", {"process": {"layer_height": 0.2, "wall_loops": 2}}),
        eff.Layer("printer:p", {"process": {"layer_height": 0.2, "top_shell_layers": 4}}),
        eff.Layer("overrides", {"": {"wall_loops": 3}}),
    ]
    cfg = eff.build("orca", layers, sections=("process",), is_vector=lambda s, k: False, section_of=lambda k: "process")
    assert cfg.sources == {"layer_height": "slicer:base", "top_shell_layers": "printer:p", "wall_loops": "overrides"}
    assert cfg.flat() == {"layer_height": "0.2", "top_shell_layers": "4", "wall_loops": "3"}
    assert sorted(cfg.changed_from_vendor()) == ["top_shell_layers", "wall_loops"]


def test_native_text() -> None:
    """Numbers become short text (at most 6 decimals), booleans 1/0; non-finite values are rejected."""
    assert eff.native_text(0.2) == "0.2" and eff.native_text(1e-7) == "0" and eff.native_text(True) == "1"
    assert eff.native_text(15) == "15" and eff.native_text("15%") == "15%"
    with pytest.raises(CadError) as info:
        eff.native_text(float("nan"))
    assert info.value.code == "E_PARAM_RANGE"


def test_orca_layers_from_profiles() -> None:
    """printer:fdm_generic_0.4 maps to OrcaSlicer keys: bed 220 x 220 x 250 -> printable_area 0x0,220x0,220x220,0x220
    and printable_height 250; layer 0.2; widths 0.42 / 0.45 / 0.45; 2 walls; 4 + 4 shells with thickness 0 (the
    count rules); 15 % grid. material:pla: density 1.24 as a one-item list, nozzle 210, bed 60 on every plate."""
    cfg = adapter_for("orca").config(_job())
    assert cfg.get("printable_area") == ["0x0", "220x0", "220x220", "0x220"]
    assert cfg.get("printable_height") == "250" and cfg.get("layer_height") == "0.2"
    assert cfg.get("outer_wall_line_width") == "0.42" and cfg.get("inner_wall_line_width") == "0.45"
    assert cfg.get("wall_loops") == "2" and cfg.get("top_shell_thickness") == "0"
    assert cfg.get("sparse_infill_density") == "15%" and cfg.get("sparse_infill_pattern") == "grid"
    assert cfg.get("filament_density") == ["1.24"] and cfg.get("nozzle_temperature") == ["210"]
    assert cfg.get("textured_plate_temp") == ["60"] and cfg.get("filament_type") == ["PLA"]
    assert cfg.sources["printable_area"] == "printer:fdm_generic_0.4"
    assert cfg.sources["filament_density"] == "material:pla"
    assert cfg.sources["skirt_loops"] == "slicer:orca_base"
    assert cfg.get("thumbnails") == "" and cfg.sources["thumbnails"] == "adapter"
    assert cfg.sections["printable_area"] == "machine" and cfg.sections["filament_density"] == "filament"


def test_inherits_chain_sources() -> None:
    """slicer:orca_fine inherits slicer:orca_base: the chain is [orca_base, orca_fine]; its 0.12 mm layers beat the
    printer's 0.2 (later layer) and carry source slicer:orca_fine; keys it inherits unchanged keep orca_base."""
    chain = eff.process_chain(load_profile("slicer:orca_fine"), load_profile)
    assert [p.id for p in chain] == ["orca_base", "orca_fine"]
    cfg = adapter_for("orca").config(_job("slicer:orca_fine"))
    assert cfg.get("layer_height") == "0.12" and cfg.sources["layer_height"] == "slicer:orca_fine"
    assert cfg.sources["seam_position"] == "slicer:orca_base"
    assert cfg.sources["top_shell_layers"] == "slicer:orca_fine"


def test_three_level_chain_with_test_profiles() -> None:
    """A test preset chain c -> b -> orca_base: each key's source is the preset that changed it."""
    with (
        profile(
            "slicer", "t_b", {"slicer": "orca", "inherits": "orca_base", "settings": {"process": {"wall_loops": 3}}}
        ),
        profile("slicer", "t_c", {"slicer": "orca", "inherits": "t_b", "settings": {"process": {"layer_height": 0.3}}}),
    ):
        cfg = adapter_for("orca").config(_job("slicer:t_c"))
    assert cfg.sources["wall_loops"] == "slicer:t_b" and cfg.get("wall_loops") == "3"
    assert cfg.sources["layer_height"] == "slicer:t_c" and cfg.get("layer_height") == "0.3"


def test_child_preset_adds_only_its_own_keys() -> None:
    """A vendor root that sets printer-mapped keys (layer_height 0.3, wall_loops 5) and a child that sets only
    top_shell_layers 7: a loaded child is already merged with its root, so its layer must hold only what it
    changes. With the root as the process, the printer profile's 0.2 mm and 2 walls win (the printer layer comes
    after the vendor preset); with the child, too, and the child's 7 top shells win over the printer's 4. The
    configuration does not depend on the chain depth."""
    root = {"slicer": "orca", "inherits": None, "settings": {"process": {"layer_height": 0.3, "wall_loops": 5}}}
    child = {"slicer": "orca", "inherits": "t_root", "settings": {"process": {"top_shell_layers": 7}}}
    orca = adapter_for("orca")
    with profile("slicer", "t_root", root), profile("slicer", "t_child", child):
        by_root = orca.config(_job("slicer:t_root"))
        by_child = orca.config(_job("slicer:t_child"))
    for cfg in (by_root, by_child):
        assert cfg.get("layer_height") == "0.2" and cfg.sources["layer_height"] == "printer:fdm_generic_0.4"
        assert cfg.get("wall_loops") == "2" and cfg.sources["wall_loops"] == "printer:fdm_generic_0.4"
    assert by_root.get("top_shell_layers") == "4"
    assert by_child.get("top_shell_layers") == "7" and by_child.sources["top_shell_layers"] == "slicer:t_child"
    assert set(by_child.flat()) == set(by_root.flat())


def test_own_settings_and_shifted_points() -> None:
    """own_settings keeps a merged preset's keys that are new or changed against its merged parent;
    shift_points moves bed points in the form given (list or one comma-separated text)."""
    parent = {"process": {"a": 1, "b": 2}, "machine": {"m": "x"}}
    child = {"process": {"a": 1, "b": 3, "c": 4}, "machine": {"m": "x"}}
    assert eff.own_settings(child, parent) == {"process": {"b": 3, "c": 4}}
    assert eff.shift_points(["0x0", "220x0"], -2, 0) == ["-2x0", "218x0"]
    assert eff.shift_points("0x0,220x0,220x220,0x220", -2, 1.5) == "-2x1.5,218x1.5,218x221.5,-2x221.5"


def test_flow_product() -> None:
    """R-slice-0005 (flow_stacking): filament 0.95 x process 0.98 x firmware M221 S90 (0.90) = 0.8379; a tool's own
    M221 T1 S50 is ignored; M221 sets the percentage outright, so the last plain M221 counts (S80 before it is
    replaced)."""
    gcode = "M221 S80\nM221 T1 S50\nG28\nM221 S90 ; flow\n"
    cfg = adapter_for("orca").config(
        _job(overrides={"filament_flow_ratio": 0.95, "print_flow_ratio": 0.98, "machine_start_gcode": gcode})
    )
    parts = adapter_for("orca").flow(cfg)
    assert parts["product"] == pytest.approx(0.95 * 0.98 * 0.90, rel=1e-12)
    assert parts["firmware"] == pytest.approx(0.90) and parts["m221"] == [pytest.approx(0.8), pytest.approx(0.9)]
    assert eff.m221_factor("G28") == (1.0, [])


def test_last_m221_over_machine_and_filament_start() -> None:
    """The filament start G-code runs after the machine start G-code, and M221 S<pct> sets the flow percentage
    (Marlin, Klipper, RepRapFirmware), so the firmware factor is the last M221 executed: machine M221 S95 then
    filament M221 S90 leave 0.90 (not 0.95 x 0.90 = 0.855); the same S90 in both leaves 0.90 (not 0.81)."""
    orca = adapter_for("orca")
    cfg = orca.config(_job(overrides={"machine_start_gcode": "G28\nM221 S95\n", "filament_start_gcode": ["M221 S90"]}))
    assert orca.flow(cfg)["firmware"] == pytest.approx(0.90)
    cfg = orca.config(_job(overrides={"machine_start_gcode": "M221 S90", "filament_start_gcode": ["M221 S90"]}))
    assert orca.flow(cfg)["product"] == pytest.approx(0.90)
    assert eff.m221_factor("M221 S95", "M221 S90") == (pytest.approx(0.90), [pytest.approx(0.95), pytest.approx(0.90)])


def _vendor_machine() -> dict:
    preset = json.loads((DATA / "vendor_offset_machine.json").read_text(encoding="utf-8"))
    return {k: v for k, v in preset.items() if k not in ("type", "name", "inherits", "from", "instantiation")}


def test_vendor_plate_offset_from_recorded_preset() -> None:
    """R-slice-0004: the recorded vendor machine preset's printable area starts at x = -2 (-2x0 ... 218x220). As
    the root of the chain (inherits null, where a vendor preset sits) the printer profile gives the bed's size
    (220 x 220) and keeps the vendor's origin, so the plate offset is (-2, 0) and the value, restated, keeps the
    vendor preset as its source; as a preset above orca_base it sets the area itself. A plain bed's offset is
    (0, 0)."""
    orca = adapter_for("orca")
    with profile(
        "slicer", "vendor_root", {"slicer": "orca", "inherits": None, "settings": {"machine": _vendor_machine()}}
    ):
        cfg = orca.config(_job("slicer:vendor_root"))
    assert orca.plate_offset(cfg) == (-2.0, 0.0)
    assert cfg.get("printable_area") == ["-2x0", "218x0", "218x220", "-2x220"]
    assert cfg.sources["printable_area"] == "slicer:vendor_root"
    assert orca.bed_area(cfg) == ((-2.0, 0.0), (218.0, 220.0))
    with profile(
        "slicer",
        "vendor_offset",
        {"slicer": "orca", "inherits": "orca_base", "settings": {"machine": _vendor_machine()}},
    ):
        cfg = orca.config(_job("slicer:vendor_offset"))
    assert orca.plate_offset(cfg) == (-2.0, 0.0)
    assert cfg.sources["printable_area"] == "slicer:vendor_offset"
    assert orca.plate_offset(orca.config(_job())) == (0.0, 0.0)


def test_vendor_origin_with_another_bed_size() -> None:
    """A vendor root whose 250 x 250 bed starts at (-2, -3) under a 220 x 220 printer profile: the bed takes the
    profile's size at the vendor's origin, -2x-3 ... 218x217, from the printer layer."""
    machine = {"printable_area": ["-2x-3", "248x-3", "248x247", "-2x247"]}
    orca = adapter_for("orca")
    with profile("slicer", "vendor_big", {"slicer": "orca", "inherits": None, "settings": {"machine": machine}}):
        cfg = orca.config(_job("slicer:vendor_big"))
    assert cfg.get("printable_area") == ["-2x-3", "218x-3", "218x217", "-2x217"]
    assert cfg.sources["printable_area"] == "printer:fdm_generic_0.4"
    assert orca.plate_offset(cfg) == (-2.0, -3.0)


def test_config_hash_is_canonical() -> None:
    """The hash depends on the values only: the same configuration hashes the same, a changed value differently."""
    orca = adapter_for("orca")
    a, b = orca.config(_job()), orca.config(_job())
    assert eff.config_hash(a) == eff.config_hash(b) and len(eff.config_hash(a)) == 16
    c = orca.config(_job(overrides={"wall_loops": 3}))
    assert eff.config_hash(c) != eff.config_hash(a)


def test_wrong_slicer_preset_and_bad_override() -> None:
    """A PrusaSlicer preset as an OrcaSlicer process is E_PROFILE_INVALID; an object as a setting value E_PARAM_TYPE."""
    with pytest.raises(CadError) as info:
        adapter_for("orca").config(_job("slicer:prusa_base"))
    assert info.value.code == "E_PROFILE_INVALID" and info.value.param == "process"
    with pytest.raises(CadError) as info:
        adapter_for("orca").config(_job(overrides={"wall_loops": {"a": 1}}))
    assert info.value.code == "E_PARAM_TYPE"


def test_prusa_layers() -> None:
    """PrusaSlicer keys: bed_shape 0x0,220x0,220x220,0x220, perimeters 2, fill_density 15%, thumbnails empty; the
    flow product is extrusion_multiplier x M221 of start_gcode."""
    prusa = adapter_for("prusa")
    cfg = prusa.config(_job(overrides={"extrusion_multiplier": 0.9, "start_gcode": "M221 S95"}))
    assert cfg.get("bed_shape") == "0x0,220x0,220x220,0x220"
    assert cfg.get("perimeters") == "2" and cfg.get("fill_density") == "15%"
    assert cfg.get("thumbnails") == "" and cfg.sources["thumbnails"] == "adapter"
    assert prusa.flow(cfg)["product"] == pytest.approx(0.9 * 0.95)
    assert prusa.plate_offset(cfg) == (0.0, 0.0)


def test_override_sections() -> None:
    """Unknown override keys go to their likely section: retraction and printable keys to the machine, filament_*
    and temperatures to the filament, the rest to the process."""
    orca = adapter_for("orca")
    assert orca.section_of("retraction_length") == "machine"
    assert orca.section_of("filament_max_volumetric_speed") == "filament"
    assert orca.section_of("nozzle_temperature_initial_layer") == "filament"
    assert orca.section_of("ironing_type") == "process"
    cfg = orca.config(_job(overrides={"filament_max_volumetric_speed": 12}))
    assert cfg.values["filament"]["filament_max_volumetric_speed"] == ["12"]
