"""Extension points of section 7.2: plugins, file readers and writers, composite-op loaders and slicer adapters, and
the process-wide extension store behind the manifest's extension index (section 4.4).

Every registration function of the package (`reader`, `writer`, `register_op_loader`, `register_slicer`,
`register_error`, `register_finding`, `register_unit`, `register_profile_kind`, `register_schema`, `register_tool`,
`fixture`, `register_model_kind`, `register_intent_kind`) calls `record_extension(kind, key, value)`. The store keeps
the value with the module that registered it; the registry's cold build copies (kind, key, module) into the manifest,
so a warm lookup (`Registry.extension(kind, key)`) imports only the owner module. `Registry.extension("reader",
".stl")` returns a ReaderSpec, ("writer", "stl") a WriterSpec and ("op_loader", "*.cadforai.json") an OpLoader.
"""

from __future__ import annotations

import re
import sys
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, Literal, TypeVar

from cad_for_ai.core.tools import ToolAdapter

if TYPE_CHECKING:
    import numpy as np

    from cad_for_ai.core.config import Settings
    from cad_for_ai.core.op import Kind, OpSpec
    from cad_for_ai.core.profiles import Profile
    from cad_for_ai.kernel.mesh import MeshModel

__all__ = [
    "EXTENSION_KINDS",
    "FIXTURES",
    "FixtureSpec",
    "OpLoader",
    "Plugin",
    "ReaderSpec",
    "SliceJob",
    "SliceOutput",
    "SlicerAdapter",
    "WriterSpec",
    "Zone",
    "extension_owner",
    "extension_records",
    "fixture",
    "forget_extension",
    "lookup_extension",
    "reader",
    "record_extension",
    "register_op_loader",
    "register_slicer",
    "writer",
]

F = TypeVar("F", bound=Callable[..., Any])

# The extension kinds of the manifest's index (registry.ExtensionKind) and the keys each uses:
# reader: ".stl" (file extension, lowercase with the dot) and "stl" (format name); writer: "stl" and ".stl";
# fixture: fixture name; profile_kind: kind; code: E_*/W_* or finding code; unit: unit symbol; intent_kind: kind;
# model_kind: kind; tool: adapter name; op_loader: glob pattern; schema: schema name.
EXTENSION_KINDS: tuple[str, ...] = (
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
)

_LOCK = threading.RLock()
_STORE: dict[str, dict[str, tuple[Any, str]]] = {kind: {} for kind in EXTENSION_KINDS}


def record_extension(kind: str, key: str, value: Any, *, module: str | None = None) -> None:
    """Record one extension registration in the process-wide store (every register_* function calls this).

    `module` is the registering module (default: the module that called the register_* function, i.e. two frames
    up; or the calling module itself when record_extension is called from module level). Recording the same key
    again replaces the value (module reloads, plugin edits); the registration functions decide beforehand whether a
    conflicting registration from another module is an error.
    """
    if kind not in _STORE:
        raise ValueError(f"unknown extension kind {kind!r}; expected one of {', '.join(EXTENSION_KINDS)}")
    if not isinstance(key, str) or not key:
        raise ValueError(f"extension key must be a non-empty string, got {key!r}")
    if module is not None:
        owner = module
    elif sys._getframe(1).f_code.co_name == "<module>":
        owner = _caller_module(1)
    else:
        owner = _caller_module(2)
    with _LOCK:
        _STORE[kind][key] = (value, owner)


# Declaring a factory needs no geometry. kernel.fixtures re-exports these
# objects and supplies the actual model builders when someone requests one.
_FIXTURE_NAME = re.compile(r"[a-z][a-z0-9_]*")


@dataclass(frozen=True)
class FixtureSpec:
    """A registered fixture (what `Registry.extension("fixture", name)` returns)."""

    name: str
    kernels: tuple[str, ...]
    func: Callable[..., Any]  # F(kernel: str, **params) -> (Model, exact: dict[str, float])
    module: str


FIXTURES: dict[str, FixtureSpec] = {}


def fixture(name: str, *, kernels: Sequence[str] = ("mesh", "brep")) -> Callable[[F], F]:
    """Register F(kernel: str, **params) -> (Model, exact: dict[str, float]) as fixture `name`, registered through
    the extension index (4.4); exact holds volume_mm3, area_mm2 and others where meaningful.

    The default kernel is the first of `kernels` that is "mesh", else the first one. Registering the same function
    again is a no-op and a module may replace its own fixture; another module taking the name raises ValueError."""
    problems = []
    if not isinstance(name, str) or not _FIXTURE_NAME.fullmatch(name):
        problems.append("the name must match [a-z][a-z0-9_]*")
    kernels = tuple(kernels)
    if not kernels or any(not isinstance(k, str) or not _FIXTURE_NAME.fullmatch(k) for k in kernels):
        problems.append("kernels must be model kind names such as 'mesh' and 'brep'")
    if problems:
        raise ValueError(f"fixture({name!r}): " + "; ".join(problems))
    module = str(sys._getframe(1).f_globals.get("__name__", ""))

    def register(func: F) -> F:
        if not callable(func):
            raise TypeError(f"fixture({name!r}) decorates a callable")
        spec = FixtureSpec(name=name, kernels=kernels, func=func, module=module)
        with _LOCK:
            old = FIXTURES.get(name)
            if old is not None and old.module != module:
                raise ValueError(f"fixture {name!r} is already registered by {old.module!r}")
            FIXTURES[name] = spec
            record_extension("fixture", name, spec, module=module)
        return func

    return register


def lookup_extension(kind: str, key: str) -> Any | None:
    """The value recorded for (kind, key) in this process, or None; imports nothing (Registry.extension adds the
    lazy import of the owner module recorded in the manifest)."""
    entry = _STORE.get(kind, {}).get(key)
    return entry[0] if entry is not None else None


def extension_owner(kind: str, key: str) -> str | None:
    """The module that recorded (kind, key) in this process, or None."""
    entry = _STORE.get(kind, {}).get(key)
    return entry[1] if entry is not None else None


def extension_records(kind: str | None = None) -> list[tuple[str, str, str]]:
    """Every recorded (kind, key, module), sorted; the registry copies them into the manifest's extension index."""
    with _LOCK:
        kinds = [kind] if kind is not None else list(EXTENSION_KINDS)
        return sorted((k, key, owner) for k in kinds for key, (_, owner) in _STORE.get(k, {}).items())


def forget_extension(kind: str, key: str) -> None:
    """Remove one recorded extension (tests and plugin unloading); a missing key is ignored."""
    with _LOCK:
        _STORE.get(kind, {}).pop(key, None)


def _caller_module(depth: int) -> str:
    # depth 0 is _caller_module, 1 its caller (record_extension), 2 the register_* function's caller.
    frame = sys._getframe(depth + 1)
    return str(frame.f_globals.get("__name__", ""))


@dataclass(frozen=True)
class Plugin:
    """What a plugin distribution's entry point (group "cad_for_ai.plugins") resolves to."""

    name: str  # "gears_plus" -> free-form ops are "x.gears_plus.*"
    api: str = "1"
    version: str = "0.0.0"
    modules: tuple[str, ...] = ()  # imported at manifest build: ops, providers, readers, writers, fixtures, units,
    # kinds, tools
    data: tuple[str, ...] = ()  # package dirs holding profiles/ std/ rules/ quirks/ tools/ ops/*.cadforai.json
    domains: tuple[str, ...] = ()  # taxonomy domains its x.* ops belong to (2.1)


@dataclass(frozen=True)
class ReaderSpec:
    """A registered file reader: F(path: Path, *, units: str | None, ctx: Ctx, **opts) -> Model."""

    fmt: str
    exts: tuple[str, ...]  # lowercase, with the dot: (".stl",)
    produces: tuple[Kind, ...]
    units: Literal["file", "none"]  # "none": unitless format (units= or mm with W_UNITS_ASSUMED)
    func: Callable[..., Any]
    module: str


@dataclass(frozen=True)
class WriterSpec:
    """A registered file writer: F(model, path, *, units, tol_mm, angle_deg, ctx, **opts) -> dict of metrics."""

    fmt: str
    exts: tuple[str, ...]
    accepts: tuple[Kind, ...]
    func: Callable[..., Any]
    module: str


@dataclass(frozen=True)
class OpLoader:
    """A composite-op loader: files matching `pattern` in plugin dirs become ops through `load`."""

    pattern: str  # glob over plugin dirs, "*.cadforai.json"
    load: Callable[[Path], OpSpec]
    module: str


_FMT_RE = re.compile(r"^[a-z0-9][a-z0-9_]*$")
_EXT_RE = re.compile(r"^\.[a-z0-9][a-z0-9_.]*$")


def _norm_exts(fmt: str, exts: Sequence[str], who: str) -> tuple[str, ...]:
    if not _FMT_RE.match(fmt):
        raise ValueError(f"{who}({fmt!r}): the format name must match [a-z0-9][a-z0-9_]*")
    if isinstance(exts, str):
        raise TypeError(f"{who}({fmt!r}): exts must be a sequence of extensions, not one string")
    out: list[str] = []
    for ext in exts:
        e = ext.lower()
        if not e.startswith("."):
            e = "." + e
        if not _EXT_RE.match(e):
            raise ValueError(f"{who}({fmt!r}): bad file extension {ext!r}")
        if e not in out:
            out.append(e)
    if not out:
        raise ValueError(f"{who}({fmt!r}): at least one file extension is required")
    return tuple(out)


def _check_owner(kind: str, key: str, module: str, who: str) -> None:
    owner = extension_owner(kind, key)
    if owner is not None and owner != module:
        raise ValueError(f"{who}: {kind} {key!r} is already registered by {owner!r}")


def reader(
    fmt: str, *, exts: Sequence[str], produces: Sequence[Kind], units: Literal["file", "none"]
) -> Callable[[F], F]:
    """Register a file reader F(path: Path, *, units: str | None, ctx: Ctx, **opts) -> Model for `exts`.

    Indexed by each extension (".stl") and by the format name ("stl"); a second module registering the same
    extension or format raises ValueError.
    """
    norm = _norm_exts(fmt, exts, "reader")
    if units not in ("file", "none"):
        raise ValueError(f"reader({fmt!r}): units must be 'file' or 'none'")
    kinds = tuple(produces)
    if not kinds:
        raise ValueError(f"reader({fmt!r}): produces must name at least one model kind")

    def deco(func: F) -> F:
        module = str(getattr(func, "__module__", "") or _caller_module(1))
        spec = ReaderSpec(fmt=fmt, exts=norm, produces=kinds, units=units, func=func, module=module)
        for key in (fmt, *norm):
            _check_owner("reader", key, module, f"reader({fmt!r})")
        for key in (fmt, *norm):
            record_extension("reader", key, spec, module=module)
        return func

    return deco


def writer(fmt: str, *, exts: Sequence[str], accepts: Sequence[Kind]) -> Callable[[F], F]:
    """Register a file writer F(model: Model, path: Path, *, units: str, tol_mm: float, angle_deg: float, ctx: Ctx,
    **opts) -> dict, indexed by the format name ("stl") and by each extension (".stl")."""
    norm = _norm_exts(fmt, exts, "writer")
    kinds = tuple(accepts)
    if not kinds:
        raise ValueError(f"writer({fmt!r}): accepts must name at least one model kind")

    def deco(func: F) -> F:
        module = str(getattr(func, "__module__", "") or _caller_module(1))
        spec = WriterSpec(fmt=fmt, exts=norm, accepts=kinds, func=func, module=module)
        for key in (fmt, *norm):
            _check_owner("writer", key, module, f"writer({fmt!r})")
        for key in (fmt, *norm):
            record_extension("writer", key, spec, module=module)
        return func

    return deco


def register_op_loader(pattern: str, load: Callable[[Path], OpSpec]) -> None:
    """Register a loader for op files matching the glob `pattern` over plugin dirs ("*.cadforai.json"); WP-pipeline
    registers the composite-op loader, so core never imports the pipeline package."""
    if not isinstance(pattern, str) or not pattern.strip() or "/" in pattern or "\\" in pattern:
        raise ValueError(
            f"register_op_loader: pattern must be a file-name glob such as '*.cadforai.json', got {pattern!r}"
        )
    if not callable(load):
        raise TypeError("register_op_loader: load must be callable")
    module = _caller_module(1)
    _check_owner("op_loader", pattern, module, "register_op_loader")
    record_extension("op_loader", pattern, OpLoader(pattern=pattern, load=load, module=module), module=module)


@dataclass(frozen=True)
class Zone:
    """A slicer zone: a solid-infill part or a settings modifier, from print.zones."""

    mesh: MeshModel
    role: Literal["solid", "modifier"] = "solid"
    direction_deg: float | None = None
    walls: int | None = None
    settings: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    name: str = ""
    support_blocker: bool = False


@dataclass(frozen=True)
class SliceJob:
    """Everything a slicer adapter needs: models, profiles, zones, per-model placements and setting overrides."""

    models: tuple[MeshModel, ...]
    printer: Profile
    material: Profile
    process: Profile | None = None
    zones: tuple[Zone, ...] = ()
    placements: tuple[tuple[float, float, float], ...] = ()  # (x_mm, y_mm, rot_deg) per model
    overrides: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))


@dataclass(frozen=True)
class SliceOutput:
    """What SlicerAdapter.collect returns: G-code, project 3MF, log, stats and the model -> plate transforms."""

    gcode: Path
    project_3mf: Path | None
    log: Path
    stats: Mapping[str, Any]
    plate_transforms: tuple[np.ndarray, ...]
    warnings: tuple[str, ...] = ()


class SlicerAdapter(ToolAdapter):
    """A ToolAdapter for slicers: argv(job: SliceJob, workdir) writes the project 3MF (models, zones as modifier
    parts, version tag) and returns the argument list; collect(run, job) returns a SliceOutput."""

    private_datadir = True
    program_keys: ClassVar[tuple[str, ...]] = ("post_process",)

    def program_sources(self, job: SliceJob) -> Iterator[tuple[str, Mapping[str, Any]]]:
        """All sources of native settings. Adapters using implicit presets also yield those presets."""
        yield "overrides", job.overrides
        for zone in job.zones:
            yield "zones", zone.settings
        for profile in (job.process, job.printer, job.material):
            if profile is not None:
                yield "process", profile.data

    def check_programs(self, job: SliceJob, settings: Settings) -> None:
        """Reject program-launching settings before writing any slicer input or invoking a probe."""
        from cad_for_ai.core import link
        from cad_for_ai.core.errors import CadError

        if settings.allow_scripts and not link.restriction():
            return
        for param, values in self.program_sources(job):
            if name := link.program_key(values, self.program_keys):
                raise CadError(
                    "E_SCRIPTS_DISABLED",
                    f"{self.name} setting {name!r} can launch a program and scripts are disabled",
                    f"remove {name!r} from {param} or choose a preset without program steps",
                    param=param,
                )

    def effective(self, job: SliceJob) -> Mapping[str, tuple[Any, str]]:
        """The effective slicer settings: key -> (value, source)."""
        raise NotImplementedError(
            "cad_for_ai.core.extensions.SlicerAdapter.effective: each slicer adapter implements it"
        )


def register_slicer(adapter: type[SlicerAdapter]) -> type[SlicerAdapter]:
    """Class decorator: register a slicer adapter; it is also registered as a tool (extension kind "tool")."""
    if not (isinstance(adapter, type) and issubclass(adapter, SlicerAdapter)):
        raise TypeError(f"register_slicer: {adapter!r} is not a SlicerAdapter subclass")
    name = getattr(adapter, "name", None)
    if not isinstance(name, str) or not re.match(r"^[a-z][a-z0-9_]*$", name):
        raise ValueError(f"register_slicer: {adapter.__name__}.name must match [a-z][a-z0-9_]*")
    from cad_for_ai.core import tools

    try:
        tools.register_tool(adapter)
    except NotImplementedError:
        # tools.register_tool lands with the runtime (M3); until then record the adapter directly.
        module = adapter.__module__
        _check_owner("tool", name, module, "register_slicer")
        record_extension("tool", name, adapter, module=module)
    return adapter
