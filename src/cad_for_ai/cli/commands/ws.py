"""`cadforai ws init | info | models [NAME] | gc` (section 5.1).

Workspace commands; `ws init` prints a one-line hint about `cadforai init --agents`. Each prints one JSON line:
init and info the workspace report (root, default, models, versions, results, cache_mb, jobs_running), models a
table {"cols", "rows"} of name, v, kind, hash, op, time, gc what was freed: first the result cache is evicted down
to settings.cache_gb (least recently used entries with their produced files and unnamed objects:
cache_entries_evicted), then unreferenced objects are removed (objects_removed, freed_mb, versions_removed). gc runs
only with --ws or CADFORAI_WORKSPACE, because it deletes for good. When neither named the workspace, the other lines
also say which one it was.
"""

from __future__ import annotations

import argparse
from typing import Any

__all__ = ["HELP", "NAME", "add_arguments", "run"]

NAME = "ws"
HELP = "create or inspect the workspace, list model versions, collect garbage"


def add_arguments(p: argparse.ArgumentParser) -> None:
    """Add this command's arguments to its subparser."""
    from cad_for_ai.cli.args import add_common_flags

    p.add_argument("action", choices=("init", "info", "models", "gc"), help="gc deletes old versions and needs --ws")
    p.add_argument("name", nargs="?", help="models: only this name")
    p.add_argument("--kind", help="models: only this model kind")
    p.add_argument("--keep", type=int, default=5, help="gc: versions kept per name (default 5)")
    add_common_flags(p)


def run(args: argparse.Namespace) -> int:
    """Run the command and return its exit code (section 5.1)."""
    from pathlib import Path

    from cad_for_ai.cli import say_folder
    from cad_for_ai.cli.format import dumps_line, error_envelope, exit_code, format_envelope, write_line
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.workspace import Workspace

    try:
        ws = Workspace.find(explicit=Path(args.ws) if args.ws else None)
        out: Any
        if args.action == "init":
            # Asked before init() makes the folder a project: a new project is what the user wants, another folder is not.
            warn = say_folder({"root": None}, args.ws).get("warn")
            out = dict(ws.init())
            out["hint"] = "cadforai init --agents adds a CAD_For_AI section to this project's AGENTS.md"
            if warn:
                out["warn"] = warn
        elif args.action == "info":
            out = ws.info()
        elif args.action == "models":
            rows = ws.models(args.name, args.kind)
            cols = ["name", "v", "kind", "hash", "op", "time"]
            out = {"cols": cols, "rows": [[r.get(c) for c in cols] for r in rows]}
        else:
            from cad_for_ai.core import link
            from cad_for_ai.core.config import load_settings
            from cad_for_ai.core.execute import CallOptions, assumed_folder, folder_named
            from cad_for_ai.core.workspace import GC_GRACE_S, need_named_folder

            named = folder_named(CallOptions(workspace=Path(args.ws) if args.ws else None))
            with link.assume(assumed_folder(ws, named)):
                need_named_folder(ws, "ws gc")
            if int(args.keep) < 1:
                raise CadError(
                    "E_PARAM_RANGE", f"--keep must be >= 1, not {args.keep}", "pass --keep 1 or more", param="--keep"
                )
            evicted = ws.cache.evict(float(load_settings(ws.root).cache_gb), grace_s=GC_GRACE_S)
            out = {**ws.gc(keep_versions=int(args.keep)), "cache_entries_evicted": evicted}
        if args.action != "init":
            say_folder(out, args.ws)
    except CadError as err:
        env = say_folder(error_envelope(f"ws {args.action}", err), args.ws)
        write_line(format_envelope(env))
        return exit_code(env)
    write_line(dumps_line(out))
    return 0
