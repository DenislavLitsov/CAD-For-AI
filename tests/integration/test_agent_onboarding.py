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
    assert len(cmds) == 10
    replies = []
    for line in cmds:
        args = shlex.split(line)
        replies.append(cli(ws, *args[1:]))
    assert "measure.thickness" in replies[1]
    assert json.loads(replies[5])["data"]["mass_g"] == pytest.approx(7.44)
    assert json.loads(replies[6])["verdict"] == "pass"
    assert (ws.root / "block.stl").is_file()
    for i in [4, 9]:
        summary = json.loads(replies[i])["data"]
        assert summary["size_mm"] == [10, 20, 30]
        assert summary["volume_mm3"] == 6000 and summary["area_mm2"] == 2200
        assert summary["watertight"] and summary["bodies"] == 1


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
            params = json.loads(re.search(r"```json\n(.*?)\n```", guide, re.DOTALL)[1])
            desc = await client.call_tool("cad_describe", {"op": params["op"], "schema": True})
            assert "density_g_cm3" in desc.content[0].text
            reply = await client.call_tool("cad_call", params)
            result = json.loads(reply.content[0].text)
            assert result["ok"] and result["data"] == {"mass_g": 1.24}

    anyio.run(workflow)
