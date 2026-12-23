"""The plugin loader (section 7.1).

Sources, in order: built-in modules under cad_for_ai.ops (origin "builtin", found by the registry's package walk);
installed distributions (entry-point group "cad_for_ai.plugins", each value a Plugin); workspace directories (config
plugins.dirs, default cadforai_plugins/): *.py files except test_*.py, conftest.py and _*.py, named after the stem
([a-z][a-z0-9_]* else E_PLUGIN), loaded as module cadforai_ws_plugins.<stem> with
importlib.util.spec_from_file_location (sys.path is never changed), and *.cadforai.json|yaml files with an `op:`
header as composite ops through the registered op loaders; CADFORAI_PLUGIN_PATH and --plugin PATH; a pipeline's
plugins: list. Load policy: CLI all sources; MCP stdio all unless allow_plugins is false; MCP HTTP built-ins and
distributions only unless --allow-plugins (callers pass allow_files). A plugin that fails to import is listed as
broken with E_PLUGIN and a log path; the registry keeps working. A plugin declaring another api is skipped with
E_PLUGIN_INCOMPATIBLE.

Only distributions enter the warm manifest: the registry's cold build calls load_plugins() without a workspace, and
file plugins (whose module names cannot be imported by name in another process) are loaded per process by
load_plugins(workspace=...) or load_file(...) and merged into the registry in memory. Loading is idempotent: an
unchanged file is not executed again (its ops are registered into the active registry again), a changed file is.
"""

from __future__ import annotations

import contextlib
import fnmatch
import hashlib
import importlib
import importlib.util
import json
import os
import re
import sys
import threading
import traceback
import types
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

__all__ = [
    "ENTRY_POINT_GROUP",
    "WS_PLUGIN_PACKAGE",
    "PluginRecord",
    "files_allowed",
    "forget_file",
    "load_file",
    "load_plugins",
    "loaded_files",
    "plugin_data_dirs",
    "records",
]

ENTRY_POINT_GROUP = "cad_for_ai.plugins"
WS_PLUGIN_PACKAGE = "cadforai_ws_plugins"
_STEM_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_COMPOSITE_SUFFIXES = (".cadforai.json", ".cadforai.yaml", ".cadforai.yml")


@dataclass(frozen=True)
class PluginRecord:
    """One plugin as `cadforai plugin ls` and `cadforai doctor` show it."""

    name: str
    origin: str  # "dist:<name>==<ver>" | "file:<path>#<sha8>" | "composite:<path>#<sha8>"
    status: Literal["ok", "broken", "incompatible", "restricted"]
    ops: tuple[str, ...] = ()
    domains: tuple[str, ...] = ()
    modules: tuple[str, ...] = ()
    error: str | None = None  # E_PLUGIN / E_PLUGIN_INCOMPATIBLE message
    log: str | None = None  # workspace-relative log path of a broken plugin


@dataclass
class _FileState:
    path: Path
    digest: str
    module: str | None  # None for composite ops
    record: PluginRecord


_LOCK = threading.RLock()
_RECORDS: dict[str, PluginRecord] = {}  # "dist:<entry point>" or "file:<resolved path>" -> record
_FILES: dict[Path, _FileState] = {}
_FILE_ROOTS: dict[Path, Path] = {}  # files discovered through a project's plugin directories
_STEMS: dict[str, Path] = {}
_DATA_DIRS: dict[str, tuple[Path, ...]] = {}
_WORKSPACE: list[Path] = []  # the workspace of the last load_plugins(workspace=...) (display paths)


def records() -> list[PluginRecord]:
    """Every plugin loaded (or found broken) in this process, distributions first."""
    with _LOCK:
        return sorted(_RECORDS.values(), key=lambda r: (not r.origin.startswith("dist:"), r.name))


def loaded_files(*, include_workspace: bool = True) -> list[Path]:
    """The plugin files loaded successfully in this process (pool workers and job runners load the same ones)."""
    with _LOCK:
        return [
            s.path
            for s in _FILES.values()
            if s.record.status == "ok" and (include_workspace or s.path not in _FILE_ROOTS)
        ]


def workspace_files(root: Path) -> list[Path]:
    """Include skipped and broken plugins so a session change also clears their diagnostics."""
    project = root.resolve()
    with _LOCK:
        return [p for p, r in _FILE_ROOTS.items() if r == project]


def plugin_data_dirs() -> list[Path]:
    """The data directories of the loaded distribution plugins (Plugin.data: profiles/ std/ rules/ quirks/ tools/
    ops/*.cadforai.json), for core.resources' search order."""
    with _LOCK:
        return [d for dirs in _DATA_DIRS.values() for d in dirs]


# ---------------------------------------------------------------------------------------------------------------
# helpers


def _register(module: str) -> list[str]:
    """Register every op of `module` into the active registry (again: the registry may have changed since the
    module was imported) and return their names."""
    from cad_for_ai.core.op import specs_of_module
    from cad_for_ai.core.registry import active

    names = []
    for spec in specs_of_module(module):
        active().register(spec)
        names.append(spec.name)
    return names


def _display(path: Path) -> str:
    for root in _WORKSPACE[-1:]:
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            pass
    return path.as_posix()


def _write_log(key: str, text: str) -> str | None:
    """The traceback of a broken plugin in .cadforai/logs/p-<hex>.txt (core.log); None without a workspace."""
    try:
        from cad_for_ai.core.log import write_log

        rid = "p:" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:8]
        return write_log(rid, text)
    except Exception:  # noqa: BLE001 - incl. NotImplementedError: the record keeps the short error text
        return None


def _broken(key: str, name: str, origin: str, exc: BaseException | str, modules: Sequence[str] = ()) -> PluginRecord:
    if isinstance(exc, BaseException):
        detail = f"{type(exc).__name__}: {exc}"
        log = _write_log(key, "".join(traceback.format_exception(exc)))
    else:
        detail, log = exc, None
    detail = " ".join(detail.split())[:300]
    return PluginRecord(name, origin, "broken", modules=tuple(modules), error=f"E_PLUGIN: {detail}", log=log)


def _ensure_package() -> None:
    if WS_PLUGIN_PACKAGE not in sys.modules:
        pkg = types.ModuleType(WS_PLUGIN_PACKAGE, "Workspace plugin files loaded by cad_for_ai.plugins.loader.")
        pkg.__path__ = []
        sys.modules[WS_PLUGIN_PACKAGE] = pkg


# ---------------------------------------------------------------------------------------------------------------
# distributions


def _entry_points() -> list[Any]:
    """The installed plugins' entry points (one scan per process, shared with the registry's manifest key)."""
    from cad_for_ai.core.registry import _entry_points as scan

    return scan()


def _data_dirs(plugin: Any, ep: Any) -> tuple[Path, ...]:
    out: list[Path] = []
    top = str(getattr(ep, "module", "") or ep.value.split(":")[0]).split(".")[0]
    for entry in getattr(plugin, "data", ()) or ():
        candidate: Path | None = None
        try:
            found = importlib.util.find_spec(entry)
            if found is not None and found.submodule_search_locations:
                candidate = Path(next(iter(found.submodule_search_locations)))
        except (ImportError, ValueError):
            candidate = None
        if candidate is None:
            base = importlib.util.find_spec(top)
            if base is not None and base.submodule_search_locations:
                candidate = Path(next(iter(base.submodule_search_locations))) / entry
        if candidate is not None and candidate.is_dir():
            out.append(candidate)
    return tuple(out)


def _load_dist(ep: Any) -> PluginRecord:
    from cad_for_ai import API_VERSION
    from cad_for_ai.core.extensions import Plugin
    from cad_for_ai.core.op import loading_origin

    dist = getattr(ep, "dist", None)
    origin = f"dist:{getattr(dist, 'name', ep.name)}=={getattr(dist, 'version', '0')}"
    key = f"dist:{ep.name}"
    try:
        obj = ep.load()
        plugin = obj() if callable(obj) and not isinstance(obj, Plugin) else obj
        if not isinstance(plugin, Plugin):
            raise TypeError(f"entry point {ep.name} does not resolve to a cad_for_ai Plugin")
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - a broken plugin (even one calling sys.exit) is E_PLUGIN
        return _broken(key, ep.name, origin, exc)
    if str(plugin.api) != API_VERSION:
        return PluginRecord(
            plugin.name,
            origin,
            "incompatible",
            domains=tuple(plugin.domains),
            modules=tuple(plugin.modules),
            error=f"E_PLUGIN_INCOMPATIBLE: plugin api {plugin.api}, core api {API_VERSION}",
        )
    ops: list[str] = []
    try:
        with loading_origin(origin):
            for module in plugin.modules:
                importlib.import_module(module)
        for module in plugin.modules:
            ops += _register(module)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - a broken plugin (even one calling sys.exit) is E_PLUGIN
        return _broken(key, plugin.name, origin, exc, plugin.modules)
    with _LOCK:
        _DATA_DIRS[key] = _data_dirs(plugin, ep)
    return PluginRecord(
        plugin.name, origin, "ok", ops=tuple(ops), domains=tuple(plugin.domains), modules=tuple(plugin.modules)
    )


# ---------------------------------------------------------------------------------------------------------------
# files


def _load_py(path: Path) -> PluginRecord:
    from cad_for_ai.core.imports import in_turn
    from cad_for_ai.core.op import loading_origin

    key = f"file:{path.as_posix()}"
    stem = path.stem
    try:
        data = path.read_bytes()
    except OSError as exc:
        return _broken(key, stem, f"file:{_display(path)}", exc)
    digest = hashlib.sha256(data).hexdigest()
    origin = f"file:{_display(path)}#{digest[:8]}"
    if not _STEM_RE.match(stem):
        return _broken(key, stem, origin, f"plugin file names match [a-z][a-z0-9_]*; rename {path.name}")
    module_name = f"{WS_PLUGIN_PACKAGE}.{stem}"
    with _LOCK:
        other = _STEMS.get(stem)
        if other is not None and other != path:
            return _broken(key, stem, origin, f"a plugin named {stem} is already loaded from {_display(other)}")
        state = _FILES.get(path)
        if state is not None and state.digest == digest and module_name in sys.modules:
            if state.record.status == "ok":
                _register(module_name)
            return state.record
        _ensure_package()
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            return _broken(key, stem, origin, f"cannot load {path.name} as a module")
        module = importlib.util.module_from_spec(spec)
        previous = sys.modules.get(module_name)
        sys.modules[module_name] = module
        try:
            with in_turn(prepare=False), loading_origin(origin, digest=digest):
                # Execute the exact bytes that identified this version. Timestamp bytecode
                # caches cannot distinguish equal-size edits made in the same second.
                exec(compile(data, str(path), "exec", dont_inherit=True), module.__dict__)  # noqa: S102 - approved file plugin
            ops = _register(module_name)
        except (Exception, SystemExit) as exc:  # noqa: BLE001 - a broken plugin (even one calling sys.exit) is E_PLUGIN
            if previous is not None:
                sys.modules[module_name] = previous
            else:
                sys.modules.pop(module_name, None)
            record = _broken(key, stem, origin, exc, (module_name,))
        else:
            record = PluginRecord(stem, origin, "ok", ops=tuple(ops), modules=(module_name,))
            _STEMS[stem] = path
        _FILES[path] = _FileState(path, digest, module_name, record)
        return record


def _is_composite(path: Path, text: str) -> bool:
    if path.name.endswith(".json"):
        try:
            data = json.loads(text)
        except ValueError:
            return True  # let the op loader report the syntax error
        return isinstance(data, dict) and "op" in data
    return re.search(r"^op\s*:", text, re.MULTILINE) is not None


def _load_composite(path: Path) -> PluginRecord | None:
    from cad_for_ai.core.op import loading_origin
    from cad_for_ai.core.registry import active

    key = f"file:{path.as_posix()}"
    try:
        data = path.read_bytes()
        text = data.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        return _broken(key, path.name, f"composite:{_display(path)}", exc)
    if not _is_composite(path, text):
        return None  # a pipeline or regression file, not a composite op
    digest = hashlib.sha256(data).hexdigest()
    origin = f"composite:{_display(path)}#{digest[:8]}"
    name = path.name.split(".")[0]
    with _LOCK:
        state = _FILES.get(path)
        if state is not None and state.digest == digest:
            return state.record
    reg = active()
    loaders = [reg.extension("op_loader", pattern) for pattern in reg.extension_keys("op_loader")]
    matching = [ld for ld in loaders if ld is not None and fnmatch.fnmatch(path.name, ld.pattern)]
    # the most specific pattern wins ("*.rt.cadforai.json" over the pipeline package's "*.cadforai.json"), whatever
    # order the loaders were registered in
    matching.sort(key=lambda ld: -sum(c not in "*?[]" for c in ld.pattern))
    if not matching:
        record = _broken(
            key, name, origin, f"no op loader handles {path.name} (the pipeline package registers *.cadforai.json)"
        )
    else:
        try:
            with loading_origin(origin):
                spec = matching[0].load(path)
            reg.register(spec)
            record = PluginRecord(spec.name, origin, "ok", ops=(spec.name,), modules=(spec.module,))
        except (Exception, SystemExit) as exc:  # noqa: BLE001 - a broken composite op is listed with E_PLUGIN
            record = _broken(key, name, origin, exc)
    with _LOCK:
        _FILES[path] = _FileState(path, digest, None, record)
    return record


def files_allowed() -> bool:
    """False when this process's environment forbids plugin files (CADFORAI_ALLOW_PLUGINS=0/false/no/off): the
    process-wide switch a server sets next to CADFORAI_ALLOW_SCRIPTS (core issue fix-agent/C1)."""
    raw = os.environ.get("CADFORAI_ALLOW_PLUGINS", "").strip().lower()
    return raw not in ("0", "false", "no", "off")


def load_file(path: Path) -> PluginRecord:
    """Load one workspace plugin file (*.py as cadforai_ws_plugins.<stem>, or a composite op file); a broken record
    naming E_SCRIPTS_DISABLED in a process where files_allowed() is false."""
    resolved = Path(path).resolve()
    key = f"file:{resolved.as_posix()}"
    if not files_allowed():
        return _broken(
            key,
            resolved.stem,
            f"file:{_display(resolved)}",
            "E_SCRIPTS_DISABLED: plugin files are disabled in this process (CADFORAI_ALLOW_PLUGINS)",
        )
    if resolved.name.endswith(_COMPOSITE_SUFFIXES):
        record = _load_composite(resolved)
        if record is None:
            record = _broken(key, resolved.name, f"composite:{_display(resolved)}", "the file has no op: header")
    elif resolved.suffix == ".py":
        if resolved.stem.startswith("test_") or resolved.stem == "conftest":
            record = _broken(key, resolved.stem, f"file:{_display(resolved)}", "test files are not plugins")
        else:
            record = _load_py(resolved)
    else:
        record = _broken(key, resolved.name, f"file:{_display(resolved)}", "plugins are *.py or *.cadforai.json files")
    with _LOCK:
        _RECORDS[key] = record
    return record


def _dir_files(d: Path) -> list[Path]:
    try:
        entries = sorted(d.iterdir(), key=lambda p: p.name)
    except OSError:
        return []
    out = []
    for p in entries:
        if not p.is_file():
            continue
        name = p.name
        if name.endswith(".py"):
            if name.startswith(("test_", "_")) or name == "conftest.py":
                continue
            out.append(p)
        elif name.endswith(_COMPOSITE_SUFFIXES):
            out.append(p)
    return out


def _load_source(entry: Path, out: list[PluginRecord]) -> None:
    if entry.is_dir():
        for p in _dir_files(entry):
            if p.name.endswith(_COMPOSITE_SUFFIXES):
                record = _load_composite(p.resolve())
                if record is None:
                    continue
                with _LOCK:
                    _RECORDS[f"file:{p.resolve().as_posix()}"] = record
                out.append(record)
            else:
                out.append(load_file(p))
    elif entry.exists():
        out.append(load_file(entry))
    else:
        key = f"file:{entry.as_posix()}"
        record = _broken(key, entry.name, f"file:{entry.as_posix()}", f"plugin path {entry.as_posix()} does not exist")
        with _LOCK:
            _RECORDS[key] = record
        out.append(record)


def _workspace_dirs(workspace: Path, *, restricted: bool | None = None) -> list[Path]:
    dirs: Sequence[str] = ("cadforai_plugins",)
    with contextlib.suppress(Exception):  # incl. NotImplementedError before config lands: the default directory
        from cad_for_ai.core.config import load_settings

        dirs = load_settings(workspace, restricted=restricted).plugin_dirs or dirs
    out = []
    for d in dirs:
        p = Path(d)
        out.append(p if p.is_absolute() else workspace / p)
    return out


def load_plugins(
    *,
    workspace: Path | None = None,
    extra_paths: Sequence[str] = (),
    allow_files: bool = True,
    restricted: bool | None = None,
) -> list[PluginRecord]:
    """Import every plugin of the sources above (allow_files=False: built-ins and installed distributions only) and
    return one record per plugin; never raises for a broken plugin.

    Distributions always load. With allow_files: the workspace's plugin dirs and CADFORAI_PLUGIN_PATH when
    `workspace` is given, and `extra_paths` (--plugin, a pipeline's plugins: list; files or directories). A process
    started with CADFORAI_ALLOW_PLUGINS=0 (an HTTP server, section 6) loads no file plugin at all: whatever a
    caller passes, file sources are left out (files_allowed())."""
    out: list[PluginRecord] = []
    for ep in _entry_points():
        record = _load_dist(ep)
        with _LOCK:
            _RECORDS[f"dist:{ep.name}"] = record
        out.append(record)
    sources: list[Path] = []
    if workspace is not None:
        from cad_for_ai.core import link

        root = Path(workspace).resolve()
        with _LOCK:
            _WORKSPACE[:] = [root]
        if restricted is None:
            restricted = link.restriction(root)
        if restricted:
            for path in _dir_files(root / "cadforai_plugins"):
                record = PluginRecord(path.stem, f"file:{_display(path)}", "restricted")
                with _LOCK:
                    _FILE_ROOTS[path.resolve()] = root
                    _RECORDS[f"file:{path.resolve().as_posix()}"] = record
                out.append(record)
        elif allow_files and files_allowed():
            for directory in _workspace_dirs(root, restricted=restricted):
                if directory.is_dir():
                    with _LOCK:
                        for item in _dir_files(directory):
                            _FILE_ROOTS[item.resolve()] = root
                    sources.append(directory)
        sources += [Path(p.strip()) for p in os.environ.get("CADFORAI_PLUGIN_PATH", "").split(os.pathsep) if p.strip()]
    if not allow_files or not files_allowed():
        return out
    sources += [Path(p) for p in extra_paths if str(p).strip()]
    seen: set[Path] = set()
    for entry in sources:
        resolved = entry.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        _load_source(resolved, out)
    return out


def forget_file(path: Path) -> None:
    """Drop a loaded file plugin from the loader's memory (its ops stay registered until the registry reloads)."""
    resolved = Path(path).resolve()
    with _LOCK:
        state = _FILES.pop(resolved, None)
        _FILE_ROOTS.pop(resolved, None)
        _RECORDS.pop(f"file:{resolved.as_posix()}", None)
        if state is not None and _STEMS.get(resolved.stem) == resolved:
            _STEMS.pop(resolved.stem, None)
        if state is not None and state.module:
            sys.modules.pop(state.module, None)
