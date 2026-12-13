"""`cadforai config show [--effective] [--why]` (section 5.1).

Prints the configuration; --why names the layer every value came from (Settings.sources).
- `config show`: the configuration files of the user and of the workspace (paths and contents).
- `config show --effective`: every effective value by dotted key.
- `config show --effective --why` (or --why): a table of key, value and layer (package, user, workspace, env,
  session).
"""

from __future__ import annotations

import argparse
import os
from typing import Any

__all__ = ["HELP", "NAME", "add_arguments", "run"]

NAME = "config"
HELP = "show the configuration and where each value came from"


def add_arguments(p: argparse.ArgumentParser) -> None:
    """Add this command's arguments to its subparser."""
    from cad_for_ai.cli.args import add_common_flags

    p.add_argument("action", nargs="?", choices=("show",), default="show")
    p.add_argument("--effective", action="store_true", help="every effective value")
    p.add_argument("--why", action="store_true", help="with the layer each value came from")
    add_common_flags(p)


def _file(path: Any) -> dict[str, Any]:
    import json

    entry: dict[str, Any] = {"path": path.as_posix(), "exists": path.is_file()}
    if entry["exists"]:
        try:
            entry["config"] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            entry["error"] = str(exc)[:120]
    return entry


def run(args: argparse.Namespace) -> int:
    """Run the command and return its exit code (section 5.1)."""
    from cad_for_ai.cli import workspace_root
    from cad_for_ai.cli.format import dumps_line, error_envelope, exit_code, format_envelope, write_line
    from cad_for_ai.core import config, paths
    from cad_for_ai.core.errors import CadError

    try:
        root = workspace_root(args.ws)
        settings = config.load_settings(root)
        if args.why:
            rows = [[key, value, layer] for key, value, layer in config.effective(settings)]
            out: Any = {"cols": ["key", "value", "layer"], "rows": rows}
        elif args.effective:
            out = {key: value for key, value, _ in config.effective(settings)}
        else:
            out = {
                "user": _file(paths.config_dir() / "config.json"),
                "workspace": _file(root / "cadforai.json"),
                "env": {k: v for k, v in sorted(os.environ.items()) if k in config.ENV_VARS},
            }
    except CadError as err:
        env = error_envelope("config show", err)
        write_line(format_envelope(env))
        return exit_code(env)
    write_line(dumps_line(out))
    return 0
