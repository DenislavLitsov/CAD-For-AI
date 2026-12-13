"""`cadforai verify [FILE] [--ids R-0001,...]` (section 5.1): re-run a workspace's regression cases
(checks.cadforai.json by default) through check.regress; exit 1 when a case fails."""

from __future__ import annotations

import argparse

__all__ = ["HELP", "NAME", "add_arguments", "run"]

NAME = "verify"
HELP = "re-run the regression cases of checks.cadforai.json (check.regress)"


def add_arguments(p: argparse.ArgumentParser) -> None:
    """Add this command's arguments to its subparser."""
    from cad_for_ai.cli.args import add_common_flags

    p.add_argument("file", nargs="?", default="checks.cadforai.json", help="the regression file")
    p.add_argument("--ids", metavar="IDS", help="only these case ids (comma-separated)")
    p.add_argument("--detail", choices=("summary", "normal", "full"), help="envelope detail")
    p.add_argument("--format", choices=("json", "text"), default="json", help="output format")
    p.add_argument("--no-cache", action="store_true", help="re-run every case fresh")
    p.add_argument("--timeout", metavar="S", type=float, help="timeout in seconds")
    add_common_flags(p)


def run(args: argparse.Namespace) -> int:
    """Run the command and return its exit code (section 5.1)."""
    import dataclasses

    from cad_for_ai.cli import prepare
    from cad_for_ai.cli.args import call_options
    from cad_for_ai.cli.format import error_envelope, exit_code, format_envelope, write_line
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.execute import execute

    try:
        root = prepare(args)
        params: dict = {"file": str(args.file)}
        if args.ids:
            params["ids"] = [s.strip() for s in str(args.ids).split(",") if s.strip()]
        opts = dataclasses.replace(call_options(args), workspace=root)
    except CadError as err:
        env = error_envelope("check.regress", err)
        write_line(format_envelope(env))
        return exit_code(env)
    env = execute("check.regress", params, opts)
    write_line(
        format_envelope(
            env,
            fmt=getattr(args, "format", "json"),
            detail=opts.detail,
            fields=opts.fields,
            budget_tokens=opts.budget_tokens,
        )
    )
    return exit_code(env)
