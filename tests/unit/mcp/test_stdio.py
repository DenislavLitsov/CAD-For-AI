"""The MCP server over real stdio (`python -m cad_for_ai serve mcp` in a subprocess): an op that prints to stdout
(through Python and straight to descriptor 1) does not corrupt the protocol stream, and a warm server starts in
less than 5 s (section 6)."""

from __future__ import annotations

import json
import os
import sys
import textwrap
import time
from pathlib import Path
from typing import Any

import pytest

pytestmark = pytest.mark.mcp

PLUGIN = textwrap.dedent(
    '''
    from cad_for_ai.plugin import Metric, op


    @op("x.noisy.shout", version="0.1.0", returns={"lines": Metric("count", "lines printed")}, cacheable=False)
    def shout(lines: int = 3) -> dict:
        """Print to stdout, through Python and to descriptor 1 (test plugin).

        Args:
            lines: lines printed.
        """
        import os

        for i in range(lines):
            print("noise from an op", i)
        os.write(1, b"raw noise on descriptor 1\\n")
        return {"lines": lines}
    '''
)


def _params(root: Path) -> Any:
    from mcp.client.stdio import StdioServerParameters

    env = dict(os.environ)
    env["CADFORAI_WORKSPACE"] = root.as_posix()
    env["PYTHONIOENCODING"] = "utf-8"
    return StdioServerParameters(
        command=sys.executable, args=["-m", "cad_for_ai", "serve", "mcp"], env=env, cwd=root.as_posix()
    )


def _workspace(root: Path) -> Path:
    plugins = root / "cadforai_plugins"
    plugins.mkdir(parents=True)
    (plugins / "noisy.py").write_text(PLUGIN, encoding="utf-8")
    return root


def _session(root: Path) -> dict[str, Any]:
    import anyio
    from mcp import Client

    out: dict[str, Any] = {}

    async def main() -> None:
        t0 = time.perf_counter()
        async with Client(_params(root), mode="legacy") as client:
            out["start_s"] = time.perf_counter() - t0
            out["tools"] = [t.name for t in (await client.list_tools()).tools]
            noisy = await client.call_tool("cad_call", {"op": "x.noisy.shout", "params": {"lines": 4}})
            out["noisy"] = noisy.content[0].text
            units = await client.call_tool("cad_call", {"op": "meta.units", "params": {"value": "1 in"}})
            out["units"] = units.content[0].text

    anyio.run(main)
    return out


def test_printing_op_does_not_corrupt_stdio(needs_mcp: None, tmp_path: Path) -> None:
    """The plugin op prints four lines and writes to descriptor 1; the client still reads valid answers: the op's
    envelope (lines 4) and the next call's (1 in = 25.4 mm)."""
    out = _session(_workspace(tmp_path / "ws"))
    assert len(out["tools"]) == 7
    env = json.loads(out["noisy"])
    assert env["ok"] and env["data"]["lines"] == 4
    assert json.loads(out["units"])["data"]["canonical_value"] == 25.4


@pytest.mark.slow
def test_warm_server_starts_within_five_seconds(needs_mcp: None, tmp_path: Path) -> None:
    """With the manifest warm (a first start), a second start reaches an initialized session in < 5 s (a timing
    budget: on a loaded machine a miss is environmental)."""
    root = _workspace(tmp_path / "ws")
    _session(root)
    assert _session(root)["start_s"] < 5.0
