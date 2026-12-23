"""`cadforai profile ls [KIND] | show KIND:ID` (section 5.1).

Lists profiles (core.profiles.list_profiles) as a table {"cols": ["ref", "source"], "rows"}, or shows one after
inherits: {"ref", "source", "path", "digest", "data"}.
"""

from __future__ import annotations

import argparse
from typing import Any

__all__ = ["HELP", "NAME", "add_arguments", "run"]

NAME = "profile"
HELP = "list or show printer, material, sheet and other profiles"


def add_arguments(p: argparse.ArgumentParser) -> None:
    """Add this command's arguments to its subparser."""
    from cad_for_ai.cli.args import add_common_flags

    p.add_argument("action", choices=("ls", "show"))
    p.add_argument("target", nargs="?", help="ls: a profile kind; show: KIND:ID")
    add_common_flags(p)


def run(args: argparse.Namespace) -> int:
    """Run the command and return its exit code (section 5.1)."""
    from cad_for_ai.cli import prepare, say_folder
    from cad_for_ai.cli.format import dumps_line, error_envelope, exit_code, format_envelope, write_line
    from cad_for_ai.core import profiles
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.workspace import Workspace, using

    try:
        root = prepare(args)
        with using(Workspace.find(explicit=root)):
            out: Any
            if args.action == "ls":
                rows = profiles.list_profiles(args.target or None)
                out = {"cols": ["ref", "source"], "rows": [list(r) for r in rows]}
            else:
                if not args.target or ":" not in args.target:
                    raise CadError(
                        "E_PARAM_TYPE",
                        "profile show needs KIND:ID, e.g. printer:fdm_generic_0.4",
                        "list them with: cadforai profile ls",
                        param="target",
                    )
                prof = profiles.load_profile(args.target)
                out = {
                    "ref": f"{prof.kind}:{prof.id}",
                    "source": prof.source,
                    "path": prof.path,
                    "digest": prof.digest[:16],
                    "data": dict(prof.data),
                }
    except CadError as err:
        env = say_folder(error_envelope(f"profile {args.action}", err), args.ws)
        write_line(format_envelope(env))
        return exit_code(env)
    write_line(dumps_line(say_folder(out, args.ws)))
    return 0
