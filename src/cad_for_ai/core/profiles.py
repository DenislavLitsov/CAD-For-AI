"""Profiles (section 4.13): printer, material, sheet, machine, tool, molding, cut2d and slicer settings as JSON.

Profile files have unit-suffixed keys, "inherits" and a "source" that states where the generic values come from;
only generic profiles ship. WP-core registers every built-in profile kind with its key schema here, so no profile
lookup depends on a domain module; plugins add kinds with `register_profile_kind`.

Key schemas map a key to a registered unit symbol (a number: "mm", "deg", "ratio", ...), "<unit>[N]" / "<unit>[]"
(a list of N / any number of such numbers), or a type: "str", "int", "float", "bool", "count" (int >= 0), "dict",
"list", "profile" (a "<kind>:<id>" ref) or "enum:a|b|c". Dotted keys ("fit.sliding_mm") describe members of nested
objects; their top-level parent counts as the key in `ProfileKind.required` / `optional`. Keys a kind does not
declare are allowed (domain packages may read more). Every profile may also carry kind, id, inherits, source and
notes.

`required` holds the keys every profile of a kind has (also partial test profiles of testing.profile): a material's
density_g_cm3, a sheet's thickness_mm, a tool's d_mm, a cut2d profile's kerf_mm, a slicer preset's slicer. Printer
profiles read from files must also have the keys of their `process` (default fdm; see PROCESS_KEYS). Everything else
is optional and type-checked when present; an op reading a missing key gets E_PROFILE_INVALID naming it
(Profile.__getitem__).

Search order of `load_profile`: testing.profile overlays > workspace cadforai_profiles/<kind>/<id>.json > user config
dir profiles/<kind>/<id>.json > plugin data profiles/ > package data/profiles/. "inherits" ("<id>" or
"<kind>:<id>" of the same kind) chains are deep-merged (child wins, nested objects merged); cycles, missing parents,
missing keys and wrong types are all reported in one E_PROFILE_INVALID.
"""

from __future__ import annotations

import contextlib
import difflib
import hashlib
import json
import re
import sys
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from cad_for_ai.core.errors import CadError

__all__ = [
    "BUILTIN_KINDS",
    "FIT_KEYS",
    "PROCESS_KEYS",
    "Profile",
    "ProfileKind",
    "kinds",
    "list_profiles",
    "load_profile",
    "profile_digest",
    "profile_kind",
    "profile_schema",
    "register_profile_kind",
    "validate_profile",
]

_KIND_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_ID_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]*$")
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
_LIST_RE = re.compile(r"^([a-z][a-z0-9_]*)\[([0-9]*)\]$")
_PROFILE_REF_PATTERN = r"^[a-z][a-z0-9_]*:[A-Za-z0-9_][A-Za-z0-9_.\-]*$"
_TYPES = ("str", "int", "float", "number", "bool", "count", "dict", "list", "profile")
_BASE_KEYS = {"kind": "str", "id": "str", "inherits": "str", "source": "str", "notes": "str"}
_RESERVED_KINDS = frozenset({"profiles", "std", "rules", "quirks", "tools", "index"})


@dataclass(frozen=True)
class Profile:
    """A loaded profile after `inherits` (deep merge): kind, id, data, where it was found and its digest."""

    kind: str
    id: str
    data: Mapping[str, Any]
    source: str  # "workspace" | "user" | "plugin:<name>" | "package"
    path: str
    digest: str

    def __getitem__(self, key: str) -> Any:
        """profile["nozzle_mm"] (dotted keys reach nested values: "fit.sliding_mm"); a missing key raises
        E_PROFILE_INVALID naming the key and the profile."""
        found, value = _lookup(self.data, key)
        if found:
            return value
        raise CadError(
            "E_PROFILE_INVALID",
            f"profile {self.kind}:{self.id} has no key {key!r}",
            f"add {key} to the profile (or to the profile it inherits), or pass the value explicitly",
            allowed=sorted(self.data)[:30],
            did_you_mean=difflib.get_close_matches(key, sorted(self.data), n=3, cutoff=0.6),
        )

    def get(self, key: str, default: Any = None) -> Any:
        """The value of `key` (dotted keys reach nested values), else `default`."""
        found, value = _lookup(self.data, key)
        return value if found else default

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and _lookup(self.data, key)[0]

    @property
    def ref(self) -> str:
        """ "<kind>:<id>"."""
        return f"{self.kind}:{self.id}"


def _lookup(data: Mapping[str, Any], key: str) -> tuple[bool, Any]:
    if key in data:
        return True, data[key]
    node: Any = data
    for part in key.split("."):
        if not isinstance(node, Mapping) or part not in node:
            return False, None
        node = node[part]
    return True, node


@dataclass(frozen=True)
class ProfileKind:
    """A registered profile kind: required and optional keys (key -> unit symbol or type name) and a doc line.

    `required` and `optional` hold top-level keys (a dotted key's parent counts as "dict"); `keys` holds every
    declared key, dotted ones included, with its unit or type."""

    kind: str
    required: Mapping[str, str]
    optional: Mapping[str, str]
    doc: str
    module: str = ""
    keys: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    required_keys: tuple[str, ...] = ()  # dotted keys that must exist


# ---------------------------------------------------------------------------------------------------------------
# registration


def _check_type(kind: str, key: str, spec: str, problems: list[str]) -> None:
    from cad_for_ai.core import units

    if not isinstance(spec, str) or not spec:
        problems.append(f"{key}: the type must be a unit symbol or a type name")
        return
    if spec in _TYPES:
        return
    if spec.startswith("enum:"):
        if not all(v for v in spec[5:].split("|")):
            problems.append(f"{key}: enum values must be non-empty ('enum:a|b')")
        return
    match = _LIST_RE.match(spec)
    symbol = match.group(1) if match else spec
    # Registration runs at import time: only units this process registered count (never a manifest lookup, which
    # could build the manifest while a module is half imported). A plugin unit's module is imported first.
    if units.registered_unit(symbol) is None:
        problems.append(
            f"{key}: {spec!r} is neither a registered unit symbol nor a type ({', '.join(_TYPES)}); "
            "import the module that registers a plugin unit before registering the kind"
        )


def register_profile_kind(
    kind: str, *, required: Mapping[str, str], optional: Mapping[str, str] = MappingProxyType({}), doc: str
) -> None:
    """Register a profile kind: key -> unit symbol or type; the schema is generated into
    schemas/profile-<kind>-1.json."""
    _register(kind, required, optional, doc, str(sys._getframe(1).f_globals.get("__name__", "")))


def _register(kind: str, required: Mapping[str, str], optional: Mapping[str, str], doc: str, module: str) -> None:
    from cad_for_ai.core.extensions import extension_owner, record_extension
    from cad_for_ai.core.schemas import _register as register_schema

    problems: list[str] = []
    if not isinstance(kind, str) or not _KIND_RE.match(kind) or kind in _RESERVED_KINDS:
        problems.append(f"the kind name {kind!r} must match [a-z][a-z0-9_]* and not be a data area")
    if not isinstance(doc, str) or not doc.strip():
        problems.append("doc must be a one-line description")
    every: dict[str, str] = {}
    for key, spec in [*dict(required).items(), *dict(optional).items()]:
        if not isinstance(key, str) or not _KEY_RE.match(key):
            problems.append(f"key {key!r} must match [a-z][a-z0-9_]* (dotted for nested keys)")
            continue
        if key in every:
            problems.append(f"key {key!r} is declared twice")
        _check_type(kind, key, spec, problems)
        every[key] = spec
    if problems:
        raise ValueError(f"register_profile_kind({kind!r}): " + "; ".join(problems))
    top_required: dict[str, str] = {}
    top_optional: dict[str, str] = {}
    for key, spec in every.items():
        top = key.split(".")[0]
        top_spec = spec if "." not in key else "dict"
        if key in required:
            top_required.setdefault(top, top_spec)
        elif top not in top_required:
            top_optional.setdefault(top, top_spec)
    for top in top_required:
        top_optional.pop(top, None)
    info = ProfileKind(
        kind=kind,
        required=MappingProxyType(top_required),
        optional=MappingProxyType(top_optional),
        doc=" ".join(doc.split()),
        module=module,
        keys=MappingProxyType(every),
        required_keys=tuple(k for k in every if k in required),
    )
    owner = extension_owner("profile_kind", kind)
    if owner is not None and owner != module:
        raise ValueError(f"register_profile_kind: kind {kind!r} is already registered by {owner!r}")
    record_extension("profile_kind", kind, info, module=module)
    register_schema(f"profile-{kind}-1", lambda: profile_schema(kind), module)


def profile_kind(kind: str) -> ProfileKind:
    """The registered kind (lazy owner import through the manifest); unknown -> E_PROFILE_NOT_FOUND."""
    from cad_for_ai.core.extensions import lookup_extension

    info = lookup_extension("profile_kind", kind)
    if info is None:
        try:
            from cad_for_ai.core.registry import active

            info = active().extension("profile_kind", kind)
        except Exception:  # noqa: BLE001 - a broken manifest still reports the unknown kind below
            info = None
    if not isinstance(info, ProfileKind):
        known = kinds()
        raise CadError(
            "E_PROFILE_NOT_FOUND",
            f"unknown profile kind {kind!r}",
            "use a kind listed in allowed (<kind>:<id>)",
            allowed=known,
            did_you_mean=difflib.get_close_matches(str(kind), known, n=3, cutoff=0.6),
        )
    return info


def kinds() -> list[str]:
    """Every registered profile kind, sorted."""
    from cad_for_ai.core.extensions import extension_records

    found = {key for _, key, _ in extension_records("profile_kind")}
    with contextlib.suppress(Exception):  # a broken manifest: this process's kinds are still listed
        from cad_for_ai.core.registry import active

        found |= set(active().extension_keys("profile_kind"))
    return sorted(found)


def _type_schema(spec: str) -> dict[str, Any]:
    if spec in ("str",):
        return {"type": "string"}
    if spec == "int":
        return {"type": "integer"}
    if spec in ("float", "number"):
        return {"type": "number"}
    if spec == "bool":
        return {"type": "boolean"}
    if spec == "count":
        return {"type": "integer", "minimum": 0}
    if spec == "dict":
        return {"type": "object"}
    if spec == "list":
        return {"type": "array"}
    if spec == "profile":
        return {"type": "string", "pattern": _PROFILE_REF_PATTERN}
    if spec.startswith("enum:"):
        return {"type": "string", "enum": spec[5:].split("|")}
    match = _LIST_RE.match(spec)
    if match:
        out: dict[str, Any] = {"type": "array", "items": {"type": "number"}, "x-unit": match.group(1)}
        if match.group(2):
            out["minItems"] = out["maxItems"] = int(match.group(2))
        return out
    return {"type": "number", "x-unit": spec}


def profile_schema(kind: str) -> dict[str, Any]:
    """The JSON Schema profile-<kind>-1 of a registered kind (nested objects for dotted keys)."""
    info = profile_kind(kind)
    props: dict[str, Any] = {
        "kind": {"type": "string", "enum": [kind]},
        "id": {"type": "string", "pattern": _ID_RE.pattern},
        "inherits": {
            "anyOf": [
                {"type": "string", "pattern": r"^([a-z][a-z0-9_]*:)?[A-Za-z0-9_][A-Za-z0-9_.\-]*$"},
                {"type": "null"},
            ]
        },
        "source": {"type": "string"},
        "notes": {"type": "string"},
    }
    for key, spec in info.keys.items():
        parts = key.split(".")
        node = props
        for parent in parts[:-1]:
            holder = node.setdefault(parent, {"type": "object", "properties": {}})
            holder.setdefault("properties", {})
            node = holder["properties"]
        node[parts[-1]] = _type_schema(spec)
    out: dict[str, Any] = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": f"CAD_For_AI {kind} profile",
        "description": info.doc,
        "type": "object",
        "properties": props,
        "additionalProperties": True,
    }
    if info.required:
        out["required"] = sorted(info.required)
    process = PROCESS_KEYS.get(kind)
    if process is not None:
        key, default, by_value = process
        # Annotation (enforced by load_profile): the dotted keys a profile file needs for each value of `key`.
        out["x-process-keys"] = {"key": key, "default": default, "keys": {v: list(k) for v, k in by_value.items()}}
    return out


# ---------------------------------------------------------------------------------------------------------------
# the built-in kinds

FIT_KEYS: tuple[str, ...] = tuple(
    f"fit.{joint}_mm" for joint in ("sliding", "running", "press", "snap", "pip_radial", "pip_face", "pip_bridge")
)

# kind -> (key, default value, value -> dotted keys a profile file of that value must have)
PROCESS_KEYS: dict[str, tuple[str, str, dict[str, tuple[str, ...]]]] = {
    "printer": (
        "process",
        "fdm",
        {
            "fdm": (
                "bed_mm",
                "nozzle_mm",
                "filament_mm",
                "layer_mm",
                "first_layer_mm",
                "line_width_mm.outer",
                "line_width_mm.inner",
                "line_width_mm.solid",
                "walls",
                "top_layers",
                "bottom_layers",
                "infill.density_ratio",
                "infill.pattern",
                "overhang_deg",
                "min_wall_mm",
                *FIT_KEYS,
            ),
            "sla": ("bed_mm", "layer_mm", "min_wall_mm", "min_drain_hole_mm", *FIT_KEYS),
            "sls": ("bed_mm", "layer_mm", "min_wall_mm", "min_escape_hole_mm", "min_clearance_mm", *FIT_KEYS),
            # powder-bed fusion of polymers with fusing agents (MJF) and of metals (DMLS, SLM): reserved check.mjf
            # and check.dmls (2.1) read these; a metal printer also states its self-supporting overhang
            "mjf": ("bed_mm", "layer_mm", "min_wall_mm", "min_escape_hole_mm", "min_clearance_mm", *FIT_KEYS),
            "dmls": ("bed_mm", "layer_mm", "min_wall_mm", "min_escape_hole_mm", "overhang_deg", *FIT_KEYS),
        },
    )
}

BUILTIN_KINDS: dict[str, tuple[dict[str, str], dict[str, str], str]] = {
    "printer": (
        {},
        {
            "process": "enum:fdm|sla|sls|mjf|dmls",
            "bed_mm": "mm[3]",
            "nozzle_mm": "mm",
            "filament_mm": "mm",
            "layer_mm": "mm",
            "first_layer_mm": "mm",
            "line_width_mm.outer": "mm",
            "line_width_mm.inner": "mm",
            "line_width_mm.solid": "mm",
            "walls": "count",
            "top_layers": "count",
            "bottom_layers": "count",
            "infill.density_ratio": "ratio",
            "infill.pattern": "str",
            "overhang_deg": "deg",
            "bridge_max_mm": "mm",
            "min_wall_mm": "mm",
            "min_hole_mm": "mm",
            "elephant_foot_mm": "mm",
            "min_drain_hole_mm": "mm",
            "min_escape_hole_mm": "mm",
            "min_clearance_mm": "mm",
            "pixel_um": "um",
            **dict.fromkeys(FIT_KEYS, "mm"),
        },
        "3D printer: process fdm|sla|sls|mjf|dmls, build volume, layers, lines, walls, infill, rules, fits",
    ),
    "material": (
        {"density_g_cm3": "g_cm3"},
        {
            "e_mpa": "mpa",
            "g_mpa": "mpa",
            "poisson_ratio": "ratio",
            "yield_mpa": "mpa",
            "uts_mpa": "mpa",
            "elongation_pct": "pct",
            "alpha_per_c": "per_c",
            "conductivity_w_per_m_k": "w_per_m_k",
            "max_service_degc": "degc",
            "shrink_pct": "pct",
            "uncertainty_ratio": "ratio",
            "fdm.e_z_ratio": "ratio",
            "fdm.e_across_ratio": "ratio",
            "fdm.bond_strength_ratio": "ratio",
            "fdm.nozzle_degc": "degc",
            "fdm.bed_degc": "degc",
        },
        "material: density, elastic constants, strengths, thermal data, FDM factors and the spread of the values",
    ),
    "sheet": (
        {"thickness_mm": "mm"},
        {
            "bend_radius_mm": "mm",
            "k_factor": "float",
            "material": "profile",
            "surface": "enum:inside|outside|mid|neutral",
            "gauge": "str",
            "min_flange_mm": "mm",
            "min_hole_d_mm": "mm",
            "min_hole_to_bend_mm": "mm",
            "min_hole_to_edge_mm": "mm",
            "relief_width_mm": "mm",
            "relief_depth_mm": "mm",
        },
        "sheet stock and bending: thickness, inside bend radius, K-factor, material and design-rule minimums",
    ),
    "machine": (
        {},
        {
            "process": "enum:mill|router|lathe",
            "axes": "count",
            "travel_mm": "mm[3]",
            "max_spindle_rpm": "rpm",
            "spindle_w": "w",
            "feed_mm_s": "mm_s",
            "tools": "list",
            "max_depth_width_ratio": "ratio",
            "min_wall_mm": "mm",
            "min_inner_radius_mm": "mm",
            "rate_money_per_h": "money_per_h",
        },
        "CNC machine: process, axes, travel, spindle, default tools and machining rule limits",
    ),
    "tool": (
        {"d_mm": "mm"},
        {
            "type": "enum:endmill|ballmill|bullnose|drill|chamfer|vbit|engraver|tap",
            "flutes": "count",
            "flute_length_mm": "mm",
            "length_mm": "mm",
            "shank_d_mm": "mm",
            "corner_r_mm": "mm",
            "tip_angle_deg": "deg",
            "material": "str",
        },
        "cutting tool: type, diameter, flutes and reach",
    ),
    "molding": (
        {},
        {
            "material": "profile",
            "nominal_wall_mm": "mm",
            "min_wall_mm": "mm",
            "max_wall_mm": "mm",
            "min_draft_deg": "deg",
            "max_wall_ratio": "ratio",
            "max_thick_ratio": "ratio",
            "min_corner_r_ratio": "ratio",
            "shrink_pct": "pct",
        },
        "injection moulding rules: material, walls, draft, thick zones, corner radii and shrinkage",
    ),
    "cut2d": (
        {"kerf_mm": "mm"},
        {
            "process": "enum:laser|plasma|waterjet|router",
            "material": "profile",
            "thickness_mm": "mm",
            "max_thickness_mm": "mm",
            "min_feature_mm": "mm",
            "min_web_mm": "mm",
            "min_hole_d_mm": "mm",
            "pierce_s": "s",
            "speed_mm_s": "mm_s",
            "power_w": "w",
            "bed_mm": "mm[2]",
            "rate_money_per_h": "money_per_h",
        },
        "2D cutting (laser, plasma, waterjet, router): kerf, minimum features and webs, pierce time and speed",
    ),
    "slicer": (
        {"slicer": "str"},
        {"version": "str", "printer": "profile", "material": "profile", "settings": "dict"},
        "slicer preset: the slicer it is for and its native process settings",
    ),
}


def _register_builtins() -> None:
    for kind, (required, optional, doc) in BUILTIN_KINDS.items():
        _register(kind, required, optional, doc, __name__)


# ---------------------------------------------------------------------------------------------------------------
# loading


def _split_ref(ref: str) -> tuple[str, str]:
    if not isinstance(ref, str) or ":" not in ref:
        raise CadError(
            "E_PROFILE_NOT_FOUND",
            f"{ref!r} is not a profile ref",
            "write <kind>:<id>, for example material:pla",
            param="profile",
        )
    kind, _, pid = ref.partition(":")
    if not _KIND_RE.match(kind) or not _ID_RE.match(pid):
        raise CadError(
            "E_PROFILE_NOT_FOUND",
            f"{ref!r} is not a profile ref",
            "write <kind>:<id> with [a-z0-9_] kinds and [A-Za-z0-9_.-] ids, for example printer:fdm_generic_0.4",
        )
    return kind, pid


def _find(kind: str, pid: str) -> tuple[Path, str] | None:
    from cad_for_ai.core.resources import search_dirs

    for source, base in search_dirs("profiles"):
        path = base / kind / f"{pid}.json"
        if path.is_file():
            return path, source
    return None


def _read(path: Path) -> Any:
    from cad_for_ai.core.workspace import read_bytes

    raw = read_bytes(path)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CadError(
            "E_PROFILE_INVALID", f"{path.name}: not valid UTF-8 JSON ({exc})", "fix the profile file's JSON syntax"
        ) from exc


def _deep_merge(base: Mapping[str, Any], over: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, Mapping) and isinstance(out.get(key), Mapping):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _stat(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns)


_MEMO: dict[tuple[str, str], tuple[tuple[tuple[str, str, Any], ...], Profile]] = {}
_MEMO_LOCK = threading.Lock()


def load_profile(ref: str) -> Profile:
    """Load "<kind>:<id>". Search order: workspace cadforai_profiles/ > user config dir profiles/ > plugin data >
    package data; "inherits" chains deep-merged; cycles or missing required keys -> E_PROFILE_INVALID (every problem
    listed); unknown -> E_PROFILE_NOT_FOUND."""
    from cad_for_ai.core.ctx import overlay_profile
    from cad_for_ai.core.reads import ABSENT, UNSURE, record

    found = overlay_profile(ref)
    if found is not None:
        record(f"profile:{ref}", str(getattr(found, "digest", "")))
        return found  # type: ignore[no-any-return]
    kind, pid = _split_ref(ref)
    info = profile_kind(kind)
    key = (ref, _scope())
    with _MEMO_LOCK:
        memo = _MEMO.get(key)
    profile = memo[1] if memo is not None and _still_current(kind, memo[0]) else None
    if profile is None:
        try:
            chain = _chain(kind, pid)
            profile = _build(info, kind, pid, chain)
        except CadError as err:  # an op that goes on without the profile depends on it staying away
            record(f"profile:{ref}", ABSENT if err.code == "E_PROFILE_NOT_FOUND" else UNSURE)
            raise
        files = tuple((cid, str(path), _stat(path)) for cid, path, _, _ in chain)
        with _MEMO_LOCK:
            if len(_MEMO) > 256:
                _MEMO.clear()
            _MEMO[key] = (files, profile)
    record(f"profile:{ref}", profile.digest)
    return profile


def _still_current(kind: str, files: tuple[tuple[str, str, Any], ...]) -> bool:
    """True when every file of a memoised chain is still the one the search order finds, unchanged."""
    for cid, path, stat in files:
        located = _find(kind, cid)
        if located is None or str(located[0]) != path or _stat(located[0]) != stat:
            return False
    return True


def _scope() -> str:
    from cad_for_ai.core.workspace import current_or_find

    return str(current_or_find().root)


def _chain(kind: str, pid: str) -> list[tuple[str, Path, str, Any]]:
    """[(id, path, source, data)] from the profile up its inherits chain; problems raise one E_PROFILE_INVALID."""
    located = _find(kind, pid)
    if located is None:
        known = [r.split(":", 1)[1] for r, _ in list_profiles(kind)]
        raise CadError(
            "E_PROFILE_NOT_FOUND",
            f"no profile {kind}:{pid}",
            f"list profiles with: cadforai profile ls {kind}",
            allowed=[f"{kind}:{k}" for k in known][:20],
            did_you_mean=[f"{kind}:{k}" for k in difflib.get_close_matches(pid, known, n=3, cutoff=0.6)],
        )
    chain: list[tuple[str, Path, str, Any]] = []
    seen: list[str] = []
    current: tuple[Path, str] | None = located
    current_id = pid
    problems: list[str] = []
    while current is not None:
        path, source = current
        data = _read(path)
        if not isinstance(data, Mapping):
            raise CadError("E_PROFILE_INVALID", f"{kind}:{current_id}: the file is not a JSON object", "fix it")
        chain.append((current_id, path, source, data))
        seen.append(current_id)
        parent = data.get("inherits")
        if parent is None:
            break
        if not isinstance(parent, str) or not parent:
            problems.append(f"{kind}:{current_id}: inherits must be a profile id or null")
            break
        pkind, _, parent_id = parent.rpartition(":")
        if pkind and pkind != kind:
            problems.append(f"{kind}:{current_id}: inherits {parent} is another kind")
            break
        if parent_id in seen:
            problems.append(f"{kind}: inherits cycle " + " -> ".join([*seen, parent_id]))
            break
        current = _find(kind, parent_id)
        if current is None:
            problems.append(f"{kind}:{current_id}: inherits {kind}:{parent_id}, which does not exist")
            break
        current_id = parent_id
    if problems:
        raise CadError("E_PROFILE_INVALID", "; ".join(problems), "fix the inherits chain of the profile files")
    return chain


def _build(info: ProfileKind, kind: str, pid: str, chain: list[tuple[str, Path, str, Any]]) -> Profile:
    merged: dict[str, Any] = {}
    for _, _, _, data in reversed(chain):
        merged = _deep_merge(merged, data)
    own = chain[0][3]
    merged["inherits"] = own.get("inherits")
    if "source" in own:
        merged["source"] = own["source"]
    merged["kind"] = own.get("kind", kind)
    merged["id"] = own.get("id", pid)
    problems = validate_profile(info, merged, pid)
    if problems:
        shown = problems[:12]
        more = f"; and {len(problems) - len(shown)} more" if len(problems) > len(shown) else ""
        raise CadError(
            "E_PROFILE_INVALID",
            f"{kind}:{pid}: " + "; ".join(shown) + more,
            "fix the listed keys of the profile file (or of the profile it inherits)",
        )
    _, path, source, _ = chain[0]
    return Profile(
        kind=kind,
        id=pid,
        data=MappingProxyType(merged),
        source=source,
        path=_display_path(path, source),
        digest=_digest(merged),
    )


def validate_profile(
    info: ProfileKind, data: Mapping[str, Any], pid: str | None = None, *, process_keys: bool = True
) -> list[str]:
    """Every problem of a merged profile: kind and id consistency, required keys, the keys of its process
    (PROCESS_KEYS; profile files only: process_keys=False checks the schema alone, as for testing.profile
    overlays), and the units and types of every declared key."""
    from cad_for_ai.core.schemas import problems as schema_problems

    out: list[str] = []
    if data.get("kind") not in (None, info.kind):
        out.append(f"kind is {data.get('kind')!r}, but the file is a {info.kind} profile")
    if pid is not None and data.get("id") not in (None, pid):
        out.append(f"id is {data.get('id')!r}, but the file is named {pid}.json")
    for found in schema_problems(dict(data), profile_schema(info.kind)):
        out.append(found.replace("$.", "", 1))
    for key in info.required_keys:
        if not _lookup(data, key)[0] and f"{key.split('.')[0]}: missing" not in out:
            out.append(f"{key}: missing")
    process = PROCESS_KEYS.get(info.kind) if process_keys else None
    if process is not None:
        pkey, default, by_value = process
        value = data.get(pkey, default)
        for key in by_value.get(str(value), ()):
            if not _lookup(data, key)[0]:
                out.append(f"{key}: missing (required for {pkey} {value})")
    return out


def _digest(data: Mapping[str, Any]) -> str:
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _display_path(path: Path, source: str) -> str:
    from cad_for_ai.core.resources import package_data_dir
    from cad_for_ai.core.workspace import current_or_find

    if source == "workspace":
        return current_or_find().rel(path)
    if source == "package":
        try:
            return "cad_for_ai/data/" + path.relative_to(package_data_dir()).as_posix()
        except ValueError:
            pass
    return path.as_posix()


def profile_digest(ref: str) -> str:
    """The digest of profile `ref` as visible now (an overlay's, else the loaded file chain's)."""
    from cad_for_ai.core.ctx import overlay_profile

    found = overlay_profile(ref)
    if found is not None:
        return str(getattr(found, "digest", ""))
    return load_profile(ref).digest


def list_profiles(kind: str | None = None) -> list[tuple[str, str]]:
    """Every visible profile as (ref "<kind>:<id>", source), optionally of one kind."""
    from cad_for_ai.core.ctx import _OVERLAY_LOCK, _PROFILES
    from cad_for_ai.core.resources import search_dirs

    wanted = [kind] if kind is not None else kinds()
    seen: dict[str, str] = {}
    with _OVERLAY_LOCK:
        for ref, _ in reversed(_PROFILES):
            k = ref.split(":", 1)[0]
            if k in wanted:
                seen.setdefault(ref, "test")
    for source, base in search_dirs("profiles"):
        for k in wanted:
            folder = base / k
            if not folder.is_dir():
                continue
            for path in sorted(folder.glob("*.json")):
                if _ID_RE.match(path.stem):
                    seen.setdefault(f"{k}:{path.stem}", source)
    return sorted(seen.items())


_register_builtins()
