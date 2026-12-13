"""`cadforai daemon start | stop | status [--idle-s S]` (section 5.4).

start spawns the workspace's warm daemon (detached; its file with pid, port and authkey lives owner-only in the
per-user state directory, never in the workspace); while it runs, `cadforai <op> ...` and `cadforai call ...` of
this workspace are forwarded to it (settings.daemon or CADFORAI_DAEMON "off" disables forwarding). It exits after
30 idle minutes, on stop, or when a new cad_for_ai version makes clients ignore it. Each prints one JSON line.
"""

from __future__ import annotations

import argparse

__all__ = ["HELP", "NAME", "add_arguments", "run"]

NAME = "daemon"
HELP = "start, stop or inspect the warm daemon of this workspace"


def add_arguments(p: argparse.ArgumentParser) -> None:
    """Add this command's arguments to its subparser."""
    p.add_argument("action", choices=("start", "stop", "status"))
    p.add_argument("--idle-s", type=float, default=None, help="start: idle seconds before it exits (default 1800)")
    p.add_argument("--ws", metavar="DIR", help="workspace directory (else CADFORAI_WORKSPACE or discovery)")


def run(args: argparse.Namespace) -> int:
    """Run the command and return its exit code (section 5.1)."""
    from cad_for_ai.cli import workspace_root
    from cad_for_ai.cli.format import dumps_line, error_envelope, exit_code, format_envelope, write_line
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.serve import daemon

    root = workspace_root(args.ws)
    try:
        if args.action == "start":
            idle = daemon.DAEMON_IDLE_S if args.idle_s is None else float(args.idle_s)
            out = daemon.start(root, idle_s=idle)
        elif args.action == "stop":
            out = daemon.stop(root)
        else:
            out = daemon.status(root)
    except CadError as err:
        env = error_envelope(f"daemon {args.action}", err)
        write_line(format_envelope(env))
        return exit_code(env)
    write_line(dumps_line(out))
    return 0
