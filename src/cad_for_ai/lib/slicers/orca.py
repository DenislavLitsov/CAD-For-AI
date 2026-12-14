"""The OrcaSlicer adapter (section 8.12): a SlicerAdapter registered as tool "orca".

One run: machine.json, process.json and filament.json (system presets generated from the effective configuration;
the process and filament presets name the machine in compatible_printers, else exit -17), the project 3MF (placed
meshes, zones as modifier parts with their settings, the version tag and project_settings.config) and

    orca-slicer --datadir _datadir --load-settings machine.json;process.json --load-filaments filament.json
                --orient 0 --arrange 0 --slice 0 --outputdir out project.3mf

with relative paths in a private work dir. Success is judged from out/plate_1.gcode (and result.json when the
slicer writes one), never from stdout; exit codes are decoded from data/quirks/orca-2.4.json. No 3MF export is
asked for, so no cover image is rendered, and thumbnails is empty in the machine preset (no OpenGL headless).
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from cad_for_ai.core.extensions import SliceOutput, register_slicer
from cad_for_ai.core.tools import ToolRun
from cad_for_ai.lib.slicers import exitcodes
from cad_for_ai.lib.slicers.base import ProbeJob, SlicerBase, gcode_stats
from cad_for_ai.lib.slicers.effective import EffectiveConfig, native_text
from cad_for_ai.lib.slicers.project3mf import write_orca_3mf

if TYPE_CHECKING:
    from cad_for_ai.core.profiles import Profile

__all__ = ["MACHINE_NAME", "OrcaAdapter", "solid_zone_settings"]

MACHINE_NAME = "cadforai machine"
PROCESS_NAME = "cadforai process"
FILAMENT_NAME = "cadforai filament"

# Per-extruder machine keys (JSON lists in OrcaSlicer presets) and the machine keys known to belong to the machine
# preset; filament keys are lists except the preset's own metadata. Facts about the preset format, not settings.
_MACHINE_VECTORS = frozenset(
    {
        "bed_exclude_area", "default_filament_profile", "deretraction_speed", "extruder_colour", "extruder_offset",
        "long_retractions_when_cut", "machine_max_acceleration_e", "machine_max_acceleration_extruding",
        "machine_max_acceleration_retracting", "machine_max_acceleration_travel", "machine_max_acceleration_x",
        "machine_max_acceleration_y", "machine_max_acceleration_z", "machine_max_jerk_e", "machine_max_jerk_x",
        "machine_max_jerk_y", "machine_max_jerk_z", "machine_max_speed_e", "machine_max_speed_x",
        "machine_max_speed_y", "machine_max_speed_z", "machine_min_extruding_rate", "machine_min_travel_rate",
        "max_layer_height", "min_layer_height", "nozzle_diameter", "printable_area", "retract_before_wipe",
        "retract_length_toolchange", "retract_lift_above", "retract_lift_below", "retract_lift_enforce",
        "retract_restart_extra", "retract_restart_extra_toolchange", "retract_when_changing_layer",
        "retraction_distances_when_cut", "retraction_length", "retraction_minimum_travel", "retraction_speed",
        "travel_slope", "wipe", "wipe_distance", "z_hop", "z_hop_types",
    }
)  # fmt: skip
_MACHINE_SCALARS = frozenset(
    {
        "auxiliary_fan", "before_layer_change_gcode", "change_filament_gcode", "disable_m73",
        "emit_machine_limits_to_gcode", "extruder_clearance_height_to_lid", "extruder_clearance_height_to_rod",
        "extruder_clearance_radius", "gcode_flavor", "layer_change_gcode", "machine_end_gcode",
        "machine_pause_gcode", "machine_start_gcode", "nozzle_type", "printable_height", "printer_model",
        "printer_technology", "printer_variant", "silent_mode", "single_extruder_multi_material", "thumbnails",
        "thumbnails_format", "use_relative_e_distances", "use_firmware_retraction", "bed_custom_model",
        "bed_custom_texture", "best_object_pos", "z_offset",
    }
)  # fmt: skip
_FILAMENT_SCALARS = frozenset(
    {"description", "filament_id", "from", "inherits", "instantiation", "name", "renamed_from", "setting_id", "type"}
)
_FILAMENT_PREFIXES = (
    "filament_", "nozzle_temperature", "hot_plate_temp", "cool_plate_temp", "eng_plate_temp", "textured_plate_temp",
    "textured_cool_plate_temp", "supertack_plate_temp", "fan_", "overhang_fan", "slow_down", "close_fan",
    "reduce_fan", "additional_cooling_fan", "enable_overhang_bridge_fan", "pressure_advance",
    "enable_pressure_advance", "temperature_vitrification", "full_fan_speed_layer", "dont_slow_down_outer_wall",
    "chamber_temperature", "activate_air_filtration", "during_print_exhaust_fan", "complete_print_exhaust_fan",
)  # fmt: skip
_PATTERNS = {"lines": "line", "rectilinear": "zig-zag", "triangle": "triangles", "cubic": "cubic"}
_PLATES = ("hot_plate_temp", "cool_plate_temp", "eng_plate_temp", "textured_plate_temp")


def solid_zone_settings(direction_deg: float | None, walls: int | None) -> dict[str, str]:
    """Modifier settings of a solid zone: 100 % infill with every layer's lines along the load direction
    (aligned rectilinear solid infill at that angle), and the zone's own wall count when given."""
    out = {"sparse_infill_density": "100%", "internal_solid_infill_pattern": "alignedrectilinear"}
    if direction_deg is not None and math.isfinite(float(direction_deg)):
        out["solid_infill_direction"] = native_text(float(direction_deg) % 180.0)
    if walls is not None:
        out["wall_loops"] = str(int(walls))
    return out


@register_slicer
class OrcaAdapter(SlicerBase):
    """OrcaSlicer command line (tested with 2.4.2)."""

    name = "orca"
    program_keys = ("post_process",)
    data_file = "quirks/orca-2.4.json"
    executables = ("orca-slicer", "OrcaSlicer", "orca_slicer")
    install_paths = (
        "%PROGRAMFILES%/OrcaSlicer/orca-slicer.exe",
        "%LOCALAPPDATA%/Programs/OrcaSlicer/orca-slicer.exe",
        "/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer",
        "/usr/bin/orca-slicer",
        "/usr/local/bin/orca-slicer",
        "/opt/OrcaSlicer/bin/orca-slicer",
    )
    vendor_profile = "orca_base"
    sections = ("machine", "process", "filament")
    default_section = "process"
    flow_keys = ("filament_flow_ratio", "print_flow_ratio", ("machine_start_gcode", "filament_start_gcode"))
    bed_key = "printable_area"
    capabilities = ("project_3mf", "modifier_parts", "version_tag", "private_datadir", "no_thumbnails", "runs_hash")
    layer_keys = MappingProxyType(
        {
            "first": "initial_layer_print_height",
            "layer": "layer_height",
            "nozzle": "nozzle_diameter",
            "width": ("inner_wall_line_width", "line_width"),
            "outer": ("outer_wall_line_width", "line_width"),
            "top": "top_shell_layers",
            "bottom": "bottom_shell_layers",
            "foot": "elefant_foot_compensation",
        }
    )
    # OrcaSlicer line widths may be a percentage of the nozzle diameter ("110%" of 0.4 mm = 0.44 mm)
    percent_base = MappingProxyType({"width": "nozzle", "outer": "nozzle"})

    # -- configuration ---------------------------------------------------------------------------------------------
    def is_vector(self, section: str, key: str) -> bool:
        if section == "filament":
            return key not in _FILAMENT_SCALARS
        if section == "machine":
            return key in _MACHINE_VECTORS
        return key == "compatible_printers"

    def section_of(self, key: str) -> str:
        if key in _MACHINE_VECTORS or key in _MACHINE_SCALARS or key.startswith(("machine_", "retract", "printable_")):
            return "machine"
        if key.startswith(_FILAMENT_PREFIXES):
            return "filament"
        return "process"

    def printer_layer(self, printer: Profile) -> dict[str, dict[str, Any]]:
        machine: dict[str, Any] = {}
        process: dict[str, Any] = {}
        filament: dict[str, Any] = {}
        bed = printer.get("bed_mm")
        if bed:
            x, y = native_text(float(bed[0])), native_text(float(bed[1]))
            machine["printable_area"] = ["0x0", f"{x}x0", f"{x}x{y}", f"0x{y}"]
            if len(bed) > 2:
                machine["printable_height"] = float(bed[2])
        _put(machine, "nozzle_diameter", printer.get("nozzle_mm"))
        _put(filament, "filament_diameter", printer.get("filament_mm"))
        _put(process, "layer_height", printer.get("layer_mm"))
        _put(process, "initial_layer_print_height", printer.get("first_layer_mm"))
        widths = printer.get("line_width_mm") or {}
        if isinstance(widths, Mapping):
            _put(process, "outer_wall_line_width", widths.get("outer"))
            for key in ("inner_wall_line_width", "line_width", "sparse_infill_line_width"):
                _put(process, key, widths.get("inner"))
            for key in ("internal_solid_infill_line_width", "top_surface_line_width"):
                _put(process, key, widths.get("solid"))
        _put(process, "wall_loops", printer.get("walls"))
        if printer.get("top_layers") is not None:
            process["top_shell_layers"] = int(printer.get("top_layers"))
            process["top_shell_thickness"] = 0  # the layer count rules, not a minimum thickness
        if printer.get("bottom_layers") is not None:
            process["bottom_shell_layers"] = int(printer.get("bottom_layers"))
            process["bottom_shell_thickness"] = 0
        density = printer.get("infill.density_ratio")
        if density is not None:
            process["sparse_infill_density"] = f"{native_text(100.0 * float(density))}%"
        pattern = printer.get("infill.pattern")
        if pattern:
            process["sparse_infill_pattern"] = _PATTERNS.get(str(pattern), str(pattern))
        _put(process, "elefant_foot_compensation", printer.get("elephant_foot_mm"))
        return {"machine": machine, "process": process, "filament": filament}

    def material_layer(self, material: Profile, printer: Profile) -> dict[str, dict[str, Any]]:
        filament: dict[str, Any] = {}
        _put(filament, "filament_density", material.get("density_g_cm3"))
        nozzle = material.get("fdm.nozzle_degc")
        if nozzle is not None:
            filament["nozzle_temperature"] = nozzle
            filament["nozzle_temperature_initial_layer"] = nozzle
        bed = material.get("fdm.bed_degc")
        if bed is not None:
            for plate in _PLATES:
                filament[plate] = bed
                filament[f"{plate}_initial_layer"] = bed
        filament["filament_type"] = str(material.id).split("_")[0].upper()
        return {"filament": filament}

    def forced_layer(self) -> dict[str, dict[str, Any]]:
        return {"machine": {"thumbnails": ""}}

    # -- running ---------------------------------------------------------------------------------------------------
    def presets(self, cfg: EffectiveConfig) -> dict[str, dict[str, Any]]:
        """The three preset files: system presets (from "system", no inherits) naming the machine."""
        meta = {"from": "system", "inherits": ""}
        machine = {"type": "machine", "name": MACHINE_NAME, **meta, "printer_settings_id": MACHINE_NAME}
        process = {
            "type": "process",
            "name": PROCESS_NAME,
            **meta,
            "print_settings_id": PROCESS_NAME,
            "compatible_printers": [MACHINE_NAME],
        }
        filament = {
            "type": "filament",
            "name": FILAMENT_NAME,
            **meta,
            "filament_settings_id": [FILAMENT_NAME],
            "compatible_printers": [MACHINE_NAME],
        }
        machine.update(cfg.values["machine"])
        process.update(cfg.values["process"])
        filament.update(cfg.values["filament"])
        return {"machine": machine, "process": process, "filament": filament}

    def project_settings(self, cfg: EffectiveConfig) -> dict[str, Any]:
        """Metadata/project_settings.config: the whole configuration (without it 2.4 crashes)."""
        out: dict[str, Any] = {}
        for section in self.sections:
            out.update(cfg.values[section])
        out.update(
            {
                "name": "project_settings",
                "from": "project",
                "printer_settings_id": MACHINE_NAME,
                "print_settings_id": PROCESS_NAME,
                "filament_settings_id": [FILAMENT_NAME],
            }
        )
        return out

    def zone_settings(self, zone: Any) -> dict[str, str]:
        """A solid zone: 100 % infill along the load direction (solid_zone_settings); a modifier: its walls; then
        the zone's own native settings."""
        settings: dict[str, str] = {}
        if zone.role == "solid":
            settings.update(solid_zone_settings(zone.direction_deg, zone.walls))
        elif zone.walls is not None:
            settings["wall_loops"] = str(int(zone.walls))
        settings.update({str(a): native_text(b) for a, b in dict(zone.settings).items()})
        return settings

    def argv(self, job: Any, workdir: Path) -> list[str]:
        """Write the presets and the project (or the probe's STL) into workdir; return the argument list."""
        workdir = Path(workdir)
        self.workdirs.append(workdir)
        base_job = job.job if isinstance(job, ProbeJob) else job
        cfg = self.config(base_job)
        for name, preset in self.presets(cfg).items():
            (workdir / f"{name}.json").write_text(json.dumps(preset, indent=1, sort_keys=True), encoding="utf-8")
        (workdir / "out").mkdir(exist_ok=True)
        if isinstance(job, ProbeJob):
            from cad_for_ai.kernel.stl import write_stl

            write_stl(job.job.models[0], workdir / "probe.stl")
            source = "probe.stl"
        else:
            write_orca_3mf(
                workdir / "project.3mf",
                self.objects(job),
                version=self.tag_version,
                project_settings=self.project_settings(cfg),
            )
            source = "project.3mf"
        return [
            *self.prefix,
            "--datadir",
            "_datadir",
            "--load-settings",
            "machine.json;process.json",
            "--load-filaments",
            "filament.json",
            "--orient",
            "0",
            "--arrange",
            "0",
            "--slice",
            "0",
            "--outputdir",
            "out",
            source,
        ]

    def collect(self, run: ToolRun, job: Any) -> SliceOutput:
        """Judge the run from out/plate_1.gcode and result.json; decode the exit code; read the G-code's own
        statistics. Raises E_TOOL_FAILED (decoded), E_TOOL_NO_OUTPUT or E_TOOL_SUSPECT."""
        import numpy as np

        workdir = Path(run.workdir)
        gcode = workdir / "out" / self.gcode_name
        table = self.data().get("exit_codes") or {}
        info = exitcodes.decode(run.returncode, table, slicer="OrcaSlicer")
        logs = _log_text(workdir, run.log)
        reason = exitcodes.log_reason(logs)
        result_json = workdir / "out" / "result.json"
        if result_json.is_file():
            try:
                record = json.loads(result_json.read_text(encoding="utf-8", errors="replace"))
            except ValueError:
                record = {}
            if isinstance(record, Mapping) and record.get("error_string"):
                reason = reason or str(record.get("error_string"))[:200]
        if not info.ok or not gcode.is_file() or gcode.stat().st_size == 0:
            # a failing exit code says enough; "no G-code" matters when the slicer claims success
            missing = not (gcode.is_file() and gcode.stat().st_size)
            lacking = f"no G-code in out/{self.gcode_name}" if missing and info.ok else ""
            known = self.decode_exit(run.returncode, {"exit_codes": table}) is not None
            detail = [info.msg] if not known and info.msg else []
            detail += [x for x in (reason, lacking) if x]
            self.fail(
                run,
                "; ".join(detail) or None,
                code="E_TOOL_NO_OUTPUT" if info.ok else "E_TOOL_FAILED",
                fix=None if known else info.fix,
                data={"exit_codes": table},
            )
        stats = gcode_stats(gcode)
        if stats.get("slicer", "").lower() != "orcaslicer":
            self.fail(
                run,
                f"out/{self.gcode_name} has no '; generated by OrcaSlicer' header",
                code="E_TOOL_SUSPECT",
                fix="check that tools.orca.exe is OrcaSlicer's command line",
                data={},
            )
        with open(gcode, "rb") as fh:
            stats["header"] = fh.read(400).decode("utf-8", "replace").split("\n", 3)[1][:120]
        warnings = (reason,) if reason else ()
        count = len(job.job.models) if isinstance(job, ProbeJob) else len(job.models)
        return SliceOutput(
            gcode=gcode,
            project_3mf=None if isinstance(job, ProbeJob) else workdir / "project.3mf",
            log=Path(run.log),
            stats=stats,
            plate_transforms=tuple(np.eye(4) for _ in range(count)),
            warnings=warnings,
        )


def _put(target: dict[str, Any], key: str, value: Any) -> None:
    if value is not None:
        target[key] = value


def _log_text(workdir: Path, log: Path) -> str:
    """The slicer's own log files in the work dir (OrcaSlicer writes <n>.log there) and the captured output."""
    parts = []
    for path in sorted(workdir.glob("*.log")):
        try:
            parts.append(path.read_text(encoding="utf-8", errors="replace")[-4000:])
        except OSError:
            continue
    try:
        parts.append(Path(log).read_text(encoding="utf-8", errors="replace")[-4000:])
    except OSError:
        pass
    return "\n".join(parts)
