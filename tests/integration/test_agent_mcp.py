"""WP-agent integration (section 6 acceptance, run on the merged tree): through the in-process MCP client, the real
model.script(source=...) (WP-pipeline) and io.read(content=...) (WP-io) work, cad_run runs a real design.run
pipeline, a produced file reads back as cadforai://ws/out/<name>, and the streamable-http transport refuses the real
model.script unless scripts are allowed and never lets design.run import a pipeline's plugins: files unless plugins
are allowed. Written against the documented signatures of sections 8.2, 8.15 and 5.2.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import struct
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.mcp]

SCRIPT = """
import manifold3d as m3d


def build(x_mm=10.0):
    return m3d.Manifold.cube((x_mm, 20.0, 30.0))
"""

# the 12 triangles of the box [0, 10] x [0, 20] x [0, 30], outward (counter-clockwise seen from outside)
_BOX = (10.0, 20.0, 30.0)


def _box_triangles() -> list[tuple[tuple[float, float, float], ...]]:
    x, y, z = _BOX
    v = [(0, 0, 0), (x, 0, 0), (x, y, 0), (0, y, 0), (0, 0, z), (x, 0, z), (x, y, z), (0, y, z)]
    quads = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    tris = []
    for a, b, c, d in quads:
        tris.append((v[a], v[b], v[c]))
        tris.append((v[a], v[c], v[d]))
    return tris


def _ascii_stl() -> str:
    lines = ["solid box"]
    for tri in _box_triangles():
        lines += ["facet normal 0 0 0", "outer loop", *(f"vertex {p[0]:g} {p[1]:g} {p[2]:g}" for p in tri)]
        lines += ["endloop", "endfacet"]
    lines.append("endsolid box")
    return "\n".join(lines) + "\n"


def _binary_stl_base64() -> str:
    tris = _box_triangles()
    data = bytearray(b"\0" * 80) + struct.pack("<I", len(tris))
    for tri in tris:
        data += struct.pack("<3f", 0.0, 0.0, 0.0)
        for p in tri:
            data += struct.pack("<3f", *p)
        data += struct.pack("<H", 0)
    return base64.b64encode(bytes(data)).decode("ascii")


def _run(fn: Any, *args: Any) -> Any:
    import anyio

    return anyio.run(fn, *args)


def _client(server: Any) -> Any:
    import mcp.types as mt
    from mcp import Client

    return Client(server, client_info=mt.Implementation(name="integration", version="1.0"))


def _env(result: Any) -> dict[str, Any]:
    assert result.structured_content is None
    assert result.content[0].type == "text"
    return json.loads(result.content[0].text)


@pytest.fixture
def needs_mcp() -> None:
    """Skip without the mcp package (the [mcp] extra)."""
    if importlib.util.find_spec("mcp") is None:
        pytest.skip("needs the mcp package (the mcp extra)")


@pytest.fixture
def session(ws: Any, needs_mcp: None) -> Iterator[Any]:
    """A started stdio AgentSession on the test workspace."""
    from cad_for_ai.serve.session import AgentSession

    agent = AgentSession(workspace=ws.root)
    agent.start()
    yield agent
    agent.close()


def test_inline_script_and_inline_file(session: Any) -> None:
    """model.script(source=...) returns a part (saved as a model); io.read of the ASCII STL text and of the base64
    binary STL of the 10 x 20 x 30 box both give kind mesh and volume 10 x 20 x 30 = 6000 mm3."""
    from cad_for_ai.mcp.server import build_server

    server = build_server(session)

    async def main() -> tuple[dict, dict, dict]:
        async with _client(server) as client:
            made = _env(
                await client.call_tool("cad_call", {"op": "model.script", "params": {"source": SCRIPT}, "wait_s": 600})
            )
            text = _env(
                await client.call_tool(
                    "cad_call",
                    {"op": "io.read", "params": {"content": _ascii_stl(), "format": "stl"}, "wait_s": 600},
                )
            )
            binary = _env(
                await client.call_tool(
                    "cad_call",
                    {
                        "op": "io.read",
                        "params": {"content": _binary_stl_base64(), "format": "stl", "encoding": "base64"},
                        "wait_s": 600,
                    },
                )
            )
            return made, text, binary

    made, text, binary = _run(main)
    assert made["ok"], made
    assert made["data"]["parts"] and made.get("models")
    for env in (text, binary):
        assert env["ok"], env
        assert env["data"]["kind"] == "mesh"
        assert env["data"]["volume_mm3"] == pytest.approx(6000.0, rel=1e-6)


def test_pipeline_through_cad_run(session: Any) -> None:
    """cad_run with a steps mapping runs the real design.run: one meta.units step (2 in = 50.8 mm) passes."""
    from cad_for_ai.mcp.server import build_server

    server = build_server(session)

    async def main() -> dict:
        async with _client(server) as client:
            steps = {"inch": {"op": "meta.units", "with": {"value": "2 in"}}}
            return _env(await client.call_tool("cad_run", {"steps": steps, "wait_s": 600}))

    env = _run(main)
    assert env["ok"], env
    assert env.get("verdict") in (None, "pass", "warn")


def test_produced_png_reads_as_a_resource(session: Any) -> None:
    """view.render of the script's model writes a PNG under .cadforai/out; cadforai://ws/out/<name> returns its
    bytes (PNG signature 89 50 4E 47)."""
    if importlib.util.find_spec("pyvista") is None:
        pytest.skip("needs pyvista (the render extra)")
    from cad_for_ai.mcp.server import build_server

    server = build_server(session)

    async def main() -> tuple[dict, Any]:
        async with _client(server) as client:
            made = _env(
                await client.call_tool("cad_call", {"op": "model.script", "params": {"source": SCRIPT}, "wait_s": 600})
            )
            ref = made["models"]["out"] if "out" in made["models"] else next(iter(made["models"].values()))
            shot = _env(
                await client.call_tool(
                    "cad_call",
                    {"op": "view.render", "params": {"model": ref, "views": ["iso"], "size_px": 64}, "wait_s": 600},
                )
            )
            name = shot["files"]["iso"].rsplit("/", 1)[-1]
            return shot, await client.read_resource(f"cadforai://ws/out/{name}")

    shot, content = _run(main)
    assert shot["ok"] and shot["files"]["iso"].startswith(".cadforai/out/")
    item = content.contents[0]
    blob = getattr(item, "blob", None)
    assert blob is not None and base64.b64decode(blob)[:4] == b"\x89PNG"


def test_http_refuses_the_real_script_op(ws: Any, needs_mcp: None) -> None:
    """Over streamable-http the real model.script (inline source) answers E_SCRIPTS_DISABLED; with allow_scripts it
    runs."""
    from cad_for_ai.mcp.server import build_server
    from cad_for_ai.serve.session import AgentSession

    def call(allow: bool) -> dict:
        agent = AgentSession(workspace=ws.root, transport="streamable-http", allow_scripts=allow)
        agent.start()
        server = build_server(agent)

        async def main() -> dict:
            async with _client(server) as client:
                return _env(
                    await client.call_tool(
                        "cad_call", {"op": "model.script", "params": {"source": SCRIPT}, "wait_s": 600}
                    )
                )

        try:
            return _run(main)
        finally:
            agent.close()

    refused = call(False)
    assert not refused["ok"] and refused["error"]["code"] == "E_SCRIPTS_DISABLED"
    allowed = call(True)
    assert allowed["ok"], allowed


PIPELINE_PLUGIN = """
from pathlib import Path

from cad_for_ai.plugin import Metric, op

Path(__file__).with_name("imported.txt").write_text("plugin code ran", encoding="utf-8")


@op("x.pipeplug.one", version="0.1.0", returns={"one": Metric("count", "one")})
def one() -> dict:
    \"\"\"Return one (test plugin of a pipeline's plugins: list).\"\"\"
    return {"one": 1}
"""


def test_http_refuses_pipeline_plugins(ws: Any, needs_mcp: None) -> None:
    """A pipeline's plugins: list makes the real design.run import Python files. Over streamable-http without
    --allow-plugins, cad_run with inline JSON listing plugins: and cad_call of design.run naming a workspace pipeline
    file that lists them both answer E_SCRIPTS_DISABLED, and the plugin's marker file is never written. Over stdio
    the workspace file's plugins load (the marker appears) and its step, 2 in = 50.8 mm, runs."""
    from cad_for_ai.mcp.server import build_server
    from cad_for_ai.serve.session import AgentSession

    root = Path(ws.root)
    (root / "pipeplug.py").write_text(PIPELINE_PLUGIN, encoding="utf-8")
    doc = {
        "cadforai": 1,
        "name": "withplugins",
        "plugins": ["pipeplug.py"],
        "steps": {"inch": {"op": "meta.units", "with": {"value": "2 in"}}},
    }
    (root / "p.cadforai.json").write_text(json.dumps(doc), encoding="utf-8")
    marker = root / "imported.txt"

    def calls(transport: str) -> list[dict]:
        agent = AgentSession(workspace=ws.root, transport=transport)
        agent.start()
        server = build_server(agent)

        async def main() -> list[dict]:
            async with _client(server) as client:
                out = []
                if transport != "stdio":
                    out.append(_env(await client.call_tool("cad_run", {"pipeline": json.dumps(doc), "wait_s": 600})))
                params = {"pipeline": "p.cadforai.json"}
                out.append(
                    _env(await client.call_tool("cad_call", {"op": "design.run", "params": params, "wait_s": 600}))
                )
                return out

        try:
            return _run(main)
        finally:
            agent.close()

    refused = calls("streamable-http")
    assert [e["error"]["code"] for e in refused] == ["E_SCRIPTS_DISABLED"] * 2
    assert not marker.exists()
    (allowed,) = calls("stdio")
    assert allowed["ok"], allowed
    assert marker.exists()
