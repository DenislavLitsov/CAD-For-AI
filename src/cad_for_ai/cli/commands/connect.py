"""Generate settings or check the last locally observed MCP connection."""

from __future__ import annotations

import argparse

NAME = "connect"
HELP = "list AI clients, print MCP settings or check local sessions without modifying client configuration"


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("action", nargs="?", choices=("list", "setup", "status", "check"), default="list")
    p.add_argument("client", nargs="?", help="client ID from cadforai connect list")
    p.add_argument("--format", choices=("native", "json"), help="setup only, defaults to the client's format")


def run(args: argparse.Namespace) -> int:
    from cad_for_ai.cli.args import UsageError
    from cad_for_ai.cli.format import dumps_line, write_line
    from cad_for_ai.core.stdio import protect_stdout
    from cad_for_ai.viewer import connect

    if args.client is not None and args.client not in connect.CLIENTS:
        raise UsageError("unknown MCP client", fix="choose a client ID from cadforai connect list", param="client")
    if args.action in ("setup", "check") and not args.client:
        raise UsageError(
            f"connect {args.action} requires a client", fix="choose a client ID from cadforai connect list"
        )
    if args.action != "setup" and args.format == "native":
        raise UsageError("native output is available only for connect setup")
    if args.action == "list":
        if args.client:
            raise UsageError("connect list takes no client ID")
        write_line(dumps_line(connect.clients()))
        return 0
    if args.action == "setup":
        stream = protect_stdout()
        stream.write(connect.setup(args.client, as_json=args.format == "json") + "\n")
        stream.flush()
        return 0
    report = connect.status(args.client)
    write_line(dumps_line(report))
    if args.action == "check" and report["clients"][0]["state"] != "connected":
        return 1 if report["mcp_installed"] else 4
    return 0
