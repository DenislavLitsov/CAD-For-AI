"""Effective slicer configuration with a source per value (section 8.12, slice.config).

A slicer's configuration is built from layers, later layers winning:
1. the vendor preset: the root of the process preset's `inherits` chain (slicer:orca_base by default);
2. values mapped from the printer profile (bed, nozzle, layers, line widths, walls, shells, infill); the bed takes
   its size from the profile's bed_mm and keeps the origin of a bed the vendor preset defines (a printable area
   starting at x = -2 stays there);
3. values mapped from the material profile (density, temperatures);
4. the other presets of the chain, root to leaf (slicer:orca_fine inherits slicer:orca_base), each with only the
   keys it changes from its parent (a loaded preset is already merged with its parents);
5. call overrides;
6. values the adapter forces (no thumbnails headless).
A value's source is the layer that last changed it ("slicer:orca_base", "printer:fdm_generic_0.4",
"material:pla", "slicer:orca_fine", "overrides", "adapter"); a layer restating the current value leaves the source.
Values are native slicer text (numbers formatted, per-extruder keys as lists), grouped in the slicer's sections
(OrcaSlicer: machine, process, filament; PrusaSlicer: printer, print, filament).

Derived numbers: the flow product (filament x process x the firmware M221 the start G-code leaves set; the
flow_stacking quirk), the plate offset (lowest corner of the printable area; the vendor_plate_offset quirk), the
config hash (sha256 of the canonical JSON) and the keys not taken from the vendor preset.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from cad_for_ai.core.errors import CadError

__all__ = [
    "EffectiveConfig",
    "Layer",
    "build",
    "config_hash",
    "flow_parts",
    "m221_factor",
    "native_text",
    "own_settings",
    "parse_points",
    "plate_offset",
    "process_chain",
    "shift_points",
    "sources_table",
]

_M221 = re.compile(r"^\s*M221\b([^;\n]*)", re.IGNORECASE | re.MULTILINE)
_NUM = r"[-+]?(?:\d+\.?\d*|\.\d+)"


@dataclass(frozen=True)
class Layer:
    """One configuration layer: its source label and section -> key -> value (values in any JSON form)."""

    source: str
    settings: Mapping[str, Mapping[str, Any]]


@dataclass(frozen=True)
class EffectiveConfig:
    """The flattened configuration: section -> key -> native value, key -> source, key -> section, and the vendor
    preset's values (for changed_from_vendor)."""

    slicer: str
    values: Mapping[str, Mapping[str, Any]]
    sources: Mapping[str, str]
    sections: Mapping[str, str]
    vendor: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    vendor_source: str = ""

    def get(self, key: str, default: Any = None) -> Any:
        """The value of a native key in whichever section holds it."""
        section = self.sections.get(key)
        if section is None:
            return default
        return self.values[section].get(key, default)

    def flat(self) -> dict[str, Any]:
        """key -> value over every section."""
        return {k: self.values[s][k] for k, s in sorted(self.sections.items())}

    def items(self) -> list[tuple[str, Any, str]]:
        """(key, value, source) sorted by key."""
        return [(k, self.values[s][k], self.sources[k]) for k, s in sorted(self.sections.items())]

    def changed_from_vendor(self) -> list[str]:
        """Keys not taken from the vendor preset: keys it lacks, and keys a later layer set to another value."""
        return [k for k, v in self.flat().items() if k not in self.vendor or self.vendor[k] != v]


def native_text(value: Any) -> str:
    """A setting value as the slicer's text: bools 1/0, numbers short (at most 6 decimals), others str()."""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CadError("E_PARAM_RANGE", f"setting value {value} is not finite", "pass a finite number")
        text = f"{value:.6f}".rstrip("0").rstrip(".")
        return "0" if text in ("", "-0") else text
    if value is None:
        return ""
    return str(value)


def _normalise(value: Any, vector: bool) -> Any:
    """Native form: a list of texts for per-extruder keys (a scalar becomes a one-item list), else one text; a list
    for a scalar key is kept as a list of texts (printable_area, bed_shape points)."""
    if isinstance(value, (list, tuple)):
        return [native_text(v) for v in value]
    if isinstance(value, Mapping):
        raise CadError(
            "E_PARAM_TYPE",
            "slicer setting values are text, numbers, booleans or lists of them, not objects",
            "pass the setting as a plain value",
            param="overrides",
        )
    text = native_text(value)
    return [text] if vector else text


def build(
    slicer: str,
    layers: Sequence[Layer],
    *,
    sections: Sequence[str],
    is_vector: Callable[[str, str], bool],
    section_of: Callable[[str], str],
) -> EffectiveConfig:
    """Merge `layers` (the first is the vendor preset) into an EffectiveConfig. A key keeps the section it first
    appeared in; a layer key without a section ("" section) goes where `section_of(key)` says."""
    values: dict[str, dict[str, Any]] = {s: {} for s in sections}
    where: dict[str, str] = {}
    sources: dict[str, str] = {}
    vendor: dict[str, Any] = {}
    for i, layer in enumerate(layers):
        for raw_section, entries in layer.settings.items():
            for key, raw in (entries or {}).items():
                key = str(key)
                section = where.get(key) or (raw_section if raw_section in values else section_of(key))
                if section not in values:
                    raise CadError(
                        "E_PROFILE_INVALID",
                        f"{layer.source}: section {raw_section!r} is not one of {list(sections)}",
                        f"put {slicer} settings under {', '.join(sections)}",
                    )
                value = _normalise(raw, is_vector(section, key))
                if values[section].get(key, _MISSING) != value:
                    values[section][key] = value
                    sources[key] = layer.source
                where[key] = section
                if i == 0:
                    vendor[key] = value
    return EffectiveConfig(
        slicer=slicer,
        values=MappingProxyType({s: MappingProxyType(dict(sorted(v.items()))) for s, v in values.items()}),
        sources=MappingProxyType(dict(sorted(sources.items()))),
        sections=MappingProxyType(dict(sorted(where.items()))),
        vendor=MappingProxyType(vendor),
        vendor_source=layers[0].source if layers else "",
    )


_MISSING = object()


def config_hash(cfg: EffectiveConfig) -> str:
    """sha256 (16 hex digits) of the canonical JSON of every section's values."""
    text = json.dumps({s: dict(v) for s, v in cfg.values.items()}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _first_number(value: Any, default: float) -> float:
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    if value is None or value == "":
        return default
    text = str(value).strip()
    pct = text.endswith("%")
    try:
        number = float(text.rstrip("%"))
    except ValueError:
        return default
    return number / 100.0 if pct else number


def m221_factor(*gcodes: Any) -> tuple[float, list[float]]:
    """The firmware flow factor the start G-code leaves set: the last `M221 S<pct>` without a tool word (T) over
    the texts in execution order (machine start, then filament start); M221 sets the percentage outright (S90 ->
    0.9), so an earlier one is replaced, not multiplied. Returns (factor, every factor found in order); 1.0 and []
    when there is none."""
    found: list[float] = []
    for code in gcodes:
        if isinstance(code, (list, tuple)):
            code = "\n".join(str(c) for c in code)
        text = str(code or "").replace("\\n", "\n")
        for match in _M221.finditer(text):
            words = match.group(1)
            if re.search(r"\bT\d", words, re.IGNORECASE):
                continue
            s = re.search(rf"\bS({_NUM})", words, re.IGNORECASE)
            if s:
                found.append(float(s.group(1)) / 100.0)
    return (found[-1] if found else 1.0), found


def parse_points(value: Any) -> list[tuple[float, float]]:
    """Bed outline points from "0x0,220x0,..." or ["0x0", "220x0", ...]."""
    items = value if isinstance(value, (list, tuple)) else str(value or "").split(",")
    out: list[tuple[float, float]] = []
    for item in items:
        text = str(item).strip()
        if not text:
            continue
        x, sep, y = text.partition("x")
        if not sep:
            raise CadError("E_PROFILE_INVALID", f"bed point {text!r} is not XxY", "write bed points as 220x0")
        out.append((float(x), float(y)))
    return out


def shift_points(value: Any, dx: float, dy: float) -> Any:
    """Bed outline points moved by (dx, dy), in the form given: a list of "XxY" texts or one "XxY,XxY" text."""
    moved = [f"{native_text(x + dx)}x{native_text(y + dy)}" for x, y in parse_points(value)]
    return moved if isinstance(value, (list, tuple)) else ",".join(moved)


def own_settings(
    child: Mapping[str, Mapping[str, Any]], parent: Mapping[str, Mapping[str, Any]]
) -> dict[str, dict[str, Any]]:
    """The settings a preset changes from its parent: both are merged presets (section -> key -> value), so the
    child's own keys are those missing from the parent's section or holding another value there."""
    out: dict[str, dict[str, Any]] = {}
    for section, entries in child.items():
        base = parent.get(section) or {}
        changed = {k: v for k, v in (entries or {}).items() if k not in base or base[k] != v}
        if changed:
            out[section] = changed
    return out


def plate_offset(points: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """The lowest corner of the printable area: where the slicer's plate begins in G-code coordinates ((0, 0) for
    a plain bed; (-2, 0) for a printable area that starts 2 mm left of the origin)."""
    if not points:
        return (0.0, 0.0)
    return (min(p[0] for p in points), min(p[1] for p in points))


def _rank(source: str, vendor: str) -> int:
    """Most specific first: overrides, the adapter's forced values, presets above the vendor's, the material, the
    printer, then the vendor preset (a shortened table shows what was changed)."""
    if source == "overrides":
        return 0
    if source == "adapter":
        return 1
    if source.startswith("slicer:") and source != vendor:
        return 2
    if source.startswith("material:"):
        return 3
    if source.startswith("printer:"):
        return 4
    return 5


def sources_table(cfg: EffectiveConfig) -> dict[str, Any]:
    """{"cols": ["key", "value", "source"], "rows": [...]}: list values joined by commas; rows ordered most specific
    source first (overrides, adapter, presets, material, printer, vendor), then by key."""
    rows = []
    for key, value, source in cfg.items():
        text = ",".join(value) if isinstance(value, list) else value
        rows.append([key, text, source])
    rows.sort(key=lambda r: (_rank(r[2], cfg.vendor_source), r[0]))
    return {"cols": ["key", "value", "source"], "rows": rows}


def process_chain(profile: Any, load: Callable[[str], Any]) -> list[Any]:
    """The `inherits` chain of a slicer preset, root first: [root, ..., profile]. `load` loads "slicer:<id>".
    Cycles cannot occur (the profile loader rejects them)."""
    chain = [profile]
    seen = {getattr(profile, "id", "")}
    current = profile
    while True:
        parent = current.data.get("inherits") if hasattr(current, "data") else None
        if not parent:
            break
        pid = str(parent).split(":", 1)[-1]
        if pid in seen:
            break
        current = load(f"slicer:{pid}")
        seen.add(pid)
        chain.append(current)
    return list(reversed(chain))


def flow_parts(
    cfg: EffectiveConfig, filament_key: str, process_key: str | None, gcode_keys: Sequence[str]
) -> dict[str, Any]:
    """The flow product and its parts: filament ratio x process ratio x firmware M221 factor (the last M221 of the
    start G-code keys, given in execution order)."""
    filament = _first_number(cfg.get(filament_key), 1.0)
    process = _first_number(cfg.get(process_key), 1.0) if process_key else 1.0
    firmware, found = m221_factor(*(cfg.get(k, "") for k in gcode_keys))
    return {
        "filament": filament,
        "process": process,
        "firmware": firmware,
        "m221": found,
        "product": filament * process * firmware,
    }
