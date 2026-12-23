"""mcp 1.x / 2.x compatibility (section 6; verified on mcp 2.3): mcp >= 2 has MCPServer, mcp 1.x FastMCP.

Everything imports mcp inside functions (lazy-import rule of section 2.2). Keyword arguments the installed version
does not take are dropped after inspect.signature; ToolAnnotations takes snake_case fields on 2.x (read_only_hint,
...) and camelCase on 1.x (readOnlyHint, ...), chosen by inspecting model_fields. Tool input schemas are compacted
(no pydantic "title" keys, no "or null" unions with null defaults) so the listing stays within its token budget.
Resource templates use RFC 6570 "{+name}" for values that may contain "/" (mcp 2.x); 1.x gets "{name}". stdio is
served on an explicit stdout stream (the one core.stdio.protect_stdout returns), because after protect_stdout
descriptor 1 points at stderr.
"""

from __future__ import annotations

import contextlib
import inspect
import os
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import Any, TextIO

__all__ = [
    "accept_extra_arguments",
    "add_prompt",
    "add_resource",
    "add_tool",
    "annotations",
    "client_info",
    "context_class",
    "generation",
    "image",
    "make_server",
    "notify_tools_changed",
    "remove_tool",
    "report_progress",
    "run_http",
    "run_stdio",
    "session_number",
    "set_tool_schema",
    "tool_schemas",
]


def make_server(name: str, instructions: str, version: str) -> Any:
    """An MCPServer (mcp >= 2) or a FastMCP (mcp 1.x)."""
    try:
        from mcp.server.mcpserver import MCPServer  # mcp 2.x

        return MCPServer(name=name, instructions=instructions, version=version)
    except ImportError:
        from mcp.server.fastmcp import FastMCP  # mcp 1.x

        return FastMCP(name=name, instructions=instructions)


def generation(server: Any) -> int:
    """2 for an MCPServer, 1 for a FastMCP."""
    return 2 if type(server).__name__ == "MCPServer" else 1


def context_class(server: Any) -> type:
    """The Context class tools annotate a parameter with to receive the request context."""
    if generation(server) == 2:
        from mcp.server.mcpserver import Context

        return Context
    from mcp.server.fastmcp import Context as FastContext

    return FastContext  # type: ignore[no-any-return]


def image(data: bytes, server: Any = None) -> Any:
    """An image content item (PNG) a tool can return next to its text."""
    try:
        from mcp.server.mcpserver import Image
    except ImportError:
        from mcp.server.fastmcp import Image  # type: ignore[no-redef]
    return Image(data=data, format="png")


def annotations(*, read_only: bool = False, idempotent: bool = False, destructive: bool = False) -> Any:
    """mcp.types.ToolAnnotations with the field names of the installed version. Only hints that differ from the MCP
    defaults (readOnly false, destructive true, idempotent false, openWorld true) or that matter are set: a
    read-only tool states readOnly; others state destructive (false here) and idempotent when true; every tool
    states openWorld false."""
    from mcp.types import ToolAnnotations

    hints: dict[str, Any] = {"open_world_hint": False}
    if read_only:
        hints["read_only_hint"] = True
    else:
        hints["destructive_hint"] = bool(destructive)
        if idempotent:
            hints["idempotent_hint"] = True
    fields = getattr(ToolAnnotations, "model_fields", {}) or {}
    if "read_only_hint" in fields:
        return ToolAnnotations(**hints)
    camel = {"open_world_hint": "openWorldHint", "read_only_hint": "readOnlyHint"}
    camel.update(destructive_hint="destructiveHint", idempotent_hint="idempotentHint")
    return ToolAnnotations(**{camel[k]: v for k, v in hints.items()})


def _accepted(fn: Callable[..., Any], kwargs: Mapping[str, Any]) -> dict[str, Any]:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return dict(kwargs)
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return dict(kwargs)
    return {k: v for k, v in kwargs.items() if k in params}


def _tool(server: Any, name: str) -> Any:
    manager = getattr(server, "_tool_manager", None)
    getter = getattr(manager, "get_tool", None)
    return getter(name) if callable(getter) else None


def _compact(node: Any) -> Any:
    """Shrink a generated schema in place: no "title"s, "X or null" with a null default becomes plain X, and
    "additionalProperties": true (the default) is dropped. Validation is unchanged for every value an agent sends:
    omitting a parameter still gives its default."""
    if isinstance(node, dict):
        node.pop("title", None)
        options = node.get("anyOf")
        if isinstance(options, list) and len(options) == 2 and {"type": "null"} in options:
            other = next(o for o in options if o != {"type": "null"})
            if node.get("default", None) is None and isinstance(other, dict):
                node.pop("anyOf")
                node.pop("default", None)
                node.update(other)
        if node.get("additionalProperties") is True:
            node.pop("additionalProperties")
        for key, value in list(node.items()):
            if key == "properties" and isinstance(value, dict):
                for prop in value.values():
                    _compact(prop)
            elif isinstance(value, (dict, list)):
                _compact(value)
    elif isinstance(node, list):
        for item in node:
            _compact(item)
    return node


def add_tool(server: Any, fn: Callable[..., Any], *, name: str, description: str, annotations: Any) -> None:
    """server.add_tool(fn, name=, description=, annotations=, structured_output=False): text content only."""
    kwargs = {"name": name, "description": description, "annotations": annotations, "structured_output": False}
    server.add_tool(fn, **_accepted(server.add_tool, kwargs))
    tool = _tool(server, name)
    if tool is not None and isinstance(getattr(tool, "parameters", None), dict):
        _compact(tool.parameters)


def set_tool_schema(server: Any, name: str, schema: Mapping[str, Any]) -> bool:
    """Replace a tool's listed input schema (exposed ops list their own params_schema); False when not possible."""
    tool = _tool(server, name)
    if tool is None:
        return False
    try:
        tool.parameters = _compact(dict(schema))
    except Exception:  # noqa: BLE001 - a frozen tool model keeps its generated schema
        return False
    return True


def accept_extra_arguments(server: Any, name: str) -> bool:
    """Let tool `name` receive the arguments its signature does not name, as keywords of its function (the library's
    argument model would drop them silently); False when the installed version keeps no argument model to adjust.
    Exposed ops use it so that a misspelled parameter reaches the op and is answered with E_PARAM_UNKNOWN."""
    meta = getattr(_tool(server, name), "fn_metadata", None)
    base = getattr(meta, "arg_model", None)
    if not isinstance(base, type):
        return False
    try:
        from pydantic import ConfigDict

        class Extra(base):  # type: ignore[misc, valid-type]
            model_config = ConfigDict(extra="allow")

            def model_dump_one_level(self) -> dict[str, Any]:
                out = dict(super().model_dump_one_level())
                out.update(self.model_extra or {})
                return out

        Extra.__name__ = base.__name__
        meta.arg_model = Extra
    except Exception:  # noqa: BLE001 - a frozen metadata model keeps the library's behaviour
        return False
    return True


def remove_tool(server: Any, name: str) -> None:
    """Remove a tool when the installed version can."""
    fn = getattr(server, "remove_tool", None)
    if callable(fn):
        fn(name)


def tool_schemas(server: Any) -> list[dict[str, Any]]:
    """The tool listing as plain dicts (name, description, inputSchema, annotations): what tools/list sends."""
    manager = getattr(server, "_tool_manager", None)
    out = []
    for tool in manager.list_tools() if manager is not None else ():
        ann = getattr(tool, "annotations", None)
        item: dict[str, Any] = {
            "name": tool.name,
            "description": tool.description,
            "inputSchema": tool.parameters,
        }
        if ann is not None:
            item["annotations"] = ann.model_dump(by_alias=True, exclude_none=True)
        out.append(item)
    return out


def add_resource(
    server: Any,
    uri: str,
    fn: Callable[..., Any],
    *,
    name: str,
    description: str,
    mime_type: str | None = None,
    exempt: Sequence[str] = (),
) -> None:
    """Register a resource (template) whose parameters are the URI's variables. `exempt` names variables that skip
    mcp 2.x's path checks (ResourceSecurity: "r:1a2b3c4d" looks like a drive-letter path); the function validates
    them itself. A "{+name}" variable (it may contain "/") is written "{name}" for mcp 1.x, which knows only that
    form."""
    if generation(server) == 1:
        uri = uri.replace("{+", "{")
    kwargs: dict[str, Any] = {"name": name, "description": description, "mime_type": mime_type}
    if exempt:
        try:
            from mcp.server.mcpserver.resources.templates import ResourceSecurity

            kwargs["security"] = ResourceSecurity(exempt_params=frozenset(exempt))
        except ImportError:  # mcp 1.x: no such checks
            pass
    deco = server.resource(uri, **_accepted(server.resource, kwargs))
    deco(fn)


def add_prompt(server: Any, fn: Callable[..., Any], *, name: str, description: str) -> None:
    """Register a prompt."""
    deco = server.prompt(**_accepted(server.prompt, {"name": name, "description": description}))
    deco(fn)


def _session(ctx: Any) -> Any:
    session = getattr(ctx, "session", None)
    if session is None:
        request = getattr(ctx, "request_context", None)
        session = getattr(request, "session", None)
    return session


async def report_progress(ctx: Any, progress: float, total: float | None = 1.0, message: str | None = None) -> None:
    """ctx.report_progress (a no-op when the client asked for no progress); errors never fail the call."""
    fn = getattr(ctx, "report_progress", None)
    if fn is None:
        return
    try:
        try:
            await fn(progress, total, message)
        except TypeError:  # older signatures without message
            await fn(progress, total)
    except Exception:  # noqa: BLE001, S110 - progress is informative only
        pass


async def notify_tools_changed(ctx: Any) -> None:
    """notifications/tools/list_changed to the client (handshake protocols) and to subscriptions/listen streams
    (mcp 2.x on 2026-era protocols)."""
    session = _session(ctx)
    send = getattr(session, "send_tool_list_changed", None)
    if callable(send):
        try:
            await send()
        except Exception:  # noqa: BLE001, S110 - a client without the capability
            pass
    publish = getattr(ctx, "notify_tools_changed", None)
    if callable(publish):
        try:
            await publish()
        except Exception:  # noqa: BLE001, S110
            pass


def client_info(ctx: Any) -> tuple[str | None, str | None] | None:
    """(name, version) of the client's initialize clientInfo, when the request carries it."""
    try:
        params = _session(ctx).client_params
    except Exception:  # noqa: BLE001 - outside a request, or a stub context
        return None
    if params is None:
        return None
    info = getattr(params, "client_info", None) or getattr(params, "clientInfo", None)
    if info is None:
        return None
    return getattr(info, "name", None), getattr(info, "version", None)


def session_number(ctx: Any) -> str | None:
    """The Mcp-Session-Id of an HTTP request; None on stdio and for a client whose protocol version has none."""
    try:
        headers = ctx.request_context.request.headers
        return headers.get("mcp-session-id") or None
    except Exception:  # noqa: BLE001 - outside a request, a transport without headers, or a stub context
        return None


def _lowlevel(server: Any) -> Any:
    return getattr(server, "_lowlevel_server", None) or server._mcp_server


def _needs_private_stdin(server: Any, platform: str, stdin: Any) -> bool:
    if platform != "win32" or generation(server) != 1:
        return False
    try:
        return stdin.fileno() == 0
    except (AttributeError, OSError, ValueError):
        return False


@contextlib.contextmanager
def _isolated_stdin() -> Iterator[TextIO]:
    """Keep the Windows SDK 1.x pipe reader off descriptor zero.

    With a cached operation manifest, NumPy can first load on a worker while the
    SDK is waiting for its next line. A blocked read on fd 0 can stall that native
    import until the client disconnects. Use a private, non-inheritable copy and
    give the rest of the process EOF. Restore fd 0 even if startup fails.
    """
    inherit = os.get_inheritable(0)
    with os.fdopen(os.dup(0), encoding="utf-8", errors="replace") as wire:
        with open(os.devnull, "rb") as empty:
            os.dup2(empty.fileno(), 0, inheritable=inherit)
        try:
            yield wire
        finally:
            os.dup2(wire.fileno(), 0, inheritable=inherit)


def run_stdio(server: Any, stdout: Any) -> None:
    """Serve on stdin and the given text stream (the real stdout kept by core.stdio.protect_stdout)."""
    import anyio
    from mcp.server.stdio import stdio_server

    low = _lowlevel(server)

    async def main(reader: TextIO | None) -> None:
        streams = {"stdout": anyio.wrap_file(stdout)}
        if reader is not None:
            streams["stdin"] = anyio.wrap_file(reader)
        async with stdio_server(**streams) as (read_stream, write_stream):
            await low.run(read_stream, write_stream, low.create_initialization_options())

    if _needs_private_stdin(server, sys.platform, sys.stdin):
        with _isolated_stdin() as reader:
            anyio.run(main, reader)
    else:
        anyio.run(main, None)


def run_http(server: Any, *, host: str, port: int) -> None:
    """Serve streamable HTTP on host:port (127.0.0.1 only, chosen by the caller). A client keeps its session, and with
    it the folder and defaults it chose, for a day without a request. The library ends it after half an hour, and the
    client then opens a new one without telling the agent."""
    day_s = 24 * 3600.0
    if generation(server) == 2:
        keep = _accepted(server.run_streamable_http_async, {"session_idle_timeout": day_s})
        server.run("streamable-http", host=host, port=port, **keep)
        return
    settings = getattr(server, "settings", None)
    if settings is not None:
        settings.host = host
        settings.port = port
        if hasattr(settings, "session_idle_timeout"):  # older versions never end a session
            settings.session_idle_timeout = day_s
    server.run("streamable-http")
