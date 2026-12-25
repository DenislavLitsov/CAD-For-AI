"""Ops, interfaces and specs (section 4.3): the @op and @interface decorators, OpSpec, Metric, Example and Case.

`@op` validates every registration rule at import time (OpSpecError lists all violations), builds the OpSpec (schema,
origin, code digest, domain) and registers it with the active registry; it also records the spec under its module,
so a registry that imports (or finds already imported) a module collects its ops. `@interface` declares a reserved
contract (stability "planned") whose acceptance cases are kept by `acceptance(name)`.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import keyword
import os
import re
import sys
import threading
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal, TypeVar

from cad_for_ai.core.errors import CadError

__all__ = [
    "BUILTIN_MODEL_KINDS",
    "ENTITY_KINDS",
    "FOLLOWED_PACKAGES",
    "NON_UNIT_METRICS",
    "PRODUCES_ANY",
    "RESERVED_PARAMS",
    "Case",
    "Cost",
    "Example",
    "Kind",
    "Metric",
    "OpSpec",
    "OpSpecError",
    "Stability",
    "acceptance",
    "build_spec",
    "code_digest",
    "interface",
    "loading_origin",
    "op",
    "specs_of_module",
]

F = TypeVar("F", bound=Callable[..., Any])

Kind = str  # a registered model kind (4.10.1): mesh surface pointcloud brep sketch flat asm toolpath
# produces="any": the op returns a model of whatever kind it gets or is asked for (model.transform, model.convert),
# and gets `feature` and `save_as` like any producing op (core issue fix-mesh/produces-same-kind).
PRODUCES_ANY = "any"
Cost = Literal["instant", "fast", "slow", "heavy"]  # default timeouts 10 / 60 / 600 / 3600 s
Stability = Literal["planned", "experimental", "beta", "stable", "deprecated"]
RESERVED_PARAMS = frozenset(
    {
        "detail",
        "fields",
        "since",
        "cache",
        "timeout_s",
        "parallel",
        "job",
        "crosscheck",
        "budget_tokens",
        "workspace",
        "repeat",
        "retries",
        "feature",
        "save_as",
    }
)
BUILTIN_MODEL_KINDS: tuple[str, ...] = ("mesh", "surface", "pointcloud", "brep", "sketch", "flat", "asm", "toolpath")
ENTITY_KINDS: tuple[str, ...] = ("face", "edge", "vertex", "body", "part", "entity", "point", "axis", "plane")
REF_SPECIAL_KINDS: tuple[str, ...] = ("profile", "result", "file", "outfile", "any")
# Metric units that are not unit symbols (section 4.3 Metric.unit); keys of such metrics carry no unit suffix.
# "factor" is a dimensionless number that is not a count (safety_factor, k_factor, scale; 4.2 "factors such as
# safety_factor"). Any other Metric.unit must be a unit symbol registered in this process when the op registers.
NON_UNIT_METRICS: frozenset[str] = frozenset({"count", "bool", "str", "enum", "ref", "table", "path", "factor"})
_COSTS = ("instant", "fast", "slow", "heavy")
_STABILITIES = ("planned", "experimental", "beta", "stable", "deprecated")
_SHAPES = ("scalar", "vec2", "vec3", "mat3", "list", "table", "map", "stats")
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*){1,2}$")
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_ERROR_CODE_RE = re.compile(r"^[EW]_[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*$")
_FINDING_CODE_RE = re.compile(r"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$")
SUMMARY_MAX = 90


class OpSpecError(Exception):
    """An @op or @interface declaration breaks a registration rule; raised when its module is imported."""

    def __init__(self, op: str, problems: Sequence[str]) -> None:
        self.op = op
        self.problems = tuple(problems)
        super().__init__(f"{op}: " + "; ".join(self.problems))


@dataclass(frozen=True)
class Metric:
    """A returned metric: unit symbol (or "count" "bool" "str" "enum" "ref" "table" "path"), one-line doc, shape.

    priority 0 is always shown, 1 at normal detail, 2 only at detail=full; volatile metrics (timestamps, machine
    facts) are excluded from golden files and byte-identity checks. crosscheck (2.5 rule 5): None compares the
    metric between the B-rep and its tessellation when the result declares a positive band for it; True compares
    it always, exactly when its band is 0 (counts both kernels must agree on: genus, voids); False never (counts
    that differ by nature: B-rep edges against triangle edges). exact: the reply keeps 12 digits, for a number that the
    caller goes on calculating with (4.2).
    """

    unit: str
    doc: str
    shape: Literal["scalar", "vec2", "vec3", "mat3", "list", "table", "map", "stats"] = "scalar"
    priority: int = 1
    volatile: bool = False
    crosscheck: bool | None = None
    exact: bool = False


@dataclass(frozen=True)
class Example:
    """Runnable params and expected paths. Setup calls share an isolated example workspace.

    result_from maps a ResultRef parameter to the one-based setup call supplying its result ID.
    """

    params: Mapping[str, Any]
    expect: Mapping[str, tuple[Any, float]] = field(default_factory=lambda: MappingProxyType({}))
    note: str = ""
    setup: tuple[Mapping[str, Any], ...] = ()
    result_from: Mapping[str, int] = field(default_factory=lambda: MappingProxyType({}))


@dataclass(frozen=True)
class Case:
    """An interface acceptance case: expect maps a metric path to (value, relative tolerance); the derivation is
    a formula or source in one line."""

    params: Mapping[str, Any]
    expect: Mapping[str, tuple[float, float]]
    derivation: str

    def example(self) -> Example:
        """Replay the original relative acceptance band in the absolute-tolerance example runner."""
        expected = {
            path: (
                value,
                rel * (abs(value) or 1) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0,
            )
            for path, (value, rel) in self.expect.items()
        }
        return Example(self.params, expected, note=self.derivation)


@dataclass(frozen=True)
class OpSpec:
    """Everything the registry knows about one op (section 4.3); built by @op / @interface or by an op loader."""

    name: str
    version: str
    func: Callable[..., Any]
    summary: str
    doc: str
    params_schema: Mapping[str, Any]  # JSON Schema 2020-12, generated (section 4.4)
    returns: Mapping[str, Metric]
    accepts: tuple[Kind, ...]
    produces: Kind | None
    requires: tuple[str, ...]
    cost: Cost
    threads: int | Literal["all"]
    mem_mb: int
    deterministic: bool
    cacheable: bool
    runs_in: Literal["worker", "main"]
    stability: Stability
    validated_by: tuple[str, ...]
    errors: tuple[str, ...]
    findings: tuple[str, ...]
    examples: tuple[Example, ...]
    implements: str | None
    aliases: tuple[str, ...]
    keywords: tuple[str, ...]
    deprecated: str | None
    exclusive: tuple[tuple[str, ...], ...]  # parameter groups whose members exclude each other (execute step 3)
    domain: str  # taxonomy domain (2.1); x.* ops declare one or get "plugins"
    origin: str  # "builtin" | "dist:<name>==<ver>" | "file:<path>#<sha8>" | "composite:<path>#<sha8>"
    # | "local" (scripts and tests outside a plugin) | "stub" (testing.stub_op)
    code_digest: str  # digest of the op's code (4.12): module + imported lib modules, or the composite file
    module: str  # import path for lazy loading
    edits: str | None = None  # the parameter whose model the op changes: what it makes is the next version of it (4.11)
    derives: str | None = None  # the parameter from which it makes something else, which is saved as "<input>-<op>"
    derives_when: tuple[str, Any] | None = None  # (parameter, value): with this value an op that edits derives as well

    @property
    def main_input(self) -> str:
        """The parameter that a result without a name of its own is called after."""
        return self.edits or self.derives or "model"

    def derived(self, params: Mapping[str, Any]) -> bool:
        """Whether a call with these parameters makes something else of the main input than its next version."""
        if self.derives_when is None:
            return self.derives is not None
        name, value = self.derives_when
        return bool(params.get(name) == value)

    def __getattribute__(self, name: str) -> Any:
        # @op stores a _LazyDigest: the digest is computed on first read (a cache key, the manifest), not at import
        # time, so importing an op module stays within the import budget of 7.6 (core issues impl-io/C1, impl-fe/C1);
        # the value then replaces it. Copies made from the fields or __dict__ carry the pending digest along.
        value = object.__getattribute__(self, name)
        if name == "code_digest" and type(value) is _LazyDigest:
            value = value()
            object.__setattr__(self, "code_digest", value)
        return value


# ---------------------------------------------------------------------------------------------------------------
# origins, module records and acceptance cases

_ORIGIN: contextvars.ContextVar[tuple[str, str | None] | None] = contextvars.ContextVar("cadforai_origin", default=None)
_LOCK = threading.RLock()
_BY_MODULE: dict[str, dict[str, OpSpec]] = {}
_ACCEPTANCE: dict[str, tuple[Case, ...]] = {}


@contextlib.contextmanager
def loading_origin(origin: str, *, digest: str | None = None) -> Iterator[None]:
    """Ops registered inside this block get `origin` ("dist:<name>==<ver>", "file:<path>#<sha8>"); the registry and
    the plugin loader wrap plugin imports in it."""
    token = _ORIGIN.set((origin, digest))
    try:
        yield
    finally:
        _ORIGIN.reset(token)


def specs_of_module(module: str) -> list[OpSpec]:
    """Every op spec registered by `module` (in registration order); the registry collects ops from here, so a
    module imported before the registry was built still contributes its ops."""
    with _LOCK:
        return list(_BY_MODULE.get(module, {}).values())


def acceptance(name: str) -> tuple[Case, ...]:
    """Analytic cases of an interface or of its built-in implementation, if declared."""
    return _ACCEPTANCE.get(name, ())


def _record(spec: OpSpec) -> None:
    with _LOCK:
        _BY_MODULE.setdefault(spec.module, {})[spec.name + "@" + spec.version.split(".")[0]] = spec


def _origin_for(module: str) -> str:
    origin = _ORIGIN.get()
    if origin:
        return origin[0]
    if module == "cad_for_ai" or module.startswith("cad_for_ai."):
        return "builtin"
    # Ops defined in scripts, notebooks and test packages; plugin loaders set "dist:..." / "file:..." explicitly.
    return "local"


# ---------------------------------------------------------------------------------------------------------------
# code digests (section 4.12)

_PKG_ROOT = Path(__file__).resolve().parent.parent  # .../cad_for_ai
_FILE_SHA: dict[tuple[str, int, int], str] = {}
_LIB_IMPORTS: dict[tuple[str, int, int], tuple[str, ...]] = {}
_TREE_DIGEST: dict[tuple[tuple[str, int, int], ...], str] = {}


def _stat_key(path: Path) -> tuple[str, int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (str(path), st.st_size, st.st_mtime_ns)


def _file_sha(path: Path) -> str:
    key = _stat_key(path)
    if key is None:
        return hashlib.sha256(str(path).encode("utf-8")).hexdigest()
    cached = _FILE_SHA.get(key)
    if cached is None:
        cached = hashlib.sha256(path.read_bytes()).hexdigest()
        _FILE_SHA[key] = cached
    return cached


def _module_path(module: str) -> Path | None:
    mod = sys.modules.get(module)
    file = getattr(mod, "__file__", None) if mod is not None else None
    if not file:
        return None
    path = Path(file)
    return path if path.suffix == ".py" and path.exists() else None


# First-party code an op runs besides its own module, followed by its code digest (4.12): the shared libraries, the
# pipeline engine (design.*, check.regress, report.*) and model.script's sandbox (core issue impl-pipeline/PIPE-3).
FOLLOWED_PACKAGES: tuple[str, ...] = ("cad_for_ai.lib", "cad_for_ai.pipeline", "cad_for_ai.script")


def _followed(name: str) -> bool:
    return any(name == p or name.startswith(p + ".") for p in FOLLOWED_PACKAGES)


def _lib_module_path(name: str) -> Path | None:
    """The source file of a followed first-party module (FOLLOWED_PACKAGES), else None."""
    parts = name.split(".")
    if not _followed(name) or name == "cad_for_ai.lib" or len(parts) < 2:
        return None
    base = _PKG_ROOT.joinpath(*parts[1:])
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


_MEMO_VERSION = 3  # 2: FOLLOWED_PACKAGES (lib, pipeline, script); 3: modules named in string constants
_PERSISTED: dict[str, Path] = {}  # last memo read, never the destination for a later write
_PERSIST_LOCK = threading.Lock()
_IMPORT_BATCH = threading.local()


def _memo_text(key: tuple[str, int, int]) -> str:
    return f"{key[0]}|{key[1]}|{key[2]}"


def _memo_file() -> Path | None:
    """Resolve the current cache for each disk operation. Discovery and execution can use different roots."""
    try:
        from cad_for_ai.core.paths import cache_dir

        return cache_dir() / "lib-imports.json"
    except (OSError, ValueError, ImportError, NotImplementedError, AttributeError):
        return None


def _memo_entries(target: Path) -> dict[str, Any]:
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    entries = data.get("entries") if isinstance(data, dict) and data.get("v") == _MEMO_VERSION else None
    return entries if isinstance(entries, dict) else {}


def _persisted_imports(key: tuple[str, int, int]) -> tuple[str, ...] | None:
    """The lib imports of a source file as an earlier process found them (<cache dir>/lib-imports.json, keyed by
    path, size and mtime_ns): warm processes do not parse lib sources again."""
    with _PERSIST_LOCK:
        target = _memo_file()
        if target is not None and _PERSISTED.get("path") != target:
            _PERSISTED["path"] = target
            for text, names in _memo_entries(target).items():
                if isinstance(names, list) and all(isinstance(n, str) for n in names):
                    _LIB_IMPORTS.setdefault(_split_memo(str(text)), tuple(names))
        return _LIB_IMPORTS.get(key)


def _split_memo(text: str) -> tuple[str, int, int]:
    head, _, mtime = text.rpartition("|")
    path, _, size = head.rpartition("|")
    try:
        return (path, int(size), int(mtime))
    except ValueError:
        return (text, -1, -1)


def _write_imports(target: Path, additions: dict[str, list[str]]) -> None:
    """Merge under _PERSIST_LOCK, checking freshness once per file at publication time."""
    try:
        entries = _memo_entries(target)
        entries.update(additions)
        kept = {}
        for text, value in entries.items():
            path, size, mtime = _split_memo(str(text))
            if _stat_key(Path(path)) == (path, size, mtime):
                kept[text] = value
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f"{target.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"v": _MEMO_VERSION, "entries": kept}, sort_keys=True), encoding="utf-8")
        os.replace(tmp, target)
    except OSError:
        return  # a read-only or busy cache directory only costs a parse in the next process


@contextlib.contextmanager
def _batch_import_memo() -> Iterator[None]:
    """Defer only disk writes while a cold manifest computes all its lazy code digests.

    Never hold the lock over plugin code or share a mutable batch with another thread.
    In-memory imports and digest invalidation keep using the current source stat keys.
    """
    outer = getattr(_IMPORT_BATCH, "pending", None)
    pending: dict[Path, dict[str, list[str]]] = {}
    _IMPORT_BATCH.pending = pending
    try:
        yield
    finally:
        _IMPORT_BATCH.pending = outer
        if pending:
            with _PERSIST_LOCK:
                # Discard deferred writes for any cache that is no longer active.
                target = _memo_file()
                if target is not None and target in pending:
                    _write_imports(target, pending[target])


def _persist_imports(key: tuple[str, int, int], names: tuple[str, ...]) -> None:
    """Persist immediately outside a manifest build, including standalone plugin lookups."""
    with _PERSIST_LOCK:
        target = _memo_file()
        if target is None:
            return
        pending = getattr(_IMPORT_BATCH, "pending", None)
        if pending is None:
            _write_imports(target, {_memo_text(key): list(names)})
        else:
            pending.setdefault(target, {})[_memo_text(key)] = list(names)


def _lib_imports(path: Path) -> tuple[str, ...]:
    """Followed first-party modules (FOLLOWED_PACKAGES: cad_for_ai.lib, .pipeline, .script) imported by a source file
    (AST scan, memoised by path, size and mtime_ns in this process and in <cache dir>/lib-imports.json across
    processes)."""
    key = _stat_key(path)
    if key is not None and key in _LIB_IMPORTS:
        return _LIB_IMPORTS[key]
    if key is not None:
        found_before = _persisted_imports(key)
        if found_before is not None:
            return found_before
    import ast

    found: list[str] = []
    try:
        tree = ast.parse(path.read_bytes())
    except (OSError, SyntaxError, ValueError):
        tree = None
    if tree is not None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found += [a.name for a in node.names if _followed(a.name)]
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                if _followed(node.module):
                    found.append(node.module)
                    found += [f"{node.module}.{a.name}" for a in node.names]
                elif node.module == "cad_for_ai":  # from cad_for_ai import script
                    found += [f"cad_for_ai.{a.name}" for a in node.names if _followed(f"cad_for_ai.{a.name}")]
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and _followed(node.value):
                found.append(node.value)  # a module run by name: python -m cad_for_ai.pipeline.script_worker
    result = tuple(sorted({name for name in found if _lib_module_path(name) is not None}))
    if key is not None:
        _LIB_IMPORTS[key] = result
        _persist_imports(key, result)
    return result


def _source_checkout() -> bool:
    parts = {p.lower() for p in _PKG_ROOT.parts}
    return "site-packages" not in parts and "dist-packages" not in parts


def _tree_digest(dirs: Sequence[str]) -> str:
    """sha256 over the sources of package sub-directories (core/ and kernel/), memoised by (path, size, mtime_ns)."""
    files: list[Path] = []
    for d in dirs:
        root = _PKG_ROOT / d
        if root.is_dir():
            files += sorted(root.rglob("*.py"))
    keys = tuple(k for k in (_stat_key(f) for f in files) if k is not None)
    cached = _TREE_DIGEST.get(keys)
    if cached is None:
        h = hashlib.sha256()
        for f in files:
            h.update(f.relative_to(_PKG_ROOT).as_posix().encode("utf-8"))
            h.update(_file_sha(f).encode("ascii"))
        cached = h.hexdigest()
        _TREE_DIGEST.clear()
        _TREE_DIGEST[keys] = cached
    return cached


class _LazyDigest:
    """code_digest(module, origin, func=func), computed when OpSpec.code_digest is first read."""

    def __init__(self, module: str, origin: str, func: Callable[..., Any] | None) -> None:
        self.module, self.origin, self.func = module, origin, func

    def __call__(self) -> str:
        return code_digest(self.module, self.origin, func=self.func)


def code_digest(module: str, origin: str, *, func: Callable[..., Any] | None = None) -> str:
    """The code digest of an op (section 4.12). Built-in: its module source and every first-party module of
    FOLLOWED_PACKAGES (cad_for_ai.lib, cad_for_ai.pipeline, cad_for_ai.script) it imports, transitively, plus core/ and
    kernel/ in a source or editable checkout. A file plugin: the file's sha256. A distribution plugin: its origin
    with the module source. Composite ops bring their own."""
    path = _module_path(module)
    h = hashlib.sha256()
    if path is None:
        text = module
        if func is not None:
            try:
                import inspect

                text += inspect.getsource(func)
            except (OSError, TypeError):
                text += getattr(func, "__qualname__", "")
        h.update(text.encode("utf-8"))
        return h.hexdigest()
    if origin.startswith("file:"):
        return _file_sha(path)
    if origin.startswith("dist:"):
        h.update(origin.encode("utf-8"))
        h.update(_file_sha(path).encode("ascii"))
        return h.hexdigest()
    h.update(_file_sha(path).encode("ascii"))
    if origin == "builtin":
        seen: set[str] = set()
        todo = list(_lib_imports(path))
        while todo:
            name = todo.pop()
            if name in seen:
                continue
            seen.add(name)
            lib_path = _lib_module_path(name)
            if lib_path is not None:
                todo += [n for n in _lib_imports(lib_path) if n not in seen]
        for name in sorted(seen):
            lib_path = _lib_module_path(name)
            if lib_path is not None:
                h.update(name.encode("utf-8"))
                h.update(_file_sha(lib_path).encode("ascii"))
        if _source_checkout() and not os.environ.get("CADFORAI_NO_TREE_DIGEST"):
            h.update(_tree_digest(("core", "kernel")).encode("ascii"))
    return h.hexdigest()


# ---------------------------------------------------------------------------------------------------------------
# rule checks


def _known_model_kinds() -> set[str]:
    from cad_for_ai.core.extensions import extension_records

    kinds = set(BUILTIN_MODEL_KINDS)
    kinds |= {key for kind, key, _ in extension_records("model_kind") if kind == "model_kind"}
    return kinds


def _domain_for(name: str, declared: str | None, problems: list[str]) -> str:
    from cad_for_ai.core import taxonomy

    domains = {row.domain for row in taxonomy.TAXONOMY} | {taxonomy.PLUGIN_DOMAIN}
    ns = name.split(".")[0]
    if declared is not None:
        if declared not in domains:
            problems.append(
                f"domain {declared!r} is not a taxonomy domain (cad_for_ai.core.taxonomy.TAXONOMY lists them)"
            )
        return declared
    if ns == "x":
        return taxonomy.PLUGIN_DOMAIN
    row = taxonomy.BY_NAMESPACE.get(ns)
    return row.domain if row is not None else taxonomy.PLUGIN_DOMAIN


def _check_name(name: str, problems: list[str]) -> None:
    if not isinstance(name, str) or not _NAME_RE.match(name):
        problems.append(f"name {name!r} must match ^[a-z][a-z0-9_]*(\\.[a-z][a-z0-9_]*){{1,2}}$")
        return
    segments = name.split(".")
    for seg in segments:
        if keyword.iskeyword(seg):
            problems.append(f"name segment {seg!r} is a Python keyword")
    if len(segments) == 3 and segments[0] != "x":
        problems.append("three-segment names are for plugins: x.<plugin>.<op>")
    if segments[0] == "x" and len(segments) != 3:
        problems.append("plugin ops are named x.<plugin>.<op>")


def _check_returns(returns: Mapping[str, Metric], problems: list[str]) -> dict[str, Metric]:
    """Metric keys, shapes, docs and units. Units are checked against this process's unit table only: a lookup
    through the manifest here would run inside the op module's import (section 4.4: a half-imported module must
    never reach the manifest), so an op module imports the module that registers a plugin unit first."""
    from cad_for_ai.core.units import registered_unit, suffix_of

    out: dict[str, Metric] = {}
    if not isinstance(returns, Mapping):
        problems.append("returns must map metric keys to Metric")
        return out
    for key, metric in returns.items():
        if not isinstance(key, str) or not _KEY_RE.match(key):
            problems.append(f"metric key {key!r} must match [a-z][a-z0-9_]*")
            continue
        if not isinstance(metric, Metric):
            problems.append(f"returns[{key!r}] must be a Metric")
            continue
        if metric.shape not in _SHAPES:
            problems.append(f"returns[{key!r}].shape {metric.shape!r} is not one of {'|'.join(_SHAPES)}")
        if metric.priority not in (0, 1, 2):
            problems.append(f"returns[{key!r}].priority must be 0, 1 or 2")
        if not metric.doc.strip() or not metric.doc.isascii():
            problems.append(f"returns[{key!r}].doc must be one ASCII line")
        suffix = suffix_of(key)
        unit_is_symbol = metric.unit not in NON_UNIT_METRICS
        if unit_is_symbol and (not isinstance(metric.unit, str) or registered_unit(metric.unit) is None):
            problems.append(
                f"returns[{key!r}].unit {metric.unit!r} is neither a registered unit symbol nor one of "
                f"{'|'.join(sorted(NON_UNIT_METRICS))}"
            )
            continue
        if suffix is not None and metric.unit != suffix:
            problems.append(f"metric {key!r} ends in _{suffix} but declares unit {metric.unit!r}")
        elif suffix is None and unit_is_symbol:
            problems.append(f"metric {key!r} has unit {metric.unit!r} but no _{metric.unit} suffix")
        out[key] = metric
    return out


def _normalise_examples(examples: Sequence[Example | Mapping[str, Any]], problems: list[str]) -> tuple[Example, ...]:
    out: list[Example] = []
    for i, ex in enumerate(examples):
        if isinstance(ex, Example):
            out.append(ex)
        elif isinstance(ex, Mapping):
            keys = set(ex)
            if "params" in keys and keys <= {"params", "expect", "note", "setup", "result_from"}:
                if not isinstance(ex.get("setup", ()), (list, tuple)):
                    problems.append(f"example {i + 1} setup must be an ordered list of calls")
                    continue
                if not isinstance(ex.get("result_from", {}), Mapping):
                    problems.append(f"example {i + 1} result_from must map parameters to setup calls")
                    continue
                out.append(
                    Example(
                        params=MappingProxyType(dict(ex["params"])),
                        expect=MappingProxyType(dict(ex.get("expect", {}))),
                        note=str(ex.get("note", "")),
                        setup=tuple(ex.get("setup", ())),
                        result_from=MappingProxyType(dict(ex.get("result_from", {}))),
                    )
                )
            else:
                out.append(Example(params=MappingProxyType(dict(ex))))
        else:
            problems.append(f"example {i + 1} must be an Example or a mapping of params")
    for i, example in enumerate(out, 1):
        if not isinstance(example.setup, (list, tuple)):
            problems.append(f"example {i} setup must be an ordered list of calls")
            continue
        for j, step in enumerate(example.setup, 1):
            if (
                not isinstance(step, Mapping)
                or set(step) != {"op", "params"}
                or not isinstance(step["op"], str)
                or not _NAME_RE.fullmatch(step["op"])
                or not isinstance(step["params"], Mapping)
            ):
                problems.append(f"example {i} setup step {j} needs an op name and a params mapping")
    return tuple(out)


def build_spec(
    func: Callable[..., Any],
    name: str,
    *,
    version: str,
    returns: Mapping[str, Metric],
    accepts: Sequence[Kind] = (),
    produces: Kind | None = None,
    requires: Sequence[str] = (),
    cost: Cost = "fast",
    threads: int | Literal["all"] = 1,
    mem_mb: int = 500,
    deterministic: bool = True,
    cacheable: bool = True,
    runs_in: Literal["worker", "main"] = "worker",
    stability: Stability = "experimental",
    validated_by: Sequence[str] = (),
    errors: Sequence[str] = (),
    findings: Sequence[str] = (),
    examples: Sequence[Example | Mapping[str, Any]] = (),
    implements: str | None = None,
    aliases: Sequence[str] = (),
    keywords: Sequence[str] = (),
    deprecated: str | None = None,
    exclusive: Sequence[Sequence[str]] = (),
    edits: str | None = None,
    derives: str | None = None,
    derives_when: tuple[str, Any] | None = None,
    domain: str | None = None,
    origin: str | None = None,
    digest: str | None = None,
    module: str | None = None,
    check_docs: bool = True,
) -> OpSpec:
    """Validate the registration rules of section 4.3 and build the OpSpec (raises OpSpecError listing every
    problem). @op, @interface and op loaders (composite ops: pass origin, digest and module) use it."""
    from cad_for_ai.core.schema import analyze, build_schema, coerce

    problems: list[str] = []
    _check_name(name, problems)
    if not isinstance(version, str) or not _SEMVER_RE.match(version):
        problems.append(f"version {version!r} must be semver (MAJOR.MINOR.PATCH)")
    analysis = analyze(func)
    problems += list(analysis.problems)
    doc = analysis.doc
    if check_docs:
        if not doc.summary:
            problems.append("docstring: a summary line is required")
        elif len(doc.summary) > SUMMARY_MAX:
            problems.append(f"docstring: summary line is {len(doc.summary)} chars (<= {SUMMARY_MAX})")
        if not doc.summary.isascii():
            problems.append("docstring: summary must be ASCII")
        if analysis.params and "Args" not in doc.sections:
            problems.append("docstring: an 'Args:' section is required")
        # describe (CLI and MCP) prints Args lines and Notes verbatim, and all output is ASCII
        for arg, text in doc.args.items():
            if not text.isascii():
                problems.append(f"docstring: the Args line of {arg} must be ASCII")
        if not doc.notes.isascii():
            problems.append("docstring: Notes must be ASCII")
    returns_ = _check_returns(returns, problems)
    if cost not in _COSTS:
        problems.append(f"cost {cost!r} is not one of {'|'.join(_COSTS)}")
    if not (threads == "all" or (isinstance(threads, int) and not isinstance(threads, bool) and threads >= 1)):
        problems.append("threads must be an int >= 1 or 'all'")
    if not isinstance(mem_mb, int) or isinstance(mem_mb, bool) or mem_mb <= 0:
        problems.append("mem_mb must be a positive int")
    if runs_in not in ("worker", "main"):
        problems.append("runs_in must be 'worker' or 'main'")
    if stability not in _STABILITIES:
        problems.append(f"stability {stability!r} is not one of {'|'.join(_STABILITIES)}")
    examples_ = _normalise_examples(examples, problems)
    if stability == "stable":
        if not validated_by:
            problems.append("stability 'stable' requires validated_by (>= 1 analytic test id)")
        if not examples_:
            problems.append("stability 'stable' requires >= 1 example")
    known = _known_model_kinds()
    for kind in accepts:
        if kind not in known:
            problems.append(f"accepts: {kind!r} is not a registered model kind")
    if produces is not None and produces != PRODUCES_ANY and produces not in known:
        problems.append(f"produces: {produces!r} is not a registered model kind (or 'any')")
    valid_ref_kinds = known | set(ENTITY_KINDS) | set(REF_SPECIAL_KINDS)
    for p in analysis.params:
        for ref in p.node.refs():
            bad = [k for k in ref.kinds if k not in valid_ref_kinds]
            if bad:
                problems.append(f"{p.name}: Ref kinds {bad} are not registered kinds")
    declared = {p.name for p in analysis.params}
    groups: list[tuple[str, ...]] = []
    for group in exclusive:
        members = tuple(group)
        if isinstance(group, str) or len(members) < 2:
            problems.append(f"exclusive group {group!r} needs at least two parameter names")
            continue
        for member in members:
            if member not in declared:
                problems.append(f"exclusive: {member!r} is not a parameter")
        groups.append(members)
    if edits is not None and derives is not None:
        problems.append("edits and derives exclude each other: an op changes its main input or makes something else")
    takes_model = {p.name for p in analysis.params if any(_whole_model(ref, known) for ref in p.node.refs())}
    for key, value in (("edits", edits), ("derives", derives)):
        if value is not None and produces is None:
            problems.append(f"{key}: the op produces no model")
        elif value is not None and value not in takes_model:
            problems.append(f"{key}: {value!r} is not a parameter that takes a model")
    if derives_when is not None:
        chosen, value = derives_when
        node = next((p.node for p in analysis.params if p.name == chosen), None)
        if edits is None:
            problems.append("derives_when goes with edits: it names the exception")
        elif node is None:
            problems.append(f"derives_when: {chosen!r} is not a parameter")
        elif node.kind == "literal" and value not in node.values:
            problems.append(f"derives_when: {chosen} is never {value!r}")
    for code in errors:
        if not _ERROR_CODE_RE.match(code):
            problems.append(f"errors: {code!r} is not an E_*/W_* code")
    for code in findings:
        if not _FINDING_CODE_RE.match(code) or code.startswith(("E_", "W_")):
            problems.append(f"findings: {code!r} is not a <DOMAIN>_<NAME> finding code")
    for alias in aliases:
        if not _NAME_RE.match(alias):
            problems.append(f"alias {alias!r} is not a valid op name")
    if implements is not None and not _NAME_RE.match(implements):
        problems.append(f"implements {implements!r} is not a valid op name")
    for req in requires:
        if not isinstance(req, str) or not re.match(r"^(?:[a-z][a-z0-9_]*|tool:[a-z][a-z0-9_]*)$", req):
            problems.append(
                f"requires: {req!r} is not a requirement name (brep, render, yaml, mcp, affinity, tool:<name>)"
            )
    domain_ = _domain_for(name, domain, problems)
    mod = module or str(getattr(func, "__module__", "") or "")
    if problems:
        raise OpSpecError(name, problems)
    other = f"the name of {derives or edits} with -{name.split('.')[-1]} added"
    called = other if derives else f"the next version of {edits}" if edits else None
    if derives_when is not None:
        called = f"{called}; for {derives_when[0]}={derives_when[1]} {other}"
    schema = build_schema(analysis.params, inject_feature=produces is not None, called=called)
    for i, example in enumerate(examples_, 1):
        if not isinstance(example.result_from, Mapping):
            problems.append(f"example {i} result_from must map parameters to setup calls")
            continue
        for key, number in example.result_from.items():
            ref = schema["properties"].get(key, {}).get("x-ref", {})
            if (
                key not in example.params
                or "result" not in ref.get("kinds", ())
                or type(number) is not int
                or not 1 <= number <= len(example.setup)
            ):
                problems.append(
                    f"example {i} result_from needs a ResultRef parameter and a one-based setup call number"
                )
    if problems:
        raise OpSpecError(name, problems)
    origin_ = origin or _origin_for(mod)
    # A file loader can pin the digest of the bytes it actually executed, even
    # when the next edit preserves the timestamp and file length.
    loading = _ORIGIN.get()
    if loading and origin_ == loading[0] and digest is None:
        digest = loading[1]
    spec = OpSpec(
        name=name,
        version=version,
        func=func,
        summary=doc.summary,
        doc=getattr(func, "__doc__", "") or "",
        params_schema=MappingProxyType(schema),
        returns=MappingProxyType(dict(returns_)),
        accepts=tuple(accepts),
        produces=produces,
        requires=tuple(requires),
        cost=cost,
        threads=threads,
        mem_mb=mem_mb,
        deterministic=deterministic,
        cacheable=cacheable,
        runs_in=runs_in,
        stability=stability,
        validated_by=tuple(validated_by),
        errors=tuple(errors),
        findings=tuple(findings),
        examples=examples_,
        implements=implements,
        aliases=tuple(aliases),
        keywords=tuple(keywords),
        deprecated=deprecated,
        exclusive=tuple(groups),
        domain=domain_,
        origin=origin_,
        code_digest=digest or _LazyDigest(mod, origin_, func),  # type: ignore[arg-type]
        module=mod,
        edits=edits,
        derives=derives,
        derives_when=derives_when,
    )
    example_problems: list[str] = []
    for i, ex in enumerate(examples_):
        try:
            coerce(spec, ex.params, {})
        except CadError as exc:
            example_problems.append(f"example {i + 1} does not validate: {getattr(exc, 'msg', exc)}")
    if example_problems:
        raise OpSpecError(name, example_problems)
    return spec


def _whole_model(ref: Any, known: Collection[str]) -> bool:
    """Whether a parameter with this Ref takes a model, not an entity on one, a profile or a file."""
    return not ref.entity and any(kind in known or kind == "any" for kind in ref.kinds)


def _register(spec: OpSpec) -> None:
    from cad_for_ai.core.registry import active

    _record(spec)
    active().register(spec)


def op(
    name: str,
    *,
    version: str,
    returns: Mapping[str, Metric],
    accepts: Sequence[Kind] = (),
    produces: Kind | None = None,
    requires: Sequence[str] = (),
    cost: Cost = "fast",
    threads: int | Literal["all"] = 1,
    mem_mb: int = 500,
    deterministic: bool = True,
    cacheable: bool = True,
    runs_in: Literal["worker", "main"] = "worker",
    stability: Stability = "experimental",
    validated_by: Sequence[str] = (),
    errors: Sequence[str] = (),
    findings: Sequence[str] = (),
    examples: Sequence[Example | Mapping[str, Any]] = (),
    acceptance: Sequence[Case] = (),
    implements: str | None = None,
    aliases: Sequence[str] = (),
    keywords: Sequence[str] = (),
    deprecated: str | None = None,
    exclusive: Sequence[Sequence[str]] = (),
    edits: str | None = None,
    derives: str | None = None,
    derives_when: tuple[str, Any] | None = None,
    domain: str | None = None,
) -> Callable[[F], F]:
    """Register `func` as op `name`; return it unchanged (tests may call it directly with a Ctx).

    Rules checked at registration (violations raise OpSpecError when the module is imported):
    - name: ^[a-z][a-z0-9_]*(\\.[a-z][a-z0-9_]*){1,2}$, segments are not Python keywords; plugins use x.<plugin>.<op>
    - optional first parameter `ctx: Ctx` (not in the schema); every other parameter keyword-able, annotated with a
      supported type (4.4), required or defaulted; no *args/**kwargs; no name in RESERVED_PARAMS
    - a parameter whose name ends in a registered unit suffix (longest match) is annotated with that Unit, and a
      Unit-annotated parameter's name ends in its suffix; dimensionless numbers (scale, k_factor) may be plain float
    - a default of None requires "| None" in the annotation
    - docstring: summary line <= 90 chars; "Args:" with one line per parameter; optional "Notes:"
    - produces != None injects optional `feature: str` and `save_as: str` into the schema (ctx.feature, ctx.save_as)
    - every name in `exclusive` is a declared parameter; `accepts`/`produces` and Ref kinds are registered kinds
    - a result that nobody names (save_as) is the next version of the parameter `model`. edits="wall": of that one
      instead. derives="model": the op makes something else of it, saved as "<input>-<op>", so that the name of the
      input keeps meaning the input. derives_when=("op", "intersect"), beside edits: it does so with this value only
    - stability "stable" requires validated_by (>= 1 analytic test id) and >= 1 example
    - acceptance preserves an interface's analytic cases and supplies examples unless explicit examples are given
    Return a Result, or a mapping of metrics (wrapped as Result(data=...)).
    """

    def deco(func: F) -> F:
        cases = _validated_cases(name, acceptance) if acceptance else ()
        spec = build_spec(
            func,
            name,
            version=version,
            returns=returns,
            accepts=accepts,
            produces=produces,
            requires=requires,
            cost=cost,
            threads=threads,
            mem_mb=mem_mb,
            deterministic=deterministic,
            cacheable=cacheable,
            runs_in=runs_in,
            stability=stability,
            validated_by=validated_by,
            errors=errors,
            findings=findings,
            examples=examples or tuple(case.example() for case in cases),
            implements=implements,
            aliases=aliases,
            keywords=keywords,
            deprecated=deprecated,
            exclusive=exclusive,
            edits=edits,
            derives=derives,
            derives_when=derives_when,
            domain=domain,
        )
        _register(spec)
        if cases:
            _ACCEPTANCE[name] = cases
            func.__cadforai_acceptance__ = cases  # type: ignore[attr-defined]
        func.__cadforai_op__ = spec.name  # type: ignore[attr-defined]
        return func

    return deco


def interface(
    name: str,
    *,
    version: str,
    returns: Mapping[str, Metric],
    acceptance: Sequence[Case],
    accepts: Sequence[Kind] = (),
    produces: Kind | None = None,
    requires: Sequence[str] = (),
) -> Callable[[F], F]:
    """Declare a reserved contract (stability "planned"); the stub's signature and docstring are the contract.

    acceptance holds at least one analytic Case. Calling it raises E_NOT_IMPLEMENTED whose fix is the command
    "cadforai plugin new x.<you> --implements <name>" plus any provider listed in the plugin index (7.4). A provider
    registers as x.<plugin>.<op> with implements="<name>", a schema that accepts every interface parameter and returns
    every declared metric; the registry resolves the interface to its single available provider, or to the one config
    "providers" names (E_OP_CONFLICT otherwise). Planned contracts are excluded from the kit's run and golden checks.
    """

    def deco(func: F) -> F:
        cases = _validated_cases(name, acceptance)
        spec = build_spec(
            func,
            name,
            version=version,
            returns=returns,
            accepts=accepts,
            produces=produces,
            requires=requires,
            stability="planned",
            cacheable=False,
        )
        _register(spec)
        _ACCEPTANCE[name] = cases
        func.__cadforai_op__ = spec.name  # type: ignore[attr-defined]
        func.__cadforai_acceptance__ = cases  # type: ignore[attr-defined]
        return func

    return deco


def _validated_cases(name: str, acceptance: Sequence[Case]) -> tuple[Case, ...]:
    cases: list[Case] = []
    problems: list[str] = []
    for i, case in enumerate(acceptance):
        if not isinstance(case, Case):
            problems.append(f"acceptance {i + 1} must be a Case")
            continue
        if not case.expect:
            problems.append(f"acceptance {i + 1} needs at least one expected metric")
        for path, pair in case.expect.items():
            if not (isinstance(pair, tuple) and len(pair) == 2):
                problems.append(f"acceptance {i + 1}: expect[{path!r}] must be (value, relative tolerance)")
        if not case.derivation.strip():
            problems.append(f"acceptance {i + 1} needs a one-line derivation")
        cases.append(case)
    if not cases:
        problems.append("an interface needs at least one analytic acceptance Case")

    if problems:
        raise OpSpecError(name, problems)
    return tuple(cases)
