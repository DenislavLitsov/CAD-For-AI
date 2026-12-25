"""Ctx (section 4.5): everything an op may touch. The runtime builds one per call; ops never construct it.

Ops read models, entities, profiles, tables and data through it (each read is recorded as a cache dependency, 4.12),
compose other ops with `call` (in-process) or `submit` (the process pool, for runs_in="main" ops), report warnings
and progress, and write files only through `tmpdir`, `out_path` and `artifact`.

The runtime (core.execute) gives every call its workspace, its result id and the model refs it resolved in step 5,
so `load` reads the versions the cache key was computed from. What an op reads besides them (a model or file it only
knows by a text, a setting, a table, an inner call) is recorded in `deps` where it is read, and a stored answer is
used again only while all of it is unchanged. A Ctx built by hand without a workspace (unit tests
calling an op function directly) is detached: fixtures and in-memory models load, but workspace refs, out_path,
artifact and index need `workspace=` (they raise NotImplementedError saying so), and `save` returns the default name.
Overlays of testing.profile and testing.table (`overlay_profile`, `overlay_table`) are consulted first by
profiles.load_profile and resources.load_json, so they are visible everywhere; a profile overlay is validated against
its kind's schema when it is pushed and is read like a profile file (dotted keys included).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, TypeVar

from cad_for_ai.core import check_files
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.reads import UNSURE, Deps, note, recorder, recording

if TYPE_CHECKING:
    from concurrent.futures import Future

    import numpy

    from cad_for_ai.core.config import Settings
    from cad_for_ai.core.op import Kind, OpSpec
    from cad_for_ai.core.profiles import Profile
    from cad_for_ai.core.refs import SelectorAst
    from cad_for_ai.core.result import Envelope, Result
    from cad_for_ai.core.tools import ToolAdapter
    from cad_for_ai.core.workspace import IndexStore, ModelHandle, Workspace
    from cad_for_ai.kernel.model import Intent, Model, Selection

__all__ = [
    "PART_KINDS",
    "Ctx",
    "default_name",
    "derives_kind",
    "overlay_profile",
    "overlay_table",
    "pop_overlay",
    "push_profile",
    "push_table",
    "sanitize_name",
]

T = TypeVar("T")
R = TypeVar("R")

_ROLE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_DETACHED = (
    "this Ctx has no workspace: the runtime gives every op call one; run the op through "
    "cad_for_ai.call, or build the Ctx with workspace=Workspace.find()"
)

# ---------------------------------------------------------------------------------------------------------------
# overlays for testing.profile and testing.table (visible to ctx.profile / ctx.table, profiles.load_profile and
# resources.load_json)

_OVERLAY_LOCK = threading.RLock()
_PROFILES: list[tuple[str, Any]] = []  # (ref, Profile)
_TABLES: list[tuple[str, Any]] = []  # (name, data)


def push_profile(ref: str, profile: Any) -> None:
    """Make a temporary profile visible under "<kind>:<id>" (testing.profile).

    The profile's data is validated against the kind's schema first (section 12.2: unit and type of every declared
    key, the kind's required keys; the keys of a printer's process are not required, so partial test profiles keep
    working): problems raise one E_PROFILE_INVALID listing them, and nothing is pushed. Kinds that are not
    registered are accepted unvalidated. The overlay is stored as a plain core.profiles.Profile, so ops read it
    exactly like a profile file (dotted keys such as "fit.pip_radial_mm" included)."""
    plain = _overlay_profile(ref, profile)
    with _OVERLAY_LOCK:
        _PROFILES.append((ref, plain))


def _overlay_profile(ref: str, profile: Any) -> Any:
    """`profile` (a Profile, or a mapping of its data) checked against its kind's schema, as a plain Profile."""
    from types import MappingProxyType

    from cad_for_ai.core.profiles import Profile, profile_kind, validate_profile

    kind, _, pid = str(ref).partition(":")
    data = getattr(profile, "data", profile)
    if not isinstance(data, Mapping):
        raise CadError(
            "E_PROFILE_INVALID",
            f"profile {ref}: the data is a {type(data).__name__}, not a mapping of keys",
            "pass the profile's keys as a dict",
        )
    try:
        info = profile_kind(str(getattr(profile, "kind", "") or kind))
    except CadError:
        info = None  # a kind no module registered (yet): accepted unvalidated
    if info is not None:
        problems = validate_profile(info, data, process_keys=False)
        if problems:
            shown = problems[:12]
            more = f"; and {len(problems) - len(shown)} more" if len(problems) > len(shown) else ""
            raise CadError(
                "E_PROFILE_INVALID",
                f"test profile {ref}: " + "; ".join(shown) + more,
                "give every key the unit or type of the profile kind's schema (cadforai profile show shows one)",
            )
    return Profile(
        kind=str(getattr(profile, "kind", "") or kind),
        id=str(getattr(profile, "id", "") or pid),
        data=MappingProxyType(dict(data)),
        source=str(getattr(profile, "source", "") or "test"),
        path=str(getattr(profile, "path", "") or ""),
        digest=str(getattr(profile, "digest", "") or _json_digest(dict(data))),
    )


def push_table(name: str, data: Any) -> None:
    """Make a temporary std table visible under `name` (testing.table)."""
    with _OVERLAY_LOCK:
        _TABLES.append((name, data))


def pop_overlay(kind: Literal["profile", "table"], key: str) -> None:
    """Remove the newest overlay entry `key` of `kind`."""
    with _OVERLAY_LOCK:
        stack = _PROFILES if kind == "profile" else _TABLES
        for i in range(len(stack) - 1, -1, -1):
            if stack[i][0] == key:
                del stack[i]
                return


def overlay_profile(ref: str) -> Any | None:
    """The temporary profile registered for `ref` by testing.profile, or None (profiles.load_profile consults it)."""
    with _OVERLAY_LOCK:
        for key, value in reversed(_PROFILES):
            if key == ref:
                return value
    return None


def overlay_table(name: str) -> Any | None:
    """The temporary table registered for `name` by testing.table, or None (resources.load_json("std", name)
    consults it)."""
    with _OVERLAY_LOCK:
        for key, value in reversed(_TABLES):
            if key == name:
                return value
    return None


def sanitize_name(text: str) -> str:
    """A model NAME (4.11): lowercase, characters outside [a-z0-9_-] replaced by "_", at most 64 characters,
    starting with a letter ("m" is prefixed otherwise)."""
    from cad_for_ai.core.workspace import sanitize_name as _sanitize

    return _sanitize(text)


def _json_digest(data: Any) -> str:
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


# Kinds that hold the 3D geometry of one part: an op turning one of them into another (tessellation, repair,
# conversion) still modifies that part and keeps its name (default_name).
PART_KINDS = frozenset({"brep", "mesh", "surface"})


def derives_kind(input_kind: str | None, output_kind: str | None) -> bool:
    """True when a model of `output_kind` made from a model of `input_kind` is another artifact (a drawing, a sketch,
    a flat, a toolpath of a solid...), not a new version of the input: the kinds differ and are not both part
    geometry (PART_KINDS). A surface made from a solid is one as well: it is for display and has no volume."""
    if not input_kind or not output_kind or input_kind == output_kind:
        return False
    if output_kind == "surface" and input_kind in ("brep", "mesh"):
        return True
    return not (input_kind in PART_KINDS and output_kind in PART_KINDS)


def default_name(
    op: str, feature: str, save_as: str | None, model_param: Any, role: str = "out", *, derived: bool = False
) -> str:
    """Default model names of section 4.11: the out model of a modifying op keeps the input's name (a file stem or
    fixture name, sanitised, for inputs without a workspace name); creating ops use save_as, else the feature id;
    every other role is "<base>-<role>". An op that makes another kind of model from its input (`derived`, see
    derives_kind: sheet.unfold's flat, a silhouette sketch) names its out model "<input name>-<op short>", so the
    input's name keeps meaning the input."""
    if derived and role == "out" and not save_as:
        return _with_suffix(default_name(op, feature, None, model_param, "out"), op.split(".")[-1])
    base = None
    if save_as:
        base = save_as
    elif isinstance(model_param, str) and model_param:
        from cad_for_ai.core.refs import parse_model_ref

        try:
            ref = parse_model_ref(model_param)
        except CadError:
            ref = None
        if ref is not None:
            if ref.kind in ("name", "fixture"):
                base = ref.value
            elif ref.kind == "file":
                base = Path(ref.value).stem
    elif model_param is not None and hasattr(model_param, "meta"):
        source = (getattr(model_param, "meta", {}) or {}).get("name")
        base = source if isinstance(source, str) else None
    base = sanitize_name(base or feature)
    return base if role == "out" else _with_suffix(base, role)


def _with_suffix(base: str, suffix: str) -> str:
    """The model name "<base>-<suffix>". Of a long one the base is cut: else the result could take the name of its input
    or of another role."""
    from cad_for_ai.core.workspace import NAME_MAX

    return sanitize_name(f"{base[: max(1, NAME_MAX - 1 - len(suffix))]}-{suffix}")


class Ctx:
    """The per-call context of one op run (section 4.5)."""

    op: str  # "part.fillet"
    feature: str  # step id, `feature` param, or "<op short><n>": n = 1 + the number of features named
    # <op short><digits> in the input model's name table (n = 1 without an input model); deterministic across runs
    save_as: str | None  # workspace name for the produced model
    cpus: tuple[int, ...]  # CPUs this call may use (the leased slot)
    settings: Settings  # effective config (4.13); what the op reads of it becomes a dependency (4.12)
    workspace: Workspace
    rng: numpy.random.Generator  # seeded from settings.seed and the cache key

    def __init__(
        self,
        *,
        op: str,
        spec: OpSpec | None = None,
        feature: str = "",
        save_as: str | None = None,
        settings: Settings | None = None,
        workspace: Any = None,
        cpus: tuple[int, ...] = (),
        deadline: float | None = None,
        cancel: threading.Event | None = None,
        on_progress: Callable[[float, str], None] | None = None,
        key: str = "",
        params: Mapping[str, Any] | None = None,
        opts: Any = None,
        depth: int = 0,
        rid: str = "",
        pinned: Mapping[str, ModelHandle] | None = None,
        defaulted: Iterable[str] = (),
    ) -> None:
        from cad_for_ai.core.config import Settings as _Settings
        from cad_for_ai.core.config import SettingsView

        self.op = op
        self.spec = spec
        self.feature = feature
        self.save_as = save_as
        # cache dependencies, what the op read besides its key: "profile:<ref>", "model:<name>", ... -> digest
        self.deps = Deps(str(workspace.root) if workspace is not None else None)
        self._settings = settings if settings is not None else _Settings()  # for the runtime, which records nothing
        self.settings = SettingsView(self._settings, self.deps)  # type: ignore[assignment]
        self._workspace = workspace
        self._cpus: tuple[int, ...] = tuple(cpus)  # empty: computed on first use (a cache hit never needs it)
        self.deadline = deadline
        self.cancel_event = cancel if cancel is not None else threading.Event()
        self.on_progress = on_progress
        self.key = key
        self.rid = rid  # this call's result id ("r:..."): out_path and artifact names use it
        self.params = dict(params or {})
        self.opts = opts
        self.depth = depth
        self.intermediate = False  # generator construction step, never inferred from a user's name alone
        self.substep = False  # a step on the way of another op, whose code makes this call (execute._OP_CODE)
        # what the check around this call has saved, which only the check sees (workspace.private_names)
        self.private: Mapping[str, dict[str, str]] = {}
        self.copies: tuple[dict[tuple[str, str], str], ...] = ()  # workspace.copies, with its own when it makes some
        self.around: tuple[str, ...] = ()  # the calls that this one is a part of and itself (execute.calls_around)
        self.warnings: list[dict[str, Any]] = []
        self.notices: list[dict[str, str]] = []  # hints about this one call: shown in its reply, never stored
        self.produced: dict[str, Any] = {}  # role -> Model saved through ctx.save
        self.saved: dict[str, ModelHandle] = {}  # role -> the workspace version ctx.save wrote
        self.losses: dict[str, tuple[Any, list[Any]]] = {}  # role -> model, tags and intents kernel.carry lost on it
        self.nondeterministic = False  # a nested op is nondeterministic (W_CACHED_NONDETERMINISTIC on hits)
        self.progress_log: list[tuple[float, str]] = []
        # parameters filled from config, session or pipeline defaults (4.13), not passed by the caller nor op defaults
        self.defaulted: frozenset[str] = frozenset(defaulted)
        self.converted: list[str] = []  # unit conversions the op made itself (note_conversion): meta.converted
        self._resolved: dict[str, str] = {}  # warning code -> note: problems of an input this op's result has not
        self._pinned: dict[str, ModelHandle] = dict(pinned or {})
        self._tmpdirs: list[Path] = []
        self._rng: Any = None
        self._loaded: list[Any] = []  # models read through load(): the inputs kernel.carry unites (execute step 8)
        self._read: dict[str, Any] = {}  # ref -> the model load() gave for it
        self._submitted: list[tuple[Any, Any]] = []  # (pool, future) of ctx.submit: pending ones cancel at cleanup
        # size of the model the result is about, [] until somebody asks: what is noise beside it is shown as 0
        self._size_mm: list[float | None] = []

    # -- attributes ----------------------------------------------------------------------------------------------
    @property
    def uncacheable(self) -> list[str]:
        """Why this result is not stored: what it met that cannot be compared later (`once`)."""
        return [key for key, digest in list(self.deps.items()) if digest == UNSURE]

    def once(self, reason: str) -> None:
        """Do not store this call's answer: `reason` says what it depends on that can change without a sign (a time
        limit that ran out, a program that is not installed). Callers of this call are not stored either."""
        self.deps[f"once:{reason}"] = UNSURE

    @property
    def workspace(self) -> Workspace:  # type: ignore[override]
        """The call's workspace (every Ctx the runtime builds has one)."""
        if self._workspace is None:
            raise NotImplementedError(f"Ctx.workspace: {_DETACHED}")
        return self._workspace  # type: ignore[no-any-return]

    @property
    def cpus(self) -> tuple[int, ...]:  # type: ignore[override]
        """The CPUs this call may use: the leased slot, else the slot this process holds or its CPU affinity."""
        if not self._cpus:
            self._cpus = _default_cpus()
        return self._cpus

    @cpus.setter
    def cpus(self, value: tuple[int, ...]) -> None:
        self._cpus = tuple(value)

    @property
    def rng(self) -> numpy.random.Generator:  # type: ignore[override]
        """A numpy Generator seeded from settings.seed and the call's key (deterministic across runs)."""
        if self._rng is None:
            import numpy as np

            seed = int(getattr(self._settings, "seed", 0) or 0)
            salt = int(hashlib.sha256((self.key or self.op).encode("utf-8")).hexdigest()[:16], 16)
            self._rng = np.random.default_rng([seed, salt])
        return self._rng  # type: ignore[no-any-return]

    # -- models ----------------------------------------------------------------------------------------------------
    def load(self, ref: str | Model, want: Kind | Literal["any"] = "any") -> Model:
        """Load a model ref. brep -> mesh when want="mesh": tessellate (2.4) with W_AUTO_TESSELLATED; mesh ->
        surface: lossless; surface -> mesh when the triangles form a closed manifold; mesh -> brep:
        E_KERNEL_MISMATCH (fix: model.convert to=brep)."""
        from cad_for_ai.core.workspace import with_names

        self.check_cancel()
        deps = recorder()  # None on a thread that the op has started itself
        try:
            with recording(self.deps if deps is None else deps), with_names(self.private, self.copies):
                model = self._load_ref(ref) if isinstance(ref, str) else ref
            if not any(m is model for m in self._loaded):
                self._loaded.append(model)
            if isinstance(ref, str):
                self._read[ref] = model
            return self._convert(model, want)
        except CadError as err:
            if err.param is None:  # the error names the op parameter that holds the ref (4.8)
                err.param = self.param_of(ref)
            raise

    def param_of(self, value: Any) -> str | None:
        """The name of this call's parameter that holds `value` (a ref string or a Model): directly or as a list item,
        else somewhere inside ({"at": ref}, {ref: "paint_red"}); or None."""

        def holds(item: Any, depth: int) -> bool:
            if item is value or (isinstance(value, str) and isinstance(item, str) and item == value):
                return True
            if isinstance(item, Mapping):
                return depth > 1 and any(holds(x, depth - 1) for pair in item.items() for x in pair)
            return depth > 0 and isinstance(item, (list, tuple)) and any(holds(x, depth - 1) for x in item)

        found = (str(name) for depth in (1, 6) for name, current in self.params.items() if holds(current, depth))
        return next(found, None)

    def _load_ref(self, ref: str) -> Model:
        from cad_for_ai.core.refs import parse_model_ref

        parsed = parse_model_ref(ref)
        if parsed.kind == "fixture":
            from cad_for_ai.core.execute import _record_fixture
            from cad_for_ai.kernel.fixtures import get_fixture

            _record_fixture(parsed.value)
            model, _ = get_fixture(parsed.value, **dict(parsed.params or {}))
            return model
        if parsed.kind == "result":
            from cad_for_ai.core import execute

            found = execute.result_model(f"r:{parsed.value}", parsed.path)
            if found is not None:
                return found  # type: ignore[no-any-return]
        if parsed.kind == "step":
            raise CadError(
                "E_REF_SYNTAX",
                f"{ref!r} is a pipeline step ref; $<step> refs resolve inside design.run only",
                "pass a model name, file, fixture or r:ID ref",
            )
        if self._workspace is None:
            raise NotImplementedError(f"Ctx.load({ref!r}): {_DETACHED}")
        ws: Workspace = self._workspace
        handle = self._pinned.get(ref)
        if handle is None:
            handle = ws.resolve(ref)
        return ws.load(handle, ctx=self)

    def _convert(self, model: Model, want: str) -> Model:
        kind = getattr(model, "kind", None)
        if want == "any" or kind == want:
            return model
        if want == "surface" and kind in ("mesh", "brep"):
            mesh = self._convert(model, "mesh") if kind == "brep" else model  # SurfaceIn: anything with triangles
            to_surface = getattr(mesh, "to_surface", None)
            if callable(to_surface):
                return to_surface()  # type: ignore[no-any-return]
            return mesh
        if want == "mesh" and kind in ("brep", "surface"):
            from cad_for_ai.kernel import convert

            mesh = convert.to_mesh(
                model,
                tol_mm=float(getattr(self._settings, "tess_tol_mm", 0.01)),
                angle_deg=float(getattr(self._settings, "tess_angle_deg", 2.0)),
                max_tris=int(getattr(self._settings, "max_tris", 5_000_000)),
                ctx=self,
            )
            if kind == "brep":
                self._tessellated(model)
            return mesh
        if want == "brep" and kind in ("mesh", "surface"):
            exact = self.exact_version(model)
            raise CadError(
                "E_KERNEL_MISMATCH",
                f"{self.op} needs a B-rep; got a {kind} (meshes never become B-reps implicitly)",
                (f"use {exact}, the last exact version (later changes are not in it), or " if exact else "")
                + "convert it first: model.convert to=brep method=faceted|primitives",
            )
        if want in ("mesh", "brep") and kind in ("brep", "mesh", "surface"):
            fix = f"convert it with model.convert to={want}, or pass a {want} model"
        else:  # model.convert turns B-reps, meshes and surfaces into meshes or B-reps only
            fix = f"pass a {want} model: no op converts a {kind} into a {want} implicitly"
        raise CadError("E_KERNEL_MISMATCH", f"{self.op} needs a {want} model; got a {kind}", fix)

    def _tessellated(self, model: Model) -> None:
        """W_AUTO_TESSELLATED for a B-rep read as triangles, once for all tools; for the part itself with `replaced`."""
        msg, exact = f"{self.op}: the B-rep input was tessellated for a mesh op", self.replaced(model)
        if exact is not None:
            msg += f"; the exact part is {exact}"
        elif any(w["code"] == "W_AUTO_TESSELLATED" for w in self.warnings):
            return
        self.warn("W_AUTO_TESSELLATED", msg)

    def replaced(self, model: Model) -> str | None:
        """The version ("bracket@v2") that `model` is, when the mesh this op makes of it takes over its name: the name
        stands for triangles from then on, so the reply says where the exact part is. None when the name goes on
        meaning `model`: it is a tool, the result has a name of its own, or no version was read."""
        main, spec = self.main_input, self.spec
        handle = self._pinned.get(main) if isinstance(main, str) and self._read.get(main) is model else None
        if handle is None or handle.name is None or self.save_as not in (None, handle.name):
            return None
        return str(handle) if spec and spec.produces in ("mesh", "any") and not self.derived else None

    def exact_version(self, model: Model) -> str | None:
        """The last version of the part's name before `model` that holds an exact solid ("bracket@v2"), for the fix of
        an op that cannot use triangles; None when there is none, or `model` has no name."""
        for ref, _ in self._sources(model):
            handle = self._pinned.get(ref or "")
            if handle is None or handle.name is None or handle.version is None:
                continue
            with recording(None):  # advice for the caller, no part of an answer
                rows = self.workspace.models(handle.name, "brep")
            older = {row["v"]: str(row["op"]) for row in rows if row["v"] < handle.version}
            # what model.convert made of triangles has flat facets: only when there is no better one
            true = [v for v, op in older.items() if not op.startswith("model.convert")]
            if older:
                return f"{handle.name}@v{max(true or older)}"
        return None

    @property
    def derived(self) -> bool:
        """Whether the result is saved as "<input>-<op>" and the name of the main input goes on meaning the input: the
        op makes something else of it (OpSpec.derived), or the call is a step inside of another op. The name is for the
        result of that one then, else the next call on the plain name would start from the step. An op whose main input
        is called `model` has always saved such a step under its name."""
        spec, main = self.spec, self.main_input
        if spec is None or spec.derived(self.params):
            return spec is not None
        named = isinstance(main, str) or (getattr(main, "meta", None) or {}).get("name")
        return bool(self.substep and spec.edits is not None and named)

    @property
    def main_input(self) -> Any:
        """The model the op was given to change, or to make something from (OpSpec.main_input): a ref or a Model."""
        return self.params.get(getattr(self.spec, "main_input", "model"))

    def entities(
        self,
        ref: str,
        model: Model | None = None,
        *,
        one: bool | None = None,
        pose: Mapping[str, float | str] | None = None,
        foreign: bool = False,
    ) -> Selection:
        """Resolve "model::[qual/]selector" or a selector relative to `model` (rules of 4.9); assembly geometry in the
        assembly frame at `pose` (home pose when None).

        With `model`, a name in front must be that part: "lid::lid.top" and "lid@v2::lid.top" give what "lid.top" gives,
        and the ids are always those of `model` itself (an exact solid counts its faces from 0, the mesh made from it
        has labels from 1). A name without a version means the version that was passed. Any other part or version is
        E_PARAM_CONFLICT, except for a plane, an axis or a point on it, which is a place and no entity of `model`, and
        with foreign=True (the path of a sweep), which selects on the part that is named.

        The value of a PlaneSpec parameter (Ref kinds plane, point or axis only) is always a selector, as in
        coercion, so "xy" is the plane, not a model named xy. Without a model, the model-free constructs "xy", "yz",
        "xz", "plane:z=5" and "point(x,y,z)" resolve to a plane or point Selection whose `model` is None
        (kernel.sections.plane_frame(None, selection) gives the frame); other selectors need "<model>::"."""
        from cad_for_ai.core.refs import parse_entity_value, split_model

        self.check_cancel()
        model_text, _, _ = split_model(ref)
        parsed = parse_entity_value(ref, has_model=model is not None, kinds=self._ref_kinds(ref))
        target = model
        if parsed.model is not None and (model is None or not self._is_part(str(model_text), model)):
            if model is not None and not foreign and not _is_place(parsed.selector):
                raise self._other_part(ref, model)
            target = self.load(model_text if model_text is not None else ref)
        from cad_for_ai.kernel.select import select

        if target is None:  # model-free constructs only (E_REF_SYNTAX "names no model" otherwise)
            return select(None, parsed.selector, one=one)
        return select(target, parsed.selector, qual=parsed.qual, one=one, pose=pose)

    def selector(self, ref: str, model: Model) -> str:
        """An entity ref on `model` without the part's own name in front ("lid@v2::lid.top" -> "lid.top"): the form in
        which a tag or a requirement is stored with the part. E_PARAM_CONFLICT for another part, as in entities."""
        from cad_for_ai.core.refs import split_model

        name, rest, _ = split_model(ref)
        if name is None or self._is_part(name, model):
            return rest
        raise self._other_part(ref, model)

    def targets(self, intent: Intent, model: Model) -> tuple[str, ...]:
        """The targets of a requirement that is stored with `model`, as selectors on it. Older versions stored a name in
        front of them (Intent.selectors), as a rule the one that the part had then. When the workspace has a model of
        this name and the part was never called so, the requirement is about that other part: the targets stay as they
        are, so that nobody takes a face of the other part for one of this."""
        own = intent.selectors
        if own == intent.targets or self._workspace is None:
            return own
        from cad_for_ai.core.refs import split_model

        def called(ref: str) -> str:  # "lid" for lid@v2, and for the file parts/lid.step
            return default_name(self.op, ref, None, ref)

        name, versions = called(str(split_model(intent.targets[0])[0])), []
        for ref, part in self._sources(model):
            handle = self._pinned.get(ref or "")
            named = handle if handle is not None and handle.name is not None else None
            if name == (named.name if named else called(ref) if ref else None):
                return own
            versions.append(str(named) if named and named.version is not None else part.version_hash())
        try:
            self.workspace.resolve(name)  # the answer depends on this name, and not on every later save
        except CadError as err:
            if err.code != "E_REF_NOT_FOUND":
                raise
            if name not in self.workspace.trashed_names():
                return own
        with recording(None):  # what a version was made from does not change any more
            return own if self.workspace.was_called(name, intent, versions) else intent.targets

    def _sources(self, model: Model) -> list[tuple[str | None, Model]]:
        """What `model` was made from in this call: (ref, model as read) of the input it is or, for the mesh of an exact
        solid, was tessellated from; the op's main input for a model that the op has moved or cut. The ref is None for
        a model that was passed in memory."""
        from cad_for_ai.kernel.convert import exact_source

        exact = exact_source(model)
        for one in (model, exact):
            refs: list[tuple[str | None, Model]] = [(ref, m) for ref, m in self._read.items() if m is one]
            if refs:
                return refs
            if any(m is one for m in self._loaded):
                break
        else:
            main = self.main_input
            if main is not None:
                return [(main, self.load(main)) if isinstance(main, str) else (None, main)]
        return [(None, m) for m in (model, exact) if m is not None]

    def _is_part(self, name: str, model: Model) -> bool:
        """Whether the model ref `name`, in front of a selector on `model`, is that part (entities): the ref it was read
        by, its name without a version, or another ref to the same content."""
        from cad_for_ai.core.refs import parse_model_ref

        sources, asked = self._sources(model), parse_model_ref(name)
        bare = asked.value if asked.kind == "name" and asked.version is None else None
        for ref, _ in sources:
            handle = self._pinned.get(ref or "")
            called = handle.name if handle is not None else (ref or "").partition("@")[0]
            if name == ref or (bare is not None and bare == called):
                return True
        if asked.value in (getattr(model, "parts", None) or ()):
            return False  # a part of the assembly: its faces are "<part>/<selector>"
        named = self.load(name)
        for ref, part in sources:
            if named is part or (named.kind == part.kind and named.version_hash() == part.version_hash()):
                return True
            if ref is None and bare is not None and self._workspace is not None:
                with contextlib.suppress(CadError):  # an older version of it that was passed in memory
                    if self._workspace.resolve(f"{bare}@{part.version_hash()}").version is not None:
                        return True
        return False

    def _other_part(self, ref: str, model: Model) -> CadError:
        """The refusal of an entity on another part or version than `model`, with both names."""
        from cad_for_ai.core.refs import split_model

        def shown(text: str) -> str:
            handle = self._pinned.get(text)
            if handle is None and self._workspace is not None:
                with contextlib.suppress(CadError):
                    handle = self._workspace.resolve(text)
            return str(handle) if handle is not None and handle.name is not None else text

        front, rest, _ = split_model(ref)
        name = str(front).partition("@")[0]
        used = self._sources(model)[0][0]
        this = shown(used) if used is not None else f"the {model.kind} that was passed"
        parts = sorted(getattr(model, "parts", None) or ())
        other, param, retry = str(front) if name in parts else shown(str(front)), self.param_of(ref), None
        if self._ref_kinds(ref) == ("plane",):  # a plane may come from any part, but this is a face
            retry = {param: f"{front}::plane({rest})"} if param else None
            fix = f"for the plane of that face write {front}::plane({rest})"
        elif name == this.partition("@")[0]:
            fix = f"leave the version out: {rest!r} means {this} (model.faces shows whether the face is still there)"
        elif parts:
            fits = self._parts_from(model, str(front))
            if name in parts and name not in fits:
                fits.append(name)  # another part that is called so in the assembly
            fix = "name the part of the assembly, <part>/<selector>"
            if fits:
                fix += ": " + " or ".join(f"{part}/{rest}" for part in fits[:4])
            else:
                fix += f"; its parts are {', '.join(parts[:8])}{', ...' if len(parts) > 8 else ''}"
        else:
            fix = f"select on {this} (model.faces lists its faces), or pass {other} as the model"
        msg = f"{ref!r} is on {other}, but {self.op} works on {this}"
        return CadError("E_PARAM_CONFLICT", msg, fix, param=param, retry=retry)

    def _parts_from(self, assembly: Any, ref: str) -> list[str]:
        """The parts of an assembly that are the model `ref`, else those that are another version of it: their names
        have nothing to do with the name of the model. Empty when there is none."""
        with contextlib.suppress(CadError), recording(None):  # advice for the caller, no part of an answer
            handle, named = self.workspace.resolve(ref), self._read.get(ref)
            same = handle.hash if named is None else named.version_hash()  # the hash of a file is not that of its model
            earlier = [row["hash"] for row in self.workspace.models(handle.name)] if handle.name else []
            for hashes in ([same], earlier):
                if found := [name for name, part in sorted(assembly.parts.items()) if part.hash in hashes]:
                    return found
        return []

    def _ref_kinds(self, value: str) -> tuple[str, ...] | None:
        """The Ref kinds of this op's parameter that holds `value` (directly or as a list item), else None."""
        if self.spec is None:
            return None
        from cad_for_ai.core.schema import _typed_params

        try:
            infos, _ = _typed_params(self.spec)
        except Exception:  # noqa: BLE001 - an op without typed params reads values by the bare-word rule
            return None
        for info in infos or ():
            current = self.params.get(info.name)
            if current == value or (isinstance(current, (list, tuple)) and value in current):
                ref = _node_ref(info.node, value)
                if ref is not None:
                    return tuple(ref.kinds)
        return None

    def save(self, model: Model, role: str = "out", *, name: str | None = None) -> str:
        """Save a produced model now and return its ref "name@vN" (default names of 4.11). The model gets the
        inputs' tags and intents (kernel.carry) first, as the runtime does for returned models; a Ctx without a
        workspace returns the default name."""
        if not _ROLE_RE.match(role):
            raise CadError("E_PARAM_TYPE", f"model role {role!r} must match [a-z][a-z0-9_]*", "use a lowercase role")
        from cad_for_ai.core import execute

        if self._workspace is None:
            self.produced[role] = model
            return execute._save_model(self, model, role, name)
        from cad_for_ai.core.schema import _is_model

        if not _is_model(model):
            raise CadError(
                "E_INTERNAL",
                f"{self.op}: ctx.save got a {type(model).__name__}",
                "report it: ctx.save takes kernel Model objects",
            )
        if self.spec is not None:
            model = execute._carry(self.spec, self, execute._named_inputs(self.params, self), model, role)
        self.produced[role] = model
        handle = execute._save_handle(self, model, role, name)
        self.saved[role] = handle
        return str(handle)

    # -- data ------------------------------------------------------------------------------------------------------
    def profile(self, ref: str) -> Profile:
        """Load "<kind>:<id>" (E_PROFILE_NOT_FOUND / E_PROFILE_INVALID); records its digest as a cache dependency."""
        from cad_for_ai.core.profiles import load_profile

        found = load_profile(ref)
        digest = str(getattr(found, "digest", "") or _json_digest(getattr(found, "data", {})))
        note(self.deps, f"profile:{ref}", digest)
        return found

    def table(self, name: str, key: str | None = None) -> Any:
        """data/std/<name>.json (+plugins, workspace), or one row of it; records its digest as a cache dependency."""
        from cad_for_ai.core.resources import data_digest, dep_key, load_json

        data = load_json("std", name)
        note(self.deps, dep_key("std", name), data_digest("std", name))
        if key is None:
            return data
        return _table_row(name, data, key)

    def note_conversion(self, path: str, note: str) -> None:
        """Echo a unit conversion the op made itself in meta.converted (4.2), like the runtime's for parameters:
        `path` names where the value was ("loads[0].force_n[2]"), `note` is what core.units.convert returned
        ("-2 lbf -> -8.896443")."""
        self.converted.append(f"{path}: {note}")

    def convert(self, value: float | str, unit: str, path: str) -> float:
        """Read `value` in unit `unit` (core.units.convert with the call's currency): numbers as given, quantity
        strings converted and echoed in meta.converted under `path`; E_UNIT_* errors name `path`."""
        from cad_for_ai.core.units import convert

        currency = str(getattr(self._settings, "currency", "USD") or "USD")  # convert records it for an amount
        try:
            number, noted = convert(value, unit, currency=currency)
        except CadError as err:
            raise CadError(err.code, f"{path}: {err.msg}", err.fix, did_you_mean=err.did_you_mean) from None
        if noted:
            self.note_conversion(path, noted)
        return float(number)

    def file_dep(self, path: str | os.PathLike[str]) -> str:
        """Record a file this call read besides its file parameters (a sidecar, a texture, an include), or looked for
        and did not find, as a cache dependency (4.12): a hit is served only while the file keeps its digest, or
        stays missing. Returns the digest (cache.ABSENT for a missing file). Inside a check, E_FILE_APART for a file that
        the check has written elsewhere (check_files)."""
        from cad_for_ai.core.cache import file_dep

        check_files.refuse(self._workspace, path)
        key, digest = file_dep(path)
        note(self.deps, key, digest)
        return digest

    def data(self, area: str, name: str) -> Any:
        """Rule packs, quirks and tool data (resources.py); records the digest as a cache dependency."""
        from cad_for_ai.core.resources import data_digest, dep_key, load_json

        data = load_json(area, name)
        note(self.deps, dep_key(area, name), data_digest(area, name))
        return data

    # -- environment -------------------------------------------------------------------------------------------------
    def require(self, name: str) -> None:
        """Check a requirement of the 2.2 vocabulary (brep, render, yaml, mcp, affinity, tool:<name>);
        E_DEP_MISSING / E_TOOL_MISSING with the install command and, where one exists, a retry patch."""
        from cad_for_ai.core import execute

        err = execute.requirement_error(name, self.spec, op=self.op)
        if err is not None:
            self.once(f"{name} is not installed")  # an op may go on without it
            raise err

    def tool(self, name: str) -> ToolAdapter:
        """The registered ToolAdapter `name` (7.2, core.tools); E_TOOL_MISSING when its program is not found."""
        self.require(f"tool:{name}")
        from cad_for_ai.core.registry import active

        adapter = active().extension("tool", name)
        if adapter is None:
            raise CadError(
                "E_TOOL_MISSING",
                f"{self.op} needs tool '{name}', which no installed package registers",
                "install the package that provides the adapter; cadforai doctor lists the tools",
            )
        return adapter()  # type: ignore[no-any-return]

    # -- composition -------------------------------------------------------------------------------------------------
    def call(self, op: str, /, **params: Any) -> Result:
        """Compose through the registry: cached, counts toward the caller's timeout, records the nested op's code
        digest and dependencies. Raises CadError with the nested op's code and fields, msg prefixed "<op>: "."""
        from cad_for_ai.core import execute

        self.check_cancel()
        return execute._nested_call(self, op, params)

    def map(self, fn: Callable[[T], R], items: Iterable[T], *, threads: int | None = None) -> list[R]:
        """Thread pool limited to len(cpus) (manifold and numpy release the GIL); order preserved."""
        seq = list(items)
        if not seq:
            return []
        workers = max(1, min(len(self.cpus) or 1, threads or len(self.cpus) or 1, len(seq)))
        if workers == 1:
            out = []
            for item in seq:
                self.check_cancel()
                out.append(fn(item))
            return out
        import contextvars
        from concurrent.futures import ThreadPoolExecutor

        from cad_for_ai.core.imports import in_turn

        def run(item: T) -> R:
            self.check_cancel()
            with in_turn():  # a call that began in a process with a single thread has not set the turns up
                return fn(item)

        context = contextvars.copy_context()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(context.copy().run, run, item) for item in seq]
            return [f.result() for f in futures]

    def submit(self, op: str, /, **params: Any) -> Future[Envelope]:
        """Run an op on the process pool; for runs_in="main" ops only (design.run, report.card). The future's
        envelope comes from a pool worker that ran the call in this call's workspace."""
        if self.spec is None:
            raise NotImplementedError(
                "Ctx.submit: this Ctx belongs to no op call; the runtime's process pool takes the submissions of "
                "runs_in='main' ops called through cad_for_ai.call"
            )
        if self.spec.runs_in != "main":
            raise CadError(
                "E_INTERNAL",
                f"{self.op}: ctx.submit is for runs_in='main' ops; {self.spec.name} runs in a worker",
                "report it: use ctx.call for nested calls, or declare runs_in='main'",
            )
        self.check_cancel()
        from cad_for_ai.core import execute

        return execute._submit(self, op, params)

    def warn(self, code: str, msg: str, **data: Any) -> None:
        """Add a registered W_* warning to the envelope (trust-critical codes survive every detail level)."""
        if not isinstance(code, str) or not code.startswith("W_"):
            raise CadError("E_INTERNAL", f"{self.op}: ctx.warn needs a W_* code, got {code!r}", "use a W_* code")
        record: dict[str, Any] = {"code": code, "msg": str(msg)}
        for key, value in data.items():
            if key not in record:
                record[key] = value
        if code in self._resolved and "resolved" not in record:
            record["resolved"] = self._resolved[code]
        self.warnings.append(record)

    def resolve_warning(self, code: str, note: str) -> None:
        """Say that this op's result no longer has the problem warning `code` reported about an input (W_NOT_SOLID
        of an open scan that mesh.repair closed): such warnings, given before or after this call, stay in the
        envelope with "(resolved: <note>)" but no longer count as trust-critical, so their marker does not join the
        summary (core issue fix-mesh/not-solid-input-marker)."""
        self._resolved[str(code)] = str(note) or "fixed by this op"
        for record in self.warnings:
            if record.get("code") == code:
                record["resolved"] = self._resolved[str(code)]

    @property
    def resolved(self) -> Mapping[str, str]:
        """The warning codes this op resolved (resolve_warning) with its notes."""
        return self._resolved

    def progress(self, frac: float, note: str = "") -> None:
        """Report progress (MCP progress notification, job status); a cancellation point."""
        frac = 0.0 if math.isnan(frac) else min(1.0, max(0.0, float(frac)))
        self.progress_log.append((frac, note))
        if self.on_progress is not None:
            self.on_progress(frac, note)
        self.check_cancel()

    def check_cancel(self) -> None:
        """Raise E_CANCELLED or E_TIMEOUT when the call was cancelled or ran out of time (an op that catches it and
        answers with what it has is not stored: the time limit is no part of the question)."""
        if self.cancel_event.is_set():
            self.once("cancelled")
            raise CadError("E_CANCELLED", f"{self.op}: cancelled", "run the call again")
        if self.deadline is not None and time.monotonic() > self.deadline:
            self.once("out of time")
            raise CadError(
                "E_TIMEOUT",
                f"{self.op}: timed out",
                "raise timeout_s, or run it as a job (--job)",
                retry={"timeout_s": _retry_timeout(self)},
            )

    def tmpdir(self) -> Path:
        """A private temporary directory, deleted after the call."""
        path = Path(tempfile.mkdtemp(prefix="cadforai-"))
        self._tmpdirs.append(path)
        return path

    def out_path(self, stem: str, ext: str) -> Path:
        """.cadforai/out/<fs id>-<stem>.<ext>, kept after the call."""
        if self._workspace is None:
            raise NotImplementedError(f"Ctx.out_path: {_DETACHED}")
        if not self.rid:
            raise CadError("E_INTERNAL", f"{self.op}: ctx.out_path needs the call's result id", "report it")
        ws: Workspace = self._workspace
        ws.ensure()
        return ws.out_path(self.rid, stem, ext)

    def artifact(self, stem: str, data: Mapping[str, Any] | bytes, ext: str = "json") -> str:
        """Write under .cadforai/out/ and return the workspace-relative POSIX path for Result.files (mappings are
        written as compact JSON)."""
        if self._workspace is None:
            raise NotImplementedError(f"Ctx.artifact: {_DETACHED}")
        from cad_for_ai.core.workspace import _json_default, atomic_write

        if isinstance(data, (bytes, bytearray)):
            body = bytes(data)
        elif isinstance(data, Mapping):
            text = json.dumps(dict(data), ensure_ascii=True, separators=(",", ":"), default=_json_default)
            body = text.encode("ascii")
        else:
            raise CadError(
                "E_INTERNAL",
                f"{self.op}: ctx.artifact takes a mapping or bytes, not {type(data).__name__}",
                "report it: pass a dict (written as JSON) or bytes",
            )
        path = atomic_write(self.out_path(stem, ext), body)
        ws: Workspace = self._workspace
        return ws.rel(path)

    def index(self, name: str) -> IndexStore:
        """The locked JSON key-value store .cadforai/index/<name>.json (a dependency of the call as it is now)."""
        if self._workspace is None:
            raise NotImplementedError(f"Ctx.index: {_DETACHED}")
        store = self._workspace.index(name)
        self.file_dep(store.path)
        return store  # type: ignore[no-any-return]

    # -- runtime -------------------------------------------------------------------------------------------------
    def inside(self, *ops: str) -> bool:
        """Whether this call is a part of a call of one of `ops`, however deep and in whichever process (report.card
        leaves the regression cases out when it is one of them)."""
        return any(call.split(" ")[0] in ops for call in self.around[:-1])

    @property
    def repeated(self) -> bool:
        """Whether this very call, the same op with the same question, is a part of itself."""
        return self.around.count(f"{self.op} {self.key}") > 1

    def remaining_s(self) -> float | None:
        """Seconds left before the deadline (None without one)."""
        if self.deadline is None:
            return None
        return max(0.0, self.deadline - time.monotonic())

    def cleanup(self) -> None:
        """Delete the call's temporary directories and cancel its ctx.submit calls that are still pending (the
        runtime calls it after the op returned, failed or timed out)."""
        submitted, self._submitted = self._submitted, []
        for pool, fut in submitted:
            if not fut.done():
                with contextlib.suppress(Exception):  # a pool that cannot cancel lets the task time out
                    pool.cancel(fut)
        for path in self._tmpdirs:
            shutil.rmtree(path, ignore_errors=True)
        self._tmpdirs.clear()


def _is_place(selector: SelectorAst) -> bool:
    """True for a plane, an axis or a point: geometry that stands for itself, whatever model it was taken from."""
    term = selector.terms[0]
    if term.kind == "group" and term.sub is not None:
        return len(selector.terms) == 1 and _is_place(term.sub)
    return len(selector.terms) == 1 and term.kind in ("plane", "axis", "point")


def _node_ref(node: Any, value: str) -> Any:
    """The Ref a string `value` was coerced as under the type node `node` (lists and tuples searched), or None."""
    if node.kind in ("str", "union"):
        from cad_for_ai.core.execute import _ref_for

        return _ref_for(node, value)
    if node.kind in ("list", "tuple"):
        for arg in node.args:
            found = _node_ref(arg, value)
            if found is not None:
                return found
    return None


def _retry_timeout(ctx: Ctx) -> float:
    opts = ctx.opts
    current = getattr(opts, "timeout_s", None) if opts is not None else None
    return float(current) * 4 if current else 600.0


def _table_row(name: str, data: Any, key: str) -> Any:
    """One row of a table: a mapping's entry, or the row of a {"cols","rows"} table (or a list of records) whose
    first column equals `key`."""
    if isinstance(data, Mapping):
        rows = data.get("rows")
        if key in data and key not in ("cols", "rows"):
            return data[key]
        if isinstance(rows, Mapping) and key in rows:
            return rows[key]
        cols = data.get("cols")
        if isinstance(rows, list) and isinstance(cols, list):
            for row in rows:
                if isinstance(row, list) and row and str(row[0]) == key:
                    return dict(zip(cols, row))
    elif isinstance(data, list):
        for row in data:
            if isinstance(row, Mapping) and row and str(next(iter(row.values()))) == key:
                return row
    keys = _table_keys(data)
    import difflib

    raise CadError(
        "E_REF_NOT_FOUND",
        f"table {name!r} has no row {key!r}",
        "use a key listed in allowed",
        allowed=keys[:20],
        did_you_mean=difflib.get_close_matches(key, keys, n=3, cutoff=0.6),
    )


def _table_keys(data: Any) -> list[str]:
    if isinstance(data, Mapping):
        rows = data.get("rows")
        if isinstance(rows, list):
            return [str(r[0]) for r in rows if isinstance(r, list) and r]
        if isinstance(rows, Mapping):
            return [str(k) for k in rows]
        return [str(k) for k in data if k not in ("cols", "rows")]
    if isinstance(data, list):
        return [str(next(iter(r.values()))) for r in data if isinstance(r, Mapping) and r]
    return []


def _default_cpus() -> tuple[int, ...]:
    try:
        from cad_for_ai.runner.lease import held_cpus

        held = held_cpus()
        if held:
            return tuple(held)
    except (NotImplementedError, ImportError, AttributeError):
        pass
    try:
        from cad_for_ai.runner.cpu import allowed_cpus

        cpus = tuple(allowed_cpus())
        if cpus:
            return cpus
    except (NotImplementedError, ImportError, OSError, ValueError, AttributeError):
        pass  # the runner lands in M3; fall back to the affinity below
    getaffinity = getattr(os, "sched_getaffinity", None)
    if getaffinity is not None:
        try:
            return tuple(sorted(getaffinity(0)))
        except OSError:
            pass
    return tuple(range(min(os.cpu_count() or 1, 2)))
