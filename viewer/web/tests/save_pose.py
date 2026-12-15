"""MCP client for the browser test. Only run inside the test's isolated sample project."""

import asyncio
import importlib.util
import json
import os
import sys
from pathlib import Path


async def save(cli: str, version: str, angle: str) -> None:
    if importlib.util.find_spec("mcp") is None:
        print("missing-mcp")
        return
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    root = Path.cwd()
    assert root == Path(os.environ["CADFORAI_WORKSPACE"]) and root.parent.name.startswith("cad-web-")
    server = StdioServerParameters(command=cli, args=["serve", "mcp"], env=dict(os.environ), cwd=str(root))
    async with stdio_client(server) as channels, ClientSession(*channels) as client:
        await client.initialize()
        reply = await client.call_tool("cad_show", {"ref": "ws", "path": "root"})
        # The first text response can include a workspace banner before its JSON.
        info = json.loads(reply.content[0].text.splitlines()[-1])
        assert Path(json.loads(info["text"])) == root
        params = {"asm": f"gearbox@v{version}", "pose": {"hinge": int(angle)}, "save_as": "gearbox"}
        reply = await client.call_tool("cad_call", {"op": "asm.pose", "params": params})
        result = json.loads(reply.content[0].text)
        assert result["ok"], result.get("error")
        print(result["models"]["out"])


if __name__ == "__main__":
    asyncio.run(save(*sys.argv[1:]))
