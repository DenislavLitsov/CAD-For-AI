"""The agent session of a warm server (MCP, section 6; jsonl, section 5.4): workspace, defaults, exposed ops, calls,
jobs and the client's identity.

One `AgentSession` serves one client of one server process. A server with several clients (HTTP) makes one per client
from its own (for_client): they share the call threads, jobs, plugins and policy, each has its own folder and defaults.
Each request resolves one project and policy for all its checks, execution, and response. Only explicit choices are
written to the session layer, so an unpinned server can follow the viewer between requests. The client's MCP initialize
clientInfo is kept once a request has carried it.

Calls run in this process, in threads of a CallRunner, inside `core.workspace.confined()` (file refs stay in the
workspace and settings.allow_roots) and `runner.task_hooks(on_progress, cancel)`: the op's ctx.progress reaches the
call's CallRecord (and through it MCP progress notifications) and a cancellation sets the cancel event that
ctx.check_cancel raises E_CANCELLED on. A call still running after wait_s becomes a server job "j:<8 hex>" that
cad_job (or the jsonl "job" command) waits for, reads or cancels; runner jobs of the workspace (cadforai --job) are
reachable the same way. Envelopes are rendered by core.render; the first response of a session states the
workspace (meta.workspace in an envelope, a leading "workspace:" line in text).
"""

from __future__ import annotations

import contextlib
import contextvars
import copy
import dataclasses
import json
import os
import secrets
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import wraps
from pathlib import Path
from typing import TYPE_CHECKING, Any, Concatenate, ParamSpec, TypeVar

if TYPE_CHECKING:
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.execute import CallOptions
    from cad_for_ai.core.result import Envelope
    from cad_for_ai.core.workspace import Workspace

__all__ = [
    "HTTP_TRANSPORTS",
    "AgentSession",
    "CallRecord",
    "ClientInfo",
    "JobTable",
    "decide_workspace",
    "dumps",
]

HTTP_TRANSPORTS = ("streamable-http", "http", "sse")
SCRIPT_OPS = ("model.script",)
PIPELINE_OPS = ("design.run", "design.search", "design.sweep")  # ops that load a pipeline's plugins: files
_MAX_NESTING = 8  # nested pipelines followed by the plugin check
_MAP_WIDTH = 118
_DETAILS = ("summary", "normal", "full")


def dumps(obj: Any) -> str:
    """Compact ASCII JSON (paths as POSIX strings)."""

    def default(value: Any) -> Any:
        if isinstance(value, Path):
            return value.as_posix()
        if isinstance(value, (set, frozenset, tuple)):
            return list(value)
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            return dataclasses.asdict(value)
        return str(value)

    return json.dumps(obj, separators=(",", ":"), ensure_ascii=True, default=default)


def decide_workspace(explicit: str | Path | None = None, chosen: str | Path | None = None) -> Workspace:
    """The server's workspace: `chosen` (cad_session), else `explicit` (--ws), else CADFORAI_WORKSPACE and discovery
    (core.workspace.discover: the start folder's project, the viewer's, the per-user default). The one place that
    decides it."""
    from cad_for_ai.core.workspace import Workspace

    target = chosen if chosen is not None else explicit
    return Workspace.find(explicit=Path(target)) if target is not None else Workspace.find()


@dataclass(frozen=True)
class ClientInfo:
    """The MCP client's initialize clientInfo."""

    name: str | None
    version: str | None


@dataclass(frozen=True)
class _Folder:
    ws: Workspace
    mode: str
    restricted: bool
    named: bool = field(default=False, compare=False)  # --ws, CADFORAI_WORKSPACE or cad_session(workspace=...)


@dataclass
class _Loaded:
    """The folder whose plugin files this process has loaded, and the trust they were loaded under."""

    folder: _Folder | None = None
    trust_stamp: float = 0.0
    files: bool | None = None
    lock: Any = field(default_factory=threading.RLock)


_P = ParamSpec("_P")
_T = TypeVar("_T")


def _request(fn: Callable[Concatenate[AgentSession, _P], _T]) -> Callable[Concatenate[AgentSession, _P], _T]:
    """Bind all preflight checks to a single workspace, including nested start_run -> start_call."""

    @wraps(fn)
    def wrapped(self: AgentSession, /, *args: _P.args, **kwargs: _P.kwargs) -> _T:
        with self._scope():
            return fn(self, *args, **kwargs)

    return wrapped


def _text_request(fn: Callable[Concatenate[AgentSession, _P], str]) -> Callable[Concatenate[AgentSession, _P], str]:
    @wraps(fn)
    def wrapped(self: AgentSession, /, *args: _P.args, **kwargs: _P.kwargs) -> str:
        from cad_for_ai.core.errors import CadError

        try:
            with self._scope():
                return fn(self, *args, **kwargs)
        except CadError as err:
            return self.error_text(f"cad_{fn.__name__}", err)

    return wrapped


# ---------------------------------------------------------------------------------------------------------------
# calls and jobs


class CallRecord:
    """One call (or multi-call, or pipeline run) in progress: its future, progress and cancel event."""

    def __init__(self, label: str, render: Callable[[Any, str | None], str]) -> None:
        self.label = label
        self.future: Future[Any] = Future()
        self.cancel_event = threading.Event()
        self.progress = 0.0
        self.note = ""
        self.started = time.monotonic()
        self.updated = self.started
        self.job: str | None = None
        self.render = render  # (result, workspace note) -> text
        self.inline_images: bool = False  # view.render inline=true: the PNG files go back as images
        self.folder: _Folder | None = None
        self._lock = threading.Lock()
        self._listeners: list[Callable[[], None]] = []

    def on_progress(self, frac: float, note: str = "") -> None:
        """runner.task_hooks progress callback: record and wake the waiters."""
        with self._lock:
            self.progress = max(0.0, min(1.0, float(frac)))
            self.note = str(note)
            self.updated = time.monotonic()
        self._notify()

    def cancel(self) -> None:
        """Ask the running op to stop (E_CANCELLED at its next ctx.progress or ctx.check_cancel)."""
        self.cancel_event.set()
        self._notify()

    def done(self) -> bool:
        """True once the call has ended (with an envelope or an exception)."""
        return self.future.done()

    def add_listener(self, fn: Callable[[], None]) -> None:
        """Call `fn` (from any thread) on progress and at the end."""
        with self._lock:
            self._listeners.append(fn)
        if self.future.done():
            fn()

    def remove_listener(self, fn: Callable[[], None]) -> None:
        """Stop calling `fn`."""
        with self._lock, contextlib.suppress(ValueError):
            self._listeners.remove(fn)

    def _notify(self) -> None:
        with self._lock:
            listeners = list(self._listeners)
        for fn in listeners:
            with contextlib.suppress(Exception):
                fn()

    def finish(self, result: Any = None, exc: BaseException | None = None) -> None:
        """Resolve the future (called by the runner thread)."""
        if exc is not None:
            self.future.set_exception(exc)
        else:
            self.future.set_result(result)
        self._notify()

    def wait(self, timeout_s: float | None) -> bool:
        """Block until the call ends or timeout_s passes (None: no limit); True when it ended."""
        try:
            self.future.exception(timeout=timeout_s)
        except TimeoutError:
            return False
        except Exception:  # noqa: BLE001 - concurrent.futures.TimeoutError is TimeoutError on 3.11+, not on 3.10
            if not self.future.done():
                return False
        return True

    def status(self) -> dict[str, Any]:
        """{"job", "op", "state", "progress", "note", "elapsed_s"} of a server job."""
        if not self.done():
            state = "cancelling" if self.cancel_event.is_set() else "running"
        else:
            state = "done"
            with contextlib.suppress(Exception):
                result = self.future.result()
                envs = result if isinstance(result, list) else [result]
                if any(not getattr(e, "ok", True) for e in envs):
                    codes = {getattr(getattr(e, "error", None), "code", None) for e in envs}
                    state = "cancelled" if "E_CANCELLED" in codes else "failed"
            if self.future.exception() is not None:
                state = "failed"
        out: dict[str, Any] = {"job": self.job, "op": self.label, "state": state, "progress": round(self.progress, 3)}
        if self.note:
            out["note"] = self.note
        out["elapsed_s"] = round(time.monotonic() - self.started, 1)
        return out


class JobTable:
    """Server jobs: calls that outlived their wait_s, by id "j:<8 hex>" (they end with the server)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, CallRecord] = {}

    def add(self, record: CallRecord) -> str:
        """Register a running call as a job and return its id."""
        with self._lock:
            if record.job is None:
                jid = "j:" + secrets.token_hex(4)
                while jid in self._jobs:
                    jid = "j:" + secrets.token_hex(4)
                record.job = jid
                self._jobs[jid] = record
            return record.job

    def get(self, jid: str) -> CallRecord | None:
        """The job `jid` of this server, or None."""
        with self._lock:
            return self._jobs.get(jid)

    def all(self) -> list[CallRecord]:
        """Every job of this server, oldest first."""
        with self._lock:
            return list(self._jobs.values())


class CallRunner:
    """Threads that run calls in this process (section 6: blocking work runs in a thread)."""

    def __init__(self, max_threads: int = 8) -> None:
        self._pool = ThreadPoolExecutor(max_workers=max(1, max_threads), thread_name_prefix="cadforai-call")
        self._records: list[CallRecord] = []
        self._lock = threading.Lock()

    def start(self, record: CallRecord, work: Callable[[CallRecord], Any]) -> CallRecord:
        """Run work(record) in a thread; its return value (or exception) resolves the record."""

        def task() -> None:
            try:
                result = work(record)
            except BaseException as exc:  # noqa: BLE001 - the waiter reports it; the thread must not die silently
                record.finish(exc=exc)
            else:
                record.finish(result)

        with self._lock:
            self._records = [r for r in self._records if not r.done()] + [record]
        self._pool.submit(task)
        return record

    def running(self) -> list[CallRecord]:
        """Calls that have not ended."""
        with self._lock:
            return [r for r in self._records if not r.done()]

    def shutdown(self) -> None:
        """Cancel every running call and stop the threads (without waiting)."""
        for record in self.running():
            record.cancel()
        self._pool.shutdown(wait=False, cancel_futures=True)


# ---------------------------------------------------------------------------------------------------------------
# the session


class AgentSession:
    """The state and the tool logic of one warm server; the MCP tools and the jsonl commands call its methods."""

    def __init__(
        self,
        *,
        workspace: str | Path | None = None,
        transport: str = "stdio",
        allow_scripts: bool | None = None,
        allow_plugins: bool | None = None,
        confine: bool = True,
        max_threads: int = 8,
    ) -> None:
        from cad_for_ai.core.workspace import Told

        self.explicit: Path | None = Path(workspace) if workspace is not None else None
        self.chosen: Path | None = None
        self.following = False
        self.asked: Path | None = None  # the folder the client named last, also when that is the viewer's
        self._folder: contextvars.ContextVar[_Folder | None] = contextvars.ContextVar("session_folder", default=None)
        self._latest: _Folder | None = None
        self._pin: Path | None = None
        self._loaded = _Loaded()
        self._announced_root: Path | None = None
        self._last_change: tuple[Path, Path] | None = None
        self._viewer_seen: tuple[int, int] | None = None
        self._told = Told()
        self._home: Workspace | None = None  # the workspace before any cad_session choice (start())
        self.transport = transport
        self._allow_scripts = allow_scripts
        self._allow_plugins = allow_plugins
        self.confine = confine
        self.defaults: dict[str, Any] = {}
        self.exposed: list[str] = []
        self.client: ClientInfo | None = None
        self.announced = False
        self.jobs = JobTable()
        self.runner = CallRunner(max_threads)
        self._announce_lock = threading.RLock()
        self.keeps_choices = True

    def for_client(self, *, keeps_choices: bool = True) -> AgentSession:
        """This server for one of its clients: the folder, the defaults, the client's name and what its replies have
        said already are its own, everything else stays the server's. keeps_choices=False: requests of this client
        cannot be told from those of others, so cad_session refuses a folder or a default from it."""
        from cad_for_ai.core.workspace import Told

        own = copy.copy(self)
        own.chosen, own.following, own.asked = None, False, None
        own.defaults = dict(self.defaults)
        own.client = None
        own.announced = False
        own._latest = own._announced_root = own._last_change = own._viewer_seen = None
        if keeps_choices:  # else the notices go to the first request only; every reply names the folder
            own._told = Told()
        own._announce_lock = threading.RLock()
        own.keeps_choices = keeps_choices
        return own

    # -- workspace and policy ------------------------------------------------------------------------------------
    def _resolve(self) -> _Folder:
        from cad_for_ai.core import link
        from cad_for_ai.core.workspace import discover

        named = self.chosen is not None or self.explicit is not None
        if named:
            ws = decide_workspace(self.explicit, self.chosen)
            mode = "chosen" if self.chosen is not None else "pinned"
        else:
            found = discover(following=self.following)
            ws, mode = found.workspace, found.mode
            asked = self.asked is not None and link.same_folder(self.asked, ws.root)
            named = asked or link.named_by_env()
        error = link.check_call(ws.root, mode, pin=self._pin)
        if error is not None:
            raise error
        return _Folder(ws, mode, link.restricted(ws.root, mode), named)

    def workspace(self) -> Workspace:
        """Return the request's snapshot even if another window takes ownership mid-call."""
        return (self._folder.get() or self._resolve()).ws

    @contextlib.contextmanager
    def _scope(self, *, startup: bool = False) -> Iterator[_Folder]:
        from cad_for_ai.core import link
        from cad_for_ai.core.execute import client_session
        from cad_for_ai.core.workspace import confined, using

        current = self._folder.get()
        if current is not None:
            yield current
            return
        folder = self._resolve()
        token = self._folder.set(folder)
        try:
            with (
                using(folder.ws),
                link.policy(folder.restricted),
                link.assume(self._assumed(folder)),
                confined(self.confine),
                client_session(*self._layer(folder.ws.root)),
            ):
                self._sync_folder(folder)
                if not startup:
                    link.session_touch(folder.ws.root, folder.mode)
                yield folder
        finally:
            self._folder.reset(token)

    def _layer(self, root: Path) -> tuple[Path | None, dict[str, Any]]:
        """The session layer of this client's calls: the folder when somebody chose it, and the defaults."""
        return root if self.explicit is not None or self.chosen is not None else None, dict(self.defaults)

    def _session_layer(self, root: Path) -> None:
        from cad_for_ai.core.execute import set_session

        if not self.http():  # the clients of an HTTP server have a layer each, which goes with their calls
            set_session(*self._layer(root))

    def _sync_folder(self, folder: _Folder) -> None:
        from cad_for_ai.core import link
        from cad_for_ai.core.registry import active
        from cad_for_ai.plugins.loader import forget_file, load_plugins, workspace_files

        loaded = self._loaded
        with loaded.lock:
            stamp = link.trust_mtime()
            old = loaded.folder
            ws = folder.ws
            scripts = self.scripts_allowed(ws)
            plugins = self.plugins_allowed(ws)
            if old != folder or loaded.trust_stamp != stamp or plugins != loaded.files:
                if old is not None:
                    files = workspace_files(old.ws.root)
                    for path in files:
                        forget_file(path)
                    if files:
                        active().reload()
                active().manifest()
                load_plugins(workspace=ws.root, allow_files=plugins, restricted=folder.restricted)
                loaded.folder, loaded.trust_stamp, loaded.files = folder, stamp, plugins
            self._latest = folder
            link.session_update(scripts=scripts, plugins=plugins, following=folder.mode in ("follow", "sticky"))

    def home(self) -> Workspace:
        """The workspace the server started in, before any cad_session choice: over HTTP, cad_session may move only
        inside it or its settings.allow_roots."""
        if self._home is None:
            self._home = decide_workspace(self.explicit, None)
        return self._home

    def _via(self) -> str:
        return "jsonl" if self.transport == "jsonl" else "mcp"

    def _assumed(self, folder: _Folder) -> tuple[Path, str] | None:
        """For link.assume. A client whose choices are not kept (for_client) cannot name a folder, only its server can."""
        channel = self._via() if self.keeps_choices else "server"
        return None if folder.named and not folder.ws.is_default else (folder.ws.root, channel)

    def http(self) -> bool:
        """True for the streamable-http transport (scripts and workspace plugins off unless allowed)."""
        return self.transport in HTTP_TRANSPORTS

    def _setting(self, name: str, ws: Workspace | None = None) -> bool:
        try:
            from cad_for_ai.core.config import load_settings

            return bool(getattr(load_settings((ws or self.workspace()).root), name))
        except Exception:  # noqa: BLE001 - an unreadable config is reported by the calls themselves
            return False

    def scripts_allowed(self, ws: Workspace | None = None) -> bool:
        """model.script may run: HTTP only with --allow-scripts; stdio and jsonl unless settings.allow_scripts is
        false."""
        allowed = self._allow_scripts if self._allow_scripts is not None else not self.http()
        return allowed and self._setting("allow_scripts", ws)

    def plugins_allowed(self, ws: Workspace | None = None) -> bool:
        """Workspace plugin files load: HTTP only with --allow-plugins; else unless settings.allow_plugins is false."""
        allowed = self._allow_plugins if self._allow_plugins is not None else not self.http()
        return allowed and self._setting("allow_plugins", ws)

    def start(self) -> None:
        """Make the workspace the session layer, load plugins by policy and warm the registry (manifest first, so
        workspace plugin files stay out of the per-user manifest)."""
        with self._scope(startup=True) as folder:
            if self._home is None:
                self._home = folder.ws
                self._pin = folder.ws.root if folder.mode == "pinned" else None
            self._session_layer(folder.ws.root)

    def close(self) -> None:
        """Cancel running calls and stop the call threads and the worker pool, if one was started."""
        self.runner.shutdown()
        with contextlib.suppress(Exception):
            from cad_for_ai.runner.pool import shutdown_pool

            shutdown_pool(wait=False)

    def note_client(self, name: str | None, version: str | None) -> None:
        """Keep the client's initialize clientInfo (the first one seen)."""
        if self.client is None and (name or version):
            from cad_for_ai.core import link

            self.client = ClientInfo(name, version)
            link.note_client(name, version)

    def workspace_note(self, ws: Workspace | None = None) -> str:
        """The workspace as the first response states it: its path, marked when it is the per-user default."""
        from cad_for_ai.core.workspace import folder_label

        return folder_label(ws or self.workspace())

    def announce(self, folder: _Folder | None = None) -> str | None:
        """Repeat the workspace note after every project change."""
        from cad_for_ai.core import link

        current = folder or self._folder.get() or self._latest
        if current is None:
            return None
        ws = current.ws
        with self._announce_lock:
            old = self._announced_root
            changed = old is not None and old != ws.root and not link.same_folder(old, ws.root)
            self._announced_root = ws.root
            if self.announced and not changed:
                return None
            if changed and old is not None:
                self._last_change = (old, ws.root)
                self._viewer_seen = None
            self.announced = True
        return self.workspace_note(ws)

    def forget_replies(self) -> None:
        """Take back what replies have said about the folder. A server that sets itself up with configure() before a
        client connects has told nobody yet."""
        from cad_for_ai.core.workspace import Told

        self.announced, self._told = False, Told()
        self._announced_root = self._last_change = None

    @property
    def announced_root(self) -> Path | None:
        return self._announced_root

    def _viewer_hint(self, folder: _Folder | None) -> str | None:
        from cad_for_ai.core import link

        if folder is None:
            return None
        with self._announce_lock:
            hint, self._viewer_seen = link.viewer_hint(folder.ws.root, self._viewer_seen)
            return hint

    def _folder_warnings(self, folder: _Folder | None) -> list[dict[str, str]]:
        from cad_for_ai.core.workspace import folder_notes

        if folder is None:
            return []
        via = self._via()
        return folder_notes(folder.ws, folder.mode, folder.restricted, named=folder.named, told=self._told, via=via)[1]

    def with_note(self, text: str) -> str:
        """Prefix a text answer with "workspace: ..." when it is the session's first response."""
        note = self.announce()
        folder = self._folder.get() or self._latest
        hint = self._viewer_hint(folder)
        lines = [f"workspace: {note}"] if note else []
        if note and self._last_change is None:  # after a change the next envelope explains it (W_FOLDER_CHANGED)
            lines += [f"{w['code']}: {w['msg']}" for w in self._folder_warnings(folder)]
        return "".join(line + "\n" for line in [*lines, *([hint] if hint else [])]) + text

    # -- errors --------------------------------------------------------------------------------------------------
    def error_text(self, label: str, err: CadError) -> str:
        """An ok=false envelope (<= 120 tokens), with the workspace note on a first response."""
        from cad_for_ai.cli.format import error_envelope

        env = error_envelope(label, err)
        return self.render(env)

    # -- find and describe ---------------------------------------------------------------------------------------
    @_text_request
    def find(self, query: str = "", namespace: str = "", include_planned: bool = False, limit: int = 15) -> str:
        """Empty query and namespace: the namespace map (with include_planned, also the names of the reserved ops of
        shipped namespaces). Otherwise one signature line per op, best first; planned ops (include_planned) name
        their known providers; a query that matches only planned ops says so."""
        from cad_for_ai.core.registry import active

        reg = active()
        query = (query or "").strip()
        namespace = (namespace or "").strip()
        if not query and not namespace:
            return self.with_note(namespace_map(reg, planned=bool(include_planned)))
        rows = max(1, int(limit)) if query else max(100, int(limit))
        entries = reg.find(query, namespace=namespace, planned=bool(include_planned), limit=rows)
        if not entries:
            planned = [] if include_planned else reg.find(query, namespace=namespace, planned=True, limit=rows)
            names = [e.name for e in planned if e.stability == "planned"][:3]
            if names:
                return self.with_note(
                    f"no shipped op matches; planned: {' '.join(names)} (cad_find(query, include_planned=true))"
                )
            return self.with_note("no op matches; cad_find('') lists the namespaces")
        lines = []
        for e in entries:
            line = e.search_line()
            if e.stability == "planned":
                providers = known_providers(e.name)
                if providers:
                    line += f" (providers: {'; '.join(providers[:2])})"
                elif "[planned]" not in line:
                    line += " [planned]"
            lines.append(line)
        return self.with_note("\n".join(lines))

    @_text_request
    def describe(self, op: str, schema: bool = False, examples: bool = False, format: str = "text") -> str:
        """Return the CLI description or one structured object, including first-response metadata."""
        from cad_for_ai.core.errors import CadError
        from cad_for_ai.core.registry import active

        try:
            if format == "json":
                registry = active()
                description = registry.describe(op)
                doc = description.as_dict(schema=bool(schema))
                if not examples:
                    doc["examples"] = doc["examples"][:1]
                folder = self._folder.get() or self._latest
                if note := self.announce():
                    doc.setdefault("meta", {})["workspace"] = note
                    if self._last_change is None and (warnings := self._folder_warnings(folder)):
                        doc["warn"] = warnings
                if hint := self._viewer_hint(folder):
                    doc.setdefault("meta", {})["viewer"] = hint
                return json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            if format != "text":
                raise CadError("E_PARAM_RANGE", "unknown description format", "use text or json", param="format")
            text = describe_text(op, schema=bool(schema), examples=bool(examples))
        except CadError as err:
            return self.error_text(op, err)
        return self.with_note(text)

    # -- calls ---------------------------------------------------------------------------------------------------
    def options(
        self, detail: str = "normal", fields: Sequence[str] | None = None, since: str | None = None
    ) -> CallOptions:
        """CallOptions of a tool call in the session's workspace (detail and budget from settings when absent)."""
        from cad_for_ai.core.errors import CadError
        from cad_for_ai.core.execute import CallOptions

        if detail not in _DETAILS:
            raise CadError(
                "E_PARAM_RANGE",
                f"detail must be summary, normal or full, not {detail!r}",
                "pass one of allowed",
                param="detail",
                allowed=list(_DETAILS),
            )
        if isinstance(fields, str):
            fields = [f.strip() for f in fields.split(",") if f.strip()]
        folder = self._folder.get() or self._resolve()
        return CallOptions(
            detail=detail,  # type: ignore[arg-type]
            fields=tuple(fields or ()),
            since=since or None,
            workspace=folder.ws.root,
            workspace_mode=folder.mode,
            restricted=folder.restricted,
        )

    def _check_scripts(self, names: Sequence[str]) -> None:
        from cad_for_ai.core.errors import CadError
        from cad_for_ai.core.registry import active

        if self.scripts_allowed(self.workspace()):
            return
        for name in names:
            try:
                resolved = active().get(name).name
            except CadError:
                continue  # unknown ops are reported by execute
            if resolved in SCRIPT_OPS:
                fix = "restart the server with --allow-scripts, or use the stdio transport"
                own = self.http() and not self._allow_scripts  # this server itself keeps them off (http_switches)
                off = os.environ.get("CADFORAI_ALLOW_SCRIPTS", "").strip().lower() in ("0", "false", "off", "no")
                if off and not own:
                    fix = "ask the user to allow Python scripts for this AI app in the CAD_For_AI viewer (Connect your AI), then restart this app's MCP server"
                elif not own and (folder := self._folder.get()) and folder.restricted:
                    fix = "ask the user to review and trust this folder in the CAD_For_AI viewer"
                raise CadError(
                    "E_SCRIPTS_DISABLED",
                    f"{resolved} is off for this server ({self.transport})",
                    fix,
                    param="op",
                )

    @_request
    def start_call(
        self,
        op: str,
        params: Mapping[str, Any] | None = None,
        detail: str = "normal",
        fields: Sequence[str] | None = None,
        since: str | None = None,
    ) -> CallRecord:
        """Check the call (multi-call split, script policy, options) and start it in a thread; CadError for a
        malformed call."""
        from cad_for_ai.core import link
        from cad_for_ai.core.errors import CadError
        from cad_for_ai.core.execute import client_session, split_multicall

        names = [n.strip() for n in str(op or "").split(",") if n.strip()]
        if not names:
            raise CadError("E_OP_UNKNOWN", "no op named", "pass op, e.g. measure.mass", param="op")
        if params is not None and not isinstance(params, Mapping):
            raise CadError(
                "E_PARAM_TYPE", "params must be an object of name: value", 'pass {"name": value}', param="params"
            )
        opts = self.options(detail, fields, since)
        self._check_scripts(names)
        values = dict(params or {})
        multi = len(names) > 1
        pairs = split_multicall(names, values) if multi else [(names[0], values)]
        self._check_plugins(pairs)
        label = ",".join(names)
        folder = self._folder.get()

        def render(result: Any, note: str | None) -> str:
            envs = result if isinstance(result, list) else [result]
            texts = [self.render(env, note if i == 0 else None, folder=folder) for i, env in enumerate(envs)]
            return "[" + ",".join(texts) + "]" if multi else texts[0]

        record = CallRecord(label, render)
        record.folder = folder
        record.inline_images = not multi and bool(values.get("inline")) and _resolves_to(names[0], "view.render")
        layer, assumed = self._layer(self.workspace().root), link.assumed()

        def work(rec: CallRecord) -> Any:  # in a thread that knows nothing of this request
            envs = []
            for i, (name, p) in enumerate(pairs):
                hook = _scaled(rec, i, len(pairs))
                with client_session(*layer), link.assume(assumed):
                    envs.append(self._execute(name, p, opts, rec, hook))
            return envs if multi else envs[0]

        return self.runner.start(record, work)

    @_request
    def start_run(
        self,
        pipeline: str | Mapping[str, Any] | None = None,
        steps: Mapping[str, Any] | None = None,
        vars: Mapping[str, Any] | None = None,
        only: Sequence[str] | None = None,
    ) -> CallRecord:
        """Start a pipeline run (design.run of WP-pipeline): a file path, inline YAML/JSON text, or a steps
        mapping; scripts are refused by policy as in start_call."""
        from cad_for_ai.core.errors import CadError

        if pipeline is None and steps is None:
            raise CadError(
                "E_PARAM_MISSING", "cad_run needs pipeline or steps", "pass a pipeline file or steps", param="pipeline"
            )
        if pipeline is not None and steps is not None:
            raise CadError("E_PARAM_CONFLICT", "pass pipeline or steps, not both", "drop one of them", param="steps")
        if isinstance(pipeline, Mapping):  # inline JSON text that the MCP layer already parsed
            doc: Any = dict(pipeline)
            pipeline = json.dumps(doc)
        else:
            doc = steps if steps is not None else self._pipeline_doc(pipeline or "")
        if not self.scripts_allowed(self.workspace()):
            self._check_scripts(_pipeline_ops(doc))
        params: dict[str, Any] = {}
        if pipeline is not None:
            params["pipeline"] = pipeline
        if steps is not None:
            params["steps"] = dict(steps)
        if vars:
            params["vars"] = dict(vars)
        if only:
            params["only"] = list(only)
        return self.start_call("design.run", params)

    def _pipeline_doc(self, pipeline: str) -> Any:
        """The parsed pipeline text or workspace file (for the script policy); None when it cannot be read."""
        text = pipeline
        if "\n" not in pipeline and not pipeline.lstrip().startswith(("{", "cadforai:")):
            try:
                path = self.workspace().path_in(pipeline)
                text = path.read_text(encoding="utf-8")
            except Exception:  # noqa: BLE001 - design.run reports unreadable files itself
                return None
        try:
            return json.loads(text)
        except ValueError:
            pass
        try:
            import yaml

            return yaml.safe_load(text)
        except Exception:  # noqa: BLE001 - not YAML either: design.run reports it
            return None

    def _check_plugins(self, pairs: Sequence[tuple[str, Mapping[str, Any]]]) -> None:
        """Refuse a call of design.run, design.search or design.sweep whose pipeline, or a pipeline nested in its
        steps, has a plugins: list (design.run imports those Python files): always for a pipeline given in the call
        itself (section 6: call arguments cannot add plugin paths), and for workspace pipeline files unless
        workspace plugins may load (plugins_allowed). A nested pipeline given by a $ reference or an expression
        cannot be read beforehand: refused unless plugins may load. E_SCRIPTS_DISABLED, param pipeline."""
        allowed = self.plugins_allowed(self.workspace())
        todo: list[tuple[Any, Any, bool, int]] = []
        for name, params in pairs:
            if _resolves_to(name.split("@")[0], *PIPELINE_OPS):
                pipe = params.get("pipeline", self.defaults.get("pipeline"))
                todo.append((pipe, params.get("steps", self.defaults.get("steps")), True, 0))
        seen: set[str] = set()
        while todo:
            pipe, steps, from_call, depth = todo.pop()
            if depth > _MAX_NESTING:
                if not allowed:
                    raise self._plugins_refused(f"a pipeline nested over {_MAX_NESTING} deep", None, from_call=False)
                continue
            doc, origin_call, label = self._pipeline_source(pipe, from_call, allowed, seen)
            if isinstance(doc, Mapping):
                plugins = doc.get("plugins")
                if plugins and (origin_call or not allowed):
                    raise self._plugins_refused(label, plugins, from_call=origin_call)
                todo += [(w.get("pipeline"), w.get("steps"), origin_call, depth + 1) for w in _nested_runs(doc)]
            if steps is not None:
                todo += [(w.get("pipeline"), w.get("steps"), from_call, depth + 1) for w in _nested_runs(steps)]

    def _pipeline_source(self, pipe: Any, from_call: bool, allowed: bool, seen: set[str]) -> tuple[Any, bool, str]:
        """(document, given in the call, label) of a pipeline value: a mapping, JSON or YAML text, or a workspace
        file (read once; unreadable files are left to design.run, which reports them)."""
        if isinstance(pipe, Mapping):
            return pipe, from_call, "the pipeline"
        if not isinstance(pipe, str) or not pipe.strip():
            return None, from_call, ""
        text = pipe.strip()
        if text.startswith(("$", "=")):
            if not allowed:
                raise self._plugins_refused(f"the nested pipeline {text[:40]}", None, from_call=False)
            return None, from_call, ""
        if "\n" in text or text.startswith(("{", "cadforai:")):
            return self._pipeline_doc(text), from_call, "the pipeline"
        try:
            path = self.workspace().path_in(text)
        except Exception:  # noqa: BLE001 - outside the workspace: design.run reports E_PATH_OUTSIDE itself
            return None, False, text
        key = os.path.normcase(str(path))
        if key in seen:
            return None, False, text
        seen.add(key)
        return self._pipeline_doc(str(path)), False, f"pipeline file {text}"

    def _plugins_refused(self, label: str, plugins: Any, *, from_call: bool) -> CadError:
        from cad_for_ai.core.errors import CadError

        if plugins is None:
            return CadError(
                "E_SCRIPTS_DISABLED",
                f"{label} cannot be checked for plugins: files, which are off for this server ({self.transport})",
                "name the pipeline file directly, or restart the server with --allow-plugins",
                param="pipeline",
            )
        names = plugins if isinstance(plugins, (list, tuple)) else [plugins]
        files = ", ".join(str(p) for p in names)[:80]
        if from_call:
            fix = (
                "save the pipeline as a *.cadforai.json file of the workspace and pass its name, or drop plugins:"
                if self.plugins_allowed()
                else "drop plugins:, or restart the server with --allow-plugins and use a workspace pipeline file"
            )
            msg = f"{label} lists plugins: ({files}); a pipeline given in a call cannot add plugin files"
            return CadError("E_SCRIPTS_DISABLED", msg, fix, param="pipeline")
        return CadError(
            "E_SCRIPTS_DISABLED",
            f"{label} lists plugins: ({files}), which are off for this server ({self.transport})",
            "restart the server with --allow-plugins, or drop plugins: from the file",
            param="pipeline",
        )

    def _execute(
        self, name: str, params: Mapping[str, Any], opts: CallOptions, record: CallRecord, hook: Callable[..., None]
    ) -> Envelope:
        """Run one op in this thread, confined to the workspace, with the record's progress and cancel hooks."""
        from cad_for_ai.core import link
        from cad_for_ai.core import workspace as wsmod
        from cad_for_ai.core.execute import execute
        from cad_for_ai.runner import task_hooks

        channel = self._via()
        with link.via(channel), wsmod.confined(self.confine), task_hooks(on_progress=hook, cancel=record.cancel_event):
            return execute(name, dict(params), opts)

    def render(self, env: Envelope, note: str | None = None, *, folder: _Folder | None = None) -> str:
        """The envelope as the CLI would print it with the call's options; `note` (or the first response's
        announcement) becomes meta.workspace."""
        from cad_for_ai.core.render import render_dict

        folder = folder or self._folder.get() or self._latest
        full: dict[str, Any] = dict(env.full or json.loads(env.to_json("full")))
        with self._announce_lock:
            note = note if note is not None else self.announce(folder)
            hint = self._viewer_hint(folder)
            notices = []
            if self._last_change:
                old, new = self._last_change
                notices.append(
                    {
                        "code": "W_FOLDER_CHANGED",
                        "msg": f"the CAD tools moved from {old.as_posix()} to {new.as_posix()} because the user opened another folder in the CAD_For_AI viewer. Re-check model names, refs and note ids.",
                    }
                )
                self._last_change = None
                self._told.folder = new
            notices.extend(self._folder_warnings(folder))
            if notices:
                full["warn"] = [*notices, *(full.get("warn") or [])]
        opts = env.render_options or {}
        since = opts.get("since")
        rendered = render_dict(
            full,
            detail=opts.get("detail", "normal"),
            budget_tokens=opts.get("budget_tokens"),
            fields=tuple(opts.get("fields") or ()),
            since=since if isinstance(since, Mapping) else None,
        )
        # These labels describe this response, even for an error, a field projection or a cached result.
        if note:
            rendered.setdefault("meta", {})["workspace"] = note
        if hint:
            rendered.setdefault("meta", {})["viewer"] = hint
        return dumps(rendered)

    def result_text(self, record: CallRecord) -> str:
        """The answer of a finished call: its envelope(s), or an E_INTERNAL envelope when the thread failed."""
        exc = record.future.exception()
        if exc is not None:
            from cad_for_ai.core.errors import wrap

            return self.error_text(record.label, wrap(exc, op=record.label))
        return record.render(record.future.result(), None)

    def job_handle(self, record: CallRecord) -> str:
        """{"job": "j:...", "op", "state", "progress", "note"}: the call goes on as a server job."""
        self.jobs.add(record)
        out = record.status()
        out.pop("elapsed_s", None)
        out["hint"] = "cad_job(job, 'wait')"
        note = self.announce(record.folder)
        if note:
            out["workspace"] = note
        return dumps(out)

    def images(self, record: CallRecord) -> list[bytes]:
        """The PNG files of a finished view.render inline=true call."""
        if not record.inline_images or not record.done() or record.future.exception() is not None:
            return []
        env = record.future.result()
        if not getattr(env, "ok", False):
            return []
        root = (record.folder.ws if record.folder else self.workspace()).root
        out = []
        for rel in (env.files or {}).values():
            path = root / rel
            if path.suffix.lower() == ".png" and path.is_file():
                out.append(path.read_bytes())
        return out

    # -- jobs ----------------------------------------------------------------------------------------------------
    @_text_request
    def job(self, job: str = "", action: str = "status", timeout_s: float = 30.0) -> str:
        """status | wait | result | cancel | list of server jobs and of the workspace's runner jobs."""
        from cad_for_ai.core.errors import CadError

        actions = ("status", "wait", "result", "cancel", "list")
        if action not in actions:
            return self.error_text(
                "cad_job",
                CadError(
                    "E_PARAM_RANGE",
                    f"unknown action {action!r}",
                    "pass one of allowed",
                    param="action",
                    allowed=list(actions),
                ),
            )
        if action == "list":
            return self.with_note(dumps(self._job_list()))
        if not job:
            return self.error_text(
                "cad_job", CadError("E_PARAM_MISSING", "job is missing", "pass the j:<hex> id", param="job")
            )
        record = self.jobs.get(job)
        try:
            if record is not None:
                return self._server_job(record, action, timeout_s)
            return self._runner_job(job, action, timeout_s)
        except CadError as err:
            return self.error_text("cad_job", err)

    def _server_job(self, record: CallRecord, action: str, timeout_s: float) -> str:
        if action == "cancel":
            record.cancel()
            record.wait(min(5.0, max(0.0, float(timeout_s))))
        elif action == "wait":
            record.wait(max(0.0, float(timeout_s)))
        if record.done() and action in ("wait", "result"):
            return self.result_text(record)
        return self.with_note(dumps(record.status()))

    def _runner_job(self, jid: str, action: str, timeout_s: float) -> str:
        from cad_for_ai.runner import jobs

        root = self.workspace().root
        if action == "cancel":
            st = jobs.cancel(jid, workspace=root)
            return self.with_note(dumps(_job_status(st)))
        if action in ("wait", "result"):
            answer = jobs.wait(jid, max(0.0, float(timeout_s)) if action == "wait" else 0.0, workspace=root)
            if isinstance(answer, jobs.JobStatus):
                return self.with_note(dumps(_job_status(answer)))
            return self.render(answer)
        return self.with_note(dumps(_job_status(jobs.status(jid, workspace=root))))

    def _job_list(self) -> dict[str, Any]:
        rows: list[list[Any]] = []
        for record in self.jobs.all():
            st = record.status()
            rows.append([st["job"], st["op"], st["state"], st["progress"], "server"])
        with contextlib.suppress(Exception):
            from cad_for_ai.core.workspace import using
            from cad_for_ai.runner import jobs

            with using(self.workspace()):
                for st in jobs.list_jobs()[:20]:
                    rows.append([st.id, st.op, st.state, round(st.progress, 3), "runner"])
        return {"cols": ["job", "op", "state", "progress", "kind"], "rows": rows}

    # -- show and session ----------------------------------------------------------------------------------------
    @_text_request
    def show(self, ref: str, path: str = "", page: int = 0) -> str:
        """api.show (r:ID, j:ID, a model, ws) as compact JSON; server jobs show their status."""
        from cad_for_ai.api import show
        from cad_for_ai.core import workspace as wsmod
        from cad_for_ai.core.errors import CadError

        record = self.jobs.get(ref) if isinstance(ref, str) else None
        if record is not None:
            if path == "result" and record.done():
                return self.result_text(record)
            return self.with_note(dumps(record.status()))
        try:
            with wsmod.confined(self.confine):
                answer = show(ref, path or "", int(page or 0))
        except CadError as err:
            return self.error_text(f"show {ref}", err)
        return self.with_note(dumps(answer))

    def _workspace_target(self, text: str) -> Path:
        """The directory cad_session(workspace=text) moves to (relative to the current workspace), created when
        missing. Over HTTP it must lie inside the start workspace or its settings.allow_roots (E_PATH_OUTSIDE);
        a file, or a directory that cannot be created, is E_PARAM_RANGE."""
        from cad_for_ai.core import link
        from cad_for_ai.core.errors import CadError

        target = Path(text).expanduser()
        if not target.is_absolute():
            target = self.workspace().root / target
        target = Path(os.path.abspath(target))
        if error := link.check_call(target, "chosen", pin=self._pin):
            raise error  # before mkdir or any change to the session
        if self.http():
            try:
                self.home().path_in(target)
            except CadError as err:
                if err.code != "E_PATH_OUTSIDE":
                    raise  # an unreadable cadforai.json says so itself
                raise CadError(
                    "E_PATH_OUTSIDE",
                    f"{target.as_posix()} lies outside the workspace this server started in",
                    "over HTTP cad_session moves only inside that workspace or its allow_roots; restart the server "
                    "with --ws for another one",
                    param="workspace",
                ) from err
            if self.plugins_allowed() and not link.same_folder(target, self.workspace().root):
                raise CadError(  # another client's call could run the other folder's operation of the same name
                    "E_PATH_OUTSIDE",
                    "plugin files are on (--allow-plugins) and loaded for the whole server, so its clients share one folder",
                    f"start another server with --ws {target.as_posix()}",
                    param="workspace",
                )
        if target.exists() and not target.is_dir():
            raise CadError(
                "E_PARAM_RANGE", f"{target.as_posix()} is a file", "pass a directory as workspace", param="workspace"
            )
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise CadError(
                "E_PARAM_RANGE",
                f"workspace {target.as_posix()} cannot be created: {exc.strerror or exc}",
                "pass an existing directory, or one whose parent exists and is writable",
                param="workspace",
            ) from exc
        return target

    def configure(
        self,
        workspace: str | None = None,
        defaults: Mapping[str, Any] | None = None,
        expose: Sequence[str] | None = None,
    ) -> tuple[str, list[str]]:
        """cad_session: set the workspace and default params, expose ops; returns (answer, newly exposed ops). The
        answer always states the workspace path. A new workspace is created when missing; one that cannot be (or,
        over HTTP, one outside the start workspace and its allow_roots) is refused and the previous one kept. So is
        a choice of a client that sends no session number (for_client): it would reach other clients."""
        from cad_for_ai.core import link
        from cad_for_ai.core.errors import CadError
        from cad_for_ai.core.registry import active

        added: list[str] = []
        target: Path | None = None
        previous = self.chosen, self.following
        try:
            if defaults is not None and not isinstance(defaults, Mapping):
                raise CadError("E_PARAM_TYPE", "defaults must be an object", 'pass {"name": value}', param="defaults")
            if not self.keeps_choices:
                self._refuse_choices(workspace, defaults)
            if workspace is not None and str(workspace).strip():
                target = self._workspace_target(str(workspace))
                self.following = link.is_ai_folder(target)
                self.chosen = None if self.following else target
            elif self.chosen is not None and link.check_call(self.chosen, "chosen", pin=self._pin):
                self.chosen, self.following = None, True
            with self._scope() as folder:
                ws = folder.ws
                for name in expose or ():
                    spec = active().get(str(name))
                    if spec.stability == "planned":
                        raise CadError(
                            "E_NOT_IMPLEMENTED", f"{spec.name} is planned", "expose an implemented op", param="expose"
                        )
                    if spec.name not in self.exposed and spec.name not in added:
                        added.append(spec.name)
                for key, value in (defaults or {}).items():
                    if value is None:
                        self.defaults.pop(str(key), None)
                    else:
                        self.defaults[str(key)] = value
                self.exposed.extend(added)
                self._session_layer(ws.root)
                scripts, plugins = self.scripts_allowed(ws), self.plugins_allowed(ws)
        except CadError as err:
            if (self.chosen, self.following) != previous:
                self.chosen, self.following = previous
                with contextlib.suppress(CadError):
                    self.start()
            return self.error_text("cad_session", err), []
        out: dict[str, Any] = {"workspace": ws.root.as_posix(), "default": ws.is_default}
        out["defaults"] = dict(self.defaults)
        out["exposed"] = list(self.exposed)
        out["transport"] = self.transport
        out["scripts"] = scripts
        out["plugins"] = plugins
        if self.client is not None:
            out["client"] = {"name": self.client.name, "version": self.client.version}
        self.announce(folder)
        if target is not None:  # nothing is left to say about the folder, unless it is another one than asked for
            self.asked = target
            self._last_change = None
            self._told.folder = ws.root if link.same_folder(target, ws.root) else None
        if self._last_change is None and (warnings := self._folder_warnings(folder)):
            out["warn"] = warnings
        return dumps(out), added

    def _refuse_choices(self, workspace: str | None, defaults: Mapping[str, Any] | None) -> None:
        from cad_for_ai.core import link
        from cad_for_ai.core.errors import CadError

        param = "defaults" if any(value is not None for value in (defaults or {}).values()) else None
        here = self.workspace().root
        if workspace is not None and str(workspace).strip() and not link.same_folder(here / str(workspace), here):
            param = "workspace"
        if param is not None:
            raise CadError(
                "E_PARAM_CONFLICT",
                "this client sends no session number (Mcp-Session-Id), so its choice would also reach other clients",
                "pass the parameters with each call; for another folder start a server with --ws DIR",
                param=param,
            )


# ---------------------------------------------------------------------------------------------------------------
# helpers


def _packed(items: Sequence[str], sep: str = "  ", first: str = "") -> list[str]:
    """Items joined into lines of at most _MAP_WIDTH characters (the first line starts with `first`)."""
    lines: list[str] = []
    current = ""
    for item in items:
        if not current:
            current = (first if not lines else "") + item
            continue
        candidate = current + sep + item
        if len(candidate) > _MAP_WIDTH:
            lines.append(current)
            current = item
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def namespace_map(reg: Any, planned: bool = False) -> str:
    """The namespace map of `cadforai ops`: shipped namespaces with op counts, then the planned ones; with
    `planned`, also the names of the reserved ops of shipped namespaces."""
    rows = reg.namespaces()
    shipped = [r for r in rows if r.status != "planned" or r.ops]
    planned_only = [r.namespace for r in rows if r.status == "planned" and not r.ops]
    reserved = sorted(name for r in shipped for name in r.planned)
    lines = _packed([f"{r.namespace} {r.ops}" for r in shipped])
    if not planned_only and not reserved:
        return "\n".join([*lines, "planned: none"])
    if planned:
        tail = f"(+{len(reserved)} reserved ops in shipped namespaces, below)"
    else:
        tail = f"(+{len(reserved)} reserved ops in shipped namespaces: cad_find('', include_planned=true))"
    lines.append(f"planned: {' '.join(planned_only)} {tail}" if planned_only else f"planned: {tail}")
    if planned and reserved:
        lines += _packed(reserved, sep=" ", first="reserved: ")
    return "\n".join(lines)


def describe_text(name: str, *, schema: bool = False, examples: bool = False) -> str:
    """The describe text of an op (core Describe.text). With schema=True the core's json.dumps of its read-only
    schema mapping fails (core issue impl-agent/C4): the text is then rendered without it and the schema line is
    appended from a plain copy. CadError (unknown op) propagates."""
    from cad_for_ai.core.registry import active

    described = active().describe(name)
    try:
        return str(described.text(schema=schema, examples=examples))
    except TypeError:
        if not schema:
            raise
    text = str(described.text(examples=examples))
    return text + "\nschema   " + json.dumps(_plain(described.schema), separators=(",", ":"))


def _plain(node: Any) -> Any:
    """A JSON-ready copy: mappings (mappingproxy included) to dicts, tuples to lists."""
    if isinstance(node, Mapping):
        return {str(k): _plain(v) for k, v in node.items()}
    if isinstance(node, (list, tuple)):
        return [_plain(v) for v in node]
    return node


def known_providers(name: str, index: Any = None) -> list[str]:
    """Install hints ("pip install <dist> (kit <status>)") of the plugins implementing a reserved contract, from the
    plugin index snapshot data/plugin_index.json (WP-plugins, section 7.4) or the given index document."""
    if index is None:
        path = Path(__file__).resolve().parent.parent / "data" / "plugin_index.json"
        try:
            index = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
    rows = index.get("plugins", index) if isinstance(index, Mapping) else index
    out = []
    for row in rows if isinstance(rows, list) else ():
        if isinstance(row, Mapping) and name in (row.get("implements") or ()):
            dist = row.get("pypi") or row.get("distribution") or row.get("name")
            kit = row.get("kit")
            out.append(f"pip install {dist}" + (f" (kit {kit})" if kit else ""))
    return out


def _resolves_to(name: str, *targets: str) -> bool:
    """True when op `name` (or alias) resolves to one of `targets`."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.registry import active

    try:
        return bool(active().get(name).name in targets)
    except CadError:
        return False


def _nested_runs(node: Any) -> list[Mapping[str, Any]]:
    """The `with` mappings of every design.run, design.search or design.sweep step in a pipeline document or steps
    mapping (those steps are not descended into: their pipelines are followed one level deeper). A `with` given as a
    $ reference becomes {"pipeline": <the reference>}, which cannot be read beforehand."""
    found: list[Mapping[str, Any]] = []

    def walk(item: Any) -> None:
        if isinstance(item, Mapping):
            op = item.get("op")
            if isinstance(op, str) and _resolves_to(op.split("@")[0], *PIPELINE_OPS):
                params = item.get("with")
                if isinstance(params, Mapping):
                    found.append(params)
                elif isinstance(params, str):
                    found.append({"pipeline": params})
                return
            for value in item.values():
                walk(value)
        elif isinstance(item, (list, tuple)):
            for value in item:
                walk(value)

    walk(node)
    return found


def _scaled(record: CallRecord, index: int, count: int) -> Callable[[float, str], None]:
    """The progress hook of op `index` of a multi-call: its fraction scaled into the whole."""
    if count <= 1:
        return record.on_progress

    def hook(frac: float, note: str = "") -> None:
        record.on_progress((index + max(0.0, min(1.0, float(frac)))) / count, note)

    return hook


def _pipeline_ops(doc: Any) -> list[str]:
    """Every "op" value of a pipeline document or steps mapping (nested lists and mappings searched)."""
    found: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, Mapping):
            value = node.get("op")
            if isinstance(value, str):
                found.append(value.split("@")[0])
            for v in node.values():
                walk(v)
        elif isinstance(node, (list, tuple)):
            for v in node:
                walk(v)

    walk(doc)
    return found


def _job_status(st: Any) -> dict[str, Any]:
    out = {"job": st.id, "op": st.op, "state": st.state, "progress": round(float(st.progress), 3)}
    if st.of > 1:
        out["done"], out["of"] = st.done, st.of
    if st.current:
        out["current"] = st.current
    if st.result:
        out["result"] = st.result
    if st.error:
        out["error"] = st.error
    return out
