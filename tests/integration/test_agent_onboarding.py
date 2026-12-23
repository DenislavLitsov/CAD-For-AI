"""Act as a new client using just published examples and the local command."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sysconfig
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")


def cli(ws, *args, expected=0):
    p = subprocess.run([str(CLI), *args], cwd=ws.root, encoding="utf-8", capture_output=True, timeout=120, check=False)
    assert p.returncode == expected, (args, p.stdout, p.stderr)
    return p.stdout.rstrip()


def test_agent_install_and_read(ws):
    path = ws.root / "agent folder"
    result = json.loads(cli(ws, "init", "--dir", str(path), "--agents", "--skill"))
    assert len(result["updated"]) == 3
    assert not json.loads(cli(ws, "init", "--dir", str(path), "--agents", "--skill"))["updated"]
    assert "agent-guide" in cli(ws, "docs")
    assert cli(ws, "docs", "agent-guide") == (ROOT / "docs/agent-guide.md").read_text("utf8").rstrip()
    assert json.loads(cli(ws, "docs", "unknown-guide", expected=3))["error"]["code"] == "E_REF_NOT_FOUND"
    assert json.loads(cli(ws, "docs", "../design", expected=3))["error"]["code"] == "E_REF_NOT_FOUND"


def test_quickstart_from_empty_directory(ws):
    text = (ROOT / "docs/quickstart.md").read_text(encoding="utf-8")
    cmds = [line for line in text.splitlines() if line.startswith("cadforai ")]
    assert cmds[0] == "cadforai connect self-test" and len(cmds) == 11
    replies = []
    for line in cmds:
        args = shlex.split(line)
        replies.append(cli(ws, *args[1:]))
    assert json.loads(replies[0])["ok"]
    assert "measure.thickness" in replies[2]
    assert json.loads(replies[6])["data"]["mass_g"] == pytest.approx(7.44)
    assert json.loads(replies[7])["verdict"] == "pass"
    assert (ws.root / "block.stl").is_file()
    for i in [5, 10]:
        summary = json.loads(replies[i])["data"]
        assert summary["size_mm"] == [10, 20, 30]
        assert summary["volume_mm3"] == 6000 and summary["area_mm2"] == 2200
        assert summary["watertight"] and summary["bodies"] == 1


@pytest.mark.mcp
def test_image_scale_described_and_used_through_stdio(ws):
    """The same calibration must work as a number and as a scaled quantity over the public MCP interface."""
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client
    from PIL import Image

    image = Image.new("L", (220, 120), 255)
    image.paste(0, (10, 10, 210, 110))
    image.save(ws.root / "drawing.png")
    server = StdioServerParameters(command=str(CLI), args=["serve", "mcp"], cwd=str(ws.root), env=dict(os.environ))

    async def workflow():
        async with stdio_client(server) as streams, ClientSession(*streams) as client:
            await client.initialize()
            name = "sketch.from_image"
            description = await client.call_tool("cad_describe", {"op": name, "format": "json", "schema": True})
            field = json.loads(description.content[0].text)["parameters"]["properties"]["mm_per_px"]
            assert field["x-unit"] == "mm_per_px"
            for scale in (0.25, "0.025 cm/px"):
                result = await client.call_tool(
                    "cad_call", {"op": name, "params": {"path": "drawing.png", "mm_per_px": scale}}
                )
                reply = json.loads(result.content[0].text)
                assert reply["ok"] and reply["data"]["width_mm"] == pytest.approx(50.0)
                assert reply["data"]["height_mm"] == pytest.approx(25.0)

    anyio.run(workflow)


@pytest.mark.mcp
def test_replay_prepared_examples_through_stdio(ws):
    """Discover real payloads without scraping syntax, create the state, and distinguish ok from verdict."""
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    server = StdioServerParameters(command=str(CLI), args=["serve", "mcp"], cwd=str(ws.root), env=dict(os.environ))

    async def workflow():
        async with stdio_client(server) as streams, ClientSession(*streams) as client:
            await client.initialize()

            async def tool(name, **args):
                reply = await client.call_tool(name, args)
                assert not getattr(reply, "is_error", getattr(reply, "isError", False)), reply
                result = json.loads(reply.content[0].text)
                if "job" in result:
                    assert name != "cad_job", "the example timed out"
                    return await tool("cad_job", job=result["job"], action="wait", timeout_s=90)
                return result

            found = await client.call_tool("cad_find", {"query": "asm.solve", "include_planned": True})
            assert "asm.solve" in found.content[0].text and "[planned]" not in found.content[0].text
            contract = await tool("cad_describe", op="asm.solve", format="json", schema=True)
            assert contract["stability"] == "stable" and contract["available"]
            assert "constraints" in contract["parameters"]["properties"]
            for name in ("model.info", "design.run", "report.diff", "report.regress"):
                desc = await tool("cad_describe", op=name, examples=True, schema=True, format="json")
                assert desc["name"] == name and desc["available"] and desc["stability"] == "stable"
                prepared = next(ex for ex in desc["examples"] if ex.get("setup"))
                steps = []
                for step in prepared["setup"]:
                    setup = await tool("cad_call", **step)
                    assert setup["ok"] and setup.get("verdict") in (None, "pass")
                    steps.append(setup)
                params = dict(prepared["params"])
                for param, number in prepared.get("result_from", {}).items():
                    params[param] = steps[number - 1]["id"]
                result = await tool("cad_call", op=name, params=params, detail="full")
                assert result["ok"]
                data = result["data"]
                if name == "model.info":
                    assert setup["models"]["out"] == prepared["params"]["model"]
                    assert data["tags"]["other"] == "box_b.top" and data["version"] == 1
                elif name == "design.run":
                    assert result["verdict"] == "fail"
                    assert data["baseline"] == setup["data"]["run"]
                    assert data["failed"][0]["lhs_mm3"] == data["outputs"]["volume_mm3"] == 12**3
                    assert data["vs_baseline"]["rows"][0][3] == pytest.approx(72.8)
                elif name == "report.diff":
                    assert data["n_changed"] == 7
                    assert data["changed"]["rows"][0][:3] == ["data.volume_mm3", 1000, 6000]
                else:
                    assert data["cases"] == 1 and data["holds"] is False
                    assert (ws.root / data["file"]).is_file()
                verified = await tool("cad_call", op="meta.validation", params={"op": name})
                assert verified["ok"] and verified["verdict"] == "pass"

    anyio.run(workflow)


@pytest.mark.mcp
def test_agent_guide_through_mcp(ws):
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    server = StdioServerParameters(command=str(CLI), args=["serve", "mcp"], cwd=str(ws.root), env=dict(os.environ))

    async def workflow():
        async with stdio_client(server) as streams, ClientSession(*streams) as client:
            await client.initialize()
            doc = await client.read_resource("cadforai://docs/agent-guide")
            guide = doc.contents[0].text
            found = await client.call_tool("cad_find", {"query": "center of mass", "limit": 3})
            assert "measure.mass" in found.content[0].text
            # Use the workflow's heading. Other sections contain argument
            # examples for tools with different inputs, including cad_show.
            section = guide.split("## Same task in three interfaces", 1)[1].split("\n## ", 1)[0]
            params = json.loads(re.search(r"```json\n(.*?)\n```", section, re.DOTALL)[1])
            assert params["op"] == "measure.mass"
            desc = await client.call_tool("cad_describe", {"op": params["op"], "schema": True})
            assert "density_g_cm3" in desc.content[0].text
            reply = await client.call_tool("cad_call", params)
            result = json.loads(reply.content[0].text)
            assert result["ok"] and result["data"] == {"mass_g": 1.24}
            saved = await client.call_tool("cad_show", {"ref": result["id"], "path": "data.com_mm.2"})
            page = json.loads(saved.content[0].text)
            assert page["page"] == 0 and page["pages"] == 1
            assert json.loads(page["text"]) == pytest.approx(5.0)
            sample = guide.split("### Request one component or a table cell", 1)[1].split("\n### ", 1)[0]
            picks = json.loads(re.search(r"```json\n(.*?)\n```", sample, re.DOTALL)[1])
            projection = await client.call_tool("cad_call", picks)
            assert json.loads(projection.content[0].text)["data"] == {"mass_g": 1.24, "com_mm": {"2": 5}}

    anyio.run(workflow)
