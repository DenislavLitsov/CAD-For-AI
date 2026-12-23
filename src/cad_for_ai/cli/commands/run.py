"""`cadforai run FILE [--set k=v]... [--only IDS] [--from ID] [--baseline NAME|last|none] [--workers N] [--dry-run]
[--job]` (section 5.1): run a pipeline file through design.run.

--set values are parsed like k=v params (JSON when they parse) and override the pipeline's vars; --only takes step
ids separated by commas. The exit code is 1 when the run's verdict is fail or incomplete (a failed assertion).
"""

from __future__ import annotations

import argparse

__all__ = ["HELP", "NAME", "add_arguments", "run"]

NAME = "run"
HELP = "run a pipeline file (*.cadforai.json|yaml) through design.run"


def add_arguments(p: argparse.ArgumentParser) -> None:
    """Add this command's arguments to its subparser."""
    from cad_for_ai.cli.args import add_common_flags

    p.add_argument("file", help="the pipeline file")
    p.add_argument("--set", metavar="K=V", action="append", default=[], help="override a pipeline var")
    p.add_argument("--only", metavar="IDS", help="run only these steps (comma-separated) and what they need")
    p.add_argument("--from", dest="from_step", metavar="ID", help="run from this step on")
    p.add_argument("--baseline", metavar="NAME", help="last | none | a baseline name | r:<run id>")
    p.add_argument("--save-baseline", metavar="NAME", help="store this run as a named baseline")
    p.add_argument("--workers", metavar="N", type=int, help="steps at once")
    p.add_argument("--dry-run", action="store_true", help="plan only: show each step's cache status")
    p.add_argument("--job", action="store_true", help="run detached as a job and print its id")
    p.add_argument("--detail", choices=("summary", "normal", "full"), help="envelope detail")
    p.add_argument("--format", choices=("json", "text"), default="json", help="output format")
    p.add_argument("--no-cache", action="store_true", help="run every step fresh")
    p.add_argument("--timeout", metavar="S", type=float, help="timeout of the whole run in seconds")
    add_common_flags(p)


def run(args: argparse.Namespace) -> int:
    """Run the command and return its exit code (section 5.1)."""
    import dataclasses

    from cad_for_ai.cli import prepare, say_folder
    from cad_for_ai.cli.args import call_options, parse_kv
    from cad_for_ai.cli.format import dumps_line, error_envelope, exit_code, format_envelope, write_line
    from cad_for_ai.core.errors import CadError

    try:
        root = prepare(args)
        params: dict = {"pipeline": str(args.file)}
        overrides = parse_kv(args.set)
        if overrides:
            params["vars"] = overrides
        if args.only:
            params["only"] = [s.strip() for s in str(args.only).split(",") if s.strip()]
        if args.from_step:
            params["from_step"] = args.from_step
        if args.baseline:
            params["baseline"] = args.baseline
        if args.save_baseline:
            params["save_baseline"] = args.save_baseline
        if args.workers is not None:
            params["workers"] = args.workers
        if args.dry_run:
            params["dry_run"] = True
        opts = call_options(args)
        opts = dataclasses.replace(opts, job=bool(args.job))
    except CadError as err:
        env = say_folder(error_envelope("design.run", err), args.ws)
        write_line(format_envelope(env))
        return exit_code(env)
    if opts.job:
        from cad_for_ai.runner.jobs import start_job, status

        try:
            jid = start_job("design.run", params, opts)
        except CadError as err:
            env = say_folder(error_envelope("design.run", err, params), args.ws)
            write_line(format_envelope(env))
            return exit_code(env)
        line = {"job": jid, "op": "design.run", "state": "queued"}
        try:
            line["state"] = status(jid, workspace=root).state
        except CadError:
            pass
        write_line(dumps_line(say_folder(line, args.ws)))
        return 0
    from cad_for_ai.core.execute import execute

    env = execute("design.run", params, opts)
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
