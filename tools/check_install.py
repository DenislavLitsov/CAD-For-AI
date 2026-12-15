"""Exercise an installed CAD_For_AI wheel in an empty project with no client settings.

Run with the target virtual environment's python -I tools/check_install.py. Optional
--expect-brep and --expect-mcp flags assert the capabilities selected for that installation.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import subprocess
import sys
import sysconfig
import tempfile
from importlib.metadata import version
from pathlib import Path


def require(condition: object, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def session(root: Path, cli: Path) -> dict:
    """Discover the engine from a separate stdio process, with no paid or external AI service."""
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    server = StdioServerParameters(command=str(cli), args=["serve", "mcp"], env=dict(os.environ), cwd=str(root))

    async def verify() -> dict:
        with anyio.fail_after(120):
            async with stdio_client(server) as channels, ClientSession(*channels) as client:
                await client.initialize()
                names = {tool.name for tool in (await client.list_tools()).tools}
                expected = {"cad_find", "cad_describe", "cad_call", "cad_run", "cad_job", "cad_show", "cad_session"}
                require(expected <= names, "Missing MCP tools")
                info = await client.call_tool(
                    "cad_describe", {"op": "gcode.fill", "format": "json", "schema": True, "examples": True}
                )
                spec = json.loads(info.content[0].text)
                require(spec["available"] and spec["examples"] and spec["parameters"], "Missing MCP contract")
                result = await client.call_tool(
                    "cad_call",
                    {"op": "measure.mass", "params": {"model": "block@v1", "material": "material:pla"}},
                )
                env = json.loads(result.content[0].text)
                require(env["ok"] and math.isclose(env["data"]["mass_g"], 7.44), "MCP project or mass mismatch")
                return {"tools": len(names), "mass_g": env["data"]["mass_g"], "sdk": version("mcp")}

    return anyio.run(verify)


def check(root: Path, args: argparse.Namespace) -> dict:
    for key in list(os.environ):
        if key.upper().startswith(("CADFORAI_", "PYTHONPATH", "SETUPTOOLS_SCM_")):
            del os.environ[key]
    for key in (
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "XDG_DATA_HOME",
        "XDG_STATE_HOME",
        "XDG_CONFIG_HOME",
        "XDG_CACHE_HOME",
        "MPLCONFIGDIR",
        "TMP",
        "TEMP",
        "TMPDIR",
    ):
        folder = root / key
        folder.mkdir(exist_ok=True)
        os.environ[key] = str(folder)
    workspace = root / "Project space"
    workspace.mkdir()
    os.environ.update(
        CADFORAI_WORKSPACE=str(workspace),
        CADFORAI_DAEMON="off",
        CADFORAI_ALLOW_PLUGINS="0",
        CADFORAI_ALLOW_SCRIPTS="0",
        CADFORAI_CLIENT="wheel-test",
        PYTHONUTF8="1",
        PYTHONNOUSERSITE="1",
    )
    os.chdir(workspace)
    from cad_for_ai import __file__ as source
    from cad_for_ai import __version__
    from cad_for_ai.mcp.resources import doc_topics, read_doc

    cli = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")
    require(
        Path(source).resolve().is_relative_to(Path(sys.prefix).resolve()), "Use the installed wheel, outside a checkout"
    )
    require(cli.is_file() and version("cad-for-ai") == __version__, "Missing CLI or inconsistent version")
    if args.version:
        require(args.version == __version__, "Unexpected wheel version")
    brep = importlib.util.find_spec("build123d") is not None
    mcp = importlib.util.find_spec("mcp") is not None
    for name, installed, expected in (("brep", brep, args.expect_brep), ("mcp", mcp, args.expect_mcp)):
        require(expected is None or expected == installed, f"Unexpected {name} dependency selection")

    def invoke(*argv: str, expected: int = 0) -> str:
        run = subprocess.run(
            [str(cli), *argv], cwd=workspace, capture_output=True, timeout=180, encoding="utf-8", check=False
        )
        if run.returncode != expected:
            # Arguments, diagnostics and server URLs may reveal local project information.
            try:
                code = json.loads(run.stdout)["error"]["code"]
            except (TypeError, KeyError, ValueError):
                code = "unknown"
            raise RuntimeError(f"{argv[0]} returned {run.returncode} ({code})")
        return run.stdout.strip()

    def op(name: str, **params) -> dict:
        result = json.loads(
            invoke(
                name,
                *(
                    f"{k}={json.dumps(v, separators=(',', ':'))}" if not isinstance(v, str) else f"{k}={v}"
                    for k, v in params.items()
                ),
            )
        )
        require(result.get("ok"), f"{name} did not complete")
        return result

    require(__version__ in invoke("--version"), "CLI version mismatch")
    topics = json.loads(invoke("docs", "--format", "json"))
    require(topics == doc_topics() and "agent-guide" in topics, "Manual index mismatch")
    for key in topics:
        body = read_doc(key)
        require(body and not body.startswith('{"ok":false'), "Unreadable manual topic")
    require(
        json.loads(invoke("docs", "../design", expected=3))["error"]["code"] == "E_REF_NOT_FOUND", "Manual traversal"
    )
    require(
        json.loads(invoke("ops", "respond to pins", "--limit", "1", "--format", "json"))[0]["name"] == "viewer.notes",
        "Search failed",
    )
    test = json.loads(invoke("view", "--self-test"))
    require(test["ok"] and test["ui"] and test["protocol"] == 1, "Missing packaged viewer")
    require(test["kind"] == ("brep" if brep else "mesh"), "Unexpected viewer kernel")
    invoke("ws", "init")
    block = op("mesh.primitive", shape="box", size_mm=[10, 20, 30], save_as="block")["models"]["out"]
    require(block == "block@v1", "Wrong project or version")
    mass = op("measure.mass", model=block, material="material:pla")["data"]["mass_g"]
    require(math.isclose(mass, 7.44), "Unexpected PLA mass")
    require(op("check.fdm", model=block)["verdict"] == "pass", "FDM control failed")
    formats = {"stl": block, "3mf": block}
    if brep:
        solid = op("part.primitive", shape="box", size_mm=[10, 20, 30], save_as="solid")["models"]["out"]
        formats["step"] = solid
    volumes = {}
    for ext, ref in formats.items():
        path = op("io.write", model=ref, path="output." + ext, sidecar=False)["files"]["out"]
        saved = op("io.read", path=path, units="mm", save_as="reopened_" + ext)["models"]["out"]
        values = op("measure.summary", model=saved)["data"]
        require(
            values["size_mm"] == [10, 20, 30] and values["bodies"] == 1 and values["watertight"],
            f"Wrong {ext} bounds or topology",
        )
        require(math.isclose(values["volume_mm3"], 6000), f"Incorrect {ext} volume")
        volumes[ext] = values["volume_mm3"]
    return {
        "ok": True,
        "python": sys.version.split()[0],
        "engine": __version__,
        "viewer_kernel": test["kind"],
        "docs": len(topics),
        "volume_mm3": volumes,
        "mass_g": mass,
        "brep": version("build123d") if brep else None,
        "mcp": session(workspace, cli) if mcp else None,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", help="Require this exact wheel version")
    parser.add_argument("--expect-brep", action=argparse.BooleanOptionalAction)
    parser.add_argument("--expect-mcp", action=argparse.BooleanOptionalAction)
    args = parser.parse_args()
    require(sys.prefix != sys.base_prefix, "Run this check using a virtual environment")
    previous = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="cad-wheel-") as directory:
        try:
            print(json.dumps(check(Path(directory).resolve(), args), sort_keys=True))
        finally:
            os.chdir(previous)


if __name__ == "__main__":
    main()
