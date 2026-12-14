"""Acceptance tests of slice.config (section 8.12): the effective configuration merges the inherits chain, records
each value's source, and reports the flow product, the plate offset and the keys changed from the vendor preset.
No slicer is run."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call, envelope, profile

DATA = Path(__file__).resolve().parents[2] / "data" / "slicers"


def _rows(res: object) -> dict[str, list]:
    return {row[0]: row for row in res.data["sources"]["rows"]}  # type: ignore[attr-defined]


def test_default_config_sources() -> None:
    """Defaults (orca, printer:fdm_generic_0.4, material:pla, slicer:orca_base): the bed 220 x 220 comes from the
    printer, the density 1.24 from the material, skirt_loops 0 from the vendor preset; flow 1.0, plate offset (0, 0);
    every key not in the vendor preset or changed from it counts in changed_from_vendor."""
    res = call("slice.config")
    rows = _rows(res)
    assert rows["printable_area"][1:] == ["0x0,220x0,220x220,0x220", "printer:fdm_generic_0.4"]
    assert rows["filament_density"][1:] == ["1.24", "material:pla"]
    assert rows["skirt_loops"][1:] == ["0", "slicer:orca_base"]
    assert res.data["keys"] == len(rows)
    assert res.data["effective_flow_ratio"] == 1.0 and res.data["plate_offset_mm"] == [0.0, 0.0]
    vendor = sum(1 for row in rows.values() if row[2] == "slicer:orca_base")
    assert res.data["changed_from_vendor"] == len(rows) - vendor
    assert len(res.data["config_hash"]) == 16


def test_inherits_chain_records_sources() -> None:
    """process=slicer:orca_fine (inherits orca_base): layer_height 0.12 from orca_fine beats the printer's 0.2;
    keys orca_fine leaves alone keep their own source; overrides win and say so."""
    res = call("slice.config", process="slicer:orca_fine", overrides={"wall_loops": 3})
    rows = _rows(res)
    assert rows["layer_height"][1:] == ["0.12", "slicer:orca_fine"]
    assert rows["seam_position"][2] == "slicer:orca_base"
    assert rows["outer_wall_line_width"][2] == "printer:fdm_generic_0.4"
    assert rows["wall_loops"][1:] == ["3", "overrides"]


def test_child_preset_adds_only_its_own_keys() -> None:
    """A vendor root preset setting printer-mapped keys (layer_height 0.3, wall_loops 5) and a child setting only
    top_shell_layers 7: the child's configuration keeps the printer profile's 0.2 mm layers and 2 walls (the
    printer layer follows the vendor preset; a loaded child is already merged with its root, so it may not
    re-apply the root's keys) and takes its own 7 top shells; its config hash and plate offset equal the root's
    apart from that key."""
    root = {"slicer": "orca", "inherits": None, "settings": {"process": {"layer_height": 0.3, "wall_loops": 5}}}
    child = {"slicer": "orca", "inherits": "my_root", "settings": {"process": {"top_shell_layers": 7}}}
    with profile("slicer", "my_root", root) as r, profile("slicer", "my_child", child) as c:
        by_root, by_child = call("slice.config", process=r), call("slice.config", process=c)
    rows = _rows(by_child)
    assert rows["layer_height"][1:] == ["0.2", "printer:fdm_generic_0.4"]
    assert rows["wall_loops"][1:] == ["2", "printer:fdm_generic_0.4"]
    assert rows["top_shell_layers"][1:] == ["7", "slicer:my_child"]
    assert _rows(by_root)["top_shell_layers"][1:] == ["4", "printer:fdm_generic_0.4"]
    assert by_child.data["plate_offset_mm"] == by_root.data["plate_offset_mm"] == [0.0, 0.0]


def test_flow_product() -> None:
    """R-slice-0005 (flow_stacking): filament_flow_ratio 0.95 x print_flow_ratio 0.98 x M221 S90 in the start
    G-code = 0.95 x 0.98 x 0.90 = 0.8379."""
    res = call(
        "slice.config",
        overrides={"filament_flow_ratio": 0.95, "print_flow_ratio": 0.98, "machine_start_gcode": "G28\nM221 S90\n"},
    )
    assert res.data["effective_flow_ratio"] == approx(0.8379, rel=1e-12)


def test_last_m221_wins() -> None:
    """M221 S<pct> sets the firmware flow outright and the filament start G-code runs after the machine start
    G-code: machine M221 S90 and filament M221 S90 leave 0.90, not 0.90 x 0.90 = 0.81."""
    res = call(
        "slice.config", overrides={"machine_start_gcode": "G28\nM221 S90\n", "filament_start_gcode": ["M221 S90"]}
    )
    assert res.data["effective_flow_ratio"] == approx(0.90, rel=1e-12)


def _vendor_machine() -> dict:
    preset = json.loads((DATA / "vendor_offset_machine.json").read_text(encoding="utf-8"))
    return {k: v for k, v in preset.items() if k not in ("type", "name", "inherits", "from", "instantiation")}


def test_vendor_plate_offset() -> None:
    """R-slice-0004: the recorded vendor machine preset (printable area -2x0 ... 218x220) loaded as the root of the
    chain (inherits null) reports plate_offset_mm (-2, 0): the printer profile sets the bed's size (220 x 220, the
    same) and keeps the vendor's origin, so printable_area keeps the vendor preset as its source. Loaded above
    orca_base it sets the area itself: (-2, 0) again."""
    with profile(
        "slicer", "vendor_root", {"slicer": "orca", "inherits": None, "settings": {"machine": _vendor_machine()}}
    ) as ref:
        res = call("slice.config", process=ref)
    assert res.data["plate_offset_mm"] == [-2.0, 0.0]
    assert _rows(res)["printable_area"][1:] == ["-2x0,218x0,218x220,-2x220", "slicer:vendor_root"]
    data = {"slicer": "orca", "inherits": "orca_base", "settings": {"machine": _vendor_machine()}}
    with profile("slicer", "vendor_offset", data) as ref:
        res = call("slice.config", process=ref)
    assert res.data["plate_offset_mm"] == [-2.0, 0.0]
    assert _rows(res)["printable_area"][1:] == ["-2x0,218x0,218x220,-2x220", "slicer:vendor_offset"]


def test_not_an_fdm_printer_or_filament() -> None:
    """A resin printer or a metal is E_PARAM_RANGE before anything is built: param printer (retry the generic FDM
    printer) or param material (retry material:pla)."""
    with pytest.raises(CadError) as info:
        call("slice.config", printer="printer:sla_generic_msla")
    assert info.value.code == "E_PARAM_RANGE" and info.value.retry == {"printer": "printer:fdm_generic_0.4"}
    with pytest.raises(CadError) as info:
        call("slice.config", material="material:al6061")
    assert info.value.param == "material" and info.value.retry == {"material": "material:pla"}


def test_thumbnails_forced_off() -> None:
    """R-slice-0007: thumbnails are never requested: an override asking for 300x300 PNGs is replaced by the empty
    value the adapter forces (no OpenGL headless)."""
    rows = _rows(call("slice.config", overrides={"thumbnails": "300x300/PNG"}))
    assert rows["thumbnails"] == ["thumbnails", "", "adapter"]
    assert _rows(call("slice.config", slicer="prusa"))["thumbnails"] == ["thumbnails", "", "adapter"]


def test_prusa_config() -> None:
    """slicer=prusa uses slicer:prusa_base and PrusaSlicer keys: bed_shape from the printer, perimeters 2, flow
    product extrusion_multiplier x M221."""
    res = call("slice.config", slicer="prusa", overrides={"extrusion_multiplier": 0.9})
    rows = _rows(res)
    assert rows["bed_shape"][1:] == ["0x0,220x0,220x220,0x220", "printer:fdm_generic_0.4"]
    assert rows["perimeters"][1] == "2" and rows["skirts"][2] == "slicer:prusa_base"
    assert res.data["effective_flow_ratio"] == approx(0.9)


def test_wrong_slicer_preset() -> None:
    """A PrusaSlicer preset passed for OrcaSlicer is E_PROFILE_INVALID on param process; an unknown preset is
    E_PROFILE_NOT_FOUND; an object as a setting value is E_PARAM_TYPE."""
    with pytest.raises(CadError) as info:
        call("slice.config", slicer="orca", process="slicer:prusa_base")
    assert info.value.code == "E_PROFILE_INVALID" and info.value.param == "process"
    with pytest.raises(CadError) as info:
        call("slice.config", process="slicer:no_such_preset")
    assert info.value.code == "E_PROFILE_NOT_FOUND"
    with pytest.raises(CadError) as info:
        call("slice.config", overrides={"wall_loops": {"n": 3}})
    assert info.value.code == "E_PARAM_TYPE"


def test_envelope_is_compact() -> None:
    """The normal envelope leads with the counts, the flow and the offset; the long sources table is shortened."""
    env = envelope("slice.config")
    assert env["ok"] and "effective_flow_ratio" in env["data"]
    assert len(json.dumps(env)) < 6000
