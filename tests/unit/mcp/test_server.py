"""The MCP server through an in-process client on mcp 2.x (section 6 acceptance): budgets, every tool round trip
(handshake and 2026-era modes), text-only answers, wait_s jobs, progress notifications, cancellation reaching
ctx.check_cancel, exposed ops with tools/list_changed, inline inputs and produced files as resources, the HTTP
script policy, and the per-user default workspace stated in the first response and in cad_session.
"""

from __future__ import annotations

import itertools
import json
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.render import estimate_tokens
from cad_for_ai.testing import stub_op

pytestmark = pytest.mark.mcp


def _run(fn: Any, *args: Any) -> Any:
    import anyio

    return anyio.run(fn, *args)


def _server(session: Any) -> Any:
    from cad_for_ai.mcp.server import build_server

    return build_server(session)


def _client(server: Any, mode: str = "legacy", **kwargs: Any) -> Any:
    import mcp.types as mt
    from mcp import Client

    return Client(server, mode=mode, client_info=mt.Implementation(name="test-client", version="9.1"), **kwargs)


def _text(result: Any) -> str:
    assert result.structured_content is None
    assert [c.type for c in result.content] == ["text"]
    return str(result.content[0].text)


def test_the_session_of_a_request(ws: Any) -> None:
    """Over HTTP a session number leads to the same session every time. The number of remembered clients is bounded, but
    a client that chose something is never forgotten: its next call would silently lose the choice. Requests without a
    number get a new session each, and a stdio server has one for all."""
    import types

    from cad_for_ai.mcp import server as mcp_server
    from cad_for_ai.serve.session import AgentSession

    def ctx(number: str | None) -> Any:
        headers = {"mcp-session-id": number} if number else {}
        return types.SimpleNamespace(
            request_context=types.SimpleNamespace(request=types.SimpleNamespace(headers=headers))
        )

    http = AgentSession(workspace=ws.root, transport="streamable-http")
    who = mcp_server._Clients(http)
    chosen = who(ctx("chose"))
    chosen.defaults["material"] = "material:steel_generic"
    assert who(ctx("chose")) is chosen and who(ctx("other")) is who(ctx("other")) is not chosen
    for i in range(3 * mcp_server._CLIENTS_KEPT):
        who(ctx(f"n{i}"))
    assert len(who.known) <= mcp_server._CLIENTS_KEPT + 1 and who(ctx("chose")) is chosen
    first, second = who(ctx(None)), who(None)
    assert first is not second and not first.keeps_choices and first.jobs is second.jobs is http.jobs
    stdio = AgentSession(workspace=ws.root)
    assert mcp_server._Clients(stdio)(ctx("any")) is stdio


def test_listing_and_instruction_budgets(needs_mcp: None, agent: Any) -> None:
    """Seven tools whose listing costs <= 1,000 tokens; the instructions <= 200 (estimate_tokens = bytes / 3.5)."""
    from cad_for_ai.mcp.instructions import INSTRUCTIONS

    server = _server(agent)

    async def main() -> list[dict]:
        async with _client(server) as client:
            assert client.instructions == INSTRUCTIONS
            tools = await client.list_tools()
            return [t.model_dump(by_alias=True, exclude_none=True) for t in tools.tools]

    listing = _run(main)
    names = [t["name"] for t in listing]
    assert names == ["cad_find", "cad_describe", "cad_call", "cad_run", "cad_job", "cad_show", "cad_session"]
    assert estimate_tokens(json.dumps({"tools": listing}, separators=(",", ":"))) <= 1000
    assert estimate_tokens(INSTRUCTIONS) <= 200
    hints = {t["name"]: t.get("annotations", {}) for t in listing}
    assert hints["cad_find"]["readOnlyHint"] and hints["cad_show"]["readOnlyHint"]
    assert hints["cad_call"]["idempotentHint"] and hints["cad_call"]["destructiveHint"] is False
    assert "readOnlyHint" not in hints["cad_session"] and "idempotentHint" not in hints["cad_job"]


@pytest.mark.parametrize("mode", ["legacy", "auto"])
def test_every_tool_round_trips(needs_mcp: None, agent: Any, mode: str) -> None:
    """Each of the seven tools answers through the in-process client with one text block: find, describe, call (0.25
    in = 6.35 mm), run (design.run stubbed), job list and an unknown job, show ws, session."""
    server = _server(agent)

    async def main() -> dict[str, str]:
        out = {}
        async with _client(server, mode) as client:
            out["find"] = _text(await client.call_tool("cad_find", {"query": "convert inches to millimeters"}))
            out["map"] = _text(await client.call_tool("cad_find", {}))
            out["describe"] = _text(await client.call_tool("cad_describe", {"op": "meta.units"}))
            out["call"] = _text(
                await client.call_tool("cad_call", {"op": "meta.units", "params": {"value": "0.25 in"}})
            )
            out["run"] = _text(await client.call_tool("cad_run", {"steps": {"a": {"op": "meta.units"}}}))
            out["jobs"] = _text(await client.call_tool("cad_job", {"action": "list"}))
            out["nojob"] = _text(await client.call_tool("cad_job", {"job": "j:00000000"}))
            out["show"] = _text(await client.call_tool("cad_show", {"ref": "ws"}))
            out["session"] = _text(await client.call_tool("cad_session", {}))
        return out

    with stub_op("design.run", returns={"run": "r:00000001"}) as runs:
        out = _run(main)
    assert out["find"].splitlines()[0].startswith("workspace: ")
    assert "meta.units(" in out["find"]
    assert "meta " in out["map"] and "view " in out["map"] and "planned:" in out["map"]
    assert out["describe"].startswith("meta.units@1.0.0")
    env = json.loads(out["call"])
    assert env["ok"] and env["data"]["canonical_value"] == 6.35
    assert len(runs) == 1 and runs[0]["steps"] == {"a": {"op": "meta.units"}}
    assert json.loads(out["run"])["ok"]
    assert json.loads(out["jobs"])["cols"] == ["job", "op", "state", "progress", "kind"]
    assert json.loads(out["nojob"])["error"]["code"] == "E_REF_NOT_FOUND"
    assert json.loads(json.loads(out["show"])["text"])["root"] == Path(agent.workspace().root).as_posix()
    session = json.loads(out["session"])
    assert session["workspace"] == Path(agent.workspace().root).as_posix()
    assert session["client"] == {"name": "test-client", "version": "9.1"}


def test_wait_s_returns_a_job_handle(needs_mcp: None, agent: Any) -> None:
    """A call still running after wait_s answers {"job": "j:<8 hex>", "state": "running"}; cad_job(job, "wait")
    then returns the op's envelope (20 steps done)."""
    server = _server(agent)

    async def main() -> tuple[str, str, str]:
        async with _client(server) as client:
            first = _text(
                await client.call_tool(
                    "cad_call", {"op": "x.mcptest.slow", "params": {"steps": 20, "pause_s": 0.05}, "wait_s": 0.1}
                )
            )
            jid = json.loads(first)["job"]
            status = _text(await client.call_tool("cad_job", {"job": jid}))
            final = _text(await client.call_tool("cad_job", {"job": jid, "action": "wait", "timeout_s": 30}))
        return first, status, final

    first, status, final = _run(main)
    handle = json.loads(first)
    assert handle["job"].startswith("j:") and len(handle["job"]) == 10 and handle["state"] == "running"
    assert json.loads(status)["state"] in ("running", "done")
    env = json.loads(final)
    assert env["ok"] and env["data"]["steps"] == 20


def test_progress_notifications_arrive(needs_mcp: None, agent: Any) -> None:
    """ctx.progress(i / 10, "i/10 step") of the op reaches the client as progress notifications (fraction of 1,
    increasing, with the op's note)."""
    server = _server(agent)
    seen: list[tuple[float, float | None, str | None]] = []

    async def on_progress(progress: float, total: float | None, message: str | None) -> None:
        seen.append((progress, total, message))

    async def main() -> str:
        async with _client(server) as client:
            result = await client.call_tool(
                "cad_call",
                {"op": "x.mcptest.slow", "params": {"steps": 10, "pause_s": 0.15}},
                progress_callback=on_progress,
            )
            return _text(result)

    env = json.loads(_run(main))
    assert env["ok"]
    assert len(seen) >= 3
    values = [p for p, _, _ in seen]
    assert values == sorted(values) and all(0 <= p < 1 for p in values) and values[-1] > 0
    assert all(total == 1.0 for _, total, _ in seen)
    assert all(msg and msg.endswith("/10 step") for _, _, msg in seen)


def test_progress_values_strictly_increase(needs_mcp: None, agent: Any) -> None:
    """An op that reports each value twice (0, 0, 1/4, 1/4, ...) with new notes: the MCP spec requires progress to
    increase with every notification, so each value is sent once (with the latest note it had): 0, 0.25, 0.5,
    0.75 at most."""
    server = _server(agent)
    seen: list[tuple[float, str | None]] = []

    async def on_progress(progress: float, total: float | None, message: str | None) -> None:
        seen.append((progress, message))

    async def main() -> str:
        async with _client(server) as client:
            result = await client.call_tool(
                "cad_call", {"op": "x.mcptest.twice", "params": {"steps": 4}}, progress_callback=on_progress
            )
            return _text(result)

    assert json.loads(_run(main))["ok"]
    values = [p for p, _ in seen]
    assert len(values) >= 2
    assert all(b > a for a, b in itertools.pairwise(values))
    assert set(values) <= {0.0, 0.25, 0.5, 0.75}


@pytest.mark.parametrize("mode", ["legacy", "auto"])
def test_cancellation_reaches_check_cancel(needs_mcp: None, agent: Any, slow_flags: Any, mode: str) -> None:
    """Cancelling the request (the client abandons it: notifications/cancelled on the handshake protocol, a scope
    cancel on the direct one) sets the call's cancel event; the op's ctx.check_cancel raises E_CANCELLED."""
    import anyio

    server = _server(agent)

    async def main() -> None:
        async with _client(server, mode) as client:
            with anyio.move_on_after(1.0):
                await client.call_tool("cad_call", {"op": "x.mcptest.slow", "params": {"steps": 400, "pause_s": 0.05}})

    _run(main)
    assert slow_flags.running.is_set()
    assert slow_flags.cancelled.wait(10.0)


def test_expose_adds_a_direct_tool(needs_mcp: None, agent: Any) -> None:
    """cad_session(expose=["meta.units"]) adds the tool meta_units with the op's own parameters, sends
    notifications/tools/list_changed, and the tool answers like cad_call (1 in = 25.4 mm), also for an argument the
    op does not take (E_PARAM_UNKNOWN with a retry patch, never silently dropped)."""
    import mcp.types as mt

    server = _server(agent)
    notes: list[str] = []

    async def handler(message: Any) -> None:
        notes.append(type(message).__name__)

    async def main() -> tuple[str, list[dict], str]:
        async with _client(server, message_handler=handler) as client:
            answer = _text(await client.call_tool("cad_session", {"expose": ["meta.units"]}))
            tools = await client.list_tools(cache_mode="refresh")
            listing = [t.model_dump(by_alias=True, exclude_none=True) for t in tools.tools]
            direct = _text(await client.call_tool("meta_units", {"value": "1 in"}))
            typo = _text(await client.call_tool("meta_units", {"value": "1 in", "too": "cm"}))
            return answer, listing, direct, typo

    answer, listing, direct, typo = _run(main)
    assert json.loads(answer)["exposed"] == ["meta.units"]
    assert mt.ToolListChangedNotification.__name__ in notes
    tool = next(t for t in listing if t["name"] == "meta_units")
    assert set(tool["inputSchema"]["properties"]) == {"value", "to"}
    assert tool["inputSchema"]["required"] == ["value"]
    assert json.loads(direct)["data"]["canonical_value"] == 25.4
    error = json.loads(typo)["error"]  # a misspelled argument reaches the op instead of being dropped
    assert error["code"] == "E_PARAM_UNKNOWN" and error["retry"] == {"to": "cm"}


@pytest.mark.parametrize("transport", ["stdio", "streamable-http"])
@pytest.mark.parametrize("viewer", ["open", "moved on", "closed"])
def test_a_server_with_exposed_ops_still_explains_its_folder(
    needs_mcp: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, viewer: str, transport: str
) -> None:
    """`serve mcp --expose OPS` adds the tools before a client connects. What there is to say about a folder that
    nobody named reaches the first client all the same, and only once. It never hears of a folder that the viewer has
    left before."""
    from cad_for_ai.core import link
    from cad_for_ai.mcp.server import build_server
    from cad_for_ai.serve.session import AgentSession

    (tmp_path / "cadforai.json").write_text('{"settings": {"allow_scripts": true}}', encoding="utf-8")
    monkeypatch.delenv("CADFORAI_WORKSPACE", raising=False)
    monkeypatch.setenv("CADFORAI_START_DIR", "-")
    assert link.write_active(tmp_path, pid=1, inst="a", app="test", version="1", take=True)
    if viewer == "closed":
        link.clear_active(1, "a")
    if viewer == "moved on":
        (tmp_path / "before").mkdir()
        assert link.write_active(tmp_path / "before", pid=1, inst="a", app="test", version="1", take=True)
    session = AgentSession(transport=transport)
    session.start()
    server = build_server(session, expose=["meta.units"])
    if viewer == "moved on":
        assert link.write_active(tmp_path, pid=1, inst="a", app="test", version="1", take=True)

    async def main() -> list[dict]:
        async with _client(server) as client:
            return [json.loads(_text(await client.call_tool("meta_units", {"value": v}))) for v in ("1 in", "2 in")]

    try:
        first, second = _run(main)
    finally:
        session.close()
    assert first["data"]["canonical_value"] == 25.4 and first["meta"]["workspace"] == tmp_path.as_posix()
    why = "W_VIEWER_CLOSED" if viewer == "closed" else "W_FOLDER_ASSUMED"
    assert [w["code"] for w in first["warn"]] == ["W_FOLDER_RESTRICTED", why]
    assert "warn" not in second


def test_inline_inputs_and_produced_files(needs_mcp: None, agent: Any) -> None:
    """model.script(source=...) and io.read(content=...) go through cad_call (both stubbed here: they belong to other
    packages); a file an op produces is readable as cadforai://ws/out/<name> and by the path its envelope gives,
    cadforai://ws/out/.cadforai/out/<name>."""
    server = _server(agent)

    async def main() -> tuple[str, str, str, Any]:
        async with _client(server) as client:
            script = _text(await client.call_tool("cad_call", {"op": "model.script", "params": {"source": "x = 1"}}))
            read = _text(
                await client.call_tool(
                    "cad_call", {"op": "io.read", "params": {"content": "solid a\nendsolid a\n", "format": "stl"}}
                )
            )
            made = _text(await client.call_tool("cad_call", {"op": "x.mcptest.artifact", "params": {"n": 4}}))
            rel = json.loads(made)["files"]["data"]
            name = rel.rsplit("/", 1)[-1]
            bare = await client.read_resource(f"cadforai://ws/out/{name}")
            full = await client.read_resource(f"cadforai://ws/out/{rel}")
            return script, read, rel, [bare.contents[0], full.contents[0]]

    with stub_op("model.script", returns={"parts": 1}) as scripts, stub_op("io.read", returns={"tris": 0}) as reads:
        script, read, rel, items = _run(main)
    assert json.loads(script)["ok"] and len(scripts) == 1 and scripts[0]["source"] == "x = 1"
    assert json.loads(read)["ok"] and reads[0]["format"] == "stl"
    assert rel.startswith(".cadforai/out/")
    assert [json.loads(item.text) for item in items] == [{"values": [0, 1, 2, 3]}] * 2


def test_http_refuses_scripts_unless_allowed(needs_mcp: None, ws: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Over streamable-http, model.script (inline source or file) and pipelines with a model.script step are refused
    with E_SCRIPTS_DISABLED; with --allow-scripts the call goes through, so that is what the fix names. Allowing
    scripts in the viewer would not help: it is this server that keeps them off."""
    from cad_for_ai.mcp.server import http_switches
    from cad_for_ai.serve.session import AgentSession

    def calls(session: Any) -> list[dict]:
        server = _server(session)

        async def main() -> list[str]:
            async with _client(server) as client:
                return [
                    _text(await client.call_tool("cad_call", {"op": "model.script", "params": {"source": "x = 1"}})),
                    _text(await client.call_tool("cad_call", {"op": "model.script", "params": {"script": "a.py"}})),
                    _text(
                        await client.call_tool(
                            "cad_run", {"steps": {"s": {"op": "model.script", "with": {"source": "x = 1"}}}}
                        )
                    ),
                    _text(
                        await client.call_tool(
                            "cad_run",
                            {"pipeline": '{"cadforai": 1, "steps": {"s": {"op": "model.script"}}}'},
                        )
                    ),
                ]

        return [json.loads(t) for t in _run(main)]

    for name in ("CADFORAI_ALLOW_SCRIPTS", "CADFORAI_ALLOW_PLUGINS"):
        monkeypatch.setenv(name, "")
    with stub_op("model.script", returns={"parts": 1}), stub_op("design.run", returns={"run": "r:00000002"}):
        http_switches(allow_scripts=False, allow_plugins=False)
        closed = AgentSession(workspace=ws.root, transport="streamable-http", allow_scripts=False)
        closed.start()
        refused = calls(closed)
        closed.close()
        monkeypatch.setenv("CADFORAI_ALLOW_SCRIPTS", "")
        opened = AgentSession(workspace=ws.root, transport="streamable-http", allow_scripts=True)
        opened.start()
        allowed = calls(opened)
        opened.close()
    assert [e["error"]["code"] for e in refused] == ["E_SCRIPTS_DISABLED"] * 4
    assert all(e["error"]["fix"].startswith("restart the server with --allow-scripts") for e in refused)
    assert all(e["ok"] for e in allowed)


def test_http_turns_scripts_and_plugin_files_off_for_the_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """An HTTP server without --allow-scripts / --allow-plugins sets CADFORAI_ALLOW_SCRIPTS=0 and
    CADFORAI_ALLOW_PLUGINS=0 for its whole process, so the plugin loader refuses files there (a pipeline's plugins:
    list included); with both flags the environment is left alone."""
    import os

    from cad_for_ai.mcp.server import http_switches
    from cad_for_ai.plugins.loader import files_allowed

    for name in ("CADFORAI_ALLOW_SCRIPTS", "CADFORAI_ALLOW_PLUGINS"):
        monkeypatch.setenv(name, "1")  # recorded first, so the test leaves the variable as it found it
        monkeypatch.delenv(name)
    http_switches(allow_scripts=True, allow_plugins=True)
    assert "CADFORAI_ALLOW_SCRIPTS" not in os.environ and "CADFORAI_ALLOW_PLUGINS" not in os.environ
    assert files_allowed()
    http_switches(allow_scripts=False, allow_plugins=False)
    assert os.environ["CADFORAI_ALLOW_SCRIPTS"] == "0" and os.environ["CADFORAI_ALLOW_PLUGINS"] == "0"
    assert not files_allowed()


def test_home_directory_uses_the_default_workspace(
    needs_mcp: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Started in the home directory without CADFORAI_WORKSPACE, the server works in <data dir>/workspace and says
    so in its first response (meta.workspace of an envelope) and in cad_session."""
    from cad_for_ai.core import paths
    from cad_for_ai.serve.session import AgentSession

    monkeypatch.delenv("CADFORAI_WORKSPACE", raising=False)
    monkeypatch.chdir(Path.home())
    session = AgentSession()
    session.start()
    expected = (paths.data_dir() / "workspace").as_posix()
    server = _server(session)

    async def main() -> tuple[str, str, str]:
        async with _client(server) as client:
            first = _text(await client.call_tool("cad_call", {"op": "meta.units", "params": {"value": "2 in"}}))
            second = _text(await client.call_tool("cad_call", {"op": "meta.units", "params": {"value": "3 in"}}))
            state = _text(await client.call_tool("cad_session", {}))
            return first, second, state

    try:
        first, second, state = _run(main)
    finally:
        session.close()
    assert json.loads(first)["meta"]["workspace"] == f"{expected} (per-user default workspace)"
    assert "workspace" not in json.loads(second)["meta"]
    assert json.loads(state)["workspace"] == expected and json.loads(state)["default"] is True


def test_view_render_inline_returns_images(needs_mcp: None, agent: Any) -> None:
    """view.render with inline=true answers with its envelope text and one PNG image per view."""
    import importlib.util

    if importlib.util.find_spec("pyvista") is None:
        pytest.skip("needs pyvista (the render extra)")
    server = _server(agent)

    async def main() -> Any:
        async with _client(server) as client:
            return await client.call_tool(
                "cad_call",
                {
                    "op": "view.render",
                    "params": {"model": "fixture:cube", "views": ["iso"], "size_px": 64, "inline": True},
                },
            )

    try:
        result = _run(main)
    except Exception as exc:  # noqa: BLE001 - no off-screen OpenGL here
        pytest.skip(f"off-screen rendering is not available: {exc}")
    kinds = [c.type for c in result.content]
    if not json.loads(result.content[0].text).get("ok"):
        pytest.skip("off-screen rendering is not available here")
    assert kinds == ["text", "image"]
    assert result.content[1].mime_type == "image/png"
