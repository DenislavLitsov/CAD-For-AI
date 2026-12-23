"""`cadforai serve mcp` (section 6): seven tools whatever the number of ops, resources, prompts and exposed ops.

Tools: cad_find, cad_describe, cad_call, cad_run, cad_job, cad_show, cad_session. They are async; blocking work runs
in threads. cad_call and cad_run start the call in a thread of the AgentSession (serve/session.py: in this process,
confined to the workspace, with runner task hooks) and wait up to wait_s: the op's ctx.progress becomes MCP progress
notifications, a client cancellation of the request sets the call's cancel event (ctx.check_cancel raises
E_CANCELLED), and a call still running after wait_s is answered with {"job": "j:..."} and goes on as a server job.
Every answer is text: the compact envelope JSON or a text block (structured_output=False); view.render with
inline=true adds its PNGs as images, the only image output. cad_session(expose=[...]) adds an op as a direct tool
named like the op with "_" for "." and emits tools/list_changed.

Resources: cadforai://docs/{topic}, cadforai://ops/{name}, cadforai://errors/{code}, cadforai://ws/out/{+path}
(a produced file by its envelope path or bare name), cadforai://ws/results/{id}. Prompts: design_loop(goal),
independent_review(model, process), new_plugin(need).
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import inspect
import os
import threading
import time
from collections.abc import Callable, Sequence
from typing import Any, Literal

__all__ = ["build_server", "http_switches", "serve", "wait_record"]

_ANNOTATIONS: dict[str, dict[str, bool]] = {
    "cad_find": {"read_only": True},
    "cad_describe": {"read_only": True},
    "cad_show": {"read_only": True},
    "cad_call": {"idempotent": True},
    "cad_run": {"idempotent": True},
    "cad_job": {},
    "cad_session": {},
}
_PROGRESS_EVERY_S = 0.1
_CLIENTS_KEPT = 256  # HTTP clients remembered before those that chose nothing are dropped


class _Wake:
    """Wakes an async waiter from any thread (call ended, progress moved)."""

    def __init__(self) -> None:
        self.flag = threading.Event()
        try:
            self.loop: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
            self.event: asyncio.Event | None = asyncio.Event()
        except RuntimeError:  # not on asyncio (trio): poll
            self.loop = None
            self.event = None

    def set(self) -> None:
        self.flag.set()
        if self.loop is not None and self.event is not None:
            with contextlib.suppress(RuntimeError):  # the loop has closed
                self.loop.call_soon_threadsafe(self.event.set)

    async def wait(self, timeout: float) -> None:
        if not self.flag.is_set():
            if self.event is not None:
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self.event.wait(), max(0.0, timeout))
                self.event.clear()
            else:
                import anyio

                end = time.monotonic() + max(0.0, timeout)
                while not self.flag.is_set() and time.monotonic() < end:
                    await anyio.sleep(0.02)
        self.flag.clear()


async def wait_record(record: Any, wait_s: float, ctx: Any = None, *, cancel_on_abort: bool = True) -> bool:
    """Wait up to wait_s for a call: True when it ended. Progress increases are sent to the client through ctx (at
    most every 0.1 s, each with the op's latest note; a note change alone waits for the next increase); when the
    waiting is cancelled (the client cancelled the request) the call is cancelled too."""
    from cad_for_ai.mcp import compat

    wake = _Wake()
    record.add_listener(wake.set)
    deadline = time.monotonic() + max(0.0, float(wait_s))
    sent: float | None = None  # the last progress value sent: MCP progress must increase with each notification
    sent_at = 0.0
    try:
        while True:
            if record.done():
                return True
            now = time.monotonic()
            progress, note = record.progress, record.note
            moved = (progress > 0 or bool(note)) if sent is None else progress > sent
            if ctx is not None and moved and now - sent_at >= _PROGRESS_EVERY_S:
                sent, sent_at = progress, now
                await compat.report_progress(ctx, progress, 1.0, note or None)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            await wake.wait(min(remaining, 0.25))
    except BaseException:
        if cancel_on_abort and not record.done():
            record.cancel()
        raise
    finally:
        record.remove_listener(wake.set)


async def _thread(fn: Callable[..., Any], *args: Any) -> Any:
    import anyio

    return await anyio.to_thread.run_sync(functools.partial(fn, *args))


class _Clients:
    """The AgentSession that answers a request (called with its ctx). A stdio server has one client. Over HTTP each
    client has its own, found by the session number the MCP library gives it (Mcp-Session-Id), so its folder and
    defaults apply to its calls only. Requests without a number (protocol 2026-07-28 has none) could come from
    anybody: each is answered from the start folder and names it."""

    def __init__(self, session: Any) -> None:
        self.server = session
        self.known: dict[str, Any] = {}
        self.lock = threading.Lock()

    def __call__(self, ctx: Any) -> Any:
        from cad_for_ai.mcp import compat

        own = self.server
        if own.http():
            number = compat.session_number(ctx)
            own = own.for_client(keeps_choices=False) if number is None else self._own(number)
        if own.client is None and ctx is not None:
            found = compat.client_info(ctx)
            if found is not None:
                own.note_client(*found)
        return own

    def _own(self, number: str) -> Any:
        with self.lock:
            if number not in self.known:
                if len(self.known) >= _CLIENTS_KEPT:  # never forget a choice: later calls would silently lose it
                    self.known = {n: s for n, s in self.known.items() if s.chosen or s.following or s.defaults}
                self.known[number] = self.server.for_client()
            return self.known[number]


def _annotate(fn: Callable[..., Any], ctx_class: type, **types: Any) -> Callable[..., Any]:
    """Give a tool function real annotation objects (not strings), so the mcp library finds the Context parameter
    and builds the input schema without resolving names in this module."""
    fn.__annotations__ = {**types, "ctx": ctx_class | None, "return": str}
    return fn


def _tools(who: _Clients, server: Any, ctx_class: type) -> dict[str, Callable[..., Any]]:
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.mcp import compat

    async def cad_find(query="", namespace="", include_planned=False, limit=15, ctx=None):  # type: ignore[no-untyped-def]
        return await _thread(who(ctx).find, query, namespace, include_planned, limit)

    async def cad_describe(op, schema=False, examples=False, format="text", ctx=None):  # type: ignore[no-untyped-def]
        return await _thread(who(ctx).describe, op, schema, examples, format)

    async def finish(session: Any, record: Any, wait_s: float, ctx: Any) -> Any:
        if not await wait_record(record, wait_s, ctx):
            return session.job_handle(record)
        text = await _thread(session.result_text, record)
        pictures = session.images(record)
        if pictures:
            return [text, *(compat.image(png, server) for png in pictures)]
        return text

    async def cad_call(op, params=None, detail="normal", fields=None, since=None, wait_s=30.0, ctx=None):  # type: ignore[no-untyped-def]
        session = who(ctx)
        try:
            record = await _thread(session.start_call, op, params, detail, fields, since)
        except CadError as err:
            return session.error_text(str(op), err)
        return await finish(session, record, wait_s, ctx)

    async def cad_run(pipeline=None, steps=None, vars=None, only=None, wait_s=30.0, ctx=None):  # type: ignore[no-untyped-def]
        session = who(ctx)
        try:
            record = await _thread(session.start_run, pipeline, steps, vars, only)
        except CadError as err:
            return session.error_text("design.run", err)
        return await finish(session, record, wait_s, ctx)

    async def cad_job(job="", action="status", timeout_s=30.0, ctx=None):  # type: ignore[no-untyped-def]
        session = who(ctx)
        record = session.jobs.get(job) if job else None
        if record is not None and action == "wait":
            await wait_record(record, timeout_s, None, cancel_on_abort=False)
            return await _thread(session.job, job, "result" if record.done() else "status", 0.0)
        return await _thread(session.job, job, action, timeout_s)

    async def cad_show(ref, path="", page=0, ctx=None):  # type: ignore[no-untyped-def]
        return await _thread(who(ctx).show, ref, path, page)

    async def cad_session(workspace=None, defaults=None, expose=None, ctx=None):  # type: ignore[no-untyped-def]
        text, added = await _thread(who(ctx).configure, workspace, defaults, expose)
        for op in added:
            _add_direct_tool(who, server, ctx_class, op)
        if added and ctx is not None:
            await compat.notify_tools_changed(ctx)
        return text

    str_or_none = str | None
    return {
        "cad_find": _annotate(cad_find, ctx_class, query=str, namespace=str, include_planned=bool, limit=int),
        "cad_describe": _annotate(
            cad_describe, ctx_class, op=str, schema=bool, examples=bool, format=Literal["text", "json"]
        ),
        "cad_call": _annotate(
            cad_call,
            ctx_class,
            op=str,
            params=dict[str, Any] | None,
            detail=str,
            fields=list[str] | None,
            since=str_or_none,
            wait_s=float,
        ),
        "cad_run": _annotate(
            cad_run,
            ctx_class,
            pipeline=str | dict[str, Any] | None,
            steps=dict[str, Any] | None,
            vars=dict[str, Any] | None,
            only=list[str] | None,
            wait_s=float,
        ),
        "cad_job": _annotate(cad_job, ctx_class, job=str, action=str, timeout_s=float),
        "cad_show": _annotate(cad_show, ctx_class, ref=str, path=str, page=int),
        "cad_session": _annotate(
            cad_session, ctx_class, workspace=str_or_none, defaults=dict[str, Any] | None, expose=list[str] | None
        ),
    }


def direct_tool_name(op: str) -> str:
    """The tool name of an exposed op: measure.mass -> measure_mass."""
    return op.replace(".", "_")


def _add_direct_tool(who: _Clients, server: Any, ctx_class: type, op: str) -> str:
    """Add op as a tool of its own (its parameters, with units, as the input schema); returns the tool name. Every
    argument the client sends goes to the op, so a misspelled one is E_PARAM_UNKNOWN (with retry), never dropped."""
    from cad_for_ai.core.registry import active
    from cad_for_ai.mcp import compat

    spec = active().get(op)
    schema = dict(spec.params_schema)
    props = list((schema.get("properties") or {}).keys())
    required = set(schema.get("required") or ())

    async def direct(**kwargs: Any) -> Any:
        ctx = kwargs.pop("ctx", None)
        session = who(ctx)
        params = {k: v for k, v in kwargs.items() if v is not None}
        from cad_for_ai.core.errors import CadError

        try:
            record = await _thread(session.start_call, spec.name, params)
        except CadError as err:
            return session.error_text(spec.name, err)
        if not await wait_record(record, 30.0, ctx):
            return session.job_handle(record)
        return await _thread(session.result_text, record)

    parameters = [
        inspect.Parameter(
            name,
            inspect.Parameter.KEYWORD_ONLY,
            default=inspect.Parameter.empty if name in required else None,
            annotation=Any,
        )
        for name in props
    ]
    parameters.append(
        inspect.Parameter("ctx", inspect.Parameter.KEYWORD_ONLY, default=None, annotation=ctx_class | None)
    )
    direct.__signature__ = inspect.Signature(parameters, return_annotation=str)  # type: ignore[attr-defined]
    direct.__annotations__ = {**dict.fromkeys(props, Any), "ctx": ctx_class | None, "return": str}
    name = direct_tool_name(spec.name)
    description = f"{spec.summary} (op {spec.name}; the compact JSON envelope)"
    compat.add_tool(server, direct, name=name, description=description, annotations=compat.annotations(idempotent=True))
    compat.set_tool_schema(server, name, schema)
    # arguments the op does not take reach the op, which answers E_PARAM_UNKNOWN with a retry patch, as cad_call
    compat.accept_extra_arguments(server, name)
    return name


def _resources(who: _Clients, server: Any, ctx_class: type) -> None:
    from cad_for_ai.mcp import compat, resources

    def docs(topic: str) -> str:
        return resources.read_doc(topic)

    def ops(name: str) -> str:
        return resources.read_op(name)

    def errors(code: str) -> str:
        return resources.read_error(code)

    def out(path: str, ctx: Any = None) -> str | bytes:
        return resources.read_out(who(ctx).workspace().root, path)

    def results(id: str, ctx: Any = None) -> str:
        return resources.read_result(who(ctx).workspace().root, id)

    for fn, ann in ((docs, "topic"), (ops, "name"), (errors, "code"), (out, "path"), (results, "id")):
        fn.__annotations__ = {ann: str, "return": str | bytes if fn is out else str}
        if fn in (out, results):  # files of the client's own folder
            fn.__annotations__["ctx"] = ctx_class | None
    compat.add_resource(server, "cadforai://docs/{topic}", docs, name="docs", description="Markdown docs by topic")
    compat.add_resource(server, "cadforai://ops/{name}", ops, name="ops", description="describe text of an op")
    compat.add_resource(server, "cadforai://errors/{code}", errors, name="errors", description="an error code")
    # {+path}: the files value of an envelope (.cadforai/out/<name>, with "/") reads as well as the bare name
    compat.add_resource(server, "cadforai://ws/out/{+path}", out, name="out", description="a produced file")
    compat.add_resource(
        server, "cadforai://ws/results/{id}", results, name="results", description="a full result", exempt=("id",)
    )


def _prompts(server: Any) -> None:
    from cad_for_ai.mcp import compat
    from cad_for_ai.mcp.prompts import PROMPTS

    for name, (fn, description) in PROMPTS.items():

        def make(f: Callable[..., str]) -> Callable[..., str]:
            def prompt(*args: Any, **kwargs: Any) -> str:
                return f(*args, **kwargs)

            prompt.__signature__ = inspect.signature(f)  # type: ignore[attr-defined]
            params = inspect.signature(f).parameters
            prompt.__annotations__ = {**dict.fromkeys(params, str), "return": str}
            prompt.__name__ = f.__name__
            prompt.__doc__ = f.__doc__
            return prompt

        compat.add_prompt(server, make(fn), name=name, description=description)


def build_server(session: Any, *, expose: Sequence[str] = ()) -> Any:
    """The MCP server object for an AgentSession: seven tools, resources, prompts and the exposed ops."""
    import cad_for_ai
    from cad_for_ai.mcp import compat
    from cad_for_ai.mcp.instructions import INSTRUCTIONS, SERVER_NAME, TOOLS

    server = compat.make_server(SERVER_NAME, INSTRUCTIONS, str(cad_for_ai.__version__))
    ctx_class = compat.context_class(server)
    who = _Clients(session)
    for name, fn in _tools(who, server, ctx_class).items():
        compat.add_tool(
            server, fn, name=name, description=TOOLS[name], annotations=compat.annotations(**_ANNOTATIONS[name])
        )
    _resources(who, server, ctx_class)
    _prompts(server)
    if expose:
        _, added = session.configure(expose=list(expose))
        for op in added:
            _add_direct_tool(who, server, ctx_class, op)
        session.forget_replies()
    return server


def http_switches(*, allow_scripts: bool, allow_plugins: bool) -> None:
    """Over HTTP every call of this process (nested ones, pipelines, pool workers) sees settings.allow_scripts and
    settings.allow_plugins false unless the server was started with --allow-scripts / --allow-plugins: their
    environment layers CADFORAI_ALLOW_SCRIPTS=0 and CADFORAI_ALLOW_PLUGINS=0 (the latter also makes the plugin loader
    refuse files, plugins.loader.files_allowed, so a pipeline's plugins: list cannot import them)."""
    if not allow_scripts:
        os.environ["CADFORAI_ALLOW_SCRIPTS"] = "0"
    if not allow_plugins:
        os.environ["CADFORAI_ALLOW_PLUGINS"] = "0"


def _client_gone(error: BaseException) -> bool:
    """An SDK can finish a reply after EOF inside one or more task groups."""
    import anyio

    if isinstance(error, (BrokenPipeError, ConnectionResetError, anyio.BrokenResourceError, anyio.ClosedResourceError)):
        return True
    errors = getattr(error, "exceptions", ())
    return isinstance(errors, tuple) and bool(errors) and all(_client_gone(exc) for exc in errors)


def serve(
    *,
    transport: str = "stdio",
    port: int = 8000,
    expose: Sequence[str] = (),
    allow_scripts: bool = False,
    allow_plugins: bool = False,
    workspace: str | None = None,
    stdout: Any = None,
) -> int:
    """Run the MCP server until the client disconnects; returns the exit code (E_DEP_MISSING without mcp)."""
    from cad_for_ai.cli.format import error_envelope, exit_code, format_envelope, write_line
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.stdio import protect_stdout
    from cad_for_ai.mcp import compat, dependency
    from cad_for_ai.serve.session import HTTP_TRANSPORTS, AgentSession

    out = stdout if stdout is not None else protect_stdout()
    http = transport in HTTP_TRANSPORTS
    if http:
        http_switches(allow_scripts=allow_scripts, allow_plugins=allow_plugins)
    session = AgentSession(
        workspace=workspace,
        transport=transport,
        allow_scripts=True if allow_scripts else (False if http else None),
        allow_plugins=True if allow_plugins else (False if http else None),
    )
    with contextlib.closing(session):
        try:
            session.start()
            server = build_server(session, expose=expose)
        except (ImportError, CadError) as exc:
            if isinstance(exc, ImportError):
                _, msg, fix = dependency.problem()
                exc = CadError("E_DEP_MISSING", msg, fix)
            env = error_envelope("serve mcp", exc)
            write_line(format_envelope(env))
            return exit_code(env)

        try:
            if http:
                compat.run_http(server, host="127.0.0.1", port=int(port))
            else:
                compat.run_stdio(server, out)
        except KeyboardInterrupt:
            pass
        except Exception as exc:
            # Never write an ordinary CLI error envelope onto a closed MCP stream.
            if http or not _client_gone(exc):
                raise
    return 0
