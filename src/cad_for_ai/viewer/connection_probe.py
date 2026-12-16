"""Exercise the same local MCP launcher a new client would use, in a disposable profile.

No client configuration is read, written or executed. Only the generated generic
stdio command for this installation is started. Do not copy stderr, configuration
contents, workspace paths or transient result IDs into the diagnostic.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any, TextIO

from cad_for_ai import __version__
from cad_for_ai.viewer.connect import SERVER, _launcher, settings

_REQUIRED = frozenset({"cad_find", "cad_describe", "cad_call", "cad_run", "cad_job", "cad_show", "cad_session"})


def _environment(root: Path, entry: dict) -> dict[str, str]:
    # The MCP library supplies a small platform-specific default environment.
    # Replace home and data directories so the check never becomes evidence
    # of a connection in a person's actual client or follows their live viewer.
    private = {}
    for key in (
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "XDG_DATA_HOME",
        "XDG_CONFIG_HOME",
        "XDG_STATE_HOME",
        "XDG_CACHE_HOME",
        "TMP",
        "TEMP",
        "TMPDIR",
        "MPLCONFIGDIR",
    ):
        directory = root / key
        directory.mkdir(mode=0o700)
        private[key] = str(directory)
    project = root / "Project"
    project.mkdir(mode=0o700)
    return {
        **entry["env"],
        **private,
        "CADFORAI_WORKSPACE": str(project),
        "CADFORAI_ALLOW_PLUGINS": "0",
        "CADFORAI_ALLOW_SCRIPTS": "0",
        "CADFORAI_DAEMON": "off",
        "CADFORAI_MAX_WORKERS": "2",
        "PYTHONUTF8": "1",
        "PYTHONNOUSERSITE": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
    }


def _require(condition: bool) -> None:
    if not condition:
        raise ValueError("Unexpected local MCP response")


def _text(response: Any) -> str:
    _require(not getattr(response, "is_error", getattr(response, "isError", False)))
    _require(len(response.content) == 1)
    return response.content[0].text


async def _exercise(client: Any, project: Path, report: dict) -> None:
    report["step"] = "initialize"
    await client.initialize()
    report["step"] = "tools"
    tools = {tool.name for tool in (await client.list_tools()).tools}
    _require(_REQUIRED <= tools)
    report["tools"] = len(tools)

    async def request(tool: str, **params):
        text = _text(await client.call_tool(tool, params))
        # A first response may have a workspace banner before the JSON.
        response = json.loads(text.splitlines()[-1])
        if tool in {"cad_call", "cad_run"} and "job" in response:
            return await request("cad_job", job=response["job"], action="wait", timeout_s=30)
        return response

    report["step"] = "workspace"
    workspace = await request("cad_show", ref="ws", path="root")
    _require(Path(json.loads(workspace["text"])) == project)
    state = await request("cad_session")
    _require(Path(state["workspace"]) == project)

    report["step"] = "discovery"
    search = await client.call_tool("cad_find", {"query": "measure the model", "limit": 3})
    _require(any(line.startswith("measure.summary(") for line in _text(search).splitlines()))
    spec = await request("cad_describe", op="measure.summary", format="json", schema=True)
    _require(spec["available"] is True and spec["name"] == "measure.summary" and bool(spec["parameters"]))

    report["step"] = "measurement"
    answer = await request(
        "cad_call",
        op="measure.summary",
        params={"model": "fixture:cube"},
        fields=["units", "size_mm", "volume_mm3", "bodies", "watertight"],
        wait_s=30,
    )
    _require(answer["ok"] is True and re.fullmatch(r"r:[a-f0-9]{8,64}", answer["id"]) is not None)
    data = answer["data"]
    _require(data["units"] == "mm" and data["size_mm"] == [10, 10, 10] and data["volume_mm3"] == 1000)
    _require(type(data["bodies"]) is int and data["bodies"] == 1 and data["watertight"] is True)

    report["step"] = "stored_result"
    stored = await request("cad_show", ref=answer["id"], path="data.volume_mm3")
    _require(stored["ref"] == answer["id"] and stored["path"] == "data.volume_mm3" and stored["pages"] == 1)
    _require(json.loads(stored["text"]) == data["volume_mm3"])
    report["step"] = "pipeline"
    step = {"op": "measure.summary", "with": {"model": "fixture:cube"}, "assert": ["volume_mm3 == 1000"]}
    pipeline = await request("cad_run", steps={"cube": step}, wait_s=30)
    _require(pipeline["ok"] is True and pipeline["verdict"] == "pass")
    report["step"] = "jobs"
    jobs = await request("cad_job", action="list")
    _require(jobs["cols"][:3] == ["job", "op", "state"] and isinstance(jobs["rows"], list))
    report.update(
        operation="measure.summary",
        size_mm=data["size_mm"],
        volume_mm3=data["volume_mm3"],
        watertight=True,
        stored=True,
        pipeline="pass",
        verified_tools=len(_REQUIRED),
    )


async def _session(report: dict, timeout_s: float, errors: TextIO) -> None:
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    report["step"] = "launcher"
    entry = settings("generic")["mcpServers"][SERVER]
    if report.get("target") == "engine":
        # A managed upgrade hasn't activated the candidate yet. The stable
        # launcher can still point at an earlier version or be paused for repair.
        entry["command"], entry["args"] = _launcher(managed=False)
    with tempfile.TemporaryDirectory(prefix="cad-mcp-test-") as directory:
        env = _environment(Path(directory), entry)
        project = Path(env["CADFORAI_WORKSPACE"])
        server = StdioServerParameters(command=entry["command"], args=entry["args"], env=env, cwd=str(project))
        with anyio.fail_after(timeout_s):
            async with stdio_client(server, errlog=errors) as streams, ClientSession(*streams) as client:
                await _exercise(client, project, report)
                report["step"] = "shutdown"


def run_check(*, timeout_s: float = 90, engine_only: bool = False) -> dict[str, Any]:
    """Return local evidence or a bounded error with recovery advice, even for an incomplete install."""
    from cad_for_ai.mcp import dependency

    report: dict[str, Any] = {"ok": False, "engine": str(__version__), "transport": "stdio", "step": "dependencies"}
    report["target"] = "engine" if engine_only else "launcher"
    start = time.monotonic()
    if sdk := dependency.sdk_version():
        report["sdk"] = sdk
    try:
        import anyio

        with open(os.devnull, "w", encoding="utf-8") as errors:
            anyio.run(_session, report, timeout_s, errors)
    except Exception as exc:  # noqa: BLE001 - SDK task groups may contain private subprocess output
        step = report["step"]
        msg = "Local MCP test failed during " + step + "."
        if step == "dependencies":
            code = "E_DEP_MISSING"
            report["dependency"], msg, fix = dependency.problem()
        elif isinstance(exc, TimeoutError):
            code, fix = "E_TIMEOUT", "Close other heavy CAD work and run the local MCP test again."
        else:
            code, fix = (
                "E_TOOL_FAILED",
                "Check the selected engine, then repair or replace it with a complete MCP installation.",
            )
        report["error"] = {"code": code, "msg": msg, "fix": fix}
    else:
        report.update(ok=True, step="complete")
    report["elapsed_ms"] = round((time.monotonic() - start) * 1000)
    return report
