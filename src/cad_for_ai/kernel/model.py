"""Common kernel types (section 4.10.1): the Model base class, provenance, model kinds, intents and intent kinds,
face and edge properties, and selections.

Models are immutable: subclasses are frozen keyword-only dataclasses (construct them with keyword arguments; the
base fields names, tags, intents, provenance and meta have defaults) and `evolve` returns a changed copy.

Base behaviour every model kind reuses:
- `hash_with(*chunks)`: the version hash, sha256 over the kind, the canonical geometry chunks (bytes, str or numpy
  arrays, each length-prefixed) and the canonical JSON of names, tags, intents and meta (provenance is not hashed,
  so the same geometry made by two ops has one hash);
- `write_meta(stem, extra)` / `read_meta(stem)` / `base_fields(record)`: the <stem>.meta.json record (names, tags,
  intents, provenance, meta plus kind-specific keys), written atomically;
- `atomic_write_bytes`, `write_npz` and `read_npz` for the geometry files (temp file + os.replace, Windows
  PermissionError retried with backoff); `load_model(stem)` loads any registered kind from its meta record.

Registries: `register_model_kind` fills MODEL_KINDS and `register_intent_kind` fills INTENT_KINDS, each entry
recording its registering module (`ModelKind.module`, `IntentKind.module`), and both record the entry in the
process-wide extension store (`core.extensions.record_extension`, kinds "model_kind" and "intent_kind") behind the
manifest's extension index; `model_kind(name)` and `intent_kind(kind)` look them up.
"""

from __future__ import annotations

import abc
import dataclasses
import hashlib
import io
import json
import math
import os
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePath
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import lookup_extension, record_extension
from cad_for_ai.core.types import Vec3
from cad_for_ai.kernel.names import Fingerprint, NameTable
from cad_for_ai.kernel.trace import note

if TYPE_CHECKING:
    import numpy as np

__all__ = [
    "BUILTIN_KINDS",
    "INTENT_KINDS",
    "MODEL_KINDS",
    "EdgeProps",
    "FaceProps",
    "Intent",
    "IntentKind",
    "Model",
    "ModelKind",
    "Provenance",
    "Selection",
    "atomic_write_bytes",
    "brief_allowed",
    "canonical_json",
    "check_intent",
    "intent_kind",
    "intent_kinds",
    "load_model",
    "model_kind",
    "model_kinds",
    "raw_ref",
    "read_npz",
    "register_intent_kind",
    "register_model_kind",
    "to_jsonable",
    "write_npz",
]

BUILTIN_KINDS: tuple[str, ...] = ("mesh", "surface", "pointcloud", "brep", "sketch", "flat", "asm", "toolpath")

_KIND_RE = re.compile(r"[a-z][a-z0-9_]*")
_INTENT_ID_RE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_EXT_RE = re.compile(r"[a-z0-9][a-z0-9.]*")
_TARGET_COUNTS = ("0", "1", "2", "1+")
META_SUFFIX = ".meta.json"
RECORD_VERSION = 1


# --- JSON helpers ----------------------------------------------------------------------------------------------------


def to_jsonable(x: Any) -> Any:
    """A JSON-safe copy: mappings (keys as str), sequences, numpy scalars and arrays, dataclasses, paths."""
    if x is None or isinstance(x, (bool, str, int)):
        return x
    if isinstance(x, float):
        return x
    if isinstance(x, Mapping):
        return {str(k): to_jsonable(v) for k, v in x.items()}
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        return {f.name: to_jsonable(getattr(x, f.name)) for f in dataclasses.fields(x)}
    if isinstance(x, (list, tuple, set, frozenset)):
        items = sorted(x, key=repr) if isinstance(x, (set, frozenset)) else x
        return [to_jsonable(v) for v in items]
    if isinstance(x, PurePath):
        return x.as_posix()
    if isinstance(x, NameTable):
        return x.to_json()
    tolist = getattr(x, "tolist", None)
    if callable(tolist):  # numpy scalars and arrays
        return to_jsonable(tolist())
    if isinstance(x, bytes):
        return x.hex()
    raise TypeError(f"not JSON-serialisable: {type(x).__name__}")


def canonical_json(x: Any) -> str:
    """Canonical JSON (sorted keys, compact separators, ASCII) of to_jsonable(x): the hashed form."""
    return json.dumps(to_jsonable(x), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


_ALLOWED_MAX_CHARS = 150  # an error envelope stays <= 120 tokens (4.8); a longer list goes to the docs instead


def brief_allowed(known: Sequence[str], did_you_mean: Sequence[str] = ()) -> list[str] | None:
    """`allowed` for a "not one of these names" error: None when did_you_mean already points at the likely names
    or when the list would push the envelope past 120 tokens (section 4.8: registries that plugins extend, such as
    intent kinds and fixtures, grow), else the names."""
    names = [str(k) for k in known]
    if did_you_mean or sum(len(n) + 3 for n in names) > _ALLOWED_MAX_CHARS:
        return None
    return names


# --- registries ------------------------------------------------------------------------------------------------------


def _caller_module() -> str:
    # Frame 0 is this function, 1 the register_* function, 2 the registering module.
    return str(sys._getframe(2).f_globals.get("__name__", ""))


def _store(table: dict[str, Any], key: str, info: Any, what: str) -> None:
    old = table.get(key)
    if old is not None and old != info and old.module != info.module:
        raise ValueError(f"{what} {key!r} is already registered by {old.module!r}")
    table[key] = info


@dataclass(frozen=True)
class Provenance:
    """How a model version was made."""

    op: str  # "part.fillet@1.0.0"
    params_hash: str
    inputs: tuple[str, ...]  # version hashes of input models
    kernels: Mapping[str, str]  # {"manifold3d": "4.0.0", "OCP": "8.0.1", "build123d": "0.14.0"}
    tess: Mapping[str, float] | None = None  # {"tol_mm": 0.01, "angle_deg": 2.0} when converted
    units_source: str = "native"  # native step_header 3mf_unit dxf_insunits svg_viewbox gltf_metres assumed
    scale_applied: float = 1.0
    lineage: tuple[str, ...] = ()  # sorted op names of all ancestors (W_NO_INTENTS names intent emitters)

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe form."""
        return {
            "op": self.op,
            "params_hash": self.params_hash,
            "inputs": list(self.inputs),
            "kernels": dict(sorted(self.kernels.items())),
            "tess": None if self.tess is None else dict(sorted(self.tess.items())),
            "units_source": self.units_source,
            "scale_applied": self.scale_applied,
            "lineage": list(self.lineage),
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Provenance:
        """Inverse of to_dict."""
        tess = d.get("tess")
        return cls(
            op=str(d["op"]),
            params_hash=str(d.get("params_hash", "")),
            inputs=tuple(d.get("inputs") or ()),
            kernels=MappingProxyType(dict(d.get("kernels") or {})),
            tess=None if tess is None else MappingProxyType({k: float(v) for k, v in tess.items()}),
            units_source=str(d.get("units_source", "native")),
            scale_applied=float(d.get("scale_applied", 1.0)),
            lineage=tuple(d.get("lineage") or ()),
        )


@dataclass(frozen=True)
class ModelKind:
    """A registered model kind (what `Registry.extension("model_kind", name)` returns)."""

    name: str
    cls: type[Model]
    ext: str
    conversions: Mapping[str, Callable[[Model], Model]]
    module: str = ""


MODEL_KINDS: dict[str, ModelKind] = {}


def register_model_kind(
    name: str,
    cls: type[Model],
    *,
    ext: str,
    conversions: Mapping[str, Callable[[Model], Model]] = MappingProxyType({}),
) -> None:
    """Register model kind `name` ([a-z][a-z0-9_]*) stored with file extension `ext`; conversions: target kind ->
    function. Built-ins: mesh surface pointcloud brep sketch flat asm toolpath.

    `cls.kind` must equal `name`. Registering the same values again is a no-op and the registering module may
    replace its own entry (reloads); another module registering a taken name raises ValueError."""
    problems = []
    if not isinstance(name, str) or not _KIND_RE.fullmatch(name):
        problems.append("the name must match [a-z][a-z0-9_]*")
    if not (isinstance(cls, type) and issubclass(cls, Model)):
        problems.append("cls must be a subclass of cad_for_ai.kernel.model.Model")
    elif getattr(cls, "kind", None) != name:
        problems.append(f"cls.kind is {getattr(cls, 'kind', None)!r}, not {name!r}")
    ext_norm = str(ext).lstrip(".").lower()
    if not _EXT_RE.fullmatch(ext_norm):
        problems.append(f"ext {ext!r} must be a file extension such as 'npz'")
    for target, fn in conversions.items():
        if not isinstance(target, str) or not _KIND_RE.fullmatch(target):
            problems.append(f"conversion target {target!r} must be a kind name")
        if not callable(fn):
            problems.append(f"conversion to {target!r} must be callable")
    if problems:
        raise ValueError(f"register_model_kind({name!r}): " + "; ".join(problems))
    info = ModelKind(name, cls, ext_norm, MappingProxyType(dict(conversions)), module=_caller_module())
    _store(MODEL_KINDS, name, info, "model kind")
    record_extension("model_kind", name, info, module=info.module)


def model_kind(name: str) -> ModelKind:
    """The registered kind `name`; plugin kinds not imported yet are looked up through the manifest's extension
    index. Unknown -> E_MODEL_LOAD listing the known kinds."""
    info = MODEL_KINDS.get(name)
    if info is None:
        info = _from_registry("model_kind", name)
        if isinstance(info, ModelKind):
            return info
        info = MODEL_KINDS.get(name)
    if info is None:
        raise CadError(
            "E_MODEL_LOAD",
            f"unknown model kind {name!r}",
            "install or load the plugin that registers it; known kinds: " + " ".join(model_kinds()),
        )
    return info


def model_kinds() -> list[str]:
    """The registered kind names (built-ins once cad_for_ai.kernel is imported, plus plugin kinds)."""
    return sorted(set(MODEL_KINDS) | set(BUILTIN_KINDS))


def _from_registry(kind: str, key: str) -> Any:
    """The process-wide extension store, then the registry's extension index (lazy owner import); None when
    neither has an entry."""
    found = lookup_extension(kind, key)
    if found is not None:
        return found
    try:
        from cad_for_ai.core.registry import REGISTRY

        return REGISTRY.extension(kind, key)
    except (NotImplementedError, CadError, ImportError, KeyError, LookupError):
        return None


@dataclass(frozen=True)
class Intent:
    """A typed design-intent record stored with the model and carried through every op (2.6).

    `params` are kept in their JSON form (tuples and numpy values become lists, keys strings), the form they have
    after a save and load, so an intent compares equal to its stored copy. Intents are hashable (on every field but
    params, which equality still compares)."""

    id: str  # [a-z][a-z0-9_]{0,63}, unique per model; default "<kind>_<n>"; generators "<feature>_<kind>"
    kind: str  # a registered intent kind (table of section 4.10.1)
    targets: tuple[str, ...]  # selectors relative to the model; part-qualified on assemblies
    params: Mapping[str, Any]  # unit-suffixed keys, per kind
    why: str = ""  # echoed in findings
    source: str = ""  # "generator:print.pip_hinge", "review:R-pipe-0001", "agent"
    near_policy: Literal["warn", "fail"] | None = None  # None -> the kind's default

    def __post_init__(self) -> None:
        if isinstance(self.targets, str):
            raise TypeError("Intent.targets is a sequence of selectors, not one string")
        object.__setattr__(self, "targets", tuple(str(t) for t in self.targets))
        object.__setattr__(self, "params", MappingProxyType(json.loads(canonical_json(dict(self.params)))))

    def __hash__(self) -> int:
        return hash((self.id, self.kind, self.targets, self.why, self.source, self.near_policy))

    @property
    def selectors(self) -> tuple[str, ...]:
        """The targets as selectors on the model that has the intent: a model in front of all of them
        ("bracket@v1::bracket.top", as older versions stored it) is the part under the name it had then. When they name
        different models, or only one of them does, the intent is about two parts, and the targets stay as they are. Who
        resolves them asks Ctx.targets, which knows whether the part has ever had this name."""
        from cad_for_ai.core.refs import split_model

        split = [split_model(t) for t in self.targets]
        fronts = [(front or "").partition("@") for front, _, _ in split]
        names, versions = {name for name, _, _ in fronts}, {version for _, _, version in fronts if version}
        return tuple(rest for _, rest, _ in split) if len(names) == 1 and len(versions) < 2 else self.targets

    def to_dict(self) -> dict[str, Any]:
        """JSON-safe form (stored in meta records, sidecars and 3MF/glTF metadata)."""
        out: dict[str, Any] = {
            "id": self.id,
            "kind": self.kind,
            "targets": list(self.targets),
            "params": to_jsonable(self.params),
        }
        if self.why:
            out["why"] = self.why
        if self.source:
            out["source"] = self.source
        if self.near_policy is not None:
            out["near_policy"] = self.near_policy
        return out

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Intent:
        """Inverse of to_dict."""
        return cls(
            id=str(d["id"]),
            kind=str(d["kind"]),
            targets=tuple(d.get("targets") or ()),
            params=MappingProxyType(dict(d.get("params") or {})),
            why=str(d.get("why", "")),
            source=str(d.get("source", "")),
            near_policy=d.get("near_policy"),
        )


@dataclass(frozen=True)
class IntentKind:
    """A registered intent kind (what `Registry.extension("intent_kind", kind)` returns)."""

    kind: str
    targets: Literal["0", "1", "2", "1+"]
    params: Mapping[str, str]  # name -> unit symbol or type name
    doc: str
    compile: Callable[..., Sequence[Mapping[str, Any]]] | None
    near_policy: Literal["warn", "fail"]
    module: str = ""


INTENT_KINDS: dict[str, IntentKind] = {}


def register_intent_kind(
    kind: str,
    *,
    targets: Literal["0", "1", "2", "1+"],
    params: Mapping[str, str],
    doc: str,
    compile: Callable[..., Sequence[Mapping[str, Any]]] | None = None,
    near_policy: Literal["warn", "fail"] = "warn",
) -> None:
    """Register an intent kind. params: name -> unit symbol or type name. compile(intent, model, ctx) returns op
    calls [{"op", "with", "checks": {metric: (cmp, limit)}}]; built-in kinds are registered by kernel/intents.py
    and compiled by WP-pipeline (lib/intent/compile.py); plugin kinds bring their own compile function.

    Registering the same values again is a no-op and the registering module may replace its own entry; another
    module registering a taken kind raises ValueError."""
    problems = []
    if not isinstance(kind, str) or not _KIND_RE.fullmatch(kind):
        problems.append("the kind must match [a-z][a-z0-9_]*")
    if targets not in _TARGET_COUNTS:
        problems.append(f"targets must be one of {list(_TARGET_COUNTS)}")
    if near_policy not in ("warn", "fail"):
        problems.append("near_policy must be 'warn' or 'fail'")
    for key, unit in params.items():
        if not isinstance(key, str) or not _KIND_RE.fullmatch(key):
            problems.append(f"param {key!r} must match [a-z][a-z0-9_]*")
        if not isinstance(unit, str) or not unit:
            problems.append(f"param {key!r} needs a unit symbol or type name")
    if not isinstance(doc, str) or not doc.strip() or not doc.isascii():
        problems.append("doc must be a non-empty ASCII line")
    if compile is not None and not callable(compile):
        problems.append("compile must be callable")
    if problems:
        raise ValueError(f"register_intent_kind({kind!r}): " + "; ".join(problems))
    info = IntentKind(
        kind=kind,
        targets=targets,
        params=MappingProxyType(dict(params)),
        doc=doc,
        compile=compile,
        near_policy=near_policy,
        module=_caller_module(),
    )
    _store(INTENT_KINDS, kind, info, "intent kind")
    record_extension("intent_kind", kind, info, module=info.module)


def intent_kind(kind: str) -> IntentKind:
    """The registered intent kind; unknown -> E_PARAM_RANGE listing the known kinds (did_you_mean)."""
    info = INTENT_KINDS.get(kind)
    if info is None:
        found = _from_registry("intent_kind", kind)
        if isinstance(found, IntentKind):
            return found
        info = INTENT_KINDS.get(kind)
    if info is None:
        import difflib

        known = intent_kinds()
        close = difflib.get_close_matches(str(kind), known, n=3, cutoff=0.6)
        raise CadError(
            "E_PARAM_RANGE",
            f"unknown intent kind {kind!r}",
            "use a registered intent kind (cadforai describe model.intent lists them)",
            param="kind",
            allowed=brief_allowed(known, close),
            did_you_mean=close,
        )
    return info


def intent_kinds() -> list[str]:
    """The registered intent kinds, sorted."""
    return sorted(INTENT_KINDS)


def check_intent(intent: Intent) -> list[str]:
    """Problems of an intent against its kind: id syntax, registered kind, number of targets, unknown params and
    near_policy (an empty list when valid)."""
    problems = []
    if not _INTENT_ID_RE.fullmatch(intent.id):
        problems.append(f"intent id {intent.id!r} must match [a-z][a-z0-9_]{{0,63}}")
    if intent.near_policy not in (None, "warn", "fail"):
        problems.append(f"near_policy {intent.near_policy!r} must be warn, fail or null")
    try:
        info = intent_kind(intent.kind)
    except CadError as exc:
        problems.append(exc.msg)
        return problems
    n = len(intent.targets)
    want = info.targets
    if (want == "1+" and n < 1) or (want != "1+" and n != int(want)):
        problems.append(f"intent {intent.id!r} of kind {intent.kind!r} takes {want} targets, not {n}")
    unknown = sorted(set(intent.params) - set(info.params))
    if unknown:
        problems.append(
            f"intent {intent.id!r}: unknown params {unknown} (kind {intent.kind!r} takes {sorted(info.params)})"
        )
    return problems


# --- files -----------------------------------------------------------------------------------------------------------


def atomic_write_bytes(path: Path, data: bytes) -> Path:
    """Write `data` to `path` through a temp file and os.replace; a Windows PermissionError (another process has
    the file open) is retried with backoff (10 ms doubling up to 1 s, 8 tries)."""
    from cad_for_ai.core.workspace import atomic_write

    return atomic_write(os.fspath(path), data)


def _read_bytes(path: Path) -> bytes:
    delay = 0.01
    for attempt in range(8):
        try:
            return Path(path).read_bytes()
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(delay)
            delay = min(delay * 2.0, 1.0)
    raise AssertionError("unreachable")  # pragma: no cover


def write_npz(path: Path, arrays: Mapping[str, Any]) -> Path:
    """Write arrays as an uncompressed .npz, atomically."""
    import numpy as np

    buf = io.BytesIO()
    np.savez(buf, **{k: np.asarray(v) for k, v in arrays.items()})
    return atomic_write_bytes(path, buf.getvalue())


def read_npz(path: Path) -> dict[str, Any]:
    """Read an .npz written by write_npz (no pickles)."""
    import numpy as np

    try:
        with np.load(io.BytesIO(_read_bytes(path)), allow_pickle=False) as data:
            return {k: data[k] for k in data.files}
    except FileNotFoundError as exc:
        raise CadError("E_MODEL_LOAD", f"missing model file {Path(path).name}", "save the model again") from exc


def _meta_path(stem: Path) -> Path:
    stem = Path(stem)
    return stem.with_name(stem.name + META_SUFFIX)


def load_model(stem: Path) -> Model:
    """Load a model saved under `stem` whatever its kind (read from <stem>.meta.json)."""
    record = Model.read_meta(stem)
    return model_kind(str(record.get("kind"))).cls.load(stem)


# --- the base class --------------------------------------------------------------------------------------------------


@dataclass(frozen=True, eq=False, kw_only=True)
class Model(abc.ABC):
    """Base class of every model kind: a name table, tags, intents, provenance and meta around the geometry."""

    kind: ClassVar[str]
    names: NameTable = field(default_factory=NameTable)
    tags: Mapping[str, str] = field(
        default_factory=lambda: MappingProxyType({})
    )  # tag -> stored selector, or "fp:" + fingerprint JSON
    intents: tuple[Intent, ...] = ()
    provenance: Provenance | None = None
    meta: Mapping[str, Any] = field(
        default_factory=lambda: MappingProxyType({})
    )  # units_source, source file, faceted, sdf program, sheet, ...

    def __post_init__(self) -> None:
        if self.names is None:
            object.__setattr__(self, "names", NameTable())
        if not isinstance(self.tags, MappingProxyType):
            object.__setattr__(self, "tags", MappingProxyType(dict(self.tags)))
        if not isinstance(self.intents, tuple):
            object.__setattr__(self, "intents", tuple(self.intents))
        if not isinstance(self.meta, MappingProxyType):
            object.__setattr__(self, "meta", MappingProxyType(dict(self.meta)))

    @abc.abstractmethod
    def version_hash(self) -> str:
        """sha256 over canonical geometry bytes + names + tags + intents + meta (use hash_with)."""
        raise NotImplementedError("cad_for_ai.kernel.model.Model.version_hash: each model kind implements it")

    @abc.abstractmethod
    def bbox(self) -> tuple[Vec3, Vec3]:
        """(min corner, max corner) in mm."""
        raise NotImplementedError("cad_for_ai.kernel.model.Model.bbox: each model kind implements it")

    def evolve(self, **changes: Any) -> Model:
        """A copy sharing the geometry, with changed fields (tags, intents, meta, names, provenance, ...)."""
        out = dataclasses.replace(self, **changes)
        note(out, (self, None))
        return out

    @abc.abstractmethod
    def save(self, stem: Path) -> list[Path]:
        """Write <stem>.<ext> + <stem>.meta.json atomically; returns the written paths."""
        raise NotImplementedError("cad_for_ai.kernel.model.Model.save: each model kind implements it")

    @classmethod
    @abc.abstractmethod
    def load(cls, stem: Path) -> Model:
        """Read a model written by save()."""
        raise NotImplementedError("cad_for_ai.kernel.model.Model.load: each model kind implements it")

    # --- framework for subclasses ------------------------------------------------------------------------------

    def record(self) -> dict[str, Any]:
        """The JSON-safe common record: names, tags, intents, provenance and meta."""
        return {
            "names": self.names.to_json(),
            "tags": dict(sorted((str(k), str(v)) for k, v in self.tags.items())),
            "intents": [i.to_dict() for i in self.intents],
            "provenance": None if self.provenance is None else self.provenance.to_dict(),
            "meta": to_jsonable(self.meta),
        }

    def hash_with(self, *chunks: Any) -> str:
        """The version hash: sha256 over the kind, each geometry chunk (bytes, str, numpy arrays with dtype and
        shape, or JSON-safe values; length-prefixed) and the canonical JSON of names, tags, intents and meta."""
        h = hashlib.sha256()
        h.update(b"cadforai-model-1\0")
        h.update(self.kind.encode("ascii") + b"\0")
        for chunk in chunks:
            data = _chunk_bytes(chunk)
            h.update(len(data).to_bytes(8, "little"))
            h.update(data)
        rec = self.record()
        del rec["provenance"]
        h.update(canonical_json(rec).encode("ascii"))
        return h.hexdigest()

    def write_meta(self, stem: Path, extra: Mapping[str, Any] = MappingProxyType({})) -> Path:
        """Write <stem>.meta.json: {"cadforai": 1, "kind", names, tags, intents, provenance, meta, **extra}."""
        rec: dict[str, Any] = {"cadforai": RECORD_VERSION, "kind": self.kind, **self.record()}
        for key, value in extra.items():
            if key in rec:
                raise ValueError(f"write_meta: extra key {key!r} collides with the common record")
            rec[key] = to_jsonable(value)
        data = json.dumps(rec, sort_keys=True, indent=1, ensure_ascii=True).encode("ascii")
        return atomic_write_bytes(_meta_path(stem), data)

    @staticmethod
    def read_meta(stem: Path) -> dict[str, Any]:
        """Read <stem>.meta.json (E_MODEL_LOAD when missing or unreadable)."""
        path = _meta_path(stem)
        try:
            rec = json.loads(_read_bytes(path).decode("utf-8"))
        except FileNotFoundError as exc:
            raise CadError("E_MODEL_LOAD", f"missing model record {path.name}", "save the model again") from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CadError("E_MODEL_LOAD", f"unreadable model record {path.name}: {exc}", "save it again") from exc
        if not isinstance(rec, dict) or "kind" not in rec:
            raise CadError("E_MODEL_LOAD", f"{path.name} is not a model record", "save the model again")
        return rec

    @staticmethod
    def base_fields(record: Mapping[str, Any]) -> dict[str, Any]:
        """Constructor keywords of the base fields from a meta record: names, tags, intents, provenance, meta."""
        prov = record.get("provenance")
        return {
            "names": NameTable.from_json(record.get("names") or {}),
            "tags": MappingProxyType(dict(record.get("tags") or {})),
            "intents": tuple(Intent.from_dict(d) for d in record.get("intents") or ()),
            "provenance": None if prov is None else Provenance.from_dict(prov),
            "meta": MappingProxyType(dict(record.get("meta") or {})),
        }


def _chunk_bytes(chunk: Any) -> bytes:
    if isinstance(chunk, bytes):
        return chunk
    if isinstance(chunk, str):
        return chunk.encode("utf-8")
    if hasattr(chunk, "dtype") and hasattr(chunk, "shape") and hasattr(chunk, "tobytes"):
        import numpy as np

        arr = np.ascontiguousarray(chunk)
        if arr.dtype.byteorder == ">":
            arr = arr.astype(arr.dtype.newbyteorder("<"))
        head = f"{arr.dtype.str}:{','.join(str(n) for n in arr.shape)}\0".encode("ascii")
        return head + arr.tobytes()
    return canonical_json(chunk).encode("ascii")


# --- properties and selections ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class FaceProps:
    """Properties of one face (B-rep face or mesh label group)."""

    id: int
    name: str | None
    type: Literal["plane", "cyl", "cone", "sphere", "torus", "bspline", "other"]
    area_mm2: float
    centroid_mm: Vec3  # area-weighted (never build123d's default Face.center())
    normal: Vec3 | None  # planes, outward
    axis: Vec3 | None  # cyl, cone, torus
    axis_point_mm: Vec3 | None
    radius_mm: float | None
    half_angle_deg: float | None
    convex: bool | None  # cyl/sphere: True = boss, False = hole
    fit_rms_mm: float | None  # meshes only

    def fingerprint(self) -> Fingerprint:
        """The re-matching fingerprint of section 2.6: type, area, centroid, plane normal or axis, radius."""
        if self.type == "plane" and self.normal is not None:
            direction, dir_kind = self.normal, "normal"
        elif self.axis is not None:
            direction, dir_kind = self.axis, "axis"
        else:
            direction, dir_kind = None, None
        return Fingerprint(
            type=self.type,
            area_mm2=float(self.area_mm2),
            centroid_mm=self.centroid_mm,
            dir=direction,
            dir_kind=dir_kind,  # type: ignore[arg-type]
            radius_mm=self.radius_mm,
        )


@dataclass(frozen=True)
class EdgeProps:
    """Properties of one edge (B-rep edge or mesh label-group boundary)."""

    id: int
    name: str | None
    type: Literal["line", "circle", "ellipse", "bspline", "other"]
    length_mm: float
    midpoint_mm: Vec3
    dir: Vec3 | None
    radius_mm: float | None
    convex: bool | None
    dihedral_deg: float | None


_PLURAL = {"vertex": "vertices", "body": "bodies", "entity": "entities"}
RAW_KINDS = ("face", "edge", "vertex", "body")  # SKIND of section 4.9


def raw_ref(model: Model, kind: str, index: int) -> str:
    """The ref of an entity without a name, pasteable as a selector: "<kind>:<index>@<hash8>" (a raw index, valid
    for this version only; selecting it warns W_REF_UNSTABLE)."""
    if kind in RAW_KINDS:
        return f"{kind}:{int(index)}@{model.version_hash()[:8]}"
    return f"{kind}:{int(index)}"


def _round_vec(v: Any) -> list[float] | None:
    if v is None:
        return None
    return [round(float(c), 3) + 0.0 for c in v]


@dataclass(frozen=True, eq=False)
class Selection:
    """Resolved entities of one model (kernel.select / ctx.entities). Two selections are equal when they hold the same
    entities of the same model object (kind, ids, names, qualifier, frame and geometry); selections are hashable."""

    model: Model
    kind: Literal["face", "edge", "vertex", "body", "part", "entity", "point", "axis", "plane"]
    ids: tuple[int, ...]
    names: tuple[str, ...]
    qual: str | None = None  # assembly part or flat layer
    frame: np.ndarray | None = None  # 4x4 part placement at the requested pose (assemblies)
    geometry: Mapping[str, Any] = field(
        default_factory=lambda: MappingProxyType({})
    )  # point {"at_mm"}, axis {"point_mm","dir"}, plane {...}

    def _key(self) -> tuple[Any, ...]:
        frame = None if self.frame is None else canonical_json(self.frame)
        return (self.kind, tuple(self.ids), tuple(self.names), self.qual, frame, canonical_json(dict(self.geometry)))

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Selection):
            return NotImplemented
        return self.model is other.model and self._key() == other._key()

    def __hash__(self) -> int:
        return hash((id(self.model), *self._key()))

    def __len__(self) -> int:
        return len(self.ids) if self.ids else (1 if self.geometry else 0)

    def one(self) -> Selection:
        """This selection when it holds exactly one entity; else E_REF_AMBIGUOUS (up to 5 candidates) or
        E_REF_NOT_FOUND."""
        if self.kind in ("point", "axis", "plane") and not self.ids:
            if self.geometry:
                return self
            raise CadError("E_REF_NOT_FOUND", f"the {self.kind} selection is empty", "check the selector")
        n = len(self.ids)
        if n == 1:
            return self
        if n == 0:
            raise CadError(
                "E_REF_NOT_FOUND",
                f"no {self.kind} matches",
                "use a near miss listed, or list names with model.faces / model.edges",
            )
        rows = [self._candidate(i) for i in range(min(n, 5))]
        what = _PLURAL.get(self.kind, self.kind + "s")
        raise CadError(
            "E_REF_AMBIGUOUS",
            f"the selection matches {n} {what} where one is required",
            "add near= or use one of the candidate names",
            candidates=rows,
        )

    def _candidate(self, i: int) -> dict[str, Any]:
        """A candidate row (4.8): ref (a name, or the raw ref of an unnamed entity, part-qualified on assemblies),
        then type and area/centroid (faces), length/midpoint (edges) or at_mm (vertices, body centroids), in the
        assembly frame for part-qualified selections."""
        id_ = self.ids[i]
        if i < len(self.names) and self.names[i]:
            ref = self.names[i]
        else:
            try:
                ref = raw_ref(self.model, self.kind, id_)
            except (CadError, NotImplementedError):  # a model kind that cannot hash itself
                ref = f"{self.kind}:{id_}"
        if self.qual:
            ref = f"{self.qual}/{ref}"
        row: dict[str, Any] = {"ref": ref}
        props = None
        at = None
        try:
            if self.kind == "face" and hasattr(self.model, "face_props"):
                props = self.model.face_props(id_)  # type: ignore[attr-defined]
            elif self.kind == "edge" and hasattr(self.model, "edge_props"):
                props = self.model.edge_props(id_)  # type: ignore[attr-defined]
            elif self.kind in ("vertex", "body"):
                from cad_for_ai.kernel.select import entity_at

                at = entity_at(self.model, self.kind, id_)
        except (CadError, NotImplementedError, LookupError, ValueError, TypeError, AttributeError):
            props = at = None
        if isinstance(props, FaceProps):
            row.update(
                type=props.type,
                area_mm2=_finite_round(props.area_mm2),
                centroid_mm=_round_vec(self._placed(props.centroid_mm)),
            )
        elif isinstance(props, EdgeProps):
            row.update(
                type=props.type,
                length_mm=_finite_round(props.length_mm),
                midpoint_mm=_round_vec(self._placed(props.midpoint_mm)),
            )
        elif at is not None:
            row["at_mm"] = _round_vec(self._placed(at))
        return row

    def _placed(self, p: Any) -> Any:
        """A point of the model in the selection's frame (the assembly frame for part-qualified selections)."""
        if self.frame is None or p is None:
            return p
        import numpy as np

        m = np.asarray(self.frame, dtype=float)
        return m[:3, :3] @ np.asarray(p, dtype=float) + m[:3, 3]


def _finite_round(x: float) -> float | None:
    x = float(x)
    return round(x, 3) + 0.0 if math.isfinite(x) else None
