"""Layered configuration (section 4.13): package defaults < user config.json < workspace cadforai.json < CADFORAI_*
environment < session defaults < pipeline defaults < call parameters.

`exclusive` groups (4.3) stop layers 2-6 from filling a parameter whose alternative was passed explicitly.
`cadforai config show --effective --why` prints every value with the layer it came from (Settings.sources).

`load_settings` merges layers 1-5 (pipeline defaults and call parameters are applied by core.execute): "settings"
keys and "timeouts_s" entries per key, "defaults" and "providers" per key, "tools" per tool and key, lists
(allow_roots, plugins.dirs) replaced whole. Both files are validated against config-1 (E_SCHEMA_INVALID listing every
problem); a malformed CADFORAI_* value is reported the same way. Results are memoised by the files' size and mtime,
the environment and the session layer.
"""

from __future__ import annotations

import contextlib
import contextvars
import copy
import json
import os
import threading
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field, fields
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.types import Detail

__all__ = [
    "ENV_VARS",
    "SETTINGS_KEYS",
    "Layer",
    "Settings",
    "SettingsView",
    "config_schema",
    "effective",
    "load_settings",
    "overlay",
    "setting_digest",
]

Layer = Literal["package", "user", "workspace", "env", "overlay", "session", "pipeline", "call"]

# Environment variables of layer 4.
ENV_VARS: tuple[str, ...] = (
    "CADFORAI_WORKSPACE",
    "CADFORAI_WORKERS",
    "CADFORAI_MAX_WORKERS",
    "CADFORAI_DETAIL",
    "CADFORAI_PLUGIN_PATH",
    "CADFORAI_DAEMON",
    "CADFORAI_ALLOW_SCRIPTS",
    "CADFORAI_ALLOW_PLUGINS",
)


@dataclass(frozen=True)
class Settings:
    """The effective configuration (what ctx.settings holds). Fields up to `timeouts_s` are the "settings" block of
    cadforai.json with their package defaults; the rest hold the other config sections and the environment."""

    workers: int | Literal["auto"] = "auto"
    cpus_per_worker: int = 2
    mem_budget_mb: int | Literal["auto"] = "auto"
    cache_gb: float = 2.0
    detail: Detail = "normal"
    budget_tokens: int = 600
    tess_tol_mm: float = 0.01
    tess_angle_deg: float = 2.0
    max_tris: int = 5_000_000
    unitless_files: str = "mm"
    currency: str = "USD"
    max_inline_mb: float = 20.0
    allow_scripts: bool = True
    allow_plugins: bool = True
    allow_roots: tuple[str, ...] = ()
    daemon: str = "auto"
    seed: int = 0
    timeouts_s: Mapping[str, float] = field(
        default_factory=lambda: MappingProxyType({"instant": 10.0, "fast": 60.0, "slow": 600.0, "heavy": 3600.0})
    )
    max_workers: int | None = None  # CADFORAI_MAX_WORKERS: caps every worker plan
    defaults: Mapping[str, Any] = field(
        default_factory=lambda: MappingProxyType({"printer": "printer:fdm_generic_0.4", "material": "material:pla"})
    )  # op parameter defaults ("defaults" section + session defaults)
    tools: Mapping[str, Mapping[str, Any]] = field(
        default_factory=lambda: MappingProxyType(
            {
                "orca": MappingProxyType({"exe": "auto"}),
                "prusa": MappingProxyType({"exe": "auto"}),
                "openscad": MappingProxyType({"exe": "auto"}),
            }
        )
    )
    plugin_dirs: tuple[str, ...] = ("cadforai_plugins",)  # "plugins": {"dirs": [...]}
    plugin_path: tuple[str, ...] = ()  # CADFORAI_PLUGIN_PATH (os.pathsep list) and --plugin
    providers: Mapping[str, str] = field(
        default_factory=lambda: MappingProxyType({})
    )  # interface -> provider op, e.g. "fe.modal": "x.myfe.modal"
    sources: Mapping[str, str] = field(
        default_factory=lambda: MappingProxyType({})
    )  # dotted key -> the Layer that set it (config show --why)


class SettingsView:
    """The settings as an op sees them (ctx.settings), its `defaults` with those of the recipes around the call. Every
    value it reads that the cache key does not hold (cache.KEY_SETTINGS) is noted in `deps` as "setting:<field>", or
    "setting:<field>.<name>" for one entry of defaults, tools, providers and the other sections, so a stored answer is
    not used after that value changed."""

    def __init__(self, settings: Any, deps: dict[str, str]) -> None:
        self._settings = settings
        self._deps = deps

    def __getattr__(self, name: str) -> Any:
        from cad_for_ai.core.cache import KEY_SETTINGS, value_digest
        from cad_for_ai.core.reads import note

        if name.startswith("_"):  # asked by copy and pickle before the view is set up
            raise AttributeError(name)
        value = getattr(self._settings, name)
        if name == "defaults":
            from cad_for_ai.core.execute import _defaults

            value = _defaults(self._settings)
        if name in KEY_SETTINGS or callable(value):
            return value
        if isinstance(value, Mapping):
            return _SectionView(name, value, self._deps)
        note(self._deps, f"setting:{name}", value_digest(value))
        return value

    def __repr__(self) -> str:
        return repr(self._settings)


class _SectionView(Mapping[str, Any]):
    """One section of a SettingsView: notes the entries looked up (also missing ones), or all when it is listed."""

    def __init__(self, field: str, data: Mapping[str, Any], deps: dict[str, str]) -> None:
        self._field = field
        self._data = data
        self._deps = deps

    def _note(self, key: str, value: Any) -> None:
        from cad_for_ai.core.cache import value_digest
        from cad_for_ai.core.reads import ABSENT, note

        note(self._deps, key, ABSENT if value is _MISSING else value_digest(value))

    def __getitem__(self, key: str) -> Any:
        value = self._data.get(key, _MISSING)
        self._note(f"setting:{self._field}.{key}", value)
        if value is _MISSING:
            raise KeyError(key)
        return value

    def __iter__(self) -> Iterator[str]:
        self._note(f"setting:{self._field}", self._data)
        return iter(self._data)

    def __len__(self) -> int:
        self._note(f"setting:{self._field}", self._data)
        return len(self._data)

    def __bool__(self) -> bool:  # `ctx.settings.defaults or {}` asks for no entry
        return bool(self._data)

    def copy(self) -> dict[str, Any]:
        """All entries, as the read-only mapping of the settings gives them."""
        return dict(self)


_MISSING = object()


def setting_digest(settings: Any, key: str, defaults: Mapping[str, Any]) -> str:
    """The digest of a dependency "setting:<key>" as `settings` has it now, and `defaults` for those of the call (ABSENT
    for an entry that is not set)."""
    from cad_for_ai.core.cache import value_digest
    from cad_for_ai.core.reads import ABSENT

    field, _, name = key.partition(".")
    value = defaults if field == "defaults" else getattr(settings, field, _MISSING)
    if name and value is not _MISSING:
        value = value.get(name, _MISSING) if isinstance(value, Mapping) else _MISSING
    return ABSENT if value is _MISSING else value_digest(value)


# The keys of the "settings" block (the Settings fields up to timeouts_s).
_FIELD_NAMES = [f.name for f in fields(Settings)]
SETTINGS_KEYS: tuple[str, ...] = tuple(_FIELD_NAMES[: _FIELD_NAMES.index("timeouts_s") + 1])
_TIMEOUT_KEYS = ("instant", "fast", "slow", "heavy")
_UNITLESS = ("mm", "cm", "m", "in", "ft")
_DAEMON = ("auto", "on", "off")


# ---------------------------------------------------------------------------------------------------------------
# config-1


def _auto_or_int(minimum: int) -> dict[str, Any]:
    return {"anyOf": [{"type": "integer", "minimum": minimum}, {"type": "string", "enum": ["auto"]}]}


def config_schema() -> dict[str, Any]:
    """The JSON Schema config-1 of cadforai.json and the user config.json."""
    number = {"type": "number"}
    settings = {
        "workers": _auto_or_int(1),
        "cpus_per_worker": {"type": "integer", "minimum": 1},
        "mem_budget_mb": _auto_or_int(1),
        "cache_gb": {"type": "number", "minimum": 0},
        "detail": {"type": "string", "enum": ["summary", "normal", "full"]},
        "budget_tokens": {"type": "integer", "minimum": 1},
        "tess_tol_mm": {"type": "number", "exclusiveMinimum": 0},
        "tess_angle_deg": {"type": "number", "exclusiveMinimum": 0, "maximum": 90},
        "max_tris": {"type": "integer", "minimum": 12},
        "unitless_files": {"type": "string", "enum": list(_UNITLESS)},
        "currency": {"type": "string", "pattern": "^[A-Z]{3}$"},
        "max_inline_mb": {"type": "number", "exclusiveMinimum": 0},
        "allow_scripts": {"type": "boolean"},
        "allow_plugins": {"type": "boolean"},
        "allow_roots": {"type": "array", "items": {"type": "string", "minLength": 1}},
        "daemon": {"type": "string", "enum": list(_DAEMON)},
        "seed": {"type": "integer"},
        "timeouts_s": {
            "type": "object",
            "properties": {k: {**number, "exclusiveMinimum": 0} for k in _TIMEOUT_KEYS},
            "additionalProperties": False,
        },
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "CAD_For_AI configuration (cadforai.json, user config.json)",
        "type": "object",
        "properties": {
            "cadforai": {"type": "integer", "enum": [1]},
            "settings": {"type": "object", "properties": settings, "additionalProperties": False},
            "defaults": {"type": "object", "description": "default values of op parameters with these names"},
            "tools": {
                "type": "object",
                "additionalProperties": {
                    "type": "object",
                    "properties": {
                        "exe": {"type": "string", "minLength": 1},
                        # arguments placed before the tool's own (a flatpak wrapper, a stand-in script in tests)
                        "args": {"type": "array", "items": {"type": "string"}},
                    },
                },
            },
            "plugins": {
                "type": "object",
                "properties": {"dirs": {"type": "array", "items": {"type": "string", "minLength": 1}}},
                "additionalProperties": False,
            },
            "providers": {"type": "object", "additionalProperties": {"type": "string", "minLength": 1}},
        },
        "additionalProperties": False,
    }


def _register_schema() -> None:
    from cad_for_ai.core.schemas import _register

    _register("config-1", config_schema, __name__)


_register_schema()


# ---------------------------------------------------------------------------------------------------------------
# layers


def _package_layer() -> dict[str, Any]:
    base = Settings()
    settings = {k: getattr(base, k) for k in SETTINGS_KEYS}
    settings["allow_roots"] = list(base.allow_roots)
    settings["timeouts_s"] = dict(base.timeouts_s)
    return {
        "settings": settings,
        "defaults": dict(base.defaults),
        "tools": {k: dict(v) for k, v in base.tools.items()},
        "plugins": {"dirs": list(base.plugin_dirs)},
        "providers": dict(base.providers),
    }


def _stat(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns)


def _read_file(path: Path, label: str) -> dict[str, Any] | None:
    from cad_for_ai.core.workspace import read_bytes

    try:
        raw = read_bytes(path)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise CadError(
            "E_SCHEMA_INVALID", f"{label}: unreadable ({exc.strerror})", "fix the file's permissions"
        ) from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise CadError("E_SCHEMA_INVALID", f"{label}: not UTF-8 text", "save the file as UTF-8") from exc
    except json.JSONDecodeError as exc:
        raise CadError(
            "E_SCHEMA_INVALID",
            f"{label}: not valid JSON (line {exc.lineno}, column {exc.colno}: {exc.msg})",
            "fix the JSON syntax",
        ) from exc
    from cad_for_ai.core.schemas import validate

    validate(data, config_schema(), code="E_SCHEMA_INVALID", source=label)
    return data  # type: ignore[no-any-return]


def _bool_env(name: str, raw: str, problems: list[str]) -> bool | None:
    text = raw.strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    problems.append(f"{name}={raw!r}: expected 1/0, true/false, yes/no or on/off")
    return None


def _env_layer(env: Mapping[str, str]) -> tuple[dict[str, Any], int | None, tuple[str, ...] | None]:
    """(settings overrides, max_workers, plugin_path) from the CADFORAI_* variables; malformed values raise one
    E_SCHEMA_INVALID listing every problem."""
    problems: list[str] = []
    settings: dict[str, Any] = {}
    max_workers: int | None = None
    plugin_path: tuple[str, ...] | None = None
    raw = env.get("CADFORAI_WORKERS")
    if raw is not None and raw.strip():
        text = raw.strip().lower()
        if text == "auto":
            settings["workers"] = "auto"
        elif text.isdigit() and int(text) >= 1:
            settings["workers"] = int(text)
        else:
            problems.append(f"CADFORAI_WORKERS={raw!r}: expected auto or an integer >= 1")
    raw = env.get("CADFORAI_MAX_WORKERS")
    if raw is not None and raw.strip():
        if raw.strip().isdigit() and int(raw.strip()) >= 1:
            max_workers = int(raw.strip())
        else:
            problems.append(f"CADFORAI_MAX_WORKERS={raw!r}: expected an integer >= 1")
    raw = env.get("CADFORAI_DETAIL")
    if raw is not None and raw.strip():
        if raw.strip() in ("summary", "normal", "full"):
            settings["detail"] = raw.strip()
        else:
            problems.append(f"CADFORAI_DETAIL={raw!r}: expected summary, normal or full")
    raw = env.get("CADFORAI_PLUGIN_PATH")
    if raw is not None and raw.strip():
        plugin_path = tuple(p.strip() for p in raw.split(os.pathsep) if p.strip())
    raw = env.get("CADFORAI_DAEMON")
    if raw is not None and raw.strip():
        text = raw.strip().lower()
        if text in _DAEMON:
            settings["daemon"] = text
        else:
            flag = _bool_env("CADFORAI_DAEMON", raw, [])
            if flag is None:
                problems.append(f"CADFORAI_DAEMON={raw!r}: expected auto, on or off")
            else:
                settings["daemon"] = "on" if flag else "off"
    for var, key in (("CADFORAI_ALLOW_SCRIPTS", "allow_scripts"), ("CADFORAI_ALLOW_PLUGINS", "allow_plugins")):
        raw = env.get(var)
        if raw is not None and raw.strip():
            flag = _bool_env(var, raw, problems)
            if flag is not None:
                settings[key] = flag
    if problems:
        raise CadError("E_SCHEMA_INVALID", "environment: " + "; ".join(problems), "fix or unset the variables")
    return settings, max_workers, plugin_path


def _merge(doc: dict[str, Any], layer: Mapping[str, Any], name: str, sources: dict[str, str]) -> None:
    """Merge one config layer into `doc` and record the source of every value it sets."""
    for key, value in (layer.get("settings") or {}).items():
        if key == "timeouts_s" and isinstance(value, Mapping):
            for k, v in value.items():
                doc["settings"]["timeouts_s"][k] = v
                sources[f"settings.timeouts_s.{k}"] = name
        else:
            doc["settings"][key] = copy.deepcopy(value)
            sources[f"settings.{key}"] = name
    for section in ("defaults", "providers"):
        for key, value in (layer.get(section) or {}).items():
            doc[section][key] = copy.deepcopy(value)
            sources[f"{section}.{key}"] = name
    for tool, conf in (layer.get("tools") or {}).items():
        target = doc["tools"].setdefault(tool, {})
        for key, value in (conf or {}).items():
            target[key] = copy.deepcopy(value)
            sources[f"tools.{tool}.{key}"] = name
    plugins = layer.get("plugins") or {}
    if "dirs" in plugins:
        doc["plugins"]["dirs"] = list(plugins["dirs"])
        sources["plugins.dirs"] = name


def _settings_from(
    doc: Mapping[str, Any], sources: Mapping[str, str], max_workers: int | None, plugin_path: tuple[str, ...]
) -> Settings:
    s = doc["settings"]
    values: dict[str, Any] = {k: s[k] for k in SETTINGS_KEYS}
    values["allow_roots"] = tuple(str(r) for r in s["allow_roots"])
    values["timeouts_s"] = MappingProxyType({k: float(v) for k, v in s["timeouts_s"].items()})
    for key in ("cache_gb", "tess_tol_mm", "tess_angle_deg", "max_inline_mb"):
        values[key] = float(values[key])
    return Settings(
        **values,
        max_workers=max_workers,
        defaults=MappingProxyType(dict(doc["defaults"])),
        tools=MappingProxyType({k: MappingProxyType(dict(v)) for k, v in doc["tools"].items()}),
        plugin_dirs=tuple(str(d) for d in doc["plugins"]["dirs"]),
        plugin_path=plugin_path,
        providers=MappingProxyType({str(k): str(v) for k, v in doc["providers"].items()}),
        sources=MappingProxyType(dict(sorted(sources.items()))),
    )


_MEMO: dict[tuple[Any, ...], Settings] = {}
_MEMO_LOCK = threading.Lock()
_OVERLAY: contextvars.ContextVar[tuple[Mapping[str, Any], ...]] = contextvars.ContextVar(
    "cadforai_config_overlay", default=()
)


@contextlib.contextmanager
def overlay(layer: Mapping[str, Any]) -> Iterator[None]:
    """A config layer above the environment for the calls made inside the block (layer "overlay"): a config-1
    document such as {"tools": {"orca": {"exe": "/usr/bin/python3", "args": ["stand_in.py"]}}}, validated like a
    cadforai.json. Tests and regression cases use it (testing.case_context) to point a tool at a recorded stand-in
    without writing the workspace's cadforai.json; blocks nest (the inner one wins)."""
    from cad_for_ai.core.schemas import validate

    doc = {"cadforai": 1, **dict(layer)}
    validate(doc, config_schema(), code="E_SCHEMA_INVALID", source="config overlay")
    token = _OVERLAY.set((*_OVERLAY.get(), doc))
    try:
        yield
    finally:
        _OVERLAY.reset(token)


def load_settings(
    workspace: Path | None = None, *, session: Mapping[str, Any] | None = None, restricted: bool | None = None
) -> Settings:
    """Merge the layers package < user <config dir>/config.json < <workspace>/cadforai.json < CADFORAI_* < session
    defaults; validated against config-1 (E_SCHEMA_INVALID listing every problem). Without `workspace` the
    workspace is discovered (core.workspace)."""
    from cad_for_ai.core import link, paths

    if workspace is None:
        from cad_for_ai.core.workspace import current_or_find

        root = current_or_find().root
    else:
        root = Path(workspace)
    if restricted is None:
        restricted = link.restriction(root)
    user_path = paths.config_dir() / "config.json"
    ws_path = root / "cadforai.json"
    env = {k: os.environ[k] for k in ENV_VARS if k in os.environ}
    try:
        session_key = json.dumps(dict(session or {}), sort_keys=True, default=repr)
    except (TypeError, ValueError):
        session_key = repr(sorted((session or {}).items()))
    layers = _OVERLAY.get()
    overlay_key = json.dumps(list(layers), sort_keys=True, default=repr) if layers else ""
    key = (
        str(user_path),
        _stat(user_path),
        str(ws_path),
        _stat(ws_path),
        tuple(sorted(env.items())),
        session_key,
        overlay_key,
        restricted,
        link.trust_mtime(),
    )
    with _MEMO_LOCK:
        found = _MEMO.get(key)
    if found is not None:
        return found
    doc = _package_layer()
    sources: dict[str, str] = {}
    user = _read_file(user_path, "user config.json")
    if user is not None:
        _merge(doc, user, "user", sources)
    local = _read_file(ws_path, "workspace cadforai.json")
    if local is not None:
        if restricted:
            local = {k: v for k, v in local.items() if k not in ("tools", "plugins", "providers")}
            local["settings"] = {k: v for k, v in local.get("settings", {}).items() if k != "allow_roots"}
        _merge(doc, local, "workspace", sources)
    env_settings, max_workers, plugin_path = _env_layer(env)
    _merge(doc, {"settings": env_settings}, "env", sources)
    if max_workers is not None:
        sources["max_workers"] = "env"
    if plugin_path is not None:
        sources["plugin_path"] = "env"
    for layer in layers:
        _merge(doc, layer, "overlay", sources)
    if session:
        _merge(doc, {"defaults": dict(session)}, "session", sources)
    if restricted:
        _merge(doc, {"settings": {"allow_scripts": False, "allow_plugins": False}}, "restricted", sources)
    settings = _settings_from(doc, sources, max_workers, plugin_path or ())
    with _MEMO_LOCK:
        if len(_MEMO) > 64:
            _MEMO.clear()
        _MEMO[key] = settings
    return settings


def effective(settings: Settings) -> list[tuple[str, Any, str]]:
    """(dotted key, value, layer) for every value of `settings`: what `cadforai config show --effective --why`
    prints (layers: package, user, workspace, env, session)."""
    rows: list[tuple[str, Any, str]] = []
    src = settings.sources
    for key in SETTINGS_KEYS:
        value = getattr(settings, key)
        if key == "timeouts_s":
            for k, v in value.items():
                rows.append((f"settings.timeouts_s.{k}", v, src.get(f"settings.timeouts_s.{k}", "package")))
            continue
        rows.append(
            (
                f"settings.{key}",
                list(value) if isinstance(value, tuple) else value,
                src.get(f"settings.{key}", "package"),
            )
        )
    rows.append(("max_workers", settings.max_workers, src.get("max_workers", "package")))
    for k, v in settings.defaults.items():
        rows.append((f"defaults.{k}", v, src.get(f"defaults.{k}", "package")))
    for tool, conf in settings.tools.items():
        for k, v in conf.items():
            rows.append((f"tools.{tool}.{k}", v, src.get(f"tools.{tool}.{k}", "package")))
    rows.append(("plugins.dirs", list(settings.plugin_dirs), src.get("plugins.dirs", "package")))
    rows.append(("plugin_path", list(settings.plugin_path), src.get("plugin_path", "package")))
    for k, v in settings.providers.items():
        rows.append((f"providers.{k}", v, src.get(f"providers.{k}", "package")))
    return rows
