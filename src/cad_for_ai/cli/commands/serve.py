"""`cadforai serve mcp [--transport stdio|streamable-http] [--port N] [--expose OPS] [--allow-scripts]
[--allow-plugins]` and `cadforai serve jsonl` (sections 5.4 and 6).

mcp: the seven-tool MCP server (needs the [mcp] extra; E_DEP_MISSING without it). stdio by default; streamable-http
binds 127.0.0.1 only, and there model.script (file or inline) and workspace plugin files are off unless
--allow-scripts / --allow-plugins. jsonl: one JSON request per stdin line, one response per stdout line. Both
protect stdout first, so only protocol messages reach it.
"""

from __future__ import annotations

import argparse

__all__ = ["HELP", "NAME", "add_arguments", "run"]

NAME = "serve"
HELP = "run the MCP server (serve mcp) or the JSON-lines server (serve jsonl)"


def add_arguments(p: argparse.ArgumentParser) -> None:
    """Add this command's arguments to its subparser."""
    p.add_argument("mode", choices=("mcp", "jsonl"))
    p.add_argument("--transport", choices=("stdio", "streamable-http"), default="stdio", help="mcp transport")
    p.add_argument("--port", type=int, default=8000, help="streamable-http port (binds 127.0.0.1)")
    p.add_argument("--expose", metavar="OPS", default="", help="comma-separated ops exposed as direct tools")
    p.add_argument("--allow-scripts", action="store_true", help="allow model.script over streamable-http")
    p.add_argument("--allow-plugins", action="store_true", help="load workspace plugin files over streamable-http")
    p.add_argument("--ws", metavar="DIR", help="workspace directory (else CADFORAI_WORKSPACE or discovery)")


def run(args: argparse.Namespace) -> int:
    """Run the command and return its exit code (section 5.1)."""
    from cad_for_ai.core.stdio import protect_stdout

    out = protect_stdout()
    folder = args.ws or None  # an empty --ws names nothing, as in the other commands
    if args.mode == "jsonl":
        from cad_for_ai.serve.jsonl import serve

        return serve(out=out, workspace=folder)
    from cad_for_ai.mcp.server import serve as serve_mcp

    expose = [o.strip() for o in str(args.expose or "").split(",") if o.strip()]
    return serve_mcp(
        transport=args.transport,
        port=int(args.port),
        expose=expose,
        allow_scripts=bool(args.allow_scripts),
        allow_plugins=bool(args.allow_plugins),
        workspace=folder,
        stdout=out,
    )
