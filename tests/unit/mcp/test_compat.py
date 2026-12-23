"""mcp 1.x / 2.x compatibility (mcp/compat.py): the 1.x path tested with a stub module (FastMCP with camelCase
ToolAnnotations and an add_tool without structured_output), schema compaction, annotations on 2.x, client info and
progress through stub contexts."""

from __future__ import annotations

import json
import sys
import types
from typing import Any, ClassVar

import pytest


class _Annotations1x:
    """mcp 1.x ToolAnnotations: camelCase fields."""

    model_fields: ClassVar[dict[str, None]] = dict.fromkeys(
        ("title", "readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
    )

    def __init__(self, **kwargs: Any) -> None:
        self.kwargs = kwargs


class _FastMCP:
    """The surface of mcp 1.x FastMCP that the server uses, recording what it is given."""

    def __init__(self, name: str | None = None, instructions: str | None = None, **settings: Any) -> None:
        self.name = name
        self.instructions = instructions
        self.tools: dict[str, tuple[Any, str, Any]] = {}
        self.resources: dict[str, Any] = {}
        self.prompts: dict[str, Any] = {}
        self.settings = types.SimpleNamespace(host="0.0.0.0", port=0)
        self.ran: list[str] = []

    def add_tool(
        self, fn: Any, name: str | None = None, description: str | None = None, annotations: Any = None
    ) -> None:
        self.tools[str(name)] = (fn, str(description), annotations)

    def resource(
        self, uri: str, name: str | None = None, description: str | None = None, mime_type: str | None = None
    ) -> Any:
        def deco(fn: Any) -> Any:
            self.resources[uri] = fn
            return fn

        return deco

    def prompt(self, name: str | None = None, description: str | None = None) -> Any:
        def deco(fn: Any) -> Any:
            self.prompts[str(name)] = fn
            return fn

        return deco

    def run(self, transport: str = "stdio") -> None:
        self.ran.append(transport)


@pytest.fixture
def mcp1(monkeypatch: pytest.MonkeyPatch) -> types.ModuleType:
    """A stub `mcp` package of the 1.x shape: mcp.server.fastmcp (FastMCP, Context, Image), mcp.types, and no
    mcp.server.mcpserver."""
    root = types.ModuleType("mcp")
    root.__path__ = []  # type: ignore[attr-defined]
    server = types.ModuleType("mcp.server")
    server.__path__ = []  # type: ignore[attr-defined]
    fastmcp = types.ModuleType("mcp.server.fastmcp")
    fastmcp.FastMCP = _FastMCP  # type: ignore[attr-defined]
    fastmcp.Context = type("Context", (), {})  # type: ignore[attr-defined]
    fastmcp.Image = type("Image", (), {"__init__": lambda self, data=None, format=None: None})  # type: ignore[attr-defined]
    mtypes = types.ModuleType("mcp.types")
    mtypes.ToolAnnotations = _Annotations1x  # type: ignore[attr-defined]
    for name, module in (("mcp", root), ("mcp.server", server), ("mcp.server.fastmcp", fastmcp), ("mcp.types", mtypes)):
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setitem(sys.modules, "mcp.server.mcpserver", None)  # importing it raises ImportError, as on 1.x
    return fastmcp


def test_the_1x_path_with_a_stub_module(mcp1: types.ModuleType, ws: Any) -> None:
    """On mcp 1.x the server is a FastMCP: seven tools with camelCase annotations (structured_output dropped, which
    1.x add_tool lacks), five resource templates and three prompts; a tool body answers with envelope text."""
    import anyio

    from cad_for_ai.mcp import compat
    from cad_for_ai.mcp.instructions import INSTRUCTIONS
    from cad_for_ai.mcp.server import build_server
    from cad_for_ai.serve.session import AgentSession

    session = AgentSession(workspace=ws.root)
    session.start()
    try:
        server = build_server(session)
        assert isinstance(server, _FastMCP) and compat.generation(server) == 1
        assert server.instructions == INSTRUCTIONS
        assert list(server.tools) == [
            "cad_find",
            "cad_describe",
            "cad_call",
            "cad_run",
            "cad_job",
            "cad_show",
            "cad_session",
        ]
        ann = server.tools["cad_find"][2].kwargs
        assert ann == {"openWorldHint": False, "readOnlyHint": True}
        assert server.tools["cad_call"][2].kwargs == {
            "openWorldHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
        }
        assert set(server.resources) == {
            "cadforai://docs/{topic}",
            "cadforai://ops/{name}",
            "cadforai://errors/{code}",
            "cadforai://ws/out/{path}",
            "cadforai://ws/results/{id}",
        }
        assert set(server.prompts) == {"design_loop", "independent_review", "new_plugin"}
        call = server.tools["cad_call"][0]
        text = anyio.run(lambda: call(op="meta.units", params={"value": "1 in"}))
        assert json.loads(text)["data"]["canonical_value"] == 25.4
        compat.run_http(server, host="127.0.0.1", port=8123)
        assert server.ran == ["streamable-http"] and (server.settings.host, server.settings.port) == ("127.0.0.1", 8123)
        assert not hasattr(server.settings, "session_idle_timeout")
        server.settings.session_idle_timeout = 1800.0  # mcp 1.30 ends a session after half an hour
        compat.run_http(server, host="127.0.0.1", port=8123)
        assert server.settings.session_idle_timeout == 86400
    finally:
        session.close()


def test_an_http_client_keeps_its_session_for_a_day(needs_mcp: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """mcp 2.x ends a session after half an hour without a request. The client opens a new one by itself, and the
    folder and defaults the agent had chosen would be gone without a word."""
    from cad_for_ai.mcp import compat

    server = compat.make_server("test", "", "1")
    seen: dict[str, Any] = {}
    monkeypatch.setattr(server, "run", lambda transport, **options: seen.update(options, transport=transport))
    compat.run_http(server, host="127.0.0.1", port=8123)
    assert seen == {"transport": "streamable-http", "host": "127.0.0.1", "port": 8123, "session_idle_timeout": 86400}


def test_the_session_number_of_a_request() -> None:
    """The header the library gives every HTTP client of a handshake protocol; None without one."""
    from cad_for_ai.mcp import compat

    def ctx(headers: Any) -> Any:
        request = types.SimpleNamespace(headers=headers)
        return types.SimpleNamespace(request_context=types.SimpleNamespace(request=request))

    assert compat.session_number(ctx({"mcp-session-id": "abc"})) == "abc"
    for other in (ctx({}), ctx(None), types.SimpleNamespace(), None):
        assert compat.session_number(other) is None


def test_annotations_on_2x(needs_mcp: None) -> None:
    """On mcp 2.x the snake_case fields are filled: read-only tools state readOnly; others destructive false and
    idempotent when true; every tool openWorld false."""
    from cad_for_ai.mcp import compat

    ro = compat.annotations(read_only=True).model_dump(by_alias=True, exclude_none=True)
    call = compat.annotations(idempotent=True).model_dump(by_alias=True, exclude_none=True)
    plain = compat.annotations().model_dump(by_alias=True, exclude_none=True)
    assert ro == {"readOnlyHint": True, "openWorldHint": False}
    assert call == {"destructiveHint": False, "idempotentHint": True, "openWorldHint": False}
    assert plain == {"destructiveHint": False, "openWorldHint": False}


def test_schema_compaction() -> None:
    """Titles go; "X or null" with a null default becomes X; additionalProperties true goes; other unions stay."""
    from cad_for_ai.mcp.compat import _compact

    schema = {
        "title": "callArguments",
        "type": "object",
        "properties": {
            "params": {
                "anyOf": [{"type": "object", "additionalProperties": True}, {"type": "null"}],
                "default": None,
                "title": "Params",
            },
            "pipeline": {"anyOf": [{"type": "string"}, {"type": "object"}, {"type": "null"}], "default": None},
            "limit": {"type": "integer", "default": 15, "title": "Limit"},
        },
    }
    assert _compact(schema) == {
        "type": "object",
        "properties": {
            "params": {"type": "object"},
            "pipeline": {"anyOf": [{"type": "string"}, {"type": "object"}, {"type": "null"}], "default": None},
            "limit": {"type": "integer", "default": 15},
        },
    }


def test_client_info_and_progress_with_stub_contexts() -> None:
    """clientInfo is read from 2.x (client_info) and 1.x (clientInfo) params; report_progress falls back to the
    two-argument form and never raises."""
    import anyio

    from cad_for_ai.mcp import compat

    info2 = types.SimpleNamespace(name="a", version="1")
    ctx2 = types.SimpleNamespace(session=types.SimpleNamespace(client_params=types.SimpleNamespace(client_info=info2)))
    assert compat.client_info(ctx2) == ("a", "1")
    info1 = types.SimpleNamespace(name="b", version="2")
    request = types.SimpleNamespace(
        session=types.SimpleNamespace(client_params=types.SimpleNamespace(clientInfo=info1))
    )
    ctx1 = types.SimpleNamespace(request_context=request)
    assert compat.client_info(ctx1) == ("b", "2")
    assert compat.client_info(types.SimpleNamespace()) is None
    calls: list[tuple[Any, ...]] = []

    class OldCtx:
        async def report_progress(self, progress: float, total: float | None = None) -> None:
            calls.append((progress, total))

    class BrokenCtx:
        async def report_progress(self, *args: Any) -> None:
            raise RuntimeError("client went away")

    anyio.run(compat.report_progress, OldCtx(), 0.5, 1.0, "half")
    anyio.run(compat.report_progress, BrokenCtx(), 0.5, 1.0, "half")
    assert calls == [(0.5, 1.0)]
