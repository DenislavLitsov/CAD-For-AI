"""The single execution path (section 4.4): Python, CLI, pipelines and MCP all call `execute`, which never raises.

Every call runs in a workspace (4.11): opts.workspace, else the session's, else discovery. Steps 5, 6, 7 and 9:
- 5: model refs in params resolve to version hashes without loading geometry (names through names.json, files by
  their sha256, r:ID refs through the stored result, fixtures by their canonical ref); input files by digest;
  profile params by their digest after `inherits`. The resolved handles are pinned on the Ctx, so ctx.load reads
  the versions the key was computed from.
- 6: the cache key (core.cache.cache_key) covers the op's code digest, the params with refs replaced by the model's
  name and content, input hashes, profile digests, geometry settings, kernel and package versions, and tool versions
  of `tool:` requirements. A verified hit returns the stored envelope with meta.cached = true
  (W_CACHED_NONDETERMINISTIC for nondeterministic entries). Ops of origin "local" (scripts, notebooks, tests) and
  "stub" never use the cache: their code digest cannot see closures or redefinitions. The same answer keeps its id.
  A nested call that makes a model of an input with tags or intents runs again (_needs_past).
- 7: in-process, or in a pool worker (cad_for_ai.runner.pool.get_pool().submit) when opts.parallel or cost "heavy"
  asks for it, unless the op runs_in="main", the call is nested, the process is itself a runner task, a param
  holds an in-memory model, or the call runs inside `in_process()` (testing.call). Heavy in-process calls hold a
  CPU slot (runner.lease.hold); runs_in="main" ops hold none (the work they submit leases its own). A runner task's
  progress callback and cancel event (runner.task_hooks) reach the top-level Ctx directly.
- 9: produced models are saved as named versions (4.11 default names, W_VERSION_RACE), except inside an op that only
  reads (`_only_reads`: a check, a measurement, a report): what the calls it makes save gets no name or version in the
  project (`_inner_call`, workspace.with_names). A check that runs the calls somebody has given it (JUDGES) writes no
  file of the project either (`_files_apart`, core.check_files). The full envelope is stored
  in results/<fs id>.json, and the cache entry records dependency digests (ctx.deps: whatever the run read besides
  its key, core.cache) and output digests (model objects, produced files); the cache is kept under settings.cache_gb.
  An inner call (ctx.call, or a call an op makes itself) hands everything it read to its caller, the models it names
  and the defaults that filled it included, whether it ran, failed or came from the cache.
- crosscheck=true (2.5 rule 5): ops taking both kernels whose `model` is a B-rep run again on its tessellation;
  metrics differing beyond the two runs' declared accuracy bands warn W_CROSSCHECK_MISMATCH.
- job=true starts the call as a detached job (runner.jobs.start_job) after steps 1-4 and returns an envelope whose
  id and meta.job name the job. Call options are checked first (E_PARAM_TYPE / E_PARAM_RANGE naming the option);
  budget_tokens defaults to settings.budget_tokens.
- Produced models of stored results (cache hits, pool and job results) are "name@vN" refs in Result.models that
  load from the call's own workspace on first access, so Envelope.model() never reads another workspace.

Default layers (section 4.13): op defaults < config "defaults" < session defaults (`set_session`, used by
cad.session and MCP cad_session) < pipeline defaults (`pipeline_defaults`, used by design.run) < explicit params.
Session defaults set inside a pipeline, by a design script that is one of its steps, go before that pipeline's.
"""

from __future__ import annotations

import contextlib
import contextvars
import dataclasses
import hashlib
import itertools
import json
import math
import os
import re
import sys
import threading
import time
import traceback
from collections import OrderedDict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from cad_for_ai.core import check_files, link
from cad_for_ai.core.errors import CadError, ErrorInfo
from cad_for_ai.core.imports import in_turn
from cad_for_ai.core.types import Detail

if TYPE_CHECKING:
    from concurrent.futures import Future

    from cad_for_ai.core.cache import Hit
    from cad_for_ai.core.config import Settings
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.core.op import OpSpec
    from cad_for_ai.core.result import Envelope, Result
    from cad_for_ai.core.workspace import ModelHandle, Workspace

__all__ = [
    "JUDGES",
    "MAX_DEPTH",
    "CallOptions",
    "assumed_folder",
    "cache_status",
    "calls_around",
    "client_session",
    "execute",
    "folder_named",
    "folder_of",
    "go_on_from",
    "in_process",
    "inside",
    "judged",
    "name_folder",
    "pipeline_defaults",
    "pipeline_layers",
    "requirement_error",
    "session_state",
    "set_session",
    "split_multicall",
    "take_names",
]

MAX_DEPTH = 32  # nested ctx.call depth
# Ops that run the calls somebody has given them, stored cases, requirements and rules, and judge the answers.
JUDGES = ("check.intent", "check.regress", "check.rules", "report.regress")
RUNNER_PROCESS = False  # set only inside worker/job entry points, never by server task hooks
_CALLS = itertools.count(1)
_RESULTS_KEPT = 256  # in-process memory of full envelopes (since= and cad.show without reading the workspace)
_UNCACHED_ORIGINS = ("local", "stub")  # code digests that cannot see closures and redefinitions
_DETAILS = ("summary", "normal", "full")
_EVICT_EVERY_S = 60.0  # the runtime checks settings.cache_gb at most this often per workspace and process
_EVICT_GRACE_S = 300.0  # cache entries used this recently are never evicted by the runtime's check


@dataclass(frozen=True)
class CallOptions:
    """Per-call options; their names are reserved (RESERVED_PARAMS) so no op parameter collides with them."""

    detail: Detail = "normal"
    fields: tuple[str, ...] = ()
    since: str | None = None
    budget_tokens: int | None = None
    cache: bool = True
    timeout_s: float | None = None
    parallel: bool = False
    job: bool = False
    crosscheck: bool = False
    workspace: Path | None = None
    step_id: str | None = None  # pipeline step id = default feature id
    # Hooks of a caller that is not a runner task (an MCP server, a GUI): progress notifications and cancellation
    # reach the op's Ctx, and the call still goes to the pool when step 7 sends it there (core issue
    # impl-agent/C2). Never serialised; a pool task gets them as Pool.submit's on_progress and Pool.cancel.
    progress_hook: Callable[[float, str], None] | None = field(default=None, compare=False, repr=False)
    cancel_event: threading.Event | None = field(default=None, compare=False, repr=False)
    # Internal snapshot. The public CLI and agent APIs never accept a restriction override.
    restricted: bool | None = None
    workspace_mode: str | None = None


# ---------------------------------------------------------------------------------------------------------------
# session and pipeline default layers


@dataclass
class _Session:
    workspace: Path | None = None
    defaults: dict[str, Any] = field(default_factory=dict)
    pipelines: tuple[Mapping[str, Any], ...] = ()  # the default layers of those that `set_session` was called in


_SESSION = _Session()
_SESSION_LOCK = threading.RLock()
_CLIENT: contextvars.ContextVar[_Session | None] = contextvars.ContextVar("cadforai_client_session", default=None)
_PIPELINE: contextvars.ContextVar[tuple[Mapping[str, Any], ...]] = contextvars.ContextVar(
    "cadforai_pipeline_defaults", default=()
)
# Whether the code of an op makes the calls now, as steps on its way (Ctx.derived). The calls of a recipe, of a design
# script, which has a process of its own, and those that JUDGES run are somebody's own, as on a command line.
_OP_CODE: contextvars.ContextVar[bool] = contextvars.ContextVar("cadforai_op_code", default=False)
# The call whose op runs now when that op only reads, else None (_run_in_process).
_READER: contextvars.ContextVar[Ctx | None] = contextvars.ContextVar("cadforai_reader", default=None)
# "<op> <key>" of the calls around the running one, the outermost first, also across worker processes (inside).
_AROUND: contextvars.ContextVar[tuple[str, ...]] = contextvars.ContextVar("cadforai_around", default=())


def set_session(workspace: Path | None, defaults: Mapping[str, Any]) -> None:
    """Set the session layer (layer 5 of 4.13): the workspace and default params of later calls in this process."""
    from cad_for_ai.core import reads

    with _SESSION_LOCK:
        _SESSION.workspace = workspace
        _SESSION.defaults = dict(defaults)
        _SESSION.pipelines = _PIPELINE.get()
    if _CLIENT.get() is None and reads.recorder() is not None:  # a design script chooses for the calls it makes
        reads.record_session(json.dumps(_jsonable(dict(defaults)), sort_keys=True, default=str))


def session_state() -> tuple[Path | None, dict[str, Any]]:
    """(workspace, defaults) of the current session layer: the one of `client_session`, else the process's."""
    with _SESSION_LOCK:
        layer = _CLIENT.get() or _SESSION
        return layer.workspace, dict(layer.defaults)


@contextlib.contextmanager
def client_session(workspace: Path | None, defaults: Mapping[str, Any]) -> Iterator[None]:
    """The session layer of the calls made inside the block, in place of the process's: a server gives every call the
    choices of the client that sent it, so clients of one server do not change each other's results."""
    token = _CLIENT.set(_Session(workspace, dict(defaults)))
    try:
        yield
    finally:
        _CLIENT.reset(token)


@contextlib.contextmanager
def pipeline_defaults(defaults: Mapping[str, Any]) -> Iterator[None]:
    """Pipeline `defaults` (layer 6 of 4.13) for the calls made inside the block (design.run)."""
    token = _PIPELINE.set((*_PIPELINE.get(), dict(defaults)))
    try:
        yield
    finally:
        _PIPELINE.reset(token)


def pipeline_layers() -> tuple[Mapping[str, Any], ...]:
    """The default layers that go before the session's, the innermost last: those of the pipelines around the running
    call. Session defaults that were set inside a pipeline come after it, because that choice is nearer to the call."""
    layers = _PIPELINE.get()
    session = _CLIENT.get() or _SESSION
    around = len(session.pipelines)
    # The same mappings, not equal ones: a later run of that pipeline is around the session again.
    if around and [id(layer) for layer in layers[:around]] == [id(layer) for layer in session.pipelines]:
        return (*layers[:around], session.defaults, *layers[around:])
    return layers


_IN_PROCESS: contextvars.ContextVar[bool] = contextvars.ContextVar("cadforai_in_process", default=False)


@contextlib.contextmanager
def in_process() -> Iterator[None]:
    """Run every call made inside the block in this process: neither cost="heavy" nor parallel=True sends it to the
    pool. testing.call and testing.envelope are in-process by section 12.2 (Result.raw and the produced Model
    objects stay available, and unit tests start no worker processes)."""
    token = _IN_PROCESS.set(True)
    try:
        yield
    finally:
        _IN_PROCESS.reset(token)


# ---------------------------------------------------------------------------------------------------------------
# calls that an op makes itself


def _only_reads(spec: OpSpec | None) -> bool:
    """Whether an op checks, measures or reports: it returns no model. A recipe (design.run, a composite op) returns none
    either, but the models of its steps are what it is run for. Like report.card, which runs checks only, it hands its
    calls to the pool and stays in the main process itself."""
    if spec is None or spec.produces is not None:
        return False
    recipe = spec.runs_in == "main" and spec.origin.startswith(("builtin", "composite:"))
    return not recipe or spec.name.split(".")[0] in ("check", "measure", "report")


def _left_alone(ctx: Ctx, name: str, params: Mapping[str, Any]) -> Workspace | None:
    """The workspace whose names a call that the running op makes leaves as they are: that of an op that only reads. What
    somebody's own op saves under a name it has chosen (save_as), or lets a recipe or another op save, is meant to stay;
    only the copy that an edit makes of a part on the way is not."""
    from cad_for_ai.core.registry import active

    if ctx.spec is None or not _only_reads(ctx.spec):
        return None
    if ctx.spec.origin != "builtin":
        if params.get("save_as"):
            return None
        with contextlib.suppress(CadError):  # no such op, which the call itself says
            if active().get(name).produces is None:
                return None
    return ctx._workspace


def calls_around() -> tuple[str, ...]:
    """The calls that the running one is a part of, the outermost first: "<op> <cache key>"."""
    return _AROUND.get()


@contextlib.contextmanager
def inside(calls: Sequence[str]) -> Iterator[None]:
    """Run the block as a part of these calls (`calls_around` of the process that sent it)."""
    token = _AROUND.set(tuple(calls))
    try:
        yield
    finally:
        _AROUND.reset(token)


def cycle_error(name: str) -> CadError:
    """The error of an op that would run itself again and again through the calls around it."""
    ops = [call.split(" ")[0] for call in _AROUND.get()]
    chain = " > ".join(ops if ops and ops[-1] == name else [*ops, name])
    return CadError(
        "E_TOO_LARGE",
        f"{name} would run itself again and again: {chain}",
        f"take the call of {name} out of the case, requirement or recipe that makes it",
    )


def judged() -> bool:
    """Whether the call is a check that runs what somebody has given it, or a part of one."""
    return any(call.split(" ")[0] in JUDGES for call in calls_around())


def _case() -> list[str]:
    """The case, requirement or rule that the running call belongs to: the check that judges it and the calls below that
    one. They run at the same time, so each has files of its own. report.regress tries out a case of check.regress."""
    around = calls_around()
    judge = max(i for i, call in enumerate(around) if call.split(" ")[0] in JUDGES)
    return [around[judge].split(" ")[0].replace("report.", "check."), *around[judge + 1 :]]


def _files_apart(spec: OpSpec, params: dict[str, Any], ctx: Ctx) -> tuple[dict[str, Any], list[str]]:
    """The parameters of a call with a place of its own for every file it is to write, and these places
    (core.check_files). Only inside a check that runs what it is given (JUDGES): a stored export would replace the file
    of the project by the part of today. An op that exports for the user, by calls of its own, writes where it says.
    Somebody's own op may go on from what the file holds, so it finds there what the project has."""
    ws = ctx._workspace
    if ws is None or ws.private is None or not judged() or spec.name in JUDGES:
        return params, []
    calls = _case()
    key = "".join(hashlib.sha256(" ".join(part).encode("utf-8")).hexdigest()[:8] for part in (calls[:2], calls))
    places = []
    for n, (path, text) in enumerate(_files_to_write(spec, params)):
        try:
            named = ws.path_in(text, as_given=True)
        except CadError:  # outside of the project: the op refuses it and says so
            continue
        left = check_files.place(ws, f"{key}-{n}", named)
        if left is None:
            continue
        own, others = spec.origin != "builtin", any(key.startswith("file:") for key in ws.private)
        name = check_files.name_of(ws, ws.root / left) if own or others else ""
        if name and ws.private.get(name) != left:
            if own:
                check_files.as_in_project(ws, left)
            if own or name in ws.private:  # the case around this one has a file of that name
                take_names(ws, {name: left})
        params = _with(params, path, left)
        places.append(left)
    return params, places


def _with(value: Any, path: Sequence[str | int], new: Any) -> Any:
    """`value` with `new` at `path`; the containers on the way are copied."""
    if not path:
        return new
    changed = _with(value[path[0]], path[1:], new)
    if isinstance(value, Mapping):
        return {**value, path[0]: changed}
    return type(value)(changed if k == path[0] else item for k, item in enumerate(value))


@contextlib.contextmanager
def _inner_call(ctx: Ctx, name: str, params: Mapping[str, Any]) -> Iterator[None]:
    """Around a call that the running op (`ctx`) makes: what it saves and records counts as the op's own. A call that
    leaves the names of the workspace alone (_left_alone) gets private names instead: it finds what it saved, the
    workspace and the next call do not. Only the calls of somebody's own op go on from the copies that those before them
    have made, as on a command line (workspace.copies). What such a call read is still part of the op's answer. A file
    that it wrote apart (_files_apart) is there for the next call too, as it would be outside of a check. The calls of
    JUDGES have nothing to do with each other, and one in which somebody's own code was refused a file has no answer."""
    from cad_for_ai.core import reads, workspace

    alone = _left_alone(ctx, name, params)
    toolkit = check_files.own_code(None)  # what it opens for the call is not the op's doing
    if alone is None or ctx.spec is None:
        with toolkit, workspace.with_names(ctx.private, ctx.copies), reads.recording(ctx.deps):
            yield
        return
    names, folder = workspace.apart(ctx.private, alone, ctx.copies), alone._folder_key
    if ctx.op in JUDGES:
        names[folder][check_files.BEGAN] = check_files.begins(alone)
    before = dict(names[folder])
    own = reads.Deps(ctx.deps.root)
    try:
        with toolkit, workspace.with_names(names), reads.recording(own):
            yield
    finally:
        left = {key: content for key, content in names[folder].items() if before.get(key) != content}
        left.pop(check_files.OWN, None)
        files = {key: left.pop(key) for key in [*left] if key.startswith("file:")}
        read = reads.Deps(ctx.deps.root)  # without the list of what it saved, which the op does not leave
        read.update(own)
        if ctx.spec.origin != "builtin":
            read.saved = own.saved
            ctx.copies[0].update({(folder, key): content for key, content in left.items()})
        reads.absorb(ctx.deps, read)
        if ctx.op in JUDGES:
            check_files.stop_if_refused(own)
        elif files:
            with workspace.with_names(ctx.private), reads.recording(ctx.deps):
                take_names(alone, files)


def go_on_from(env: Envelope) -> None:
    """Somebody's own op has the answer of a job that it has started, or of ctx.submit: its next calls find what that has
    made and written, as if the op had made the call itself (_inner_call)."""
    from cad_for_ai.core import workspace

    ctx, ws = _READER.get(), workspace.current()
    if env.error is not None:
        check_files.note(env.error.to_error())
    if ws is None or not env.ok or (ctx is not None and ctx.spec is not None and ctx.spec.origin == "builtin"):
        return
    if ctx is None:  # its calls save under the names that it has itself
        with contextlib.suppress(CadError):  # the job has run in another project
            _go_on_here(ws, env.full, env.full.get("names"))
        return
    left = dict(env.full.get("names") or {})
    files = {name: left.pop(name) for name in [*left] if name.startswith("file:")}
    with workspace.with_names(ctx.private):
        take_names(ws, files)
    for ref in (env.full.get("models") or {}).values():
        with contextlib.suppress(CadError):  # the job has run in another project
            left[str(ref).partition("@")[0]] = ws.resolve(str(ref)).hash
    ws.forget_copies(left)
    for name, content in left.items():
        if ws._names().get(name, [{}])[-1].get("hash") != content:  # else the job has saved it there for good
            ctx.copies[0][ws._folder_key, name] = content


# ---------------------------------------------------------------------------------------------------------------
# workspace and settings of a call


def _call_workspace(opts: CallOptions) -> Workspace:
    """opts.workspace > the workspace of the running call > the session's workspace > discovery (4.11)."""
    from cad_for_ai.core.workspace import Workspace, current

    session_ws, _ = session_state()
    explicit = opts.workspace if opts.workspace is not None or current() is not None else session_ws
    return Workspace.find(explicit=Path(explicit)) if explicit is not None else Workspace.find()


def resolve_call(opts: CallOptions) -> tuple[Workspace, CallOptions]:
    """Capture a workspace and its policy before reading any project settings or queueing work."""
    from cad_for_ai.core import workspace

    session_root, _ = session_state()
    nested = workspace.current() is not None
    if opts.workspace is not None or session_root is not None or nested:
        ws = _call_workspace(opts)
        chosen = opts.workspace is None and session_root is not None and not nested
        mode = opts.workspace_mode or ("chosen" if chosen else "pinned")
    else:
        found = workspace.discover()
        ws, mode = found.workspace, found.mode
    restricted = opts.restricted if opts.restricted is not None else link.restricted(ws.root, mode)
    restricted = restricted or link.restriction()
    return ws, dataclasses.replace(opts, workspace=ws.root, restricted=restricted, workspace_mode=mode)


def _settings(opts: CallOptions, ws: Workspace | None = None) -> Settings:
    """The effective settings of a call: config.load_settings for its workspace with the session defaults."""
    from cad_for_ai.core import config

    workspace, session_defaults = session_state()
    root = ws.root if ws is not None else (opts.workspace or workspace)
    return config.load_settings(root, session=session_defaults)


# ---------------------------------------------------------------------------------------------------------------
# in-process memory of recent results


_RESULTS: OrderedDict[tuple[Path, str], dict[str, Any]] = OrderedDict()
_RESULT_OBJECTS: OrderedDict[tuple[Path, str], Any] = OrderedDict()
_RESULT_OBJECTS_KEPT = 32  # Result objects (with produced models) of the latest runs, for r:ID.models.<role>
_RESULTS_LOCK = threading.RLock()


def _remember(full: dict[str, Any], result: Any, root: Path) -> None:
    key = root, full["id"]
    with _RESULTS_LOCK:
        _RESULTS[key] = full
        _RESULTS.move_to_end(key)
        while len(_RESULTS) > _RESULTS_KEPT:
            _RESULTS.popitem(last=False)
        if result is not None:
            _RESULT_OBJECTS[key] = result
            _RESULT_OBJECTS.move_to_end(key)
            while len(_RESULT_OBJECTS) > _RESULT_OBJECTS_KEPT:
                _RESULT_OBJECTS.popitem(last=False)


def result_model(rid: str, path: str | None) -> Any:
    """The produced model of an earlier in-process result: "r:ID" + path "models.<role>" (default role "out");
    None when this process does not hold it (the workspace resolves stored results)."""
    from cad_for_ai.core.workspace import current

    ws = current() or _call_workspace(CallOptions())
    with _RESULTS_LOCK:
        result = _RESULT_OBJECTS.get((ws.root, rid))
    if result is None:
        return None
    role = "out"
    if path:
        parts = path.split(".")
        if parts[0] != "models" or len(parts) != 2:
            return None
        role = parts[1]
    model = result.models.get(role)
    return None if model is None or isinstance(model, str) else model


def _load_result(rid: str, opts: CallOptions) -> dict[str, Any]:
    """The stored full envelope of an earlier result (since=, cad.show): this process's recent results, else
    results/<fs id>.json of the call's workspace (E_REF_NOT_FOUND)."""
    ws = _call_workspace(opts)
    with _RESULTS_LOCK:
        found = _RESULTS.get((ws.root, rid))
    if found is not None:
        return found
    try:
        return dict(ws.result(rid))
    except CadError as err:
        if err.code == "E_REF_SYNTAX":  # not an id at all (since=r:zz): say so instead of "not found"
            raise CadError(err.code, err.msg, err.fix, param="since") from err
        raise CadError(
            "E_REF_NOT_FOUND",
            f"no stored result {rid}",
            "pass the id of an earlier result of this workspace (since=r:<id>)",
            param="since",
        ) from err


def _write_log(rid: str, text: str, opts: CallOptions, ws: Workspace | None = None) -> str | None:
    """Write a traceback to .cadforai/logs/<fs id>.txt and return its workspace-relative path (never inlined)."""
    try:
        from cad_for_ai.core.log import write_log

        return write_log(rid, text, workspace=ws if ws is not None else _call_workspace(opts))
    except Exception:  # noqa: BLE001 - a failed log write must not hide the error being reported
        return None


# ---------------------------------------------------------------------------------------------------------------
# requirements (step 2 and ctx.require)


def _python_version() -> tuple[int, int]:
    return (sys.version_info[0], sys.version_info[1])


def requirement_error(name: str, spec: OpSpec | None, *, op: str) -> CadError | None:
    """The E_DEP_MISSING / E_TOOL_MISSING error of a missing requirement (2.2 vocabulary), or None."""
    from cad_for_ai.core.registry import requirement_missing

    reason = requirement_missing(name)
    if reason is None:
        return None
    if name.startswith("tool:"):
        tool = name[5:]
        return CadError(
            "E_TOOL_MISSING",
            f"{op} needs the external program of tool '{tool}' ({reason})",
            f"install it, or set tools.{tool}.exe in cadforai.json; cadforai doctor lists the tools found",
        )
    from cad_for_ai.core import doctor

    retry = _kernel_retry(spec) if name == "brep" else None
    if name == "brep":
        major, minor = _python_version()
        if (major, minor) < (3, 11) or (major, minor) > (3, 14):
            msg = f"B-rep ops need build123d/OCP, which need Python 3.11-3.14 (this is {major}.{minor})"
            fix = "use Python 3.11-3.14: uv venv -p 3.12 && uv pip install cad-for-ai"
        else:
            msg = f"B-rep ops need build123d/OCP, which are not installed ({reason})"
            fix = 'pip install "cad-for-ai[brep]"'
        alternative = _mesh_alternative(spec)
        if alternative:
            fix += f", or use {alternative}"
        elif retry:
            fix += ", or pass kernel=mesh"
        return CadError("E_DEP_MISSING", msg, fix, retry=retry)
    fix = doctor.INSTALL.get(name, f'pip install "cad-for-ai[{name}]"')
    return CadError("E_DEP_MISSING", f"{op} needs the {name} extra ({reason})", fix)


def _kernel_retry(spec: OpSpec | None) -> dict[str, Any] | None:
    if spec is None:
        return None
    kernel = (spec.params_schema.get("properties") or {}).get("kernel")
    if isinstance(kernel, Mapping) and "mesh" in (kernel.get("enum") or ()):
        return {"kernel": "mesh"}
    return None


def _mesh_alternative(spec: OpSpec | None) -> str | None:
    if spec is None or spec.name.startswith("mesh."):
        return None
    candidate = "mesh." + spec.name.split(".")[-1]
    try:
        from cad_for_ai.core.registry import active

        entries = active().manifest()
    except Exception:  # noqa: BLE001 - a manifest problem must not mask the dependency error being built
        return None
    entry = entries.get(candidate)
    return candidate if entry is not None and entry.stability != "planned" else None


def _not_implemented(spec: OpSpec) -> CadError:
    fix = f"cadforai plugin new x.<you> --implements {spec.name}"
    providers = _known_providers(spec.name)
    if providers:
        fix += "; known providers: " + "; ".join(providers[:3])
    return CadError(
        "E_NOT_IMPLEMENTED",
        f"{spec.name} is a reserved contract that no installed plugin implements yet",
        fix,
    )


def _known_providers(name: str) -> list[str]:
    """Install hints of the known providers of reserved contract `name` (section 7.4): from the plugin index in its
    load order (CADFORAI_PLUGIN_INDEX > the copy `cadforai plugin index --refresh` wrote > the shipped snapshot),
    through cad_for_ai.plugins.index.install_hints; the shipped snapshot is read directly when that module is
    missing or fails."""
    try:
        from cad_for_ai.plugins import index as plugin_index

        hints: list[str] | None = [str(h) for h in plugin_index.install_hints(name)]
    except Exception:  # noqa: BLE001 - an unreadable index must not hide the E_NOT_IMPLEMENTED being built
        hints = None
    if hints is not None:
        return hints
    path = Path(__file__).resolve().parent.parent / "data" / "plugin_index.json"
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = index.get("plugins", index) if isinstance(index, Mapping) else index
    out = []
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, Mapping):
            continue
        implements = row.get("implements") or ()
        if name in implements:
            dist = row.get("pypi") or row.get("distribution") or row.get("name")
            status = row.get("kit") or row.get("kit_status") or ""
            out.append(f"pip install {dist}" + (f" ({status})" if status else ""))
    return out


# ---------------------------------------------------------------------------------------------------------------
# helpers


_COUNTER = itertools.count(1)


def _jsonable(value: Any) -> Any:
    """A JSON-safe copy: numpy to Python, tuples to lists, Models to their version hash, Enums to values."""
    import enum

    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, enum.Enum):
        return _jsonable(value.value)
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = sorted(value, key=repr) if isinstance(value, (set, frozenset)) else value
        return [_jsonable(v) for v in items]
    mod = type(value).__module__
    if mod == "numpy" or mod.startswith("numpy."):
        return _jsonable(value.tolist())
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        from cad_for_ai.core.schema import _is_model

        # Kernel models are dataclasses too. Their transient arrays, geometry
        # caches and source metadata are not public parameters. Store the same
        # compact identity used when resolving direct and nested cache inputs.
        if not _is_model(value):
            return {f.name: _jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    version_hash = getattr(value, "version_hash", None)
    if callable(version_hash):
        try:
            return f"model:{version_hash()}"
        except (NotImplementedError, AttributeError, TypeError, ValueError, OSError):
            return f"model:{type(value).__name__}"
    return str(value)


def _canonical(value: Any) -> str:
    return json.dumps(_jsonable(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _error_id(name: str, params: Mapping[str, Any], code: str) -> str:
    text = f"{name}|{_canonical(params)}|{code}"
    return "r:" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]


def _cacheable(spec: OpSpec, opts: CallOptions) -> bool:
    """Whether the cache may serve and store this call (4.12): storable ops with cache on."""
    return bool(opts.cache and _storable(spec))


def _storable(spec: OpSpec) -> bool:
    """Cacheable ops, never local or stub ops (their digests cannot see closures, notebook cells or redefinitions
    in one file)."""
    return bool(spec.cacheable and spec.origin not in _UNCACHED_ORIGINS)


_KEY_IN_RESULT = re.compile(rb'"key":"([0-9a-f]{64})"')


def _result_id(
    spec: OpSpec, key: str, opts: CallOptions, ws: Workspace | None = None, settings: Settings | None = None
) -> str:
    """Cacheable runs: "r:" + key[:8], lengthened while another key holds that id. Uncached runs: "r:" +
    sha256(key + ":" + run_counter)[:8] from the workspace's run counter (4.12). An id stands for one answer: when
    the stored one was made from something that has changed since, the new run gets an id like an uncached run and
    the earlier result stays."""
    if spec.cacheable and opts.cache:
        if ws is None:
            return "r:" + key[:8]
        for n in range(8, 65, 2):
            rid = "r:" + key[:n]
            stored = _stored_key(ws, rid)
            if stored is None or (stored == key and _repeats(spec, ws, rid, settings)):
                return rid
            if stored == key:
                break
    counter = ws.next_run_counter() if ws is not None else next(_COUNTER)
    while True:
        rid = "r:" + hashlib.sha256(f"{key}:{counter}".encode()).hexdigest()[:8]
        if ws is None or not ws.has_result(rid):
            return rid
        counter = ws.next_run_counter()  # pragma: no cover - a 32-bit collision with an earlier run


def _repeats(spec: OpSpec, ws: Workspace, rid: str, settings: Settings | None) -> bool:
    """Whether running a stored call again can only give the stored answer: nothing it was made from has changed
    (its cache entry was evicted, or a file it produced was deleted). Not when it has changed and is back now: other
    versions of the models lie in between. For a local op it cannot be told before the run (_keep_id)."""
    from cad_for_ai.core.cache import Cache

    if spec.origin in _UNCACHED_ORIGINS:
        return False
    try:
        deps = dict(ws.result(rid).get("deps") or {})
    except (CadError, OSError, TypeError, ValueError):
        return False
    cache = Cache(ws, settings)
    return cache.stale(deps) is None and not cache.outdated(rid)


def _stored_key(ws: Workspace, rid: str) -> str | None:
    """The cache key stored first in results/<fs id>.json, or None when there is no such result (or no key)."""
    path = ws.result_path(rid)
    try:
        with open(path, "rb") as fh:
            head = fh.read(256)
    except OSError:
        return None
    match = _KEY_IN_RESULT.search(head)
    return match.group(1).decode("ascii") if match else None


def _feature(
    spec: OpSpec, explicit: str | None, opts: CallOptions, params: Mapping[str, Any], names: Sequence[str] = ()
) -> str:
    if opts.step_id:
        return opts.step_id
    if explicit:
        return explicit
    short = spec.name.split(".")[-1]
    model = params.get(spec.main_input)
    found = list(names)
    table = getattr(model, "names", None)
    if table is not None and hasattr(table, "names"):
        try:
            found += [str(nm) for nm in table.names()]
        except (NotImplementedError, AttributeError, TypeError, ValueError):
            pass
    # One more than the highest number in use: a count would give a number twice once an earlier feature is gone.
    numbers = [int(m[1]) for nm in found if (m := re.match(rf"{re.escape(short)}(\d+)\.", nm))]
    return f"{short}{1 + max(numbers, default=0)}"


def _defaults(settings: Settings) -> dict[str, Any]:
    merged = dict(getattr(settings, "defaults", {}) or {})
    for layer in pipeline_layers():
        merged.update(layer)
    return merged


def _defaults_digest(names: Sequence[str], defaults: Mapping[str, Any]) -> str:
    """The digest of the dependency "defaults:<names>": the configured defaults of these parameters."""
    from cad_for_ai.core.cache import value_digest

    return value_digest({name: defaults[name] for name in names if name in defaults})


def _deadline(spec: OpSpec, settings: Settings, opts: CallOptions) -> float | None:
    timeout = opts.timeout_s
    if timeout is None:
        timeouts = getattr(settings, "timeouts_s", {}) or {}
        timeout = timeouts.get(spec.cost)
    if timeout is None:
        return None
    return time.monotonic() + float(timeout)


# ---------------------------------------------------------------------------------------------------------------
# step 5: refs -> version hashes


@dataclass
class _Resolved:
    """Step 5's output: params with refs replaced for the key, input hashes, profile digests, pinned handles."""

    key_params: dict[str, Any] = field(default_factory=dict)
    inputs: list[str] = field(default_factory=list)
    profiles: list[str] = field(default_factory=list)
    pinned: dict[str, ModelHandle] = field(default_factory=dict)
    notices: list[dict[str, str]] = field(default_factory=list)  # W_FILE_SHADOWED: about this call, never stored
    own: str | None = None  # the ref in `model` (or `asm`), whose entities the others name
    fronts: dict[str, ModelHandle] = field(default_factory=dict)  # its name alone in front of a face, and its version


def _resolve_refs(spec: OpSpec, params: Mapping[str, Any], ws: Workspace) -> _Resolved:
    """Step 5: resolve model refs to version hashes (no geometry load), files to digests and profiles to their
    digests; E_REF_* / E_PROFILE_* for refs that do not resolve."""
    from cad_for_ai.core.schema import _typed_params

    infos, has_model = _typed_params(spec)
    given = (params.get(name) for name in ("model", "asm")) if has_model else ()
    res = _Resolved(own=next((ref for ref in given if isinstance(ref, str)), None))
    by_name = {p.name: p for p in infos or ()}
    for name, value in params.items():
        p = by_name.get(name)
        if p is None:
            res.key_params[name] = _plain(value, res)
        else:
            res.key_params[name] = _walk(p.node, value, res, ws, has_model)
    for text, handle in res.fronts.items():  # unless the name alone is a model of the call as well: the newest one
        res.pinned.setdefault(text, handle)
    return res


def _plain(value: Any, res: _Resolved) -> Any:
    from cad_for_ai.core.schema import _is_model

    if _is_model(value):
        h = value.version_hash()
        res.inputs.append(h)
        return f"model:{h}"
    if isinstance(value, (list, tuple)):
        return [_plain(v, res) for v in value]
    if isinstance(value, Mapping):
        return {str(k): _plain(v, res) for k, v in value.items()}
    return value


def _walk(node: Any, value: Any, res: _Resolved, ws: Workspace, has_model: bool) -> Any:
    from cad_for_ai.core.schema import _is_model

    if _is_model(value):
        h = value.version_hash()
        res.inputs.append(h)
        return f"model:{h}"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        ref = _ref_for(node, value)
        return value if ref is None else _resolve_value(ref, value, res, ws, has_model)
    kind = node.kind
    if kind == "union":
        member = _member_for(node, value)
        return _walk(member, value, res, ws, has_model) if member is not None else _plain(value, res)
    if isinstance(value, (list, tuple)):
        if kind == "list" and node.args:
            return [_walk(node.args[0], v, res, ws, has_model) for v in value]
        if kind == "tuple" and node.args:
            if node.variadic:
                return [_walk(node.args[0], v, res, ws, has_model) for v in value]
            return [_walk(n, v, res, ws, has_model) for n, v in zip(node.args, value)] + [
                _plain(v, res) for v in value[len(node.args) :]
            ]
        return _plain(value, res)
    if isinstance(value, Mapping):
        if kind == "dict" and node.args:
            return {str(k): _walk(node.args[0], v, res, ws, has_model) for k, v in value.items()}
        if kind == "object":
            nodes = {name: sub for name, sub, _, _ in node.fields}
            return {
                str(k): (_walk(nodes[k], v, res, ws, has_model) if k in nodes else _plain(v, res))
                for k, v in value.items()
            }
        return _plain(value, res)
    if dataclasses.is_dataclass(value) and not isinstance(value, type) and kind == "object":
        nodes = {name: sub for name, sub, _, _ in node.fields}
        return {
            f.name: (_walk(nodes[f.name], getattr(value, f.name), res, ws, has_model) if f.name in nodes else None)
            for f in dataclasses.fields(value)
        }
    return _jsonable(value)


def _member_for(node: Any, value: Any) -> Any:
    """The union member a container value was coerced through (lists, tuples, dicts, objects)."""
    for m in node.args:
        if isinstance(value, (list, tuple)) and m.kind in ("list", "tuple"):
            return m
        if isinstance(value, Mapping) and m.kind in ("dict", "object"):
            return m
        if dataclasses.is_dataclass(value) and m.kind == "object":
            return m
    return None


def _ref_for(node: Any, value: str) -> Any:
    """The Ref a string value was coerced as, or None (literal, enum and direction members match first)."""
    from cad_for_ai.core.schema import _merged_ref
    from cad_for_ai.core.types import DIR_TOKENS

    if node.kind == "str":
        return node.ref
    if node.kind != "union":
        return None
    for m in node.args:
        if m.kind == "literal" and value in m.values:
            return None
        if m.kind == "enum" and value in [getattr(e, "value", e) for e in m.values]:
            return None
        if m.kind == "dir3" and value in DIR_TOKENS:
            return None
    refs = [m.ref for m in node.args if m.kind == "str" and m.ref is not None]
    return _merged_ref(refs) if refs else None


_PROFILE_RE = re.compile(r"^[a-z][a-z0-9_]*:[A-Za-z0-9_][A-Za-z0-9_.\-]*$")


def _resolve_value(ref: Any, value: str, res: _Resolved, ws: Workspace, has_model: bool) -> str:
    from cad_for_ai.core.refs import split_model

    kinds = set(ref.kinds)
    if ref.entity:
        model_text, rest, _ = split_model(value)
        if model_text is None:
            if has_model or not _names_a_model(value, ref.kinds):
                return value
            return _model_key(value, res, ws)
        if not has_model or "@" in model_text:
            return f"{_model_key(model_text, res, ws)}::{rest}"
        if res.own is not None and res.own not in res.pinned:
            _model_key(res.own, res, ws)
        own = res.pinned.get(res.own or "")
        if own is not None and own.name == model_text:
            # "lid::lid.top" beside model=lid@v1 is a face of v1, whatever the newest version is (Ctx.entities)
            res.fronts[model_text] = own
            return f"{_model_key(str(own), res, ws)}::{rest}"
        return f"~{_model_key(model_text, res, ws)}::{rest}"  # it can also be an older one that was passed in memory
    if kinds <= {"profile"}:
        return _profile_key(value, res)
    if kinds <= {"result"}:
        return value
    if kinds <= {"file"}:
        return _file_key(value, res, ws)
    if kinds <= {"outfile"}:
        return value
    if "profile" in kinds and _PROFILE_RE.match(value) and not value.startswith(("fixture:", "r:", "file:")):
        return _profile_key(value, res)
    return _model_key(value, res, ws)


def _names_a_model(value: str, kinds: Sequence[str]) -> bool:
    """True when an entity value without "::" on an op without a `model` parameter is a whole model (4.9 bare-word
    rule); a PlaneSpec value ("xy", "plane:z=5") or a model-free construct is a selector, never a model."""
    from cad_for_ai.core.refs import parse_entity_value

    try:
        return parse_entity_value(value, has_model=False, kinds=kinds).model is not None
    except CadError:
        return False


def _model_key(text: str, res: _Resolved, ws: Workspace) -> str:
    from cad_for_ai.core.refs import parse_model_ref
    from cad_for_ai.core.workspace import fixture_ref

    parsed = parse_model_ref(text)
    if parsed.kind == "fixture":  # a fixture is an input whose definition is code: its module's digest keys it (G1)
        _record_fixture(parsed.value)
        return f"{fixture_ref(parsed.value, parsed.params or {})}#{_fixture_digest(parsed.value)}"
    if parsed.kind == "step":
        return text
    try:
        handle = ws.resolve(text)
    except CadError as err:
        if err.code != "E_REF_NOT_FOUND":
            raise
        return text  # not there (yet): the text keys the call; ctx.load raises E_REF_NOT_FOUND if the op reads it
    res.pinned[text] = handle
    res.inputs.append(handle.hash)
    if parsed.kind == "file" and (note := ws.file_warning(parsed.value)):
        res.notices.append(note)
    if parsed.kind == "file":  # what a file reads as depends on its path too (name, format, sidecar): fix-io/C1
        return f"model:{ws.rel(handle.path)}:{handle.hash}"
    # The name belongs to the question: what a call makes of a model is saved under it, and the stored answer names
    # it. The version does not: a name that holds the same content again gives the same answer.
    return f"model:{handle.name}:{handle.hash}" if handle.name is not None else f"model:{handle.hash}"


def _record_fixture(name: str) -> None:
    """Record the code of a plugin's fixture as a dependency of the running op (4.12). The package's own fixtures
    change with the package version, which every key holds."""
    from cad_for_ai.core import reads

    if reads.recorder() is None:
        return
    try:
        from cad_for_ai.kernel.fixtures import _spec

        if _spec(name).module.split(".")[0] == "cad_for_ai":
            return
    except CadError:
        reads.record(f"fixture:{name}", reads.ABSENT)
        return
    reads.record(f"fixture:{name}", _fixture_digest(name))


def _fixture_digest(name: str) -> str:
    """The code digest of the module that registers fixture `name` (with the first-party modules it imports, as an
    op's), so editing a fixture's geometry code turns a cached result into a miss (core issue impl-gcode/G1); "" for
    an unknown fixture (ctx.load reports it)."""
    try:
        from cad_for_ai.kernel.fixtures import _spec

        module = _spec(name).module
    except Exception:  # noqa: BLE001 - an unknown fixture keys by its ref; loading it raises the error
        return ""
    from cad_for_ai.core.op import code_digest

    origin = "builtin" if module == "cad_for_ai" or module.startswith("cad_for_ai.") else "file:"
    return code_digest(module, origin)[:16]


def _file_key(text: str, res: _Resolved, ws: Workspace) -> str:
    """A FileIn value keys the call by its path and its content (4.12): two files with the same bytes can still read
    differently (the model name is the file's stem, the format comes from the extension, a sidecar sits next to
    one of them), so they never share a cache entry (core issue fix-io/C1)."""
    from cad_for_ai.core.cache import file_digest

    path = ws.file_path(text)
    if not path.is_file():
        return text
    if note := ws.file_warning(text):
        res.notices.append(note)
    digest = file_digest(path)
    res.inputs.append(digest)
    return f"file:{ws.rel(path)}:{digest}"


def _profile_key(text: str, res: _Resolved) -> str:
    from cad_for_ai.core.profiles import load_profile

    try:
        res.profiles.append(load_profile(text).digest)
    except CadError as err:
        if err.code not in ("E_PROFILE_NOT_FOUND", "E_PROFILE_INVALID"):
            raise
        res.profiles.append(f"unresolved:{text}")  # ctx.profile raises the error if the op reads it
    return text


_TOOL_VERSIONS: dict[tuple[str, str, int], str] = {}


def _tool_extra(spec: OpSpec, settings: Settings) -> dict[str, str]:
    """extra of the cache key: for each tool: requirement, the program's version and the tool's config."""
    out: dict[str, str] = {}
    for req in spec.requires:
        if not req.startswith("tool:"):
            continue
        name = req[5:]
        conf = json.dumps(dict((getattr(settings, "tools", {}) or {}).get(name, {})), sort_keys=True, default=str)
        version = _tool_version(name, settings)
        out[f"tool:{name}"] = f"{version}|{hashlib.sha256(conf.encode('utf-8')).hexdigest()[:16]}"
    return out


def _program_digest(name: str, settings: Settings) -> str:
    """The digest of the dependency "tool:<name>": which file the adapter runs now (path, size, mtime_ns) and its
    configuration; ABSENT when there is none. Nothing is started, unlike for the version in the key."""
    from cad_for_ai.core.cache import value_digest
    from cad_for_ai.core.reads import ABSENT, UNSURE
    from cad_for_ai.core.registry import active

    adapter = active().extension("tool", name)
    exe = adapter().find(settings) if adapter is not None else None
    if exe is None:
        return ABSENT
    try:
        st = Path(exe).stat()
    except OSError:
        return UNSURE
    conf = dict((getattr(settings, "tools", {}) or {}).get(name, {}))
    return value_digest([str(exe), st.st_size, st.st_mtime_ns, conf])


def _tool_version(name: str, settings: Settings) -> str:
    """The program version of tool adapter `name` (memoised by executable and mtime). When the probe finds no
    version, the executable's size and mtime_ns stand in for it ("unknown:<size>:<mtime_ns>"), so replacing the
    program still changes the key; "unknown" only when no executable is found."""
    exe: Path | None = None
    try:
        from cad_for_ai.core.registry import active

        adapter = active().extension("tool", name)
        found = adapter().find(settings) if adapter is not None else None
        if found is None:
            return "unknown"
        exe = Path(found)
        memo = (str(exe), name, exe.stat().st_mtime_ns)
        version = _TOOL_VERSIONS.get(memo) or str(adapter().cached_version(exe))
        _TOOL_VERSIONS[memo] = version
    except Exception:  # noqa: BLE001 - a failed probe still keys the call (by the executable and the tool config)
        version = "unknown"
    if version and version != "unknown":
        return version
    try:
        st = exe.stat() if exe is not None else None
    except OSError:
        st = None
    return f"unknown:{st.st_size}:{st.st_mtime_ns}" if st is not None else "unknown"


def _names_of(handle: ModelHandle | None, ws: Workspace) -> list[str]:
    """Face names of a stored model from its meta record (no geometry load), for feature numbering (4.5)."""
    if handle is None or handle.name is None:
        return []
    from cad_for_ai.core.workspace import read_json

    stem = handle.path
    record = read_json(stem.with_name(stem.name + ".meta.json"), {}) or {}
    faces = ((record.get("names") or {}).get("faces") or {}) if isinstance(record, Mapping) else {}
    return [str(k) for k in faces] if isinstance(faces, Mapping) else []


# ---------------------------------------------------------------------------------------------------------------
# step 6: cache lookup


def _cache_lookup(
    spec: OpSpec, key: str, opts: CallOptions, ws: Workspace, settings: Settings | None = None
) -> tuple[dict[str, Any], Hit] | None:
    """Step 6: a verified hit's stored full envelope and the hit, or None (`settings`: the call's, against which the
    settings and defaults an answer was made from are compared)."""
    from cad_for_ai.core.cache import Cache
    from cad_for_ai.core.reads import recording

    if not _cacheable(spec, opts):
        return None
    try:
        with recording(None):  # looking whether an answer still holds is no read of a running op
            hit = Cache(ws, settings).get(key)
    except Exception:  # noqa: BLE001 - an unreadable cache is a miss, never a failed call
        return None
    if hit is None:
        return None
    try:
        full = dict(ws.result(hit.rid))
    except CadError:
        return None
    if full.get("key") not in (None, key) or not full.get("ok"):
        return None
    return full, hit


def _stored_answer(
    spec: OpSpec, keyed: _Keyed, opts: CallOptions, ws: Workspace, settings: Settings
) -> tuple[dict[str, Any], Hit] | None:
    """The stored answer of a call. Inside a check the one of the user's own call serves as well. There the calls after
    this one look for what the stored run has saved and written on its way, so that must be known and still exist, a file
    at the place that the running case has for its name. (A call that is to write files itself has the case in its key.)"""
    for key in (keyed.key, keyed.outside):
        found = _cache_lookup(spec, key, opts, ws, settings) if key is not None else None
        if found is None:
            continue
        if ws.private is None:
            return found
        full, hit = found
        names, writes = _names_left(spec, full), any(_files_to_write(spec, keyed.typed))
        if names is not None and all(
            ws.private.get(name, left if writes else None) == left and check_files.renew(ws, left)
            if name.startswith("file:")
            else ws.has_object(left)
            for name, left in names.items()
        ):
            said = [
                w for w in full.get("warn") or () if w.get("code") != "W_VERSION_RACE"
            ]  # about a save of the user's
            return {**full, "warn": said}, hit
    return None


def _names_left(spec: OpSpec, full: Mapping[str, Any]) -> dict[str, str] | None:
    """Which content a stored call has left under model names besides its results, and where the files are that it has
    written inside a check (None: the answer does not say)."""
    names = full.get("names")
    return {} if names is None and _only_reads(spec) else names


def take_names(ws: Workspace, names: Mapping[str, str] | None) -> None:
    """Go on from what a call has left under a name (`_names_left`), also when it is answered from the store or ran in
    another process: the check around it finds it, and the answer of the op that made the call lists it."""
    from cad_for_ai.core import reads

    private = ws.private
    ws.forget_copies(names or ())
    if private is None or names is None:
        reads.record_names(names)
        return
    for name, digest in names.items():
        private[name] = digest
        reads.record_saved(name, digest, ws.root)


def _go_on_here(ws: Workspace, full: Mapping[str, Any], names: Mapping[str, str] | None) -> None:
    """The same for a call that ran in another process, with the models that it answers with."""
    made = full.get("models") or {}
    ws.forget_copies([str(ref).partition("@")[0] for ref in made.values()])
    if ws.private is None:
        take_names(ws, None if made else names)
    else:  # that process kept the names to itself as well, and the calls after this one look for them here
        take_names(ws, names)
        for ref in made.values():
            ws.renew_name(ref, result=str(full.get("id")))


def _needs_past(spec: OpSpec, params: Mapping[str, Any], ctx: Ctx) -> bool:
    """Whether the caller of this nested call needs a run of it, not the stored answer: the op makes a model, and one of
    its inputs has tags or intents, or was made from a model with some by a kernel step, which drops them. They stay on
    their faces because every step notes which face became which (kernel.trace). A stored model comes without these
    notes, and the numbers in its names can mean other faces. A toolpath, or a drawing of a solid, takes no tags."""
    if ctx.depth == 0 or spec.produces in (None, "toolpath"):
        return False
    from cad_for_ai.kernel.trace import from_tagged

    models = _model_inputs(params, ctx)
    for _, ref in _model_refs(spec, params):
        with contextlib.suppress(CadError, NotImplementedError):  # the run itself says what is wrong with it
            models.append(ctx._load_ref(ref))
    drawn = ("sketch", "flat")
    return any(from_tagged(m) for m in models if m.kind in drawn or spec.produces not in drawn)


def _renew_names(full: dict[str, Any], ws: Workspace, hit: Hit, ctx: Ctx) -> dict[str, Any]:
    """A cache hit names its produced models as a fresh run would (save_as, default names; core issue PIPE-2): each
    "name@vN" whose name has moved to another object since gets a new version holding vN's object
    (Workspace.renew_name), and the served envelope names that version. Whether changes of others are missing in it
    (W_VERSION_RACE) is worked out for this call too (ctx), and not at all for a nested one, as in a fresh run. The
    stored result is left as it is."""
    models = full.get("models") or {}
    if not isinstance(models, Mapping) or not models:
        return full
    renewed = {}
    targets = [ref.split("@v")[0] for ref in models.values() if isinstance(ref, str) and "@v" in ref]
    with ws.saving_names(targets):
        for role, ref in models.items():
            looked = role == "out" and ctx.depth == 0 and isinstance(ref, str)
            parent, seen = _goes_on_from(ctx, ref.split("@v")[0]) if looked else (None, None)
            try:
                renewed[role] = (
                    ws.renew_name(
                        ref,
                        result=hit.rid,
                        expected_hash=hit.outputs.get(f"version:{ref}"),
                        parent=parent,
                        seen=seen,
                        ctx=ctx,
                    )
                    if isinstance(ref, str)
                    else ref
                )
            except (CadError, OSError) as exc:
                # Abort a group before its history can commit with missing roles.
                # Never report a reserved name or a conflicting version as valid.
                if len(targets) > 1 or (
                    isinstance(exc, CadError) and exc.code in {"E_PARAM_CONFLICT", "E_MODEL_LOAD", "E_WS_GONE"}
                ):
                    raise
                renewed[role] = ref
    stored = list(full.get("warn") or ())
    moved = [_jsonable(w) for w in ctx.warnings if w.get("code") == "W_VERSION_RACE"]
    warn = [*(w for w in stored if w.get("code") != "W_VERSION_RACE"), *moved]
    if renewed == dict(models) and warn == stored:
        return full
    out = {**full, "models": renewed, "warn": warn}
    if warn != stored:
        out["summary"] = _marked(str(full.get("summary") or ""), "W_VERSION_RACE", wanted=bool(moved))
    return out


def _marked(summary: str, code: str, *, wanted: bool = True) -> str:
    """The summary with the marker of a trust-critical warning in brackets at its end ("... (version moved)"), or,
    unless it is `wanted`, without this marker."""
    from cad_for_ai.core.errors import code_info
    from cad_for_ai.core.render import SUMMARY_MAX_CHARS, shortened

    marker = getattr(code_info(code), "marker", None)
    if not marker:
        return summary
    body, _, last = f" {summary}".rpartition(" (")
    listed = last[:-1].split(", ") if last.endswith(")") else []  # _summary puts several markers into one bracket
    if not wanted:
        rest = ", ".join(m for m in listed if m != marker)
        return summary if marker not in listed else (f"{body} ({rest})" if rest else body).strip()
    if marker in listed or f"({marker})" in summary:
        return summary
    return f"{shortened(summary, SUMMARY_MAX_CHARS - len(marker) - 3)} ({marker})".strip()


def _cached_full(
    full: dict[str, Any], hit: Hit | None, converted: Sequence[str], ms: int | None = None
) -> dict[str, Any]:
    """The stored envelope served for a hit: meta.cached = true, this call's conversions and its own time (meta.ms
    at detail=full is the hit's time, not the original run's), and W_CACHED_NONDETERMINISTIC (with its summary
    marker) when the entry came from nondeterministic work."""
    out = dict(full)
    meta = dict(out.get("meta") or {})
    meta["cached"] = True
    meta["converted"] = [*converted, *(full.get("converted_by_op") or ())]
    if ms is not None:
        meta["ms"] = int(ms)
    out["meta"] = meta
    if hit is not None and not hit.deterministic:
        warns = [dict(w) for w in out.get("warn") or ()]
        if not any(w.get("code") == "W_CACHED_NONDETERMINISTIC" for w in warns):
            warns.append(
                {
                    "code": "W_CACHED_NONDETERMINISTIC",
                    "msg": "this result came from the cache, and the op is nondeterministic: pass cache=false "
                    "(--no-cache) for a fresh run",
                }
            )
            out["warn"] = warns
            out["summary"] = _marked(str(out.get("summary") or ""), "W_CACHED_NONDETERMINISTIC")
    return out


class _StoredModels(dict):  # type: ignore[type-arg]
    """Result.models of a stored result (a cache hit, a pool worker's or a job's result): its "name@vN" refs load,
    on first access through [] or get(), from the workspace the call ran in (then the Model replaces the ref), so
    Envelope.model() and r:ID refs never read a same-named model of another workspace. Iteration, items() and
    dict(...) give the values as they are (refs until loaded)."""

    def __init__(self, models: Any = (), root: Path | None = None) -> None:
        super().__init__(models)
        self.root = root  # a path, so copies and pickles of a Result stay plain

    def __getitem__(self, role: str) -> Any:
        value = super().__getitem__(role)
        if isinstance(value, str) and self.root is not None:
            from cad_for_ai.core.workspace import Workspace

            value = Workspace.find(explicit=self.root).load(value)
            super().__setitem__(role, value)
        return value

    def get(self, role: str, default: Any = None) -> Any:  # type: ignore[override]
        if role not in self:
            return default
        return self[role]


def _bind_models(result: Result | None, workspace: Workspace | str | os.PathLike[str] | None) -> None:
    """Make the model refs of `result` load from `workspace` (the call's) on access (_StoredModels)."""
    if result is None or workspace is None or isinstance(result.models, _StoredModels):
        return
    if any(isinstance(m, str) for m in result.models.values()):
        root = workspace if isinstance(workspace, (str, os.PathLike)) else workspace.root  # a Path has .root too
        result.models = _StoredModels(result.models, Path(os.fspath(root)))


def _result_from_full(full: Mapping[str, Any], ws: Workspace | None = None, *, load_models: bool = False) -> Result:
    """The full-precision Result of a stored envelope (Result.raw is never stored); models as refs, or loaded."""
    from cad_for_ai.core.result import Check, Finding, Result

    def fields_of(d: Mapping[str, Any], names: Any) -> dict[str, Any]:
        return {k: (tuple(v) if isinstance(v, list) else v) for k, v in d.items() if k in names}

    check_fields = {f.name for f in dataclasses.fields(Check)}
    finding_fields = {f.name for f in dataclasses.fields(Finding)}
    models: dict[str, Any] = dict(full.get("models") or {})
    if load_models and ws is not None:
        models = {role: ws.load(ref) for role, ref in models.items() if isinstance(ref, str)}
    return Result(
        data=dict(full.get("data") or {}),
        checks=[Check(**fields_of(c, check_fields)) for c in full.get("checks") or () if isinstance(c, Mapping)],
        findings=[
            Finding(**fields_of(f, finding_fields)) for f in full.get("findings") or () if isinstance(f, Mapping)
        ],
        verdict=full.get("verdict"),
        models=models,
        files=dict(full.get("files") or {}),
        method=full.get("method"),
        accuracy=dict(full.get("accuracy") or {}),
        summary=full.get("summary"),
    )


# ---------------------------------------------------------------------------------------------------------------
# step 7: dispatch


def _in_runner_task() -> bool:
    """True inside a pool worker's or job runner's task (their calls run in-process)."""
    try:
        from cad_for_ai.runner import current_task

        if current_task() is not None:
            return True
    except ImportError:
        pass
    main = sys.modules.get("__main__")
    spec = getattr(main, "__spec__", None)
    return getattr(spec, "name", None) == "cad_for_ai.runner.worker"


def _worker_can_reproduce(spec: OpSpec) -> bool:
    """A worker resolves the op by name in its own process: ops defined in scripts, notebooks or test functions
    (origin local), stubs, temporary registry overrides and testing.profile / testing.table overlays exist only
    here, so such calls stay in-process."""
    if spec.origin in _UNCACHED_ORIGINS:
        return False
    from cad_for_ai.core import ctx as ctx_module
    from cad_for_ai.core.registry import active

    with ctx_module._OVERLAY_LOCK:
        if ctx_module._PROFILES or ctx_module._TABLES:
            return False
    return not getattr(active(), "_overrides", None)


def _task_hooks() -> Any:
    """The progress callback and cancel event of the runner task running in this context (a pool worker's or job
    runner's), else None."""
    try:
        from cad_for_ai.runner import current_task
    except ImportError:
        return None
    return current_task()


def _wants_pool(spec: OpSpec, opts: CallOptions, ctx: Ctx, raw: Mapping[str, Any]) -> bool:
    if not (opts.parallel or spec.cost == "heavy") or _IN_PROCESS.get():
        return False
    if spec.runs_in == "main" or ctx.depth > 0 or _in_runner_task() or not _worker_can_reproduce(spec):
        return False
    from cad_for_ai.core.schema import _is_model

    def has_model(value: Any) -> bool:
        if _is_model(value):
            return True
        if isinstance(value, Mapping):
            return any(has_model(v) for v in value.values())
        if isinstance(value, (list, tuple)):
            return any(has_model(v) for v in value)
        return False

    return not has_model(raw)


@dataclass
class _Pooled:
    """Step 7 ran in a pool worker: the worker's envelope (it stored the result and wrote the cache itself)."""

    envelope: Envelope


def _dispatch(spec: OpSpec, params: dict[str, Any], ctx: Ctx, opts: CallOptions, raw: Mapping[str, Any]) -> Any:
    """Step 7: run in-process, or in a pool worker (opts.parallel / cost "heavy"; never for runs_in="main" ops,
    nested calls, runner tasks or in-memory model params). Until the runner's pool exists the call runs
    in-process."""
    if _wants_pool(spec, opts, ctx, raw):
        try:
            from cad_for_ai.runner.pool import get_pool

            pool = get_pool()
        except NotImplementedError:
            pool = None
        if pool is not None:
            pinned_name = f"{spec.name}@{spec.version.split('.')[0]}"
            return _Pooled(_run_in_pool(pool, pinned_name, raw, ctx, opts))
    return _run_in_process(spec, params, ctx)


def _worker_opts(opts: CallOptions, ws: Workspace) -> CallOptions:
    """The options a pool task runs with: no dispatch options, the call's workspace, and no hooks (the pool gets the
    progress callback as on_progress and the cancellation through Pool.cancel)."""
    return dataclasses.replace(
        opts, parallel=False, job=False, since=None, workspace=ws.root, progress_hook=None, cancel_event=None
    )


def _run_in_pool(pool: Any, name: str, raw: Mapping[str, Any], ctx: Ctx, opts: CallOptions) -> Envelope:
    """Submit one call to the pool and wait for its envelope; a cancellation of this call cancels the task."""
    fut = pool.submit(name, dict(raw), _worker_opts(opts, ctx.workspace), on_progress=ctx.on_progress)
    return _wait(pool, fut, ctx)


def _wait(pool: Any, fut: Future[Envelope], ctx: Ctx) -> Envelope:
    from concurrent.futures import TimeoutError as FutureTimeout

    cancelled = False
    while True:
        try:
            return fut.result(timeout=0.1)
        except FutureTimeout:
            if ctx.cancel_event.is_set() and not cancelled:
                cancelled = True
                pool.cancel(fut)


def _submit(ctx: Ctx, name: str, params: Mapping[str, Any]) -> Future[Envelope]:
    """ctx.submit: queue a call on the process pool in the caller's workspace (runs_in="main" ops). Submissions
    still pending when the caller's call ends (it returned, failed or timed out) are cancelled (Ctx.cleanup). When the
    op reads the answer, its next calls find what the call has made and written (as in _run_resolved)."""
    from cad_for_ai.core import reads, workspace
    from cad_for_ai.runner.pool import get_pool

    parent_opts = ctx.opts if isinstance(ctx.opts, CallOptions) else CallOptions()
    opts = CallOptions(cache=parent_opts.cache, timeout_s=ctx.remaining_s(), workspace=ctx.workspace.root)
    pool = get_pool()
    with inside(ctx.around), _inner_call(ctx, name, params):
        fut: Future[Envelope] = pool.submit(name, dict(params), opts, on_progress=ctx.on_progress)
    ctx._submitted.append((pool, fut))
    ctx.once(f"{name} runs in a worker")
    answer, unread = fut.result, [fut]

    def result(timeout: float | None = None) -> Envelope:
        env = answer(timeout)
        if unread:
            unread.clear()
            names = workspace.with_names(ctx.private, ctx.copies)
            with workspace.using(ctx.workspace), names, reads.recording(ctx.deps):
                go_on_from(env)
        return env

    fut.result = result  # type: ignore[method-assign]
    return fut


@contextlib.contextmanager
def _slot(spec: OpSpec, ctx: Ctx) -> Iterator[None]:
    """Heavy (and threads="all") in-process calls hold CPU slots while they run (runner.lease, 5.3); a call inside a
    held block (a worker's task, a heavy caller) reuses its slots. runs_in="main" ops hold none: they orchestrate
    pool work, and each pool task leases its own slot (a held one would make the tasks wait for their caller, on a
    one-slot machine until they time out); their nested heavy ctx.call work leases a slot of its own."""
    if spec.runs_in == "main" or not (spec.cost == "heavy" or spec.threads == "all"):
        yield
        return
    try:
        from cad_for_ai.runner import lease

        n = len(lease.CpuLease().slots) if spec.threads == "all" else 1
        holder = lease.hold(n, ctx.remaining_s())
        cpus = holder.__enter__()
    except (NotImplementedError, ImportError, AttributeError, OSError, ValueError):
        yield
        return
    ctx.cpus = tuple(cpus) or ctx.cpus
    try:
        yield
    finally:
        holder.__exit__(None, None, None)


def _run_in_process(spec: OpSpec, params: dict[str, Any], ctx: Ctx) -> Any:
    from cad_for_ai.core import reads, workspace
    from cad_for_ai.core.schema import analyze

    target = getattr(spec.func, "__cadforai_typed__", spec.func)
    takes_ctx = analyze(target).takes_ctx if target is not None else True
    if target is not spec.func:
        takes_ctx = True  # stubs (testing.stub_op) always take ctx
    guards = sys.modules.get("cad_for_ai.kernel.guards")
    collect = getattr(guards, "collect_warnings", None) if guards is not None else None
    ws = ctx._workspace
    with contextlib.ExitStack() as stack:
        stack.enter_context(_slot(spec, ctx))
        stack.enter_context(reads.recording(ctx.deps))
        if ws is not None:
            stack.enter_context(workspace.using(ws))
        own_steps = spec.produces is not None or (_only_reads(spec) and spec.name not in JUDGES)
        stack.callback(_OP_CODE.reset, _OP_CODE.set(own_steps))
        stack.enter_context(workspace.with_names(ctx.private, ctx.copies))
        stack.callback(_READER.reset, _READER.set(ctx if _only_reads(spec) else None))
        stack.enter_context(inside(ctx.around))
        kernel_warnings = stack.enter_context(collect() if callable(collect) else contextlib.nullcontext([]))
        own = False  # somebody's own code, inside a check
        if ws is not None and ws.private is not None and judged():
            stack.enter_context(check_files.own_code(None))
            own = not spec.origin.startswith(("builtin", "composite:"))
        params, places = _files_apart(spec, params, ctx)
        before = {left: check_files.lying(ctx.workspace, left) for left in places}
        with (
            check_files.long_paths(ctx.workspace, places[0]) if places else contextlib.nullcontext(),
            check_files.own_code(ws) if own else contextlib.nullcontext(),
        ):
            out = spec.func(ctx, **params) if takes_ctx else spec.func(**params)
        if own:
            take_names(ctx.workspace, check_files.made_beside(ctx.workspace))
        for left, files in before.items():  # the calls after it look for what it wrote under the names that were given
            take_names(ctx.workspace, check_files.written(ctx.workspace, left, files))
    for record in kernel_warnings or ():
        ctx.warn(
            str(record.get("code", "")),
            str(record.get("msg", "")),
            **{k: v for k, v in record.items() if k not in ("code", "msg")},
        )
    return out


# ---------------------------------------------------------------------------------------------------------------
# step 8: postconditions


def _normalise_result(spec: OpSpec, out: Any) -> Result:
    from cad_for_ai.core.result import Result

    if isinstance(out, Result):
        return out
    if isinstance(out, Mapping):
        return Result(data=dict(out))
    raise CadError(
        "E_INTERNAL",
        f"{spec.name} returned {type(out).__name__}; ops return a Result or a mapping of metrics",
        "report it: the op must return Result(...) or a dict of its declared metrics",
    )


def _clean_data(data: Mapping[str, Any], ctx: Ctx) -> dict[str, Any]:
    nonfinite: list[str] = []

    def clean(value: Any, path: str) -> Any:
        if isinstance(value, float):
            if not math.isfinite(value):
                nonfinite.append(path)
                return None
            return value
        if isinstance(value, Mapping):
            return {str(k): clean(v, f"{path}.{k}") for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [clean(v, f"{path}[{i}]") for i, v in enumerate(value)]
        mod = type(value).__module__
        if mod == "numpy" or mod.startswith("numpy."):
            return clean(value.tolist(), path)
        if value is None or isinstance(value, (bool, int, str)):
            return value
        return _jsonable(value)

    out = {str(k): clean(v, str(k)) for k, v in data.items()}
    if nonfinite:
        shown = ", ".join(nonfinite[:5]) + (" ..." if len(nonfinite) > 5 else "")
        ctx.warn("W_NONFINITE", f"NaN or infinite values written as null: {shown}")
    return out


def _cluster_findings(findings: list[Any], radius_mm: float = 2.0) -> list[Any]:
    """Merge findings of the same code, severity and ref whose spots lie within radius_mm (union-find). The spot
    with the largest size is the worst and gives the finding its place, value and hint; extent and heights span all.
    Sizes add up, except ratios: there the worst spot's counts."""
    from cad_for_ai.core.errors import size_unit

    if len(findings) < 2 or len(findings) > 2000:
        return findings
    parent = list(range(len(findings)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(findings):
        if a.at is None:
            continue
        for j in range(i + 1, len(findings)):
            b = findings[j]
            if b.at is None or (a.code, a.sev, a.ref) != (b.code, b.sev, b.ref):
                continue
            if math.dist(a.at, b.at) <= radius_mm:
                parent[root(j)] = root(i)
    groups: dict[int, list[Any]] = {}
    for i in range(len(findings)):
        groups.setdefault(root(i), []).append(findings[i])
    out = []
    for members in groups.values():
        if len(members) == 1:
            out.append(members[0])
            continue
        worst = max(members, key=lambda f: f.size if f.size is not None else -math.inf)
        points = []
        for f in members:
            if f.extent is not None:
                points += [f.extent[:3], f.extent[3:]]
            if f.at is not None:
                points.append(tuple(f.at))
        lo = tuple(min(p[k] for p in points) for k in range(3))
        hi = tuple(max(p[k] for p in points) for k in range(3))
        sizes = [f.size for f in members if f.size is not None]
        heights = [z for f in members if f.z_mm is not None for z in f.z_mm]
        total = max if size_unit(worst.code, worst.unit, worst.value) == "ratio" else sum
        out.append(
            dataclasses.replace(
                worst,
                count=sum(f.count for f in members),
                size=total(sizes) if sizes else None,
                extent=(*lo, *hi),
                z_mm=(min(heights), max(heights)) if heights else None,
            )
        )
    return out


def _size_mm(models: Sequence[Any]) -> float | None:
    for model in models:
        bbox = getattr(model, "bbox", None)
        if not callable(bbox):
            continue
        try:
            lo, hi = bbox()
            size = math.dist(lo, hi)
        except (NotImplementedError, AttributeError, TypeError, ValueError, CadError):
            continue
        if size > 0 and math.isfinite(size):
            return float(size)
    return None


def _carry(spec: OpSpec, ctx: Ctx, inputs: list[tuple[str, Any]], model: Any, role: str) -> Any:
    """kernel.carry over a produced model (2.6, D24) from the _named_inputs; skipped until the kernel provides it. What it
    cannot keep is reported by _postconditions, when every result of the call is known."""
    if not inputs:
        return model
    carry_mod = sys.modules.get("cad_for_ai.kernel.carry")
    if carry_mod is None:
        try:
            import importlib

            carry_mod = importlib.import_module("cad_for_ai.kernel.carry")
        except ImportError:
            return model
    lost: list[Any] = []
    try:
        carried = carry_mod.carry([m for _, m in inputs], model, op=spec.name, ctx=ctx, losses=lost)
    except NotImplementedError:
        return model
    # the first input is the part itself; of the others the warning says whose record it was
    ctx.losses[role] = carried, [x._replace(whose=inputs[x.source][0]) if x.source > 0 else x for x in lost]
    return carried


def _named_inputs(params: Mapping[str, Any], ctx: Ctx) -> list[tuple[str, Any]]:
    """(param, model) for every model the op was given or has read, each once: the main input first (OpSpec.main_input),
    which is the part itself, then in the order of the params, whether passed by name or as an object ("a", "b[1]"),
    then what it read beside them ("")."""
    from cad_for_ai.core.refs import split_model
    from cad_for_ai.core.schema import _is_model

    out: list[tuple[str, Any]] = []

    def add(name: str, value: Any) -> None:
        if isinstance(value, str):  # "k", or "k::k.top"
            value = ctx._read.get(value, ctx._read.get(split_model(value)[0] or ""))
        if _is_model(value) and not any(value is m for _, m in out):
            out.append((name, value))

    main = getattr(ctx.spec, "main_input", "model")
    for name, value in sorted(params.items(), key=lambda item: item[0] != main):
        add(name, value)
        for i, item in enumerate(value if isinstance(value, (list, tuple)) else ()):
            add(f"{name}[{i}]", item)
    for model in ctx._loaded:
        add("", model)
    return out


def _model_inputs(params: Mapping[str, Any], ctx: Ctx) -> list[Any]:
    return [model for _, model in _named_inputs(params, ctx)]


def _model_size(result: Result, ctx: Ctx, typed: Mapping[str, Any]) -> float | None:
    """The size of the model a result is about: the one it produced, else an input. Measured once per call."""
    if not ctx._size_mm:
        produced = [m for m in result.models.values() if not isinstance(m, str)]
        ctx._size_mm.append(_size_mm(produced + _model_inputs(typed, ctx)))
    return ctx._size_mm[0]


def _summary(
    spec: OpSpec,
    result: Result,
    verdict: str | None,
    warnings: Sequence[Mapping[str, Any]],
    size_mm: Callable[[], float | None] = lambda: None,
) -> str:
    from cad_for_ai.core.errors import code_info
    from cad_for_ai.core.render import SUMMARY_MAX_CHARS, dumps, round_value, shortened
    from cad_for_ai.core.units import format_number

    def text(key: str, value: Any, unit: str | None = None) -> str:
        metric = spec.returns.get(key)
        exact = metric is not None and metric.exact
        rounded = round_value(key, value, accuracy=result.accuracy, size_mm=size_mm(), unit=unit, exact=exact)
        if isinstance(rounded, float):
            return dumps(rounded) if exact else format_number(rounded)
        if isinstance(rounded, (list, tuple)):
            return "(" + ", ".join(text(key, v, unit) for v in rounded) + ")"
        if isinstance(rounded, dict):
            return "{...}"
        return str(rounded)

    if result.summary:
        body = " ".join(str(result.summary).split())
    else:
        parts: list[str] = []
        order = {"fail": 0, "near": 1, "warn": 2, "pass": 3}
        checks = sorted(result.checks, key=lambda c: order.get(c.status or "pass", 3))
        for c in checks[:3]:
            unit = f" {c.unit}" if c.unit else ""
            piece = f"{c.id} {text(c.id.split('.')[-1], c.value, c.unit or None)}{unit}"
            if c.why and str(c.value).startswith("E_"):  # not a bad part but a check that could not run: say why
                piece += f": {c.why}"
            elif c.status == "near" and c.margin is not None and c.margin < 0:
                piece += f" (near, {text(c.id.split('.')[-1], c.margin, c.unit or None)}{unit})"
            elif c.status in ("fail", "warn") and c.limit is not None:
                limit = text(c.id.split(".")[-1], c.limit, c.unit or None)
                piece += f" {_VIOLATED.get(c.cmp, c.cmp)} {limit}{unit}"
            parts.append(piece)
        if not parts:
            keys = [k for k, m in spec.returns.items() if m.priority == 0 and k in result.data]
            keys += [k for k in result.data if k not in keys]
            for key in keys[:4]:
                value = result.data[key]
                if isinstance(value, (dict, list)) and not _is_vector(value):
                    continue
                parts.append(f"{key} {text(key, value)}")
                if len(parts) == 3:
                    break
        body = ", ".join(parts)
        if verdict:
            body = f"{verdict.upper()} {body}".strip()
    markers: list[str] = []
    for w in warnings:
        if w.get("resolved"):  # Ctx.resolve_warning: the result no longer has the input's problem
            continue
        info = code_info(str(w.get("code", "")))
        if (
            info is not None
            and info.critical
            and info.marker
            and info.marker not in markers
            and f"({info.marker})" not in body
        ):
            markers.append(info.marker)
    tail = f" ({', '.join(markers)})" if markers else ""
    note = shortened(result.note or "", _NOTE_MAX_CHARS)
    if note not in body:  # it is there when the summary is made again with later warnings
        tail = f"; {note}{tail}"
    body = body.encode("ascii", "replace").decode("ascii")
    return (shortened(body, SUMMARY_MAX_CHARS - len(tail)) + tail).strip()


_NOTE_MAX_CHARS = 90  # of Result.note: the numbers before it have the rest of the line


# The relation a violated check shows in a generated summary ("7.85 g > 1.25 g" for a failed "<=").
_VIOLATED = {"<=": ">", "<": ">=", ">=": "<", ">": "<=", "==": "!=", "!=": "=="}


def _is_vector(value: Any) -> bool:
    return isinstance(value, list) and len(value) <= 4 and all(isinstance(v, (int, float)) for v in value)


# ---------------------------------------------------------------------------------------------------------------
# the run


@dataclass
class _Run:
    spec: OpSpec
    result: Result
    ctx: Ctx
    typed: dict[str, Any]
    converted: list[str]
    key: str
    rid: str
    ms: int
    full: dict[str, Any] = field(default_factory=dict)  # set for cache hits and pool runs (stored already)
    hit: Hit | None = None
    pooled: bool = False
    cache_ok: bool = False
    handles: dict[str, ModelHandle] = field(default_factory=dict)  # role -> saved version (step 9)
    model_inputs: dict[str, str] = field(default_factory=dict)  # only model refs may enter workspace notifications


def _run(
    name: str, params: Mapping[str, Any], opts: CallOptions, parent: Ctx | None, *, ws: Workspace | None = None
) -> _Run:
    """Steps 1-8 (raises CadError). The caller saves and stores (step 9) and renders (execute) or unwraps
    (ctx.call)."""
    from cad_for_ai.core import reads, schema, workspace
    from cad_for_ai.core.registry import active

    t0 = time.perf_counter()
    if ws is None:
        ws = parent._workspace if parent is not None and parent._workspace is not None else _call_workspace(opts)
    settings = parent._settings if parent is not None else _settings(opts, ws)
    caller = reads.recorder()  # what the op making this call depends on (None: no op made it)
    if caller is not None and reads.elsewhere(caller, ws.root):
        reads.note(caller, f"once:{name} ran in another workspace", reads.UNSURE)
    spec = None
    token = schema.CURRENCY.set(str(getattr(settings, "currency", "USD") or "USD"))
    try:
        with workspace.using(ws), reads.recording(caller):
            try:
                # 1 resolve the name
                spec = active().get(name)
                _record_op(name, spec)
                return _run_resolved(spec, params, opts, parent, settings, t0, ws, caller)
            except CadError as err:
                if spec is not None:
                    err.spec = spec  # type: ignore[attr-defined]  # the error envelope names op@version
                check_files.note(err)
                if _temporary(err.code):
                    reads.record(f"once:{name} {err.code}", reads.UNSURE)
                raise
            except (Exception, SystemExit) as exc:  # unexpected failures of steps 2-8 also name op@version
                if spec is not None:
                    with contextlib.suppress(Exception):
                        exc._cadforai_spec = spec  # type: ignore[union-attr]
                reads.record(f"once:{name} E_INTERNAL", reads.UNSURE)
                raise
    finally:
        schema.CURRENCY.reset(token)


def _record_op(name: str, spec: OpSpec) -> None:
    """The code of an inner op, and which op config picked for an interface, as dependencies of the calling op."""
    from cad_for_ai.core.reads import record, recorder
    from cad_for_ai.core.registry import active

    if recorder() is None:
        return
    record(f"op:{spec.name}@{spec.version}", str(spec.code_digest))
    asked = name.partition("@")[0]
    if asked != spec.name:
        entry = active().manifest().get(asked)
        if entry is not None and entry.provider is not None:
            record(f"provider:{asked}", entry.provider)


def _temporary(code: str) -> bool:
    """An error that tells about this moment or this installation, not about the question: a missing or broken program
    or package, no time or memory left, a reserved contract, a bug (exit 4 to 7 and 10), or a file or project folder
    that cannot be read now. An answer of an op that went on after such an inner error is not stored: nothing it could
    be compared with tells when it would differ."""
    from cad_for_ai.core.errors import exit_for

    return code in ("E_MODEL_LOAD", "E_WS_GONE") or exit_for(code) in (4, 5, 6, 7, 10)


def _run_resolved(
    spec: OpSpec,
    params: Mapping[str, Any],
    opts: CallOptions,
    parent: Ctx | None,
    settings: Settings,
    t0: float,
    ws: Workspace,
    caller: dict[str, str] | None,
) -> _Run:
    from cad_for_ai.core import reads, workspace
    from cad_for_ai.core.ctx import Ctx

    if spec.stability == "planned":
        raise _not_implemented(spec)
    # 2 static requirements
    for req in spec.requires:
        err = requirement_error(req, spec, op=spec.name)
        if err is not None:
            raise err
    # 3 + 4 defaults, coercion and validation (every problem at once); 5 refs -> hashes and digests; the key
    keyed = _keyed(spec, params, opts, settings, ws, nested=parent is not None)
    typed, converted, resolved, key = keyed.typed, keyed.converted, keyed.resolved, keyed.key
    explicit_feature, save_as = keyed.feature, keyed.save_as
    if _AROUND.get().count(f"{spec.name} {key}") > 1:  # once may be right: a card that is a case leaves the cases out
        raise cycle_error(spec.name)
    cache_ok = _cacheable(spec, opts)
    if not _storable(spec):  # cache=False alone hides nothing from a caller: what the run reads is recorded as well
        reads.record(f"once:{spec.name} is not stored", reads.UNSURE)
    deadline = _deadline(spec, settings, opts)
    if parent is not None and parent.deadline is not None:
        deadline = parent.deadline if deadline is None else min(deadline, parent.deadline)
    model_ref = typed.get(spec.main_input)
    names = _names_of(resolved.pinned.get(model_ref), ws) if isinstance(model_ref, str) else []
    if parent is not None:
        cancel, on_progress = parent.cancel_event, parent.on_progress
    else:  # the caller's hooks (CallOptions), else a pool worker's or job runner's task (runner.task_hooks)
        hooks = _task_hooks()
        cancel = opts.cancel_event if opts.cancel_event is not None else getattr(hooks, "cancel", None)
        on_progress = opts.progress_hook if opts.progress_hook is not None else getattr(hooks, "on_progress", None)
    ctx = Ctx(
        op=spec.name,
        spec=spec,
        feature=_feature(spec, explicit_feature, opts, typed, names),
        save_as=save_as,
        settings=settings,
        workspace=ws,
        cpus=parent.cpus if parent is not None else (),
        deadline=deadline,
        cancel=cancel,
        on_progress=on_progress,
        key=key,
        params=typed,
        opts=opts,
        depth=(parent.depth + 1) if parent is not None else 0,
        pinned=resolved.pinned,
        defaulted=keyed.defaulted,
    )
    ctx.notices = resolved.notices
    ctx.private, ctx.around = workspace.private_names(), (*calls_around(), f"{spec.name} {key}")
    ctx.copies = workspace.copies()
    if spec.origin != "builtin" and _only_reads(spec):
        ctx.copies = ({}, *ctx.copies)
    # Generators request a nested save under their own feature prefix. Only
    # these records may be grouped as steps in the viewer. Keep user-supplied
    # look-alike names visible and preserve the original revision history.
    ctx.intermediate = bool(parent is not None and save_as and save_as.startswith(parent.feature + "_tmp_"))
    ctx.substep = _OP_CODE.get()
    # 6 cache lookup
    found = _stored_answer(spec, keyed, opts, ws, settings) if cache_ok else None
    if found is not None and not _needs_past(spec, typed, ctx):
        full, hit = found
        take_names(ws, _names_left(spec, full))
        full = _renew_names(full, ws, hit, ctx)
        if caller is not None:
            reads.absorb(caller, hit.deps)
        load = parent is not None  # nested callers get Model objects; top-level results load them on access
        result = _result_from_full(full, ws, load_models=load)
        _bind_models(result, ws)
        ms = round((time.perf_counter() - t0) * 1000)
        return _Run(spec, result, ctx, typed, list(converted), key, hit.rid, ms, full, hit, cache_ok=cache_ok)
    # 7 run
    ctx.rid = rid = _result_id(spec, key, opts, ws, settings)
    raw = dict(params)
    try:
        out = _dispatch(spec, typed, ctx, opts, raw)
    except CadError as err:
        err.notices = ctx.notices  # type: ignore[attr-defined]  # which file was read matters most when it fails
        err.msg, err.fix = check_files.as_named((err.msg, err.fix))
        raise
    except KeyboardInterrupt:
        raise
    except BaseException as exc:  # incl. SystemExit: an op, plugin or library calling sys.exit
        from cad_for_ai.core.errors import wrap

        err = wrap(exc, op=spec.name)
        err.msg = check_files.as_named(err.msg)
        if err.code == "E_INTERNAL":
            err.log = _write_log(rid, "".join(traceback.format_exception(exc)), opts, ws)
            err.rid = rid  # type: ignore[attr-defined]  # the error envelope's id names the log (4.8)
        raise err from exc
    finally:
        ctx.cleanup()
        if caller is not None:  # also after an error: the calling op may go on without this answer
            reads.absorb(caller, ctx.deps)
    if isinstance(out, _Pooled):
        env = out.envelope
        if caller is not None:
            read = (env.full or {}).get("deps")  # a failed run does not say what it read
            reads.absorb(caller, read if isinstance(read, Mapping) else {f"once:{spec.name}": reads.UNSURE})
        if not env.ok:
            if env.error is not None:
                raise env.error.to_error()
            raise CadError("E_INTERNAL", f"{spec.name}: the pool returned a failure without an error", "report it")
        full = dict(env.full) if env.full else json.loads(env.to_json("full"))
        _go_on_here(ws, full, _names_left(spec, full))
        result = env.result if env.result is not None else _result_from_full(full)
        _bind_models(result, ws)  # the worker saved the models in this workspace: they load from it on access
        ms = round((time.perf_counter() - t0) * 1000)
        return _Run(spec, result, ctx, typed, list(converted), key, str(full.get("id", rid)), ms, full, pooled=True)
    # 8 postconditions
    result = _normalise_result(spec, out)
    _postconditions(spec, result, ctx, typed)
    if opts.crosscheck and parent is None:
        _crosscheck(spec, result, ctx, typed, settings)
    ms = round((time.perf_counter() - t0) * 1000)
    return _Run(spec, result, ctx, typed, list(converted), key, rid, ms, cache_ok=cache_ok)


@dataclass
class _Keyed:
    """Steps 3-5 and the key of step 6 for one call: typed params, conversion notes, resolved refs, the key."""

    typed: dict[str, Any]
    converted: list[str]
    resolved: _Resolved
    key: str
    feature: str | None
    save_as: str | None
    defaulted: frozenset[str] = frozenset()
    outside: str | None = None  # the key of the same call outside the check around it, when that is another one


def _keyed(
    spec: OpSpec, params: Mapping[str, Any], opts: CallOptions, settings: Settings, ws: Workspace, *, nested: bool
) -> _Keyed:
    """Defaults and coercion (steps 3-4), refs to version hashes and digests (step 5) and the cache key; raises the
    CadError of the first step that fails. execute and cache_status share it, so both compute the same key."""
    from cad_for_ai.core import schema
    from cad_for_ai.core.cache import KEY_SETTINGS, cache_key

    filled: set[str] = set()
    _record_defaults(spec, schema.given(spec, params), settings)  # before one of them can fail
    typed, converted = schema.coerce(spec, params, _defaults(settings), filled=filled)
    explicit_feature = typed.pop("feature", None)
    save_as = typed.pop("save_as", None)
    resolved = _resolve_refs(spec, typed, ws)
    key_params = {
        **resolved.key_params,
        "__feature": explicit_feature,
        "__save_as": save_as,
        "__step": opts.step_id,
    }
    if spec.edits is not None and _OP_CODE.get():  # inside of an op it has another name than for the user (Ctx.derived)
        key_params["__substep"] = True
    asked: dict[str, set[str]] = {}
    for text, handle in resolved.pinned.items():
        if resolved.fronts.get(text) is not handle:  # in front of a face, lid beside model=lid@v1 is no other question
            asked.setdefault(handle.name or text, set()).add(text)
    if any(len(texts) > 1 for texts in asked.values()):
        # part@v1 against part and part against part@v1 are two questions, also while both hold the same content.
        key_params["__refs"] = [ref for _, ref in _model_refs(spec, typed)]
    if filled:
        # An op can distinguish a configured fallback from an identical explicit choice via ctx.defaulted.
        key_params["__defaulted"] = sorted(filled)
    if settings.sources.get("settings.allow_scripts") == "restricted":
        key_params["__restricted"] = True  # never reuse plugin or tool outputs across a trust boundary
    if not settings.allow_scripts and "E_SCRIPTS_DISABLED" in spec.errors:
        key_params["__scripts_disabled"] = True
    if opts.crosscheck and not nested:
        key_params["__crosscheck"] = True  # the second kernel's verdict is part of the result
    parts = {
        "inputs": resolved.inputs,
        "profiles": resolved.profiles,
        "settings": {k: getattr(settings, k, None) for k in KEY_SETTINGS},
        "extra": _tool_extra(spec, settings),
    }
    key, outside = cache_key(spec, key_params, **parts), None
    if ws.private is not None and judged() and any(_files_to_write(spec, typed)):
        # Its answer names files that the running case has for itself (_files_apart).
        key = cache_key(spec, {**key_params, "__apart": _case()}, **parts)
    elif ws.private is not None and (spec.origin != "builtin" or not _only_reads(spec)):
        # Inside a check nothing is left in the project: that is no answer for a call that is to save or write something,
        # as somebody's own op can do in the calls it makes (_left_alone).
        key, outside = cache_key(spec, {**key_params, "__private": True}, **parts), key
    return _Keyed(typed, list(converted), resolved, key, explicit_feature, save_as, frozenset(filled), outside)


def _record_defaults(spec: OpSpec, params: Mapping[str, Any], settings: Settings) -> None:
    """The configured defaults of the parameters an inner call leaves open, set or not, as a dependency of the
    calling op (its own key holds those of its own parameters only)."""
    from cad_for_ai.core import reads
    from cad_for_ai.core.schema import _typed_params

    if reads.recorder() is None:
        return
    left_open = sorted(p.name for p in _typed_params(spec)[0] or () if p.name not in params)
    if left_open:
        reads.record("defaults:" + ",".join(left_open), _defaults_digest(left_open, _defaults(settings)))


def cache_status(
    name: str, params: Mapping[str, Any], opts: CallOptions = CallOptions()
) -> tuple[bool | None, dict[str, Any] | None]:
    """Whether a call would be served from the cache, without running it (dry runs, 5.2 step 2): (True, the stored
    full envelope) for a valid hit (dependencies and outputs re-validated as a hit is), (False, None) for a miss,
    (None, None) when it cannot be told (the op is not cacheable, cache=False, or a step before the lookup fails:
    an unknown op, a missing requirement, a parameter or reference problem). The key is execute's (same steps,
    same layers of defaults, opts.workspace, opts.step_id); nothing is run, saved, stored or recorded."""
    from cad_for_ai.core import reads, schema, workspace
    from cad_for_ai.core.registry import active

    try:
        _check_options(opts)
        ws = _call_workspace(opts)
        settings = _settings(opts, ws)
        token = schema.CURRENCY.set(str(getattr(settings, "currency", "USD") or "USD"))
        try:
            with workspace.using(ws), reads.recording(None):
                spec = active().get(name)
                if spec.stability == "planned" or not _cacheable(spec, opts):
                    return None, None
                for req in spec.requires:
                    if requirement_error(req, spec, op=spec.name) is not None:
                        return None, None
                keyed = _keyed(spec, params, opts, settings, ws, nested=False)
                found = _stored_answer(spec, keyed, opts, ws, settings)
        finally:
            schema.CURRENCY.reset(token)
    except CadError:
        return None, None
    if found is None:
        return False, None
    return True, dict(found[0])


def _model_kinds(spec: OpSpec) -> set[str]:
    prop = (spec.params_schema.get("properties") or {}).get("model") or {}
    members = prop.get("anyOf") if isinstance(prop, Mapping) and "anyOf" in prop else [prop]
    kinds: set[str] = set(spec.accepts)
    for m in members or ():
        ref = m.get("x-ref") if isinstance(m, Mapping) else None
        if isinstance(ref, Mapping) and not ref.get("entity"):
            kinds |= set(ref.get("kinds") or ())
    return kinds


def _band(unit: str | None, value: float, accuracy: Mapping[str, Any]) -> float:
    """The accuracy band a result declares for a metric: abs_<unit>, else rel x |value|, else 0 (unknown)."""
    if unit:
        found = accuracy.get(f"abs_{unit}")
        if isinstance(found, (int, float)) and not isinstance(found, bool):
            return abs(float(found))
    rel = accuracy.get("rel")
    if isinstance(rel, (int, float)) and not isinstance(rel, bool):
        return abs(float(rel)) * abs(value)
    return 0.0


def _crosscheck(spec: OpSpec, result: Result, ctx: Ctx, typed: Mapping[str, Any], settings: Settings) -> None:
    """crosscheck=true (2.5 rule 5): when the op takes both kernels and its `model` is a B-rep, run it again on the
    tessellation (chord tolerance max(tess_tol_mm, 1e-5 x diagonal)) and warn W_CROSSCHECK_MISMATCH for every number
    metric whose two values differ by more than the sum of the two runs' declared accuracy bands (mm metrics: at
    least the chord tolerance). Metrics without a declared band are not compared."""
    model_ref = typed.get("model")
    if model_ref is None or not {"brep", "mesh"} <= _model_kinds(spec):
        return
    brep = ctx.load(model_ref)
    if getattr(brep, "kind", None) != "brep":
        return
    from cad_for_ai.core.reads import recording
    from cad_for_ai.core.units import suffix_of
    from cad_for_ai.kernel import convert

    tol = convert.chord_tolerance(brep, float(settings.tess_tol_mm))
    mesh = convert.to_mesh(
        brep, tol_mm=float(settings.tess_tol_mm), angle_deg=float(settings.tess_angle_deg), max_tris=settings.max_tris
    )
    grouped = {name for group in spec.exclusive for name in group}
    params = {k: v for k, v in typed.items() if not (v is None and k in grouped)}
    params["model"] = mesh
    opts = CallOptions(cache=False, workspace=ctx.workspace.root if ctx._workspace is not None else None)

    def size() -> float | None:
        return _model_size(result, ctx, typed)

    try:
        with recording(ctx.deps):
            other = _run(f"{spec.name}@{spec.version.split('.')[0]}", params, opts, ctx).result
    except CadError as err:
        ctx.warn("W_CROSSCHECK_MISMATCH", f"the run on the tessellation failed: {err.code}: {err.msg}"[:300])
        result.summary = _summary(spec, result, result.verdict, ctx.warnings, size)
        return
    mismatches: list[str] = []
    for key, a in result.data.items():
        b = other.data.get(key)
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (a, b)):
            continue
        metric = spec.returns.get(key)
        wanted = metric.crosscheck if metric is not None else None
        if wanted is False:  # differs between the kernels by nature (Metric.crosscheck)
            continue
        unit = metric.unit if metric is not None else suffix_of(key)
        band = _band(unit, float(a), result.accuracy) + _band(unit, float(b), other.accuracy)
        if unit == "mm":
            band = max(band, tol)
        if (band > 0 or wanted is True) and abs(float(a) - float(b)) > band:
            mismatches.append(f"{key} {float(a):.6g} (B-rep) vs {float(b):.6g} (mesh), band {band:.3g}")
    if mismatches:
        ctx.warn(
            "W_CROSSCHECK_MISMATCH",
            f"B-rep and its tessellation at {tol:.3g} mm disagree: " + "; ".join(mismatches[:3]),
            metrics=[m.split(" ", 1)[0] for m in mismatches],
        )
        result.summary = _summary(spec, result, result.verdict, ctx.warnings, size)


def _postconditions(spec: OpSpec, result: Result, ctx: Ctx, typed: Mapping[str, Any]) -> None:
    from cad_for_ai.core.result import apply_status, derive_verdict, sort_findings
    from cad_for_ai.core.units import suffix_of

    if spec.origin != "stub":
        undeclared = [k for k in result.data if k not in spec.returns]
        if undeclared:
            raise CadError(
                "E_INTERNAL",
                f"{spec.name} returned undeclared metrics: {', '.join(undeclared[:5])}",
                "report it: every metric key must be declared in returns=",
            )
        inconsistent = [k for k, m in spec.returns.items() if k in result.data and suffix_of(k) not in (None, m.unit)]
        if inconsistent:
            raise CadError(
                "E_INTERNAL",
                f"{spec.name}: metric suffixes disagree with their units: {', '.join(inconsistent)}",
                "report it: metric keys end in their unit suffix",
            )
    result.data = _clean_data(result.data, ctx)
    inputs = _named_inputs(typed, ctx)
    for role, model in list(ctx.produced.items()):
        result.models.setdefault(role, model)
    from cad_for_ai.core.schema import _is_model

    for role, model in list(result.models.items()):
        if not isinstance(role, str) or not role.isidentifier() or not role.islower():
            raise CadError(
                "E_INTERNAL",
                f"{spec.name} produced a model with the role {role!r}",
                "report it: roles match [a-z][a-z0-9_]*",
            )
        if isinstance(model, str):
            continue
        if not _is_model(model):
            raise CadError(
                "E_INTERNAL",
                f"{spec.name} returned a {type(model).__name__} as model {role!r}",
                "report it: produced models are kernel Model objects or model refs",
            )
        if role in ctx.saved and model is ctx.produced.get(role):
            continue  # ctx.save carried and saved it already
        result.models[role] = _carry(spec, ctx, inputs, model, role)
    if any(lost for _, lost in ctx.losses.values()):
        from cad_for_ai.kernel.carry import report_losses

        report_losses(ctx.losses, op=spec.name, ctx=ctx)
    made = [m for m in result.models.values() if not isinstance(m, str)]
    if made:
        from cad_for_ai.kernel.trace import forget, from_tagged, trace_of

        for model in made:
            if ctx.depth == 0:
                forget(model)
            elif not from_tagged(model):  # the next time it comes from the store, as a finished one
                trace_of(model).finished = True
    for check in result.checks:
        apply_status(check, result.accuracy)
    result.findings = sort_findings(_cluster_findings(list(result.findings)))
    result.verdict = derive_verdict(result.checks, result.findings, result.verdict)
    result.summary = _summary(spec, result, result.verdict, ctx.warnings, lambda: _model_size(result, ctx, typed))


# ---------------------------------------------------------------------------------------------------------------
# step 9: save, store, cache


def _base_name(ctx: Ctx, role: str, model: Any = None) -> str:
    """The default name of a produced model (4.11), using the resolved name of the main input; the out model of a call
    that makes something else of it (Ctx.derived), or a model of another kind (ctx.derives_kind), is
    "<input name>-<op short>"."""
    from cad_for_ai.core.ctx import default_name, derives_kind

    model_param = ctx.main_input
    derived = role == "out" and (
        ctx.derived or derives_kind(_input_kind(ctx, model_param), getattr(model, "kind", None))
    )
    if isinstance(model_param, str):
        handle = ctx._pinned.get(model_param)
        if handle is not None and handle.name is not None:
            model_param = handle.name
    return default_name(ctx.op, ctx.feature, ctx.save_as, model_param, role, derived=derived)


def _input_kind(ctx: Ctx, model_param: Any) -> str | None:
    """The kind of the call's main input without loading it: a Model's kind, a pinned handle's (names, files,
    r:ID refs), a fixture's kernel; None without a model input."""
    if model_param is None:
        return None
    kind = getattr(model_param, "kind", None)
    if isinstance(kind, str):
        return kind
    if not isinstance(model_param, str):
        return None
    handle = ctx._pinned.get(model_param)
    if handle is not None and handle.kind:
        return str(handle.kind)
    from cad_for_ai.core.refs import parse_model_ref
    from cad_for_ai.core.workspace import _fixture_kind

    try:
        parsed = parse_model_ref(model_param)
    except CadError:
        return None
    if parsed.kind == "fixture":
        return _fixture_kind(parsed.value, parsed.params or {})
    return None


def _save_handle(ctx: Ctx, model: Any, role: str, name: str | None) -> ModelHandle:
    """Save one produced model as a new version (4.11) in the call's workspace; the out model of a modifying op
    names the version it read as parent (W_VERSION_RACE when the name moved meanwhile)."""
    from cad_for_ai.core.workspace import sanitize_name, with_names

    ws: Workspace = ctx.workspace
    target = sanitize_name(name) if name else _base_name(ctx, role, model)
    parent, seen = _goes_on_from(ctx, target) if role == "out" else (None, None)
    spec = ctx.spec
    op_label = f"{spec.name}@{spec.version}" if spec is not None else ctx.op
    with with_names(ctx.private, ctx.copies):  # also on a thread that the op has started itself
        return ws.save(model, target, op=op_label, result=ctx.rid or None, parent=parent, seen=seen, ctx=ctx)


def _goes_on_from(ctx: Ctx, target: str) -> tuple[str | None, list[str] | None]:
    """(parent, seen) of Workspace.save for the out model of a call that is saved as `target`: the version it was made
    from, and all whole models that are in it, by their hashes (what a cut takes away is not). seen is None when the
    name that was read stays where it is."""
    model_param = ctx.main_input
    handle = ctx._pinned.get(model_param) if isinstance(model_param, str) else None
    if handle is None or handle.name is None:
        return None, None
    if target != handle.name:
        return handle.hash, None
    from cad_for_ai.kernel.carry import _cuts

    if _cuts(ctx):
        return handle.hash, []
    return handle.hash, [h.hash for ref, h in ctx._pinned.items() if ctx.param_of(ref) is not None]


def _plain_name(ref: str) -> bool:
    """Whether a model ref is a name alone ("block", "block@latest"), which means the newest version when it is read."""
    from cad_for_ai.core.refs import parse_model_ref

    with contextlib.suppress(CadError):
        parsed = parse_model_ref(ref)
        return parsed.kind == "name" and parsed.version in (None, "latest")
    return False


def _versions_read(ctx: Ctx) -> list[str]:
    """Which versions the plain names among the call's model refs were ("block" -> "block@v2"), for meta.read. A ref
    with a version, a file and a fixture say it themselves."""
    found = [str(h) for ref, h in ctx._pinned.items() if h.version is not None and _plain_name(ref)]
    return list(dict.fromkeys(found))


def _save_model(ctx: Ctx, model: Any, role: str, name: str | None) -> str:
    """Save one produced model and return its ref ("name@vN"); a Ctx without a workspace gets the default name."""
    from cad_for_ai.core.ctx import sanitize_name

    if ctx._workspace is None:
        if name:
            return sanitize_name(name)
        return _base_name(ctx, role, model)
    return str(_save_handle(ctx, model, role, name))


def _model_refs(spec: OpSpec, params: Mapping[str, Any]) -> Iterator[tuple[tuple[str | int, ...], str]]:
    """Visit model references declared by the schema. Never infer them from arbitrary strings or JSON."""
    from cad_for_ai.core.refs import split_model
    from cad_for_ai.core.schema import _typed_params

    has_model = _typed_params(spec)[1]
    for path, value, ref in _declared_refs(spec, params):
        if ref.entity:
            model, _, _ = split_model(value)
            if model is not None:
                yield path, model
            elif not has_model and _names_a_model(value, ref.kinds):
                yield path, value
        elif set(ref.kinds) - {"file", "outfile", "profile", "result"}:
            if (
                "profile" in ref.kinds
                and _PROFILE_RE.match(value)
                and not value.startswith(("fixture:", "r:", "file:"))
            ):
                continue
            yield path, value


def _files_to_write(spec: OpSpec, params: Mapping[str, Any]) -> Iterator[tuple[tuple[str | int, ...], str]]:
    """Visit the names of the files that a call is to write (FileOut)."""
    for path, value, ref in _declared_refs(spec, params):
        if set(ref.kinds) == {"outfile"}:
            yield path, value


def _declared_refs(spec: OpSpec, params: Mapping[str, Any]) -> Iterator[tuple[tuple[str | int, ...], str, Any]]:
    """Visit every string that the schema declares as a reference: (where it stands, the string, its Ref)."""
    from cad_for_ai.core.schema import _typed_params

    def walk(node: Any, value: Any, path: tuple[str | int, ...]) -> Iterator[tuple[tuple[str | int, ...], str, Any]]:
        if isinstance(value, str):
            ref = _ref_for(node, value)
            if ref:
                yield path, value, ref
            return
        if node.kind == "union":
            member = _member_for(node, value)
            if member is not None:
                yield from walk(member, value, path)
        elif node.kind == "dict" and node.args and isinstance(value, Mapping):
            for k, v in value.items():
                yield from walk(node.args[0], v, (*path, str(k)))
        elif node.kind == "object" and isinstance(value, Mapping):
            for k, sub, _, _ in node.fields:
                if k in value:
                    yield from walk(sub, value[k], (*path, k))
        elif node.kind in ("list", "tuple") and node.args and isinstance(value, (list, tuple)):
            for i, v in enumerate(value):
                j = 0 if node.kind == "list" or node.variadic else i
                if j < len(node.args):
                    yield from walk(node.args[j], v, (*path, i))

    for p in _typed_params(spec)[0] or ():
        if p.name in params:
            yield from walk(p.node, params[p.name], (p.name,))


def _stored_inputs(run: _Run, params: dict[str, Any]) -> dict[str, Any]:
    """Keep the original parameters and a second view pinned to the exact versions used in this run."""
    import copy

    from cad_for_ai.core.refs import parse_model_ref
    from cad_for_ai.core.workspace import fixture_ref

    inputs = params
    try:
        for path, ref in _model_refs(run.spec, params):
            handle = run.ctx._pinned.get(ref)
            if handle is not None:
                display = str(handle)
            elif ref.startswith("fixture:"):
                fixture = parse_model_ref(ref)
                display = fixture_ref(fixture.value, fixture.params or {})
            else:
                continue
            if inputs is params:
                inputs = copy.deepcopy(params)
            target = inputs
            for part in path[:-1]:
                target = target[part]
            key = path[-1]
            target[key] = display + target[key][len(ref) :]
            label = "".join(f"[{part}]" if isinstance(part, int) else "." + part for part in path)[1:]
            run.model_inputs[label] = display
    except Exception as exc:  # noqa: BLE001 - optional input metadata cannot change execution
        link.report_once("result input identity", exc)
    return inputs


def _full(run: _Run, opts: CallOptions) -> dict[str, Any]:
    """Save the produced models (step 9) and build the full-precision envelope stored in results/<fs id>.json."""
    from cad_for_ai.core.render import ENVELOPE_VERSION

    spec, result, ctx = run.spec, run.result, run.ctx
    models: dict[str, str] = {}
    before = len(ctx.warnings)
    targets = (
        [
            _base_name(ctx, role, model)
            for role, model in result.models.items()
            if not isinstance(model, str) and role not in ctx.saved
        ]
        if len(result.models) > 1 and ctx._workspace is not None
        else []
    )
    with ctx.workspace.saving_names(targets) if targets else contextlib.nullcontext():
        for role, model in result.models.items():
            if isinstance(model, str):
                models[role] = model
                # ctx.save returns a pinned string. Its object still belongs to
                # this call, so a collected part must invalidate the cache too.
                if role in ctx.saved and str(ctx.saved[role]) == model:
                    run.handles[role] = ctx.saved[role]
            elif role in ctx.saved:
                run.handles[role] = ctx.saved[role]
                models[role] = str(ctx.saved[role])
            elif ctx._workspace is None:
                models[role] = _save_model(ctx, model, role, None)
            else:
                handle = _save_handle(ctx, model, role, None)
                run.handles[role] = handle
                models[role] = str(handle)
    size = _model_size(result, ctx, run.typed)
    if len(ctx.warnings) > before:  # W_VERSION_RACE: its marker joins the summary
        result.summary = _summary(spec, result, result.verdict, ctx.warnings, lambda: size)
    warnings = _dedupe_warnings(ctx.warnings)
    params = _jsonable(run.typed)
    full: dict[str, Any] = {
        "key": run.key,
        "ok": True,
        "op": f"{spec.name}@{spec.version}",
        "id": run.rid,
        "summary": result.summary or "",
        "verdict": result.verdict,
        "data": _ordered_data(spec, result.data),
        "checks": [_jsonable(dataclasses.asdict(c)) for c in result.checks],
        "findings": [_jsonable(dataclasses.asdict(f)) for f in result.findings],
        "models": models,
        "files": dict(result.files),
        "method": result.method,
        "accuracy": _jsonable(dict(result.accuracy)),
        "warn": [_jsonable(w) for w in warnings],
        "error": None,
        "meta": {
            "cached": False,
            "v": ENVELOPE_VERSION,
            "converted": [*run.converted, *ctx.converted],
            "read": _versions_read(ctx),
            "ms": run.ms,
        },
        "converted_by_op": list(ctx.converted),  # the op's own conversions (Ctx.note_conversion): kept on hits
        "metrics": {
            k: {"unit": m.unit, "priority": m.priority, "volatile": m.volatile, "shape": m.shape}
            | ({"exact": True} if m.exact else {})
            for k, m in spec.returns.items()
        },
        "size_mm": size,
        "params": params,
        "inputs": _stored_inputs(run, params),
        "defaulted": sorted(ctx.defaulted),
        "names": None if ctx.deps.names is None else dict(ctx.deps.names),
        "deps": _stored_deps(spec, ctx),
    }
    if spec.origin in _UNCACHED_ORIGINS and opts.cache and ctx._workspace is not None:
        _keep_id(run, full, ctx._workspace)
    return full


# What a result says; the rest of the stored envelope tells how the run was made.
_ANSWER = ("summary", "verdict", "data", "checks", "findings", "models", "method", "accuracy", "warn")


def _keep_id(run: _Run, full: dict[str, Any], ws: Workspace) -> None:
    """A local op runs at every call, under an id of its own: that a number or a helper beside it has changed leaves no
    trace before the run. When it gives the stored answer once more, the answer keeps its id, and the files this run
    wrote (the same again) go."""
    from cad_for_ai.core.cache import file_digest
    from cad_for_ai.core.workspace import _dumps

    rid, stored = "", ""
    for n in range(8, 65, 2):
        rid = "r:" + run.key[:n]
        stored = _stored_key(ws, rid)
        if stored in (run.key, None):
            break
    if stored is None or run.ctx.saved:  # what the op saved itself names this run in its history
        return
    try:
        old, new = dict(ws.result(rid)), json.loads(_dumps(full))
        volatile = {name for name, metric in run.spec.returns.items() if metric.volatile}
        for said in (old, new) if volatile else ():  # the time a run took is no part of its answer
            said["data"] = {name: value for name, value in said["data"].items() if name not in volatile}
            said["summary"] = None
        files = {name: (ws.root / path, ws.root / full["files"].get(name, "")) for name, path in old["files"].items()}
        if old["files"].keys() != full["files"].keys() or any(old[part] != new[part] for part in _ANSWER):
            return
        if any(file_digest(before) != file_digest(now) for before, now in files.values()):
            return
    except (CadError, OSError, KeyError, TypeError, AttributeError):  # an answer that cannot be compared
        return
    for before, now in files.values():
        if before != now:
            now.unlink(missing_ok=True)
    full["files"] = run.result.files = dict(old["files"])
    full["id"] = run.rid = run.ctx.rid = rid


def _stored_deps(spec: OpSpec, ctx: Ctx) -> dict[str, str]:
    """The dependencies kept with a result. That a nondeterministic run can differ from itself is one of them, so a
    second run gets its own id (_result_id); the cache entry serves the first one with a warning (4.12)."""
    from cad_for_ai.core.reads import UNSURE

    varies = {} if spec.deterministic and not ctx.nondeterministic else {"once:nondeterministic": UNSURE}
    return dict(sorted({**ctx.deps, **varies}.items()))


def _store(run: _Run, full: Mapping[str, Any]) -> None:
    """Step 9: store results/<fs id>.json and, for cacheable runs, the cache entry with its dependency digests and
    output digests (model objects, produced files)."""
    ctx = run.ctx
    ws = ctx._workspace
    if ws is None:
        return
    ws.store_result(run.rid, full, model_inputs=run.model_inputs)
    if not run.cache_ok or ctx.uncacheable:
        return
    from cad_for_ai.core.cache import file_digest

    outputs: dict[str, str] = {}
    size = 0
    with contextlib.suppress(OSError):
        size += ws.result_path(run.rid).stat().st_size
    for handle in run.handles.values():
        outputs[f"model:{handle.hash}"] = handle.hash
        if handle.name is not None and handle.version is not None:
            outputs[f"version:{handle}"] = handle.hash
        stem = handle.path
        for f in stem.parent.glob(stem.name + ".*"):
            with contextlib.suppress(OSError):
                size += f.stat().st_size
    for rel in (full.get("files") or {}).values():
        if not isinstance(rel, str):
            continue
        path = Path(rel) if Path(rel).is_absolute() else ws.root / rel
        if path.is_file():
            outputs[f"file:{ws.rel(path)}"] = file_digest(path)
            with contextlib.suppress(OSError):
                size += path.stat().st_size
    deterministic = bool(run.spec.deterministic and not ctx.nondeterministic)
    try:
        ws.cache.put(
            run.key,
            run.rid,
            op=f"{run.spec.name}@{run.spec.version}",
            size=size,
            deterministic=deterministic,
            deps=dict(ctx.deps),
            outputs=outputs,
        )
    except Exception as exc:  # noqa: BLE001 - a cache that cannot be written costs speed, never the result
        from cad_for_ai.core.log import get_logger

        get_logger("cad_for_ai.core.cache").warning("cache write failed: %s", exc)
        return
    try:
        _keep_cache_bounded(ws, ctx._settings, run.key)
    except Exception as exc:  # noqa: BLE001 - a failed eviction leaves the cache larger, never fails the call
        from cad_for_ai.core.log import get_logger

        get_logger("cad_for_ai.core.cache").warning("cache eviction failed: %s", exc)


_LAST_EVICT: dict[str, float] = {}
_EVICT_LOCK = threading.Lock()


def _keep_cache_bounded(ws: Workspace, settings: Settings, key: str) -> None:
    """settings.cache_gb (4.13): after a store, evict least-recently-used entries beyond the limit (Cache.evict),
    at most once a minute per workspace in this process; the entry just written and entries used in the last five
    minutes (a running pipeline's steps) stay."""
    limit = getattr(settings, "cache_gb", None)
    if not isinstance(limit, (int, float)) or isinstance(limit, bool) or not limit >= 0:
        return
    now = time.monotonic()
    root = os.path.normcase(str(ws.root))
    with _EVICT_LOCK:
        last = _LAST_EVICT.get(root)
        if last is not None and now - last < _EVICT_EVERY_S:
            return
        _LAST_EVICT[root] = now
    ws.cache.evict(float(limit), keep=(key,), grace_s=_EVICT_GRACE_S)


def _ordered_data(spec: OpSpec, data: Mapping[str, Any]) -> dict[str, Any]:
    ordered = {k: data[k] for k in spec.returns if k in data}
    ordered.update({k: v for k, v in data.items() if k not in ordered})
    return ordered


def _dedupe_warnings(warnings: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    out = []
    for w in warnings:
        key = (str(w.get("code", "")), str(w.get("msg", "")))
        if key in seen:
            continue
        seen.add(key)
        out.append(dict(w))
    return out


# ---------------------------------------------------------------------------------------------------------------
# envelopes


def _envelope_from_full(
    full: dict[str, Any],
    result: Result | None,
    opts: CallOptions,
    since: Mapping[str, Any] | None,
    *,
    workspace: Workspace | Path | None = None,
) -> Envelope:
    """The Envelope of a full envelope. The Result's model refs load from `workspace` (else opts.workspace: the
    pool's and job runner's calls carry their root) on access."""
    from cad_for_ai.core.render import render_dict
    from cad_for_ai.core.result import Check, Envelope, Finding

    _bind_models(result, workspace if workspace is not None else opts.workspace)
    view = render_dict(full, detail="full")
    checks = [Check(**{k: v for k, v in c.items() if k in Check.__dataclass_fields__}) for c in full.get("checks", ())]
    findings = [
        Finding(
            **{k: (tuple(v) if isinstance(v, list) else v) for k, v in f.items() if k in Finding.__dataclass_fields__}
        )
        for f in full.get("findings", ())
    ]
    error = ErrorInfo.from_dict(full["error"]) if full.get("error") else None
    return Envelope(
        ok=bool(full.get("ok")),
        op=str(full.get("op", "")),
        id=str(full.get("id", "")),
        summary=str(full.get("summary") or ""),
        verdict=full.get("verdict"),
        data=dict(view.get("data", {})),
        checks=checks,
        findings=findings,
        models=dict(full.get("models") or {}),
        files=dict(full.get("files") or {}),
        warn=[dict(w) for w in full.get("warn") or ()],
        meta=dict(full.get("meta") or {}),
        error=error,
        result=result,
        full=full,
        render_options={
            "detail": opts.detail,
            "budget_tokens": opts.budget_tokens,
            "fields": tuple(opts.fields),
            "since": since,
        },
    )


def _error_envelope(
    name: str, params: Mapping[str, Any], err: CadError, opts: CallOptions, spec: OpSpec | None, warnings: Any = ()
) -> Envelope:
    from cad_for_ai.core.render import ENVELOPE_VERSION

    op_label = f"{spec.name}@{spec.version}" if spec is not None else str(name)
    rid = getattr(err, "rid", None)  # an op body's E_INTERNAL: the call's result id, which names its log file
    full: dict[str, Any] = {
        "ok": False,
        "op": op_label,
        "id": rid if isinstance(rid, str) and rid else _error_id(str(name), params, err.code),
        "warn": [_jsonable(w) for w in _dedupe_warnings(warnings)],
        "error": _jsonable(err.to_dict()),
        "meta": {"v": ENVELOPE_VERSION},
    }
    return _envelope_from_full(full, None, opts, None)


def _add_notices(env: Envelope, notices: Sequence[Mapping[str, Any]]) -> None:
    """Put hints about this one call first among its warnings. The stored answer (and the one kept in memory) stays
    without them: they would be wrong for the next call that gets it from the cache."""
    if notices:
        env.warn = [*(dict(n) for n in notices), *env.warn]
        env.full = {**env.full, "warn": env.warn}


def folder_named(opts: CallOptions) -> bool:
    """Whether the caller said which folder to work in: in the call, for its session or for the whole process."""
    return opts.workspace is not None or session_state()[0] is not None or link.named_by_env()


def assumed_folder(ws: Workspace, named: bool) -> tuple[Path, str] | None:
    """What link.assume remembers of a call in `ws`: None when somebody named that folder. A call inside another one
    works in the folder of that one and is as named as that. Nobody ever named the per-user default (is_default): it is
    used when there is no other folder, and in place of a home or system folder."""
    from cad_for_ai.core.workspace import current

    outer = link.assumed()
    if ws.is_default or (outer is None and current() is None and not named):
        return ws.root, str(link.actor()["via"])
    return outer


def folder_of(opts: CallOptions, *, reply: bool = True) -> tuple[Workspace, str | None, list[dict[str, str]]]:
    """The folder of a call with what its reply has to say about it (workspace.folder_notes), for the functions and
    commands that answer without an envelope or build it themselves."""
    from cad_for_ai.core.workspace import folder_notes

    named = folder_named(opts)
    ws, opts = resolve_call(opts)
    mode, via = opts.workspace_mode or "pinned", link.actor()["via"]
    return ws, *folder_notes(ws, mode, bool(opts.restricted), named=named, via=via, reply=reply)


def name_folder(env: Envelope, label: str | None, notes: Sequence[Mapping[str, Any]]) -> None:
    """Put the notes about its folder into a reply: the warnings and meta.workspace (label)."""
    _add_notices(env, notes)
    if label is not None:
        env.meta = {**env.meta, "workspace": label}
        env.full = {**env.full, "meta": env.meta}


def _start_event(ws: Workspace, name: str, params: Mapping[str, Any]) -> None:
    """Record the first typed model ref without coercing arguments, loading geometry or logging source."""
    from cad_for_ai.core import workspace
    from cad_for_ai.core.refs import parse_model_ref
    from cad_for_ai.core.registry import active

    model = None
    try:
        with workspace.using(ws):
            item = next(_model_refs(active().get(name), params), None)
            if item is not None:
                parse_model_ref(item[1])
                model = item[1]
    except CadError:
        pass  # the normal execution path reports unknown ops and malformed arguments
    except Exception as exc:  # noqa: BLE001 - optional input metadata cannot change execution
        link.report_once("start event model", exc)
    ws.append_event({"ev": "start", "op": name, "call": link.call_id.get(), "model": model})


def execute(name: str, params: Mapping[str, Any], opts: CallOptions = CallOptions()) -> Envelope:
    """The only execution path (Python, CLI, pipelines, MCP). Never raises.

     1 resolve the name (aliases, @major, interface -> provider); planned -> E_NOT_IMPLEMENTED
     2 static `requires` via importlib.util.find_spec / ToolAdapter lookup (no import) -> E_DEP_MISSING / E_TOOL_MISSING
     3 defaults: op defaults < config/session/pipeline defaults for same-named params < explicit params; a default is
       not applied to a member of an `exclusive` group when another member is explicit; two explicit members ->
       E_PARAM_CONFLICT
     4 coerce and validate (units, ranges, enums, unions, ref syntax); report every problem at once
     5 resolve model refs to version hashes (no geometry load) -> E_REF_*
     6 cache lookup (4.12): the key includes the op's code digest; a hit re-validates its recorded dependency digests
       and that its outputs still exist; valid hit -> stored envelope with meta.cached = true
     7 run in-process or in a pool worker (opts.parallel / runs_in / cost "heavy"). Timeouts are cooperative
       in-process (raised at ctx.progress / ctx.check_cancel) and enforced in pool workers (process-tree kill);
       exceptions mapped by errors.wrap()
     8 postconditions: metric keys subset of `returns` and suffix-consistent; produced models pass guards;
       kernel.carry unites input tags and intents into every produced model (2.6); checks get status and margin
       (4.6); verdict derived; summary generated if missing
     9 save produced models (names per 4.11), store results/<fs id>.json (full precision), write the cache entry with
       its dependency digests and output digests
    10 render at opts.detail within the budget (4.7)

    The options are checked first (E_PARAM_TYPE / E_PARAM_RANGE naming the option). job=True runs steps 1-4 here
    and starts the call as a detached job (runner.jobs.start_job): the envelope's id and meta.job name the job.
    budget_tokens defaults to settings.budget_tokens.
    """
    spec: OpSpec | None = None
    ws = None
    token = None
    env = None
    stack = contextlib.ExitStack()
    start = time.perf_counter()
    named = folder_named(opts)
    served = opts.workspace_mode is not None  # a server resolved the folder and names it in its own reply
    try:
        _check_options(opts)
        ws, opts = resolve_call(opts)
        stack.enter_context(link.policy(bool(opts.restricted)))
        stack.enter_context(link.assume(assumed_folder(ws, named)))
        if not RUNNER_PROCESS and link.call_id.get() is None:
            link.session_touch(ws.root, opts.workspace_mode or "pinned")
            token = link.call_id.set(f"{os.getpid()}-{next(_CALLS)}")
            _start_event(ws, name, params)
        reader = _READER.get()
        if reader is not None:  # an op that only reads makes this call
            stack.enter_context(_inner_call(reader, name, params))
        if opts.job and not _in_runner_task():
            from cad_for_ai.core import reads

            reads.record(f"once:{name} runs as a job", reads.UNSURE)  # what it reads and writes there is not known here
            env = _start_job(name, params, opts, ws)
            return env
        since_full = _load_result(opts.since, opts) if opts.since else None
        stack.enter_context(in_turn())  # packages this call loads, up to the saving of its models
        run = _run(name, params, opts, None, ws=ws)
        spec = run.spec
        if run.hit is not None:  # 6 a verified hit: the stored envelope, re-rendered
            full = _cached_full(run.full, run.hit, run.converted, run.ms)
        elif run.pooled:  # 7 a pool worker ran, saved and stored it (and said the same about the files it read)
            full = {**run.full, "warn": [w for w in run.full.get("warn") or () if w not in run.ctx.notices]}
        else:
            # 9 save produced models, store the result, write the cache entry
            from cad_for_ai.core import workspace

            with workspace.using(run.ctx.workspace):
                full = _full(run, opts)
                _store(run, full)
        if run.hit is not None or run.pooled:  # what the names of this call stood for, not those of the stored one
            full["meta"] = {**(full.get("meta") or {}), "read": _versions_read(run.ctx)}
        _remember(full, run.result, ws.root)
        # 10 render (Envelope.__str__ / to_json render at the requested detail within the budget)
        shown = _shown(opts, run.ctx._settings)
        env = _envelope_from_full(full, run.result, shown, since_full, workspace=run.ctx.workspace)
        _add_notices(env, run.ctx.notices)
    except CadError as err:
        notices = getattr(err, "notices", ())
        env = _error_envelope(name, params, err, _shown(opts), spec or getattr(err, "spec", None), notices)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - execute never raises: unexpected exceptions -> E_INTERNAL
        from cad_for_ai.core.errors import wrap

        err = wrap(exc, op=str(name))
        if err.code == "E_INTERNAL":
            err.log = _write_log(_error_id(str(name), params, err.code), "".join(traceback.format_exception(exc)), opts)
        env = _error_envelope(name, params, err, _shown(opts), spec or getattr(exc, "_cadforai_spec", None))
    finally:
        stack.close()
        if token is not None and ws is not None:
            try:
                if env is not None and not served:
                    from cad_for_ai.core.workspace import folder_notes

                    mode, via = opts.workspace_mode or "pinned", link.actor()["via"]
                    name_folder(env, *folder_notes(ws, mode, bool(opts.restricted), named=named, via=via))
                ws.append_event(
                    {
                        "ev": "end",
                        "op": name,
                        "call": link.call_id.get(),
                        "ok": env.ok if env else False,
                        "ms": round((time.perf_counter() - start) * 1000),
                        "result": env.id if env and env.id.startswith("r:") else None,
                        "cached": bool(env and env.meta.get("cached")),
                        "error": env.error.code if env and env.error else None,
                        "job": env.meta.get("job") if env else None,
                    }
                )
            finally:
                link.call_id.reset(token)
    return env


def _valid_budget(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _shown(opts: CallOptions, settings: Settings | None = None) -> CallOptions:
    """The options an envelope renders with (str(env)): budget_tokens defaulted to settings.budget_tokens (4.13);
    malformed detail, fields or budget (an error envelope reporting them) replaced by the defaults."""
    detail = opts.detail if opts.detail in _DETAILS else "normal"
    fields = opts.fields
    if not isinstance(fields, (tuple, list)) or not all(isinstance(f, str) for f in fields):
        fields = ()
    budget = opts.budget_tokens if _valid_budget(opts.budget_tokens) else None
    if budget is None:
        if settings is None:
            try:
                settings = _settings(opts if isinstance(opts.workspace, (str, os.PathLike)) else CallOptions())
            except Exception:  # noqa: BLE001 - e.g. an invalid cadforai.json being reported: the renderer's default
                settings = None
        found = getattr(settings, "budget_tokens", None)
        budget = found if _valid_budget(found) else None
    if (detail, tuple(fields), budget) == (opts.detail, opts.fields, opts.budget_tokens):
        return opts
    return dataclasses.replace(opts, detail=detail, fields=tuple(fields), budget_tokens=budget)


def _option_error(name: str, value: Any, expected: str, *, code: str = "E_PARAM_TYPE", allowed: Any = None) -> CadError:
    return CadError(
        code,
        f"call option {name} must be {expected}, not {value!r}"[:200],
        f"pass {name} as {expected}" if allowed is None else f"pass {name} as one of allowed",
        param=name,
        allowed=allowed,
    )


def _check_options(opts: CallOptions) -> None:
    """Every call option has its type and range (one E_PARAM_TYPE / E_PARAM_RANGE naming the option), so a malformed
    option is a usage error, never an internal one or silently ignored."""
    if opts.detail not in _DETAILS:
        raise _option_error(
            "detail", opts.detail, "summary, normal or full", code="E_PARAM_RANGE", allowed=list(_DETAILS)
        )
    fields = opts.fields
    if not isinstance(fields, (tuple, list)) or not all(isinstance(f, str) for f in fields):
        raise _option_error("fields", fields, "a list of envelope paths")
    if opts.since is not None and not isinstance(opts.since, str):
        raise _option_error("since", opts.since, "a result id r:<hex>")
    budget = opts.budget_tokens
    if budget is not None:
        if not isinstance(budget, int) or isinstance(budget, bool):
            raise _option_error("budget_tokens", budget, "a whole number of tokens")
        if budget < 1:
            raise _option_error("budget_tokens", budget, "at least 1", code="E_PARAM_RANGE", allowed=[1, None])
    for flag in ("cache", "parallel", "job", "crosscheck"):
        value = getattr(opts, flag)
        if not isinstance(value, bool):
            raise _option_error(flag, value, "true or false", allowed=[True, False])
    timeout = opts.timeout_s
    if timeout is not None:
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool):
            raise _option_error("timeout_s", timeout, "a number of seconds")
        if not (math.isfinite(timeout) and timeout > 0):
            raise _option_error("timeout_s", timeout, "a positive number of seconds", code="E_PARAM_RANGE")
    if opts.workspace is not None and not isinstance(opts.workspace, (str, os.PathLike)):
        raise _option_error("workspace", opts.workspace, "a directory path")
    if opts.step_id is not None and not isinstance(opts.step_id, str):
        raise _option_error("step_id", opts.step_id, "a pipeline step id")
    if opts.progress_hook is not None and not callable(opts.progress_hook):
        raise _option_error("progress_hook", opts.progress_hook, "a callable(frac, note)")
    if opts.cancel_event is not None and not callable(getattr(opts.cancel_event, "is_set", None)):
        raise _option_error("cancel_event", opts.cancel_event, "a threading.Event")


def _start_job(name: str, params: Mapping[str, Any], opts: CallOptions, ws: Workspace) -> Envelope:
    """CallOptions.job (5.3): check the call (steps 1-4: the op, its requirements, every parameter problem) and
    start it as a detached job in the call's workspace. The envelope's id and meta.job are the job id
    (cadforai job wait / cad.show take it); a runner that could not leave the parent's job object warns
    W_JOB_NOT_DETACHED."""
    from cad_for_ai.core import schema, workspace
    from cad_for_ai.core.registry import active
    from cad_for_ai.core.render import ENVELOPE_VERSION
    from cad_for_ai.runner import jobs

    settings = _settings(opts, ws)
    token = schema.CURRENCY.set(str(getattr(settings, "currency", "USD") or "USD"))
    try:
        with workspace.using(ws):
            spec = active().get(name)
            try:
                if spec.stability == "planned":
                    raise _not_implemented(spec)
                for req in spec.requires:
                    err = requirement_error(req, spec, op=spec.name)
                    if err is not None:
                        raise err
                schema.coerce(spec, dict(params), _defaults(settings))
            except CadError as err:
                err.spec = spec  # type: ignore[attr-defined]
                raise
    finally:
        schema.CURRENCY.reset(token)
    jid = jobs.start_job(
        name, params, dataclasses.replace(opts, workspace=ws.root, progress_hook=None, cancel_event=None)
    )
    try:
        st = jobs.status(jid, workspace=ws.root)
        state, warn = st.state, [dict(w) for w in st.warn]
    except Exception:  # noqa: BLE001 - the job runs; its state is informative here
        state, warn = "queued", []
    full: dict[str, Any] = {
        "ok": True,
        "op": f"{spec.name}@{spec.version}",
        "id": jid,
        "summary": f"started as job {jid} ({state}): cadforai job wait {jid}",
        "verdict": None,
        "warn": warn,
        "meta": {"v": ENVELOPE_VERSION, "job": jid},
    }
    return _envelope_from_full(full, None, _shown(opts, settings), None)


def _nested_call(parent: Ctx, name: str, params: Mapping[str, Any]) -> Result:
    """ctx.call: run a nested op in-process (counts toward the caller's timeout, records its code digest and
    dependencies, forwards its warnings) and return its full-precision Result."""
    if parent.depth >= MAX_DEPTH:
        raise CadError(
            "E_TOO_LARGE",
            f"{parent.op}: nested ctx.call depth over {MAX_DEPTH} (a call cycle?)",
            "check the ops for a call cycle",
        )
    parent_opts = parent.opts if isinstance(parent.opts, CallOptions) else CallOptions()
    remaining = parent.remaining_s()
    workspace = parent._workspace.root if parent._workspace is not None else parent_opts.workspace
    opts = CallOptions(cache=parent_opts.cache, timeout_s=remaining, workspace=workspace)
    with inside(parent.around), _inner_call(parent, name, params):
        try:
            run = _run(name, params, opts, parent)  # which gives the parent everything the call read
        except CadError as err:
            raise _nested_error(parent, name, params, err) from err
        parent.notices += [n for n in run.ctx.notices if n not in parent.notices]
        found = run.hit
        if not run.spec.deterministic or run.ctx.nondeterministic or (found is not None and not found.deterministic):
            parent.nondeterministic = True
        if found is not None:
            for w in _cached_full(run.full, found, run.converted).get("warn") or ():
                parent.warnings.append(dict(w))  # incl. W_CACHED_NONDETERMINISTIC for nondeterministic entries
            return run.result
        for w in run.ctx.warnings:
            parent.warnings.append(dict(w))
        if parent._workspace is not None:
            full = _full(run, opts)
            _store(run, full)
    return run.result


def _nested_error(parent: Ctx, name: str, params: Mapping[str, Any], err: CadError) -> CadError:
    """The error a failed ctx.call raises in its caller: the nested op's code, msg prefixed "<op>: ", fix, allowed
    and candidates. `param`, `retry` and `did_you_mean` describe the caller's own call (4.8), so they are kept only
    where they name a parameter of the caller that the nested call got unchanged (the caller passed it through);
    an unknown or missing nested op (E_OP_UNKNOWN, E_OP_VERSION) names no parameter of the caller at all."""
    caller = dict(parent.params)
    if err.code in ("E_OP_UNKNOWN", "E_OP_VERSION"):
        return CadError(
            err.code,
            f"{name}: {err.msg}",
            f"{parent.op} needs op {name}, which is not installed: install the package that provides it "
            "(cadforai ops lists the installed ops)",
            log=err.log,
        )

    def passed_through(key: str) -> bool:
        return key in caller and key in params and _same_value(caller[key], params[key])

    options = {f.name for f in dataclasses.fields(CallOptions)}  # e.g. {"timeout_s": 120}: an option of the caller too
    param = err.param if err.param is not None and passed_through(err.param) else None
    retry = {k: v for k, v in (err.retry or {}).items() if passed_through(k) or k in options} or None
    return CadError(
        err.code,
        f"{name}: {err.msg}",
        err.fix,
        param=param,
        retry=retry,
        did_you_mean=err.did_you_mean if param is not None else (),
        allowed=err.allowed,
        candidates=err.candidates,
        log=err.log,
    )


def _same_value(a: Any, b: Any) -> bool:
    if a is b:
        return True
    try:
        return bool(a == b)
    except Exception:  # noqa: BLE001 - arrays and other values without a plain ==
        return False


def split_multicall(ops: Sequence[str], params: Mapping[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Multi-call distribution (CLI "op1,op2" and MCP cad_call): a shared k=v goes to every op that declares k;
    "OP.k" goes to that op only; a key no op declares -> E_PARAM_UNKNOWN."""
    import difflib

    from cad_for_ai.core.registry import active

    names = [str(o).strip() for o in ops if str(o).strip()]
    if not names:
        raise CadError("E_OP_UNKNOWN", "no op named in the multi-call", "pass OP1,OP2 with at least one op")
    declared: dict[str, set[str]] = {}
    for op_name in names:
        spec = active().get(op_name)
        declared[op_name] = set((spec.params_schema.get("properties") or {}).keys())
    out: dict[str, dict[str, Any]] = {op_name: {} for op_name in names}
    by_length = sorted(set(names), key=len, reverse=True)
    for key, value in params.items():
        target = next((o for o in by_length if key.startswith(o + ".") and len(key) > len(o) + 1), None)
        if target is not None:
            sub = key[len(target) + 1 :]
            if sub not in declared[target]:
                close = difflib.get_close_matches(sub, sorted(declared[target]), n=3, cutoff=0.6)
                raise CadError(
                    "E_PARAM_UNKNOWN",
                    f"{target} has no param '{sub}'",
                    f"rename to {target}.{close[0]}" if close else f"use a parameter of {target}",
                    param=key,
                    did_you_mean=[f"{target}.{c}" for c in close],
                )
            out[target][sub] = value
            continue
        matched = [o for o in names if key in declared[o]]
        if not matched:
            everything = sorted(set().union(*declared.values()))
            close = difflib.get_close_matches(key, everything, n=3, cutoff=0.6)
            raise CadError(
                "E_PARAM_UNKNOWN",
                f"no op of {','.join(names)} declares param '{key}'",
                f"rename to {close[0]}" if close else "use OP.key for one op, or a key some op declares",
                param=key,
                did_you_mean=close,
            )
        for o in matched:
            out[o][key] = value
    return [(o, out[o]) for o in names]
