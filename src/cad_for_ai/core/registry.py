"""The op registry (section 4.4): package-walk discovery, the cached manifest and its extension index, lookup, search.

Ops are found by walking `cad_for_ai.ops` (use importlib / sys.modules for that package: the attribute
`cad_for_ai.ops` is the OpsProxy of section 4.1) and every plugin module. Extensions (readers, writers, fixtures,
profile kinds, codes, units, intent kinds, model kinds, tools, op loaders, schemas) register themselves when their
module is imported; the manifest records each registration with its module, so a lookup imports the owner lazily.

The warm manifest is <cache dir>/manifest-<key16>.json; reading it imports nothing. `active()` is the registry that
@op registers into and that execute() uses: REGISTRY, or a temporary one installed with `use_registry(...)` (tests,
tools that build a registry over another package).

What the cold build persists: the ops registered while it imports the walked packages and the installed plugins
(never ops of scripts, notebooks or tests, never testing stubs or file plugins), and the extension registrations of
the package, the walked and plugin packages and the modules those imports loaded. A build made while one of the
walked or plugin modules is still being imported (a lookup at import time, e.g. by an @op decorator) is kept in
memory only and redone once that import has finished, so a half-imported module never reaches the shared file.
"""

from __future__ import annotations

import contextlib
import dataclasses
import difflib
import hashlib
import importlib
import importlib.util
import json
import os
import pkgutil
import sys
import threading
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from cad_for_ai.core.errors import CadError

if TYPE_CHECKING:
    from cad_for_ai.core.op import Example, Metric, OpSpec, Stability

__all__ = [
    "MANIFEST_VERSION",
    "REGISTRY",
    "Description",
    "ExtensionKind",
    "ManifestEntry",
    "NamespaceInfo",
    "ParamDoc",
    "Registry",
    "active",
    "requirement_missing",
    "use_registry",
]

# Extension kinds of the manifest's index and what `Registry.extension(kind, key)` returns for each:
# reader / writer -> extensions.ReaderSpec / WriterSpec (key: file extension ".stl" / format name "stl"),
# fixture -> kernel.fixtures.FixtureSpec, profile_kind -> profiles.ProfileKind, code -> errors.CodeInfo or
# errors.FindingInfo, unit -> units.UnitInfo, intent_kind -> kernel.model.IntentKind, model_kind ->
# kernel.model.ModelKind, tool -> the ToolAdapter subclass, op_loader -> extensions.OpLoader, schema -> the schema
# function registered with register_schema.
ExtensionKind = Literal[
    "reader",
    "writer",
    "fixture",
    "profile_kind",
    "code",
    "unit",
    "intent_kind",
    "model_kind",
    "tool",
    "op_loader",
    "schema",
]

MANIFEST_VERSION = 4  # reserved signatures require a provider before they can be called
ENTRY_POINT_GROUP = "cad_for_ai.plugins"
# Origins never written to the shared manifest: testing.stub_op specs and file plugins (they exist in one process).
_PROCESS_ORIGINS = ("stub", "file:")


@dataclass(frozen=True)
class ManifestEntry:
    """One op as the warm manifest lists it, without importing its module."""

    name: str
    version: str
    summary: str
    sig: str
    stability: Stability
    requires: tuple[str, ...]
    available: bool
    reason: str | None
    module: str
    origin: str
    keywords: tuple[str, ...]
    implements: str | None
    namespace: str
    domain: str
    code_digest: str
    aliases: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    provider: str | None = None  # resolved at lookup time, never persisted across workspaces

    def search_line(self) -> str:
        line = self.sig
        if self.provider:
            line += f" (provider: {self.provider})"
        if not self.available:
            line += f" (unavailable: {self.reason})"
        return line


@dataclass(frozen=True)
class NamespaceInfo:
    """A taxonomy row (core/taxonomy.py) with the op count and the names of its planned (reserved) ops."""

    namespace: str
    domain: str
    description: str
    status: str
    ops: int
    planned: tuple[str, ...]


@dataclass(frozen=True)
class ParamDoc:
    """One parameter as `describe` shows it: "limit_mm  float mm >0  = 0.8  walls thinner than this are reported"."""

    name: str
    type: str  # describe notation: "float mm >0", "material|gap", "SolidIn", "EntitySel"
    default: Any
    required: bool
    unit: str | None
    doc: str


@dataclass(frozen=True)
class Description:
    """Everything `describe` shows (section 5.1): signature line, params, returns, errors, examples, validation."""

    name: str
    version: str
    stability: Stability
    summary: str
    sig: str
    params: tuple[ParamDoc, ...]
    returns: Mapping[str, Metric]
    errors: tuple[str, ...]
    findings: tuple[str, ...]
    examples: tuple[Example, ...]
    validated_by: tuple[str, ...]
    notes: str  # the docstring's "Notes:" section (accuracy and limits)
    schema: Mapping[str, Any]  # params_schema
    available: bool = True
    reason: str | None = None
    requires: tuple[str, ...] = ()
    implements: str | None = None

    def as_dict(self, *, schema: bool = True, examples: bool = True) -> dict[str, Any]:
        """Return a structured description without requiring a client to scrape the human text."""
        doc = {
            "name": self.name,
            "version": self.version,
            "stability": self.stability,
            "available": self.available,
            "reason": self.reason,
            "requires": list(self.requires),
            "summary": self.summary,
            "signature": self.sig,
            "returns": {
                key: {k: v for k, v in vars(metric).items() if k != "exact" or v}
                for key, metric in self.returns.items()
            },
            "errors": self.errors,
            "findings": self.findings,
            "notes": self.notes,
            "validated_by": self.validated_by,
        }
        if self.implements:
            doc["implements"] = self.implements
        if schema:
            doc["parameters"] = self.schema
        if examples:
            doc["examples"] = [
                {k: v for k, v in vars(ex).items() if k not in ("setup", "result_from") or v} for ex in self.examples
            ]
        return plain_json(doc)

    def text(self, *, schema: bool = False, examples: bool = False) -> str:
        """The describe block of section 5.1 (CLI `describe` and MCP `cad_describe` print the same text).

        The type column is as wide as the widest type up to DESCRIBE_TYPE_WIDTH characters (a longer type overflows
        its own row only); example lines quote values for POSIX shells and PowerShell (_cli_word); the validated line
        names the first test and how many more there are; --schema appends the parameters' JSON Schema.
        For large descriptions only, the default text prioritises the call, result keys and limits.
        Either explicit detail flag keeps the entire parameter table."""
        lines = [f"{self.name}@{self.version} {self.stability} - {self.summary}"]
        if self.implements:
            lines.append(f"implements  {self.implements}")
        if not self.available:
            lines.append(f"unavailable  {self.reason}")
        header = list(lines)
        if self.params:
            w_name = max(len(p.name) for p in self.params)
            w_type = min(DESCRIBE_TYPE_WIDTH, max(len(p.type) for p in self.params))
            for p in self.params:
                default = "" if p.required else f"= {_default_text(p.default)}"
                row = f"  {p.name.ljust(w_name)}  {p.type.ljust(w_type)}"
                if default or p.doc:
                    row += f" {default.ljust(10) if p.doc else default}"
                if p.doc:
                    row += f" {p.doc}"
                lines.append(row.rstrip())
        if self.returns:
            keys = []
            for key, metric in self.returns.items():
                suffix = "{n,min,p05,p50,p95,max}" if metric.shape == "stats" else ""
                keys.append(key + suffix)
            lines.append("returns  " + " ".join(keys))
        outputs = lines[-1:] if self.returns else []
        tail = []
        if self.errors:
            tail.append("errors   " + " ".join(self.errors))
        if self.notes:
            tail.append("notes    " + " ".join(self.notes.split()))
        lines += tail
        shown = self.examples if examples else self.examples[:1]
        for ex in shown:
            if ex.setup:
                lines.append("         Run these calls in order in a fresh example workspace.")
            for step in ex.setup:
                args = " ".join(_cli_word(k, v) for k, v in step["params"].items())
                lines.append(f"setup    cadforai {step['op']} {args}".rstrip())
            for key, number in ex.result_from.items():
                lines.append(f"         Replace {key} with the result id from setup call {number}.")
            args = " ".join(_cli_word(k, v) for k, v in ex.params.items())
            line = f"example  cadforai {self.name} {args}".rstrip()
            if ex.expect:
                path, (value, _) = next(iter(ex.expect.items()))
                shown_value = (
                    str(value).lower()
                    if isinstance(value, bool)
                    else f"{value:g}"
                    if isinstance(value, (int, float))
                    else str(value)
                )
                line += f"   -> {path} {shown_value}"
            lines.append(line)
        if self.validated_by:
            more = len(self.validated_by) - 1
            lines.append("validated " + self.validated_by[0] + (f" (+{more} more)" if more else ""))
        if schema:
            lines.append("schema   " + json.dumps(plain_json(self.schema), separators=(",", ":"), sort_keys=False))
        text = "\n".join(lines)
        if examples or schema:
            return text
        from cad_for_ai.core.render import estimate_tokens

        if estimate_tokens(text) <= DESCRIBE_TOKENS:
            return text
        # Do not clip a command, lose an optional argument or imply that a
        # setup-dependent example is runnable by itself. Keep availability,
        # all output keys and the complete Notes section in every layout.
        help_line = "full  --examples | examples=true"
        usage = [line for line in lines if line.startswith("example  ")]
        if self.examples and self.examples[0].setup:
            usage = ["example  Run the setup calls first in a fresh project (see details)."]
        required = [p for p in self.params if p.required]
        optional = [p for p in self.params if not p.required]
        args = (["required  " + " ".join(p.name + ":" + p.type for p in required)] if required else []) + (
            ["optional  " + " ".join(p.name + "=" + _default_text(p.default) for p in optional)] if optional else []
        )
        notes = [line for line in tail if line.startswith("notes")]
        validation = [line for line in lines if line.startswith("validated ")]
        # A long return list can displace the runnable command even when
        # the overview alone fits. Keep argument names grouped by necessity
        # before dropping the example. Explicit detail keeps types and defaults.
        names = [
            label + "  " + " ".join(p.name for p in group)
            for label, group in (("required", required), ("optional", optional))
            if group
        ]
        for inputs, extra in (
            (args, tail + usage + validation),
            (args, tail + usage),
            (args, notes + usage),
            (names, notes + usage),
            (args, notes),
            (names, notes),
        ):
            overview = "\n".join([*header, *inputs, *outputs, *extra, help_line])
            if estimate_tokens(overview) <= DESCRIBE_TOKENS:
                return overview
        return overview


# Widest type column of describe rows: a longer type (a long union) overflows its own row instead of padding every
# row of the table (section 9 budget: describe <= 350 tokens).
DESCRIBE_TYPE_WIDTH = 24
DESCRIBE_TOKENS = 350


def plain_json(value: Any) -> Any:
    """A JSON-serialisable copy of a frozen structure: read-only mappings (MappingProxyType) to dicts and tuples to
    lists, recursively (op schemas are frozen; json.dumps cannot encode a mappingproxy)."""
    if isinstance(value, Mapping):
        return {str(k): plain_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain_json(v) for v in value]
    return value


def _default_text(value: Any) -> str:
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(value, separators=(",", ":"), default=str)
    text = str(getattr(value, "value", value))
    return text if text.isascii() else json.dumps(text)  # describe output stays ASCII


def _cli_value(value: Any) -> str:
    """The value of one example k=v as the CLI parses it (section 5.1: JSON when it parses, else a string): plain
    strings as they are; strings that would parse as JSON (numbers, true, null, lists), or that hold quotes,
    newlines or other control characters, as JSON strings; everything else as compact JSON. ASCII only, and no
    single quote (escaped as \\u0027), so the word can be single-quoted for a shell (_cli_word)."""
    if isinstance(value, str):
        plain = value.isascii() and value.isprintable() and not any(c in value for c in "\"'")
        if value and plain and not _parses_as_json(value):
            return value
        text = json.dumps(value, ensure_ascii=True)  # json.dumps escapes newlines and non-ASCII
    else:
        text = json.dumps(value, separators=(",", ":"), default=str, ensure_ascii=True)
    return text.replace("'", "\\u0027")  # a quote can only stand inside a JSON string here


def _parses_as_json(text: str) -> bool:
    try:
        json.loads(text)
    except ValueError:
        return False
    return True


# Characters a k=v word may hold unquoted in bash, zsh and PowerShell (no globbing, brace or tilde expansion,
# variables, script blocks, array commas, comments or redirections).
_SHELL_SAFE = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-.:/=@+%^")


def _cli_word(key: str, value: Any) -> str:
    """One `k=v` word of an example command line that survives a paste into bash, zsh and PowerShell: bare when every
    character is safe, else single-quoted as a whole ('zones=["bodies()"]', 'source="a\\nb"'): single quotes keep
    the text literal in POSIX shells and PowerShell, and the CLI decodes the JSON value (newlines included). A
    value with a single quote of its own is written with the JSON escape \\u0027, so no quote needs escaping.
    Windows PowerShell 5.1 drops double quotes inside arguments of native programs: there, values holding JSON
    strings go through `--json -` (the documented way around PowerShell and cmd quoting)."""
    word = f"{key}={_cli_value(value)}"
    return word if all(c in _SHELL_SAFE for c in word) else f"'{word}'"


# ---------------------------------------------------------------------------------------------------------------
# requirements (section 2.2 vocabulary)


def requirement_missing(name: str, *, registry: Registry | None = None) -> str | None:
    """None when requirement `name` is available, else the reason; never imports the module it checks
    (importlib.util.find_spec / ToolAdapter lookup). Uses core.doctor.missing once it is implemented."""
    try:
        from cad_for_ai.core import doctor

        return doctor.missing(name)
    except NotImplementedError:  # core.doctor.missing is not implemented yet: check here
        pass
    if name.startswith("tool:"):
        tool = name[5:]
        reg = registry or active()
        adapter = reg.extension("tool", tool)
        if adapter is None:
            return f"no tool adapter named '{tool}' is registered"
        try:
            from cad_for_ai.core.config import Settings

            exe = adapter().find(Settings())
        except NotImplementedError:
            return None  # the lookup lands with the runtime (M3); the op's own ctx.tool() checks again
        except Exception as exc:  # noqa: BLE001 - a broken adapter reports why instead of crashing the call
            return f"tool '{tool}' lookup failed: {exc}"
        return None if exe is not None else f"the program of tool '{tool}' was not found"
    from cad_for_ai.core import doctor

    modules = doctor.REQUIREMENTS.get(name)
    if modules is None:
        return f"unknown requirement '{name}'"
    for module in modules:
        if _find_spec(module) is None:
            return f"module '{module}' is not installed"
    return None


def _find_spec(module: str) -> Any:
    try:
        return importlib.util.find_spec(module)
    except (ImportError, ValueError):
        return None


# ---------------------------------------------------------------------------------------------------------------
# the active registry

_ACTIVE: list[Registry] = []
_ACTIVE_LOCK = threading.RLock()


def active() -> Registry:
    """The registry @op registers into and execute() resolves names with: REGISTRY unless a temporary registry is
    installed with use_registry()."""
    return _ACTIVE[-1] if _ACTIVE else REGISTRY


@contextlib.contextmanager
def use_registry(registry: Registry) -> Iterator[Registry]:
    """Make `registry` the active registry for the duration (tests and tools; the real REGISTRY is untouched)."""
    with _ACTIVE_LOCK:
        _ACTIVE.append(registry)
    try:
        yield registry
    finally:
        with _ACTIVE_LOCK:
            for i in range(len(_ACTIVE) - 1, -1, -1):
                if _ACTIVE[i] is registry:
                    del _ACTIVE[i]
                    break


# ---------------------------------------------------------------------------------------------------------------
# the registry


def _major(version: str) -> int:
    try:
        return int(version.split(".")[0])
    except ValueError:
        return 0


def _package_version() -> str:
    try:
        import cad_for_ai

        return str(cad_for_ai.__version__)
    except (ImportError, AttributeError):
        return "0.0.0"


def _scan_py(root: Path, out: list[tuple[str, int, int]], base: Path) -> None:
    try:
        entries = list(os.scandir(root))
    except OSError:
        return
    for entry in sorted(entries, key=lambda e: e.name):
        if entry.is_dir(follow_symlinks=False):
            if entry.name != "__pycache__":
                _scan_py(Path(entry.path), out, base)
        elif entry.name.endswith(".py"):
            try:
                st = entry.stat()
            except OSError:
                continue
            rel = os.path.relpath(entry.path, base).replace("\\", "/")
            out.append((rel, st.st_size, st.st_mtime_ns))


class Registry:
    """Ops and extensions by name; REGISTRY is the process-wide instance.

    Registry(packages, plugins, cache_dir, providers): `packages` are walked on a cold build (default
    "cad_for_ai.ops"); `plugins=False` skips plugin discovery; `cache_dir` overrides the per-user cache dir for the
    manifest; `providers` maps an interface to the provider op config "providers" picks.
    """

    def __init__(
        self,
        packages: Sequence[str] = ("cad_for_ai.ops",),
        *,
        plugins: bool = True,
        cache_dir: str | os.PathLike[str] | None = None,
        providers: Mapping[str, str] | None = None,
    ) -> None:
        self.packages = tuple(packages)
        self.plugins = plugins
        self._cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.providers: dict[str, str] = dict(providers or {})
        self._lock = threading.RLock()
        self._specs: dict[str, dict[int, OpSpec]] = {}
        self._aliases: dict[str, str] = {}
        self._manifest: dict[str, Any] | None = None
        self._entries_cache: dict[str, ManifestEntry] | None = None
        self._overrides: list[tuple[str, dict[int, OpSpec] | None]] = []
        self._imported: dict[str, tuple[int, int] | None] = {}
        self.warnings: list[dict[str, Any]] = []  # W_PLUGIN_SHADOWED and similar registration notes
        self.plugin_records: list[dict[str, Any]] = []
        self.broken: dict[str, str] = {}  # module -> error text of modules that failed to import
        self._broken_exc: dict[str, BaseException] = {}
        self._building = False
        self._build_thread: int | None = None
        self._build_keys: set[tuple[str, int]] = set()  # (name, major) stored while the cold build runs
        self._build_loaded: set[str] = set()  # modules first imported by a cold build of this registry
        self._provisional = False  # the in-memory manifest was built while a walked module was mid-import

    # -- manifest --------------------------------------------------------------------------------------------------
    def cache_path(self) -> Path:
        """Where the warm manifest of the current sources lives."""
        from cad_for_ai.core import paths

        root = self._cache_dir if self._cache_dir is not None else paths.cache_dir()
        return root / f"manifest-{self._key()[:16]}.json"

    def _package_dirs(self) -> list[tuple[str, Path]]:
        dirs: list[tuple[str, Path]] = []
        for pkg in self.packages:
            spec = _find_spec(pkg)
            locations = list(spec.submodule_search_locations or []) if spec is not None else []
            dirs += [(pkg, Path(loc)) for loc in locations]
        from cad_for_ai.core import op as op_module

        root = op_module._PKG_ROOT
        dirs.append(("cad_for_ai.lib", root / "lib"))
        if op_module._source_checkout():
            dirs += [("cad_for_ai.core", root / "core"), ("cad_for_ai.kernel", root / "kernel")]
        return dirs

    def _plugin_key_parts(self) -> list[str]:
        """Plugin origins and hashes of the key: each entry point with its distribution's name and version, plus
        (path, size, mtime_ns) of every source file of the entry point's top-level package, found with find_spec
        (no import), so an edited plugin (an editable install keeps its version) gets a new manifest."""
        if not self.plugins:
            return ["plugins:off"]
        parts: list[str] = []
        scanned: set[str] = set()
        for ep in _entry_points():
            dist = getattr(ep, "dist", None)
            parts.append(f"{ep.name}={ep.value}|{getattr(dist, 'name', '')}=={getattr(dist, 'version', '')}")
            top = _entry_point_module(ep).split(".")[0]
            if top and top not in scanned:
                scanned.add(top)
                parts += _source_stats(top)
        for raw in os.environ.get("CADFORAI_PLUGIN_PATH", "").split(os.pathsep):
            if raw.strip():
                p = Path(raw.strip())
                try:
                    st = p.stat()
                    parts.append(f"path:{p.as_posix()}|{st.st_size}|{st.st_mtime_ns}")
                except OSError:
                    parts.append(f"path:{p.as_posix()}|missing")
        return sorted(parts)

    def _key(self) -> str:
        h = hashlib.sha256()
        h.update(f"manifest{MANIFEST_VERSION}|{_package_version()}|{sys.version_info[:2]}|{sys.prefix}".encode())
        h.update(("|".join(self.packages)).encode("utf-8"))
        for name, root in self._package_dirs():
            files: list[tuple[str, int, int]] = []
            _scan_py(root, files, root)
            h.update(name.encode("utf-8"))
            for rel, size, mtime in files:
                h.update(f"{rel}|{size}|{mtime};".encode())
        for part in self._plugin_key_parts():
            h.update(part.encode("utf-8"))
        return h.hexdigest()

    def manifest(self) -> Mapping[str, ManifestEntry]:
        """Warm: read <cache dir>/manifest-<key16>.json and import nothing. Cold: import every module under
        cad_for_ai.ops (pkgutil.walk_packages) and every plugin module, collect the op registrations and every
        extension registration made during those imports (with the registering module), write the cache.
        key = sha256(package version, sys.version_info[:2], sys.prefix, sorted (path, size, mtime_ns) of
        ops/**/*.py and lib/**/*.py, plugin origins + hashes)."""
        entries = self._entries()
        # A local choice or file plugin can change while the shared manifest remains warm.
        # Never import a provider just to search its interface, or let a conflict hide other ops.
        providers: dict[str, dict[str, ManifestEntry]] = {}
        for key, entry in entries.items():
            if entry.implements and entry.stability != "planned" and key == entry.name:
                providers.setdefault(entry.implements, {})[key] = entry
        if not providers:
            return entries
        resolved = entries.copy()
        for key, entry in entries.items():
            if entry.stability != "planned" or entry.name not in providers:
                continue
            try:
                selected = self._select_provider(entry.name, providers[entry.name])
            except CadError as err:
                resolved[key] = dataclasses.replace(entry, available=False, reason=f"{err.code}: {err.msg}")
            else:
                resolved[key] = dataclasses.replace(
                    entry,
                    available=selected.available,
                    reason=selected.reason,
                    provider=selected.name,
                    requires=selected.requires,
                )
        return resolved

    def _data(self) -> dict[str, Any]:
        with self._lock:
            if self._manifest is not None and not self._provisional:
                return self._manifest
            if self._building:  # a lookup made while the cold build imports modules: nothing is indexed yet
                return self._manifest or {"v": MANIFEST_VERSION, "ops": [], "aliases": {}, "extensions": {}}
            if self._manifest is not None and self._partial_modules():
                return self._manifest  # provisional: a walked module is still being imported
            key = self._key()
            path = self.cache_path_for(key)
            data = _read_json(path)
            provisional = False
            if not (
                isinstance(data, dict)
                and data.get("key") == key
                and data.get("v") == MANIFEST_VERSION
                and _files_fresh(data.get("files"))
            ):
                self._building = True
                self._build_thread = threading.get_ident()
                self._build_keys = set()
                try:
                    data = self._build(key)
                finally:
                    self._building = False
                    self._build_thread = None
                # A module of the build still being imported (this lookup came from its import, or another thread
                # imports it) has not registered all its ops yet: keep this build in memory and redo it later.
                provisional = bool(self._partial_modules())
                if not provisional:
                    _write_json(path, data)
            self._manifest = data
            self._provisional = provisional
            self._entries_cache = None
            return data

    def _owned_prefixes(self) -> list[str]:
        """The walked packages and the top-level packages of the installed plugins' modules."""
        prefixes = list(self.packages)
        for rec in self.plugin_records:
            for module in rec.get("modules") or ():
                top = str(module).split(".")[0]
                if top and top not in prefixes:
                    prefixes.append(top)
        return prefixes

    def _partial_modules(self) -> list[str]:
        """Modules of the walked or plugin packages whose import is in progress (module spec `_initializing`)."""
        prefixes = self._owned_prefixes()
        if not prefixes:
            return []
        out = []
        for name, module in list(sys.modules.items()):
            if module is None or not any(name == p or name.startswith(p + ".") for p in prefixes):
                continue
            if getattr(getattr(module, "__spec__", None), "_initializing", False) is True:
                out.append(name)
        return out

    def cache_path_for(self, key: str) -> Path:
        from cad_for_ai.core import paths

        root = self._cache_dir if self._cache_dir is not None else paths.cache_dir()
        return root / f"manifest-{key[:16]}.json"

    def _walk(self) -> list[str]:
        names: list[str] = []
        for pkg in self.packages:
            try:
                module = importlib.import_module(pkg)
            except Exception as exc:  # noqa: BLE001 - a broken package is recorded, the registry keeps working
                self.broken[pkg] = f"{type(exc).__name__}: {exc}"
                continue
            path = getattr(module, "__path__", None)
            if path is None:
                names.append(pkg)
                # Scanning one built-in operation should discover the same extension
                # owners as walking its package. Keep package initializers empty.
                if pkg.startswith("cad_for_ai.ops."):
                    sibling = pkg.rpartition(".")[0] + "._extensions"
                    if sibling != pkg and sibling not in names and importlib.util.find_spec(sibling) is not None:
                        names.append(sibling)
                continue
            for info in pkgutil.walk_packages(path, prefix=pkg + ".", onerror=lambda name: None):
                names.append(info.name)
        return names

    def _import(self, name: str) -> bool:
        from cad_for_ai.core.op import specs_of_module

        try:
            module = sys.modules.get(name)
            if module is not None and getattr(getattr(module, "__spec__", None), "_initializing", False) is True:
                # Another thread is still executing the module (its @op decorators have not all run): import_module
                # waits on the module's import lock until that import ends. The thread importing it gets the
                # partial module back at once (the lock is re-entrant), as a plain import would.
                module = importlib.import_module(name)
            stat = _module_stat(module) if module is not None else None
            if module is not None and name in self._imported and self._imported[name] != stat:
                module = importlib.reload(module)
            elif module is None:
                module = importlib.import_module(name)
            self._imported[name] = _module_stat(module)
        except Exception as exc:  # noqa: BLE001 - a module that fails to import is recorded as broken (7.1)
            self.broken[name] = f"{type(exc).__name__}: {exc}"
            self._broken_exc[name] = exc
            return False
        self.broken.pop(name, None)
        self._broken_exc.pop(name, None)
        for spec in specs_of_module(name):
            self.register(spec)
        return True

    def _build(self, key: str) -> dict[str, Any]:
        """Import the walked packages and the installed plugins and collect what they register. Only ops stored
        during this build are listed (not ops of scripts, notebooks or tests registered earlier, not stubs or file
        plugins), and only extensions of the package, the walked and plugin packages and the modules imported
        during the build are indexed (a lookup in another process imports the owner module by name)."""
        from cad_for_ai.core.extensions import extension_records
        from cad_for_ai.core.op import _batch_import_memo

        before = set(sys.modules)
        self.plugin_records = []
        with use_registry(self):
            for name in self._walk():
                if not self._import(name):
                    continue
                # Load the owners only on a cold build. A cached description
                # can import an operation without loading its geometry library.
                if name.startswith("cad_for_ai.ops.") and name.endswith("._extensions"):
                    for owner in vars(sys.modules[name]).get("EXTENSION_MODULES", ()):
                        self._import(owner)
            if self.plugins:
                self._load_plugins()
        self._build_loaded |= set(sys.modules) - before  # a provisional build's imports count for its redo
        specs = [
            spec
            for spec in self._real_specs()
            if (spec.name, _major(spec.version)) in self._build_keys and not spec.origin.startswith(_PROCESS_ORIGINS)
        ]
        with _batch_import_memo():
            entries = [self._entry_dict(spec) for spec in specs]
        names = {spec.name for spec in specs}
        owned = ["cad_for_ai", *self._owned_prefixes()]
        index: dict[str, dict[str, str]] = {}
        for kind, ext_key, module in extension_records():
            if module in self._build_loaded or _shareable(module, owned):
                index.setdefault(kind, {})[ext_key] = module
        return {
            "v": MANIFEST_VERSION,
            "key": key,
            "created_with": _package_version(),
            "ops": entries,
            "aliases": {alias: target for alias, target in sorted(self._aliases.items()) if target in names},
            "extensions": index,
            "plugins": self.plugin_records,
            "files": self._plugin_files(),
            "broken": dict(sorted(self.broken.items())),
            "warnings": self.warnings,
        }

    def _real_specs(self) -> list[OpSpec]:
        """Every registered spec with temporary overrides (testing.stub_op, fake_ops) undone."""
        with self._lock:
            majors_by_name = {name: dict(majors) for name, majors in self._specs.items()}
            seen: set[str] = set()
            for name, previous in self._overrides:  # the oldest override of a name holds the real specs
                if name in seen:
                    continue
                seen.add(name)
                if previous is None:
                    majors_by_name.pop(name, None)
                else:
                    majors_by_name[name] = dict(previous)
            return [spec for majors in majors_by_name.values() for _, spec in sorted(majors.items())]

    def _plugin_files(self) -> list[list[Any]]:
        """[path, size, mtime_ns] of every module file the installed plugins loaded (checked on a warm read)."""
        out: list[list[Any]] = []
        for rec in self.plugin_records:
            for module in rec.get("modules") or ():
                file = getattr(sys.modules.get(str(module)), "__file__", None)
                if not file:
                    continue
                try:
                    st = os.stat(file)
                except OSError:
                    continue
                out.append([Path(file).as_posix(), st.st_size, st.st_mtime_ns])
        return sorted(out)

    def _load_plugins(self) -> None:
        from cad_for_ai.core.op import loading_origin, specs_of_module

        try:
            from cad_for_ai.plugins import loader

            records = loader.load_plugins()
        except NotImplementedError:
            records = None
        except Exception as exc:  # noqa: BLE001 - a broken loader must not break the registry
            self.warnings.append({"code": "E_PLUGIN", "msg": f"plugin loader failed: {exc}"})
            records = None
        if records is not None:
            for rec in records:
                for module in getattr(rec, "modules", ()):
                    for spec in specs_of_module(module):
                        self.register(spec)
                self.plugin_records.append(
                    {
                        "name": rec.name,
                        "origin": rec.origin,
                        "status": rec.status,
                        "ops": list(rec.ops),
                        "modules": list(rec.modules),
                        "error": rec.error,
                    }
                )
            return
        from cad_for_ai import API_VERSION
        from cad_for_ai.core.extensions import Plugin

        for ep in _entry_points():
            dist = getattr(ep, "dist", None)
            origin = f"dist:{getattr(dist, 'name', ep.name)}=={getattr(dist, 'version', '0')}"
            record: dict[str, Any] = {"name": ep.name, "origin": origin, "status": "ok", "ops": [], "modules": []}
            try:
                plugin = ep.load()
                if callable(plugin) and not isinstance(plugin, Plugin):
                    plugin = plugin()
                if not isinstance(plugin, Plugin):
                    raise TypeError(f"entry point {ep.name} does not resolve to a Plugin")
                record["name"] = plugin.name
                record["modules"] = list(plugin.modules)
                if plugin.api != API_VERSION:
                    record["status"] = "incompatible"
                    record["error"] = f"E_PLUGIN_INCOMPATIBLE: plugin api {plugin.api}, core api {API_VERSION}"
                else:
                    with loading_origin(origin):
                        for module in plugin.modules:
                            if not self._import(module):
                                raise ImportError(self.broken.get(module, module))
                            record["ops"] += [s.name for s in specs_of_module(module)]
            except Exception as exc:  # noqa: BLE001 - a broken plugin is listed with E_PLUGIN (7.1)
                record["status"] = "broken"
                record["error"] = f"E_PLUGIN: {type(exc).__name__}: {exc}"
            self.plugin_records.append(record)

    def _unavailable_reason(self, spec: OpSpec) -> str | None:
        if spec.stability == "planned":
            return "no provider loaded for this interface"
        for req in spec.requires:
            reason = requirement_missing(req, registry=self)
            if reason:
                return reason
        return None

    def _entry_dict(self, spec: OpSpec) -> dict[str, Any]:
        from cad_for_ai.core.schema import sig_line

        reason = self._unavailable_reason(spec)
        return {
            "name": spec.name,
            "version": spec.version,
            "summary": spec.summary,
            "sig": sig_line(spec),
            "stability": spec.stability,
            "requires": list(spec.requires),
            "available": reason is None,
            "reason": reason,
            "module": spec.module,
            "origin": spec.origin,
            "keywords": list(spec.keywords),
            "implements": spec.implements,
            "namespace": _namespace(spec.name),
            "domain": spec.domain,
            "code_digest": spec.code_digest,
            "aliases": list(spec.aliases),
            "errors": list(spec.errors),
            "major": _major(spec.version),
        }

    def _entries(self) -> dict[str, ManifestEntry]:
        data = self._data()
        with self._lock:
            if self._entries_cache is not None:
                return self._entries_cache
            out: dict[str, ManifestEntry] = {}
            fields = {f.name for f in dataclasses.fields(ManifestEntry)}
            latest: dict[str, int] = {}
            rows = list(data.get("ops", ()))
            known = {(row["name"], row.get("major", 0)) for row in rows}
            rows += [self._entry_dict(s) for s in self._all_specs() if (s.name, _major(s.version)) not in known]
            in_memory = {(s.name, _major(s.version)): s for s in self._all_specs()}
            for row in rows:
                major = int(row.get("major", 0))
                spec = in_memory.get((row["name"], major))
                if spec is not None and spec.code_digest != row.get("code_digest"):
                    row = self._entry_dict(spec)
                entry = ManifestEntry(
                    **{k: (tuple(v) if isinstance(v, list) else v) for k, v in row.items() if k in fields}
                )
                if major >= latest.get(entry.name, -1):
                    if entry.name in out and latest[entry.name] != major:
                        out[f"{entry.name}@{latest[entry.name]}"] = out[entry.name]
                    out[entry.name] = entry
                    latest[entry.name] = major
                else:
                    out[f"{entry.name}@{major}"] = entry
            self._entries_cache = out
            return out

    # -- extensions ------------------------------------------------------------------------------------------------
    def extension(self, kind: str, key: str) -> Any:
        """The registered extension `key` of `kind` (ExtensionKind). A miss imports the module recorded in the
        manifest, then looks again; still missing -> None (the caller raises its not-found error, E_PROFILE_INVALID,
        E_MODEL_LOAD, ...)."""
        from cad_for_ai.core.extensions import lookup_extension

        value = lookup_extension(kind, key)
        if value is not None:
            return value
        module = self._data().get("extensions", {}).get(kind, {}).get(key)
        if module is None:
            return None
        try:
            importlib.import_module(module)
        except Exception:  # noqa: BLE001 - the caller raises its own not-found error
            return None
        return lookup_extension(kind, key)

    def extension_keys(self, kind: str) -> list[str]:
        """Every registered key of extension `kind`, from the manifest's index (no import) and this process."""
        from cad_for_ai.core.extensions import extension_records

        keys = set(self._data().get("extensions", {}).get(kind, {}))
        keys |= {key for k, key, _ in extension_records(kind) if k == kind}
        return sorted(keys)

    # -- ops ---------------------------------------------------------------------------------------------------------
    def _all_specs(self) -> list[OpSpec]:
        with self._lock:
            return [spec for majors in self._specs.values() for _, spec in sorted(majors.items())]

    def specs(self) -> list[OpSpec]:
        """Every op spec registered in this process (imported modules only)."""
        return self._all_specs()

    def register(self, spec: OpSpec) -> None:
        """Add an op. A duplicate name@major: the built-in wins (plugin: W_PLUGIN_SHADOWED); two providers of one
        interface: E_OP_CONFLICT unless config "providers" picks one (raised when the interface is resolved)."""
        from cad_for_ai.core.op import OpSpecError

        plugin_origin = spec.origin.startswith(("dist:", "file:"))
        if plugin_origin and not spec.name.startswith("x.") and spec.stability != "planned":
            raise OpSpecError(
                spec.name,
                ["plugin ops are named x.<plugin>.<op>; built-in namespaces take plugins only through implements="],
            )
        major = _major(spec.version)
        with self._lock:
            building = self._building and self._build_thread == threading.get_ident()
            for i, (name, previous) in enumerate(self._overrides):
                if name == spec.name:  # a stub replaces this op: the oldest override keeps the real specs
                    saved = dict(previous or {})
                    saved[major] = spec
                    self._overrides[i] = (name, saved)
                    if building:
                        self._build_keys.add((spec.name, major))
                    return
            majors = self._specs.setdefault(spec.name, {})
            existing = majors.get(major)
            if existing is not None and existing is not spec and existing.module != spec.module:
                if existing.origin == "builtin" and spec.origin != "builtin":
                    self._shadowed(spec, existing)
                    return
                if spec.origin == "builtin" and existing.origin != "builtin":
                    self._shadowed(existing, spec)
                elif existing.origin != "stub":
                    raise OpSpecError(spec.name, [f"{spec.name}@{major} is already registered by {existing.module}"])
            majors[major] = spec
            if building:
                self._build_keys.add((spec.name, major))
            for alias in spec.aliases:
                if alias not in self._specs:
                    self._aliases[alias] = spec.name
            self._entries_cache = None

    def _shadowed(self, loser: OpSpec, winner: OpSpec) -> None:
        note = {
            "code": "W_PLUGIN_SHADOWED",
            "msg": f"{loser.name} from {loser.origin} shadows the built-in op and was skipped",
            "op": loser.name,
        }
        if note not in self.warnings:
            self.warnings.append(note)

    def _override(self, spec: OpSpec) -> None:
        """Replace every version of `spec.name` by `spec` until _restore() (testing.stub_op)."""
        with self._lock:
            self._overrides.append((spec.name, self._specs.get(spec.name)))
            self._specs[spec.name] = {_major(spec.version): spec}
            self._entries_cache = None

    def _restore(self) -> None:
        with self._lock:
            name, previous = self._overrides.pop()
            if previous is None:
                self._specs.pop(name, None)
            else:
                self._specs[name] = previous
            self._entries_cache = None

    def _lookup(self, name: str, major: int | None) -> OpSpec | None:
        majors = self._specs.get(name)
        if not majors:
            return None
        if major is None:
            return majors[max(majors)]
        return majors.get(major)

    def _load_for(self, name: str) -> None:
        """Import the module that registers op `name` according to the manifest."""
        entries = self._entries()
        modules = {e.module for key, e in entries.items() if e.name == name}
        for module in sorted(modules):
            self._import(module)

    def get(self, name: str) -> OpSpec:
        """Resolve "measure.mass", "measure.mass@1", aliases and interface -> provider; imports the module; unknown
        -> E_OP_UNKNOWN with did_you_mean (difflib, cutoff 0.6)."""
        try:
            return self._get(name)
        except CadError as err:
            if err.code in ("E_OP_UNKNOWN", "E_OP_VERSION"):
                from cad_for_ai.core.reads import ABSENT, record

                record(f"op:{name}", ABSENT)  # an op that goes on without it answers differently once it is there
            raise

    def _get(self, name: str) -> OpSpec:
        if not isinstance(name, str) or not name:
            raise CadError("E_OP_UNKNOWN", f"no op named {name!r}", "find the op with: cadforai ops <task words>")
        base, _, version = name.partition("@")
        major: int | None = None
        if version:
            try:
                major = int(version.split(".")[0].lstrip("v"))
            except ValueError:
                raise CadError(
                    "E_OP_VERSION",
                    f"bad op version {version!r} in {name!r}",
                    "use name@<major>, for example measure.mass@1",
                    param="op",
                ) from None
        base = self._aliases.get(base, base)
        spec = self._lookup(base, major)
        if spec is None:
            alias_target = self._data().get("aliases", {}).get(base)
            if alias_target:
                base = alias_target
                spec = self._lookup(base, major)
        if spec is None:
            self._load_for(base)
            spec = self._lookup(base, major)
        if spec is None:
            for entry in self._entries().values():
                if entry.name == base and entry.module in self._broken_exc:
                    from cad_for_ai.core.errors import wrap

                    raise wrap(self._broken_exc[entry.module], op=base)
            known = self._specs.get(base)
            listed = [e for e in self._entries().values() if e.name == base]
            if major is None and listed:  # the manifest names a module that did not register the op
                raise CadError(
                    "E_OP_UNKNOWN",
                    f"no op named {base!r}: module {listed[0].module} did not register it",
                    "find the op with: cadforai ops <task words>",
                    param="op",
                )
            if known or listed:
                majors = sorted(set(known or ()) | {_major(e.version) for e in listed})
                raise CadError(
                    "E_OP_VERSION",
                    f"{base} has no major version {major}",
                    f"use one of: {', '.join(f'{base}@{m}' for m in majors)}",
                    param="op",
                    allowed=[f"{base}@{m}" for m in majors],
                )
            names = sorted({e.name for e in self._entries().values()} | set(self._specs))
            close = difflib.get_close_matches(base, names, n=3, cutoff=0.6)
            raise CadError(
                "E_OP_UNKNOWN",
                f"no op named {base!r}",
                f"did you mean {close[0]}?" if close else "find the op with: cadforai ops <task words>",
                param="op",
                did_you_mean=close,
            )
        if spec.stability == "planned":
            provider = self._provider(spec)
            if provider is not None:
                return provider
        return spec

    def _provider(self, interface_spec: OpSpec) -> OpSpec | None:
        """The provider of an interface (4.3): the one config "providers" names, else the single available one
        (providers with a missing requirement do not count; E_OP_CONFLICT when several are available). When none is
        available, the first provider is returned and execute step 2 reports its missing requirement."""
        name = interface_spec.name
        implementations = {
            key: entry
            for key, entry in self._entries().items()
            if entry.implements == name and entry.stability != "planned" and key == entry.name
        }
        if not implementations:
            return None
        return self.get(self._select_provider(name, implementations).name)

    def _select_provider(self, name: str, implementations: dict[str, ManifestEntry]) -> ManifestEntry:
        """Resolve the same default major version for both discovery and execution."""
        candidates = sorted(implementations)
        usable = [c for c in candidates if implementations[c].available]
        chosen = self.providers.get(name) or _config_provider(name)
        if chosen is not None:
            if chosen not in implementations:
                raise CadError(
                    "E_OP_CONFLICT",
                    f"config providers names {chosen} for {name}, which does not implement it",
                    f"use one of: {', '.join(usable or candidates)}",
                )
            return implementations[chosen]
        if len(usable) > 1:
            raise CadError(
                "E_OP_CONFLICT",
                f"{len(usable)} plugins implement {name}: {', '.join(usable)}",
                f'pick one in config: "providers": {{"{name}": "{usable[0]}"}}',
                candidates=[{"provider": c} for c in usable],
            )
        return implementations[usable[0] if usable else candidates[0]]

    def find(
        self, query: str = "", namespace: str = "", *, planned: bool = False, limit: int = 15
    ) -> list[ManifestEntry]:
        """Find operations by task, exact name or alias, or declared error and warning codes.

        A code restricts results to its declaring operations. Extra search words rank those operations without
        importing their modules. Planned operations are included only when requested.
        """
        from cad_for_ai.core import search

        source = self.manifest() if planned else self._entries()
        entries = [e for key, e in source.items() if "@" not in key]
        cands = [
            e
            for e in entries
            if (planned or e.stability != "planned")
            and (not namespace or e.namespace == namespace or e.name.startswith(namespace + "."))
        ]
        query, codes = search.extract_codes(query)
        if codes:
            cands = [e for e in cands if codes.issubset(e.errors)]
        if not query.strip():
            # With only a diagnostic code, show the general operations before
            # specialist readers that need an optional dependency.
            if codes:
                return sorted(cands, key=lambda e: (bool(e.requires), e.name))[:limit]
            return sorted(cands, key=lambda e: e.name)[:limit]
        exact = query.strip().strip("`").lower()
        if "." in exact:
            direct = {e.name for e in entries if exact == e.name or exact in e.aliases}
            if direct:
                # If an explicit identifier is filtered out, never substitute a different op sharing its namespace.
                matches = [e for e in cands if e.name in direct]
                return sorted(matches, key=lambda e: (e.name != exact, e.name))[:limit]
        docs = {}
        for e in cands:
            name_text = " ".join(e.name.split(".")[1:] if e.name.startswith("x.") else e.name.split("."))
            docs[e.name] = " ".join([name_text] * 3 + [" ".join(e.keywords)] * 2 + [e.summary])
        by_name = {e.name: e for e in cands}
        ranked = search.rank(query, docs, synonyms=search.load_synonyms(), limit=limit)
        if codes and not ranked and limit > 0:
            return sorted(cands, key=lambda e: e.name)[:limit]
        return [by_name[key] for key, _ in ranked]

    def namespaces(self) -> list[NamespaceInfo]:
        """taxonomy.py rows + op counts + planned names (and one row per plugin namespace x.<plugin>)."""
        from cad_for_ai.core import taxonomy

        entries = [e for key, e in self._entries().items() if "@" not in key]
        counts: dict[str, int] = {}
        planned: dict[str, list[str]] = {}
        domains: dict[str, str] = {}
        for e in entries:
            ns = e.namespace
            if e.stability == "planned":
                planned.setdefault(ns, []).append(e.name)
            else:
                counts[ns] = counts.get(ns, 0) + 1
            domains.setdefault(ns, e.domain)
        rows = [
            NamespaceInfo(
                row.namespace,
                row.domain,
                row.description,
                row.status,
                counts.get(row.namespace, 0),
                tuple(sorted(planned.get(row.namespace, ()))),
            )
            for row in taxonomy.TAXONOMY
        ]
        known = {row.namespace for row in taxonomy.TAXONOMY}
        for ns in sorted(set(counts) | set(planned)):
            if ns not in known:
                rows.append(
                    NamespaceInfo(
                        ns,
                        domains.get(ns, taxonomy.PLUGIN_DOMAIN),
                        "",
                        "plugin" if ns.startswith("x.") else "unlisted",
                        counts.get(ns, 0),
                        tuple(sorted(planned.get(ns, ()))),
                    )
                )
        return rows

    def describe(self, name: str) -> Description:
        """Signature line, params, returns, errors, examples and validation of op `name`."""
        from cad_for_ai.core.schema import _typed_params, describe_type, parse_docstring, sig_line

        spec = self.get(name)
        params, _ = _typed_params(spec)
        docs = []
        for p in params or ():
            docs.append(ParamDoc(p.name, describe_type(p.node), p.default, p.required, p.node.unit, p.doc))
        notes = parse_docstring(spec.doc).notes
        reason = self._unavailable_reason(spec)
        return Description(
            name=spec.name,
            version=spec.version,
            stability=spec.stability,
            summary=spec.summary,
            sig=sig_line(spec),
            params=tuple(docs),
            returns=spec.returns,
            errors=spec.errors,
            findings=spec.findings,
            examples=spec.examples,
            validated_by=spec.validated_by,
            notes=notes,
            schema=spec.params_schema,
            available=reason is None,
            reason=reason,
            requires=tuple(spec.requires),
            implements=spec.implements,
        )

    def reload(self) -> None:
        """Drop the in-memory state and rebuild the manifest (cold when sources changed)."""
        with self._lock:
            self._specs.clear()
            self._aliases.clear()
            self._manifest = None
            self._provisional = False
            self._entries_cache = None
            self.warnings = []
            self.plugin_records = []
            self.broken = {}
            self._broken_exc = {}
        self._data()


def _namespace(name: str) -> str:
    parts = name.split(".")
    return ".".join(parts[:2]) if parts[0] == "x" and len(parts) == 3 else parts[0]


def _module_stat(module: Any) -> tuple[int, int] | None:
    file = getattr(module, "__file__", None)
    if not file:
        return None
    try:
        st = os.stat(file)
    except OSError:
        return None
    return (st.st_size, st.st_mtime_ns)


_EP_LOCK = threading.Lock()
_EP_MEMO: list[Any] = []  # [(sys.path stamp, entry points)] of the last scan


def _path_stamp() -> tuple[tuple[str, int | None], ...]:
    """sys.path with the mtime of each directory: an install or uninstall adds or removes a dist-info directory."""
    out: list[tuple[str, int | None]] = []
    for entry in sys.path:
        try:
            out.append((entry, os.stat(entry or ".").st_mtime_ns))
        except OSError:
            out.append((entry, None))
    return tuple(out)


def _entry_points() -> list[Any]:
    """The entry points of group cad_for_ai.plugins. Scanning every distribution's metadata is the costliest step of
    a warm start, so one scan is shared by the manifest key, the plugin loader and plugin data dirs of a process,
    until sys.path or one of its directories changes."""
    stamp = _path_stamp()
    with _EP_LOCK:
        if _EP_MEMO and _EP_MEMO[0][0] == stamp:
            return list(_EP_MEMO[0][1])
    try:
        from importlib.metadata import entry_points

        found = list(entry_points(group=ENTRY_POINT_GROUP))
    except Exception:  # noqa: BLE001 - broken distribution metadata must not break discovery
        return []
    with _EP_LOCK:
        _EP_MEMO[:] = [(stamp, found)]
    return list(found)


def _shareable(module: str, owned: Sequence[str]) -> bool:
    """True when another process can import `module` by name to reach its extension: the package itself, a walked
    or plugin package, or an installed library. Scripts (__main__), test modules and file plugins
    (cadforai_ws_plugins.*) are not."""
    if any(module == p or module.startswith(p + ".") for p in owned):
        return True
    file = getattr(sys.modules.get(module), "__file__", None)
    parts = {part.lower() for part in Path(file).parts} if file else set()
    return "site-packages" in parts or "dist-packages" in parts


def _entry_point_module(ep: Any) -> str:
    """The module part of an entry point value ("pkg.mod:attr [extra]" -> "pkg.mod")."""
    module = getattr(ep, "module", None)
    if isinstance(module, str) and module:
        return module
    return str(getattr(ep, "value", "")).split(":")[0].split("[")[0].strip()


def _source_stats(top: str) -> list[str]:
    """Key parts (path, size, mtime_ns) of the sources of a top-level package or module, found with find_spec
    (nothing is imported)."""
    spec = _find_spec(top)
    if spec is None:
        return [f"src:{top}|missing"]
    out: list[str] = []
    locations = list(spec.submodule_search_locations or [])
    if locations:
        for loc in locations:
            files: list[tuple[str, int, int]] = []
            _scan_py(Path(loc), files, Path(loc))
            out += [f"src:{top}/{rel}|{size}|{mtime}" for rel, size, mtime in files]
    elif isinstance(spec.origin, str) and spec.origin.endswith(".py"):
        try:
            st = os.stat(spec.origin)
            out.append(f"src:{top}.py|{st.st_size}|{st.st_mtime_ns}")
        except OSError:
            out.append(f"src:{top}.py|missing")
    return out


def _files_fresh(files: Any) -> bool:
    """True when every [path, size, mtime_ns] recorded by the build still matches (plugin module files)."""
    for item in files or ():
        try:
            path, size, mtime = item
            st = os.stat(path)
        except (OSError, TypeError, ValueError):
            return False
        if (st.st_size, st.st_mtime_ns) != (size, mtime):
            return False
    return True


def _config_provider(name: str) -> str | None:
    try:
        from cad_for_ai.core.config import load_settings

        return load_settings().providers.get(name)
    except Exception:  # noqa: BLE001 - incl. NotImplementedError until config lands; no choice is made then
        return None


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_json(path: Path, data: Any) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=True, separators=(",", ":"), default=str), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


REGISTRY: Registry = Registry()
