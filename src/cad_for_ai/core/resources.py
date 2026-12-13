"""Data resources (section 4.13): profiles, standard tables, rule packs, quirks, tool data and the plugin index.

Package data lives in the plain folder cad_for_ai/data, read through importlib.resources.files("cad_for_ai") /
"data". Search order: workspace > user config dir > plugin data dirs > package data; every read records its digest as
a cache dependency (4.12).

Directories per area (`search_dirs`): profiles - <root>/cadforai_profiles/<kind>/, <config dir>/profiles/<kind>/,
<plugin data>/profiles/<kind>/, data/profiles/<kind>/; std, rules, quirks and tools - <root>/cadforai_profiles/<area>/,
<config dir>/profiles/<area>/, <plugin data>/<area>/, data/<area>/; index (the plugin index) - <cache dir>/ (a copy
refreshed on request), then data/. Plugin data dirs are the `Plugin.data` entries of installed distributions
(dotted package names or paths relative to the plugin's package).

Dependency recording: `load_json` and profiles.load_profile record "<area>:<name>" ("table:<name>" for std tables)
and "profile:<kind>:<id>" with their digests into the recorder the runtime installs around each op run
(`recording`), so cached results are invalidated by edited data (4.12). testing.table overlays come first for std
tables; their digest is the sha256 of their canonical JSON, a file's digest is the sha256 of its bytes.
"""

from __future__ import annotations

import contextlib
import contextvars
import difflib
import hashlib
import importlib.util
import json
import re
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal

from cad_for_ai.core.errors import CadError

__all__ = [
    "AREAS",
    "DataArea",
    "data_digest",
    "dep_key",
    "find_data",
    "list_data",
    "load_json",
    "package_data_dir",
    "plugin_data_dirs",
    "record",
    "recording",
    "search_dirs",
]

DataArea = Literal["profiles", "std", "rules", "quirks", "tools", "index"]
AREAS: tuple[str, ...] = ("profiles", "std", "rules", "quirks", "tools", "index")
# Schemas data files are validated against on load, when their owner has registered them (7.5).
AREA_SCHEMAS = {"std": "std-table-1", "rules": "rules-1", "index": "plugin-index-1"}

_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]*(/[A-Za-z0-9_][A-Za-z0-9_.\-]*)?$")
_RECORDER: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar("cadforai_deps", default=None)


# ---------------------------------------------------------------------------------------------------------------
# dependency recording


@contextlib.contextmanager
def recording(deps: dict[str, str]) -> Iterator[dict[str, str]]:
    """Record the digests of data and profiles read inside the block into `deps` (the runtime's op runs)."""
    token = _RECORDER.set(deps)
    try:
        yield deps
    finally:
        _RECORDER.reset(token)


def record(key: str, digest: str) -> None:
    """Record one dependency digest into the active recorder (no-op outside an op run)."""
    deps = _RECORDER.get()
    if deps is not None and digest:
        deps[key] = digest


def dep_key(area: str, name: str) -> str:
    """The dependency key of a data file: "table:<name>" for std tables, else "<area>:<name>"."""
    return f"table:{name}" if area == "std" else f"{area}:{name}"


# ---------------------------------------------------------------------------------------------------------------
# directories


def package_data_dir() -> Path:
    """cad_for_ai/data (a plain folder in the wheel and the source tree)."""
    try:
        from importlib.resources import files

        found = files("cad_for_ai") / "data"
        return Path(str(found))
    except (ImportError, TypeError, ValueError):
        return Path(__file__).resolve().parent.parent / "data"


_PLUGIN_DIRS: list[tuple[str, Path]] | None = None
_PLUGIN_LOCK = threading.Lock()


def plugin_data_dirs(*, refresh: bool = False) -> list[tuple[str, Path]]:
    """(plugin name, directory) of every `Plugin.data` entry of the installed distributions (entry-point group
    cad_for_ai.plugins), memoised per process; broken plugins are skipped (the registry reports them)."""
    global _PLUGIN_DIRS
    with _PLUGIN_LOCK:
        if _PLUGIN_DIRS is not None and not refresh:
            return list(_PLUGIN_DIRS)
    found: list[tuple[str, Path]] = []
    try:
        from cad_for_ai.core.registry import _entry_points

        points = _entry_points()
    except Exception:  # noqa: BLE001 - broken metadata: no plugin data
        points = []
    from cad_for_ai.core.extensions import Plugin

    for ep in points:
        plugin = _load_plugin(ep)
        if not isinstance(plugin, Plugin):
            continue
        base = _plugin_base(ep)
        for entry in plugin.data:
            folder = _data_entry(str(entry), base)
            if folder is not None and folder.is_dir():
                found.append((f"plugin:{plugin.name}", folder))
    try:  # distributions the plugin loader loaded in this process (core-runtime-run's plugins.loader)
        from cad_for_ai.plugins.loader import plugin_data_dirs as loaded_dirs

        known = {str(d) for _, d in found}
        found += [("plugin", Path(d)) for d in loaded_dirs() if str(d) not in known and Path(d).is_dir()]
    except (ImportError, NotImplementedError, AttributeError):
        pass
    with _PLUGIN_LOCK:
        _PLUGIN_DIRS = found
    return list(found)


def _load_plugin(ep: Any) -> Any:
    from cad_for_ai.core.extensions import Plugin

    try:
        plugin = ep.load()
        if callable(plugin) and not isinstance(plugin, Plugin):
            plugin = plugin()
    except Exception:  # noqa: BLE001 - a broken plugin contributes no data (the registry lists it as broken)
        return None
    return plugin


def _plugin_base(ep: Any) -> Path | None:
    module = str(getattr(ep, "module", "") or str(getattr(ep, "value", "")).split(":")[0])
    top = module.split(".")[0]
    try:
        spec = importlib.util.find_spec(top)
    except (ImportError, ValueError):
        return None
    if spec is None:
        return None
    locations = list(spec.submodule_search_locations or [])
    if locations:
        return Path(locations[0])
    return Path(spec.origin).parent if spec.origin else None


def _data_entry(entry: str, base: Path | None) -> Path | None:
    if "/" not in entry and "\\" not in entry and re.match(r"^[A-Za-z_][A-Za-z0-9_.]*$", entry):
        try:
            spec = importlib.util.find_spec(entry)
        except (ImportError, ValueError):
            spec = None
        if spec is not None and spec.submodule_search_locations:
            return Path(next(iter(spec.submodule_search_locations)))
    path = Path(entry)
    if path.is_absolute():
        return path
    return base / path if base is not None else None


def search_dirs(area: str, workspace: Any = None) -> list[tuple[str, Path]]:
    """(source, directory) in search order for `area`: workspace, user config dir, plugin data, package data
    (profiles directories hold one folder per kind)."""
    from cad_for_ai.core import paths
    from cad_for_ai.core.workspace import PROFILES_DIR, current_or_find

    _check_area(area)
    pkg = package_data_dir()
    if area == "index":
        return [("user", paths.cache_dir()), ("package", pkg)]
    ws = workspace if workspace is not None else current_or_find()
    if area == "profiles":
        return [
            ("workspace", ws.root / PROFILES_DIR),
            ("user", paths.config_dir() / "profiles"),
            *[(name, d / "profiles") for name, d in plugin_data_dirs()],
            ("package", pkg / "profiles"),
        ]
    return [
        ("workspace", ws.root / PROFILES_DIR / area),
        ("user", paths.config_dir() / "profiles" / area),
        *[(name, d / area) for name, d in plugin_data_dirs()],
        ("package", pkg / area),
    ]


def _check_area(area: str) -> None:
    if area not in AREAS:
        raise CadError(
            "E_PARAM_RANGE",
            f"unknown data area {area!r}",
            "use one of the areas listed in allowed",
            allowed=list(AREAS),
            did_you_mean=difflib.get_close_matches(str(area), list(AREAS), n=3, cutoff=0.6),
        )


def _file_name(name: str) -> str:
    if not isinstance(name, str) or ".." in name or not _NAME_RE.match(name.removesuffix(".json")):
        raise CadError(
            "E_REF_SYNTAX",
            f"data name {name!r} must be a plain file name ([A-Za-z0-9_.-], no '..')",
            "pass the table, rule pack or data file name without a path",
        )
    return name if name.endswith(".json") else name + ".json"


# ---------------------------------------------------------------------------------------------------------------
# lookup and loading


def find_data(area: DataArea, name: str) -> Path:
    """The file `name` of data area `area` by the search order above; missing -> the caller's not-found error
    (raised here as E_REF_NOT_FOUND with the names that exist)."""
    file = _file_name(name)
    for _, base in search_dirs(area):
        path = base / file
        if path.is_file():
            return path
    known = list_data(area)
    raise CadError(
        "E_REF_NOT_FOUND",
        f"no {area} data named {name!r}",
        f"use a name listed in allowed, or add {area}/{file} to the workspace's cadforai_profiles/",
        allowed=known[:30],
        did_you_mean=difflib.get_close_matches(name, known, n=3, cutoff=0.6),
    )


def list_data(area: DataArea) -> list[str]:
    """Every visible file name (without .json) of a data area (profiles: "<kind>/<id>")."""
    names: set[str] = set()
    for _, base in search_dirs(area):
        if not base.is_dir():
            continue
        pattern = "*/*.json" if area == "profiles" else "*.json"
        for path in base.glob(pattern):
            rel = path.relative_to(base).as_posix()
            names.add(rel[: -len(".json")])
    if area == "std":
        from cad_for_ai.core.ctx import _OVERLAY_LOCK, _TABLES

        with _OVERLAY_LOCK:
            names |= {n for n, _ in _TABLES}
    return sorted(names)


_TEXT: dict[str, tuple[Any, bytes]] = {}
_TEXT_LOCK = threading.Lock()
_VALIDATED: set[tuple[str, Any]] = set()


def _read_text(path: Path) -> bytes:
    from cad_for_ai.core.workspace import _stat_key, read_bytes

    key = str(path)
    st = _stat_key(path)
    with _TEXT_LOCK:
        found = _TEXT.get(key)
    if found is not None and found[0] == st:
        return found[1]
    data = read_bytes(path)
    with _TEXT_LOCK:
        if len(_TEXT) > 512:
            _TEXT.clear()
        _TEXT[key] = (st, data)
    return data


def _json_digest(data: Any) -> str:
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def load_json(area: str, name: str) -> Any:
    """Parse a data file found by `find_data` (same search order) and record its digest as a cache dependency.
    std tables registered with testing.table come first. Files of areas with a registered schema (std-table-1,
    rules-1, plugin-index-1) are validated on load (E_SCHEMA_INVALID listing every problem)."""
    if area == "std":
        from cad_for_ai.core.ctx import overlay_table

        overlay = overlay_table(name)
        if overlay is not None:
            record(dep_key(area, name), _json_digest(overlay))
            return overlay
    path = find_data(area, name)  # type: ignore[arg-type]
    raw = _read_text(path)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CadError(
            "E_SCHEMA_INVALID", f"{area}/{path.name}: not valid UTF-8 JSON ({exc})", "fix the data file's JSON"
        ) from exc
    _validate(area, path, data)
    from cad_for_ai.core.cache import file_digest

    record(dep_key(area, name), file_digest(path))
    return data


def _validate(area: str, path: Path, data: Any) -> None:
    schema = AREA_SCHEMAS.get(area)
    if schema is None:
        return
    from cad_for_ai.core.workspace import _stat_key

    key = (str(path), _stat_key(path))
    if key in _VALIDATED:
        return
    from cad_for_ai.core import schemas

    if schema not in schemas.schema_names():
        return
    schemas.validate(data, schema, source=f"{area}/{path.name}")
    _VALIDATED.add(key)


def data_digest(area: str, name: str) -> str:
    """The digest of data file `name` as visible now: a testing.table overlay's canonical-JSON digest for std
    tables, else the sha256 of the file found by the search order (E_REF_NOT_FOUND when none)."""
    if area == "std":
        from cad_for_ai.core.ctx import overlay_table

        overlay = overlay_table(name)
        if overlay is not None:
            return _json_digest(overlay)
    from cad_for_ai.core.cache import file_digest

    return file_digest(find_data(area, name))  # type: ignore[arg-type]
