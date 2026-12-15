"""A small, shared list of reviewed FDM choices for the local viewer.

The browser selects IDs and bounded values. Native setting names, printer startup
instructions, executables and profile paths never come from the browser.
"""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from cad_for_ai.core.resources import package_data_dir

_PRINTERS = {
    "fdm_generic_0.4": [0.12, 0.16, 0.2, 0.24, 0.28],
    "fdm_generic_0.6": [0.18, 0.2, 0.24, 0.28, 0.3, 0.36, 0.4],
}
_MATERIALS = ("pla", "petg", "abs", "asa")
_PATTERNS = ("grid", "gyroid", "cubic", "rectilinear")
_RANGES = {
    "walls": (1, 10),
    "top_layers": (0, 20),
    "bottom_layers": (0, 20),
    "infill_pct": (0, 100),
    "brim_mm": (0, 15),
}
_FIELDS = {"printer", "material", "process", "layer_mm", "pattern", "supports", *_RANGES}


def _bundled(kind: str, name: str) -> dict:
    # Read only fixed package files. Normal profile lookup intentionally allows
    # a workspace or user override, which must not alter the viewer's presets.
    path = package_data_dir() / "profiles" / kind / f"{name}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["id"] != name or data["kind"] != kind:
        raise ValueError("Invalid bundled print profile.")
    return data


@lru_cache(maxsize=1)
def slice_profiles() -> dict:
    """Public printing controls. Native commands and paths are excluded."""
    base = _bundled("printer", "fdm_generic_0.4")
    fine = _bundled("slicer", "orca_fine")["settings"]["process"]
    strong = _bundled("slicer", "orca_strong")["settings"]["process"]
    printers = []
    for pid, layers in _PRINTERS.items():
        # The 0.6 mm preset overrides top-level fields of the 0.4 mm preset.
        printer = {**base, **_bundled("printer", pid)}
        standard = {
            "layer_mm": printer["layer_mm"],
            "infill_pct": round(printer["infill"]["density_ratio"] * 100),
            "pattern": printer["infill"]["pattern"],
            "walls": printer["walls"],
            "top_layers": printer["top_layers"],
            "bottom_layers": printer["bottom_layers"],
            "supports": False,
            "brim_mm": 0,
        }
        # Use the same physical choices on both slicers. Scale the fine layer
        # with nozzle diameter and keep the printer's distinct first layer.
        presets = {
            "standard": standard,
            "fine": {
                **standard,
                "layer_mm": round(fine["layer_height"] * printer["nozzle_mm"] / base["nozzle_mm"], 2),
                "top_layers": fine["top_shell_layers"],
                "bottom_layers": fine["bottom_shell_layers"],
            },
            "strong": {
                **standard,
                "walls": strong["wall_loops"],
                "top_layers": strong["top_shell_layers"],
                "bottom_layers": strong["bottom_shell_layers"],
                "infill_pct": int(strong["sparse_infill_density"].removesuffix("%")),
                "pattern": strong["sparse_infill_pattern"],
            },
        }
        printers.append(
            {
                "id": pid,
                "nozzle_mm": printer["nozzle_mm"],
                "bed_mm": printer["bed_mm"],
                "first_layer_mm": printer["first_layer_mm"],
                "layer_heights": layers,
                "presets": presets,
            }
        )
    materials = []
    for mid in _MATERIALS:
        fdm = _bundled("material", mid)["fdm"]
        materials.append({"id": mid, "nozzle_degc": fdm["nozzle_degc"], "bed_degc": fdm["bed_degc"]})
    return {
        "printers": printers,
        "materials": materials,
        "patterns": list(_PATTERNS),
        "ranges": {k: list(v) for k, v in _RANGES.items()},
    }


def validate_profile(slicer: str, options: dict, *, machine: dict | None = None) -> dict[str, Any]:
    """Return a fully specified preview profile, including unchanged defaults."""
    if slicer not in ("orca", "prusa"):
        raise ValueError("Choose OrcaSlicer or PrusaSlicer.")
    allowed = _FIELDS | {"printer_hash"} if machine is not None else _FIELDS
    if not isinstance(options, dict) or options.keys() - allowed:
        raise ValueError("Choose only the available preview settings.")
    pid = options.get("printer", "fdm_generic_0.4")
    meta = {}
    if machine is not None:
        from cad_for_ai.viewer.printers import verified

        choice = verified(machine, options)
        pid = choice["base"]
        width, depth, height = choice["bed_mm"]
        meta = {
            "base": pid,
            "width_mm": width,
            "depth_mm": depth,
            "height_mm": height,
            "nozzle_mm": choice["nozzle_mm"],
        }
    material = options.get("material", "pla")
    process = options.get("process", "standard")
    if not isinstance(pid, str) or pid not in _PRINTERS or material not in _MATERIALS:
        raise ValueError("Choose a bundled FDM printer and filament.")
    if process not in ("standard", "fine", "strong"):
        raise ValueError("Choose a known process preset.")
    printer = next(p for p in slice_profiles()["printers"] if p["id"] == pid)
    values = {
        "printer": pid,
        "material": material,
        "process": process,
        **printer["presets"][process],
        **options,
        **meta,
    }
    if type(values["layer_mm"]) not in (int, float) or values["layer_mm"] not in _PRINTERS[pid]:
        raise ValueError("Choose a layer height suitable for the selected nozzle.")
    if type(values["supports"]) is not bool:
        raise ValueError("Supports must be enabled or disabled.")
    for field, (lo, hi) in _RANGES.items():
        if type(values[field]) is not int or not lo <= values[field] <= hi:
            raise ValueError(f"{field.replace('_', ' ').capitalize()} must be a whole number from {lo} to {hi}.")
    if values["pattern"] not in _PATTERNS:
        raise ValueError("Choose one of the listed infill patterns.")
    if values["infill_pct"] == 100:
        if options.get("pattern", "rectilinear") != "rectilinear":
            raise ValueError("Choose rectilinear for 100% infill.")
        values["pattern"] = "rectilinear"
    return values


def native_settings(slicer: str, profile: dict) -> dict:
    """Translate only reviewed differences from the selected printer's defaults."""
    defaults = validate_profile(slicer, {"printer": profile.get("base", profile["printer"])})
    orca = slicer == "orca"
    names = {
        "layer_mm": "layer_height",
        "walls": "wall_loops" if orca else "perimeters",
        "top_layers": "top_shell_layers" if orca else "top_solid_layers",
        "bottom_layers": "bottom_shell_layers" if orca else "bottom_solid_layers",
        "infill_pct": "sparse_infill_density" if orca else "fill_density",
        "pattern": "sparse_infill_pattern" if orca else "fill_pattern",
        "supports": "enable_support" if orca else "support_material",
        "brim_mm": "brim_width",
    }
    mapped = {**profile, "supports": int(profile["supports"]), "infill_pct": f"{profile['infill_pct']}%"}
    settings = {native: mapped[name] for name, native in names.items() if profile[name] != defaults[name]}
    if profile["brim_mm"]:
        settings["brim_type"] = "outer_only"
    return settings
