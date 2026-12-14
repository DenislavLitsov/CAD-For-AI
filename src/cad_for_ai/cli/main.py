"""Entry point of the `cadforai` console script (pyproject: cadforai = "cad_for_ai.cli.main:main").

`cadforai <op> [k=v ...] [flags]`: any first word containing "." is an op name; other first words name a command
module of cli/commands/. At start the CLI calls core.stdio.protect_stdout() and reconfigures stdout to UTF-8; when
settings.daemon is "auto" and a live daemon of the same version serves this workspace, the request is forwarded.

Every answer is one line on the protected stdout: a compact ASCII JSON envelope (usage errors included, with exit 2)
or the text of describe, ops and help. Leading -v / -vv turn on info / debug logging on stderr.

Daemon forwarding hook (WP-agent): `cad_for_ai.serve.client.forward(argv: list[str], *, cwd: str)` returns
(exit_code, output_text) when a live daemon of this version served the request, or None to run in-process. Op calls
and `call` are forwarded unless --plugin is given or CADFORAI_DAEMON / settings.daemon is off.
"""

from __future__ import annotations

import argparse
import importlib
import os
import sys
from collections.abc import Sequence

__all__ = ["main"]

_OFF = ("off", "0", "false", "no", "never")


def _usage() -> str:
    from cad_for_ai.cli.commands import load_all

    lines = [
        "usage: cadforai <op> [k=v ...] [flags]   (any first word containing '.' is an op name)",
        "       cadforai <command> [args]          (cadforai <command> --help for its flags)",
        "find ops: cadforai ops <task words>;  describe one: cadforai describe <op>",
        "commands:",
    ]
    modules = load_all()
    width = max((len(n) for n in modules), default=8)
    for name, module in modules.items():
        lines.append(f"  {name.ljust(width)}  {getattr(module, 'HELP', '')}")
    return "\n".join(lines)


def _parse(parser: argparse.ArgumentParser, rest: Sequence[str]) -> argparse.Namespace:
    try:
        return parser.parse_intermixed_args(list(rest))
    except TypeError:  # subparsers or REMAINDER: no intermixed parsing
        return parser.parse_args(list(rest))


def _daemon_mode() -> str:
    env = os.environ.get("CADFORAI_DAEMON", "").strip()
    if env:
        return env.lower()
    try:
        from cad_for_ai.core.config import load_settings

        return str(load_settings().daemon).lower()
    except Exception:  # noqa: BLE001 - incl. NotImplementedError: the package default
        return "auto"


def _forward(args: Sequence[str]) -> int | None:
    """Forward an op call to a live daemon of this workspace (5.4); None runs it in-process."""
    if any(a == "--plugin" or a.startswith("--plugin=") for a in args):
        return None
    if _daemon_mode() in _OFF:
        return None
    try:
        client = importlib.import_module("cad_for_ai.serve.client")
    except Exception:  # noqa: BLE001 - no daemon support installed or importable: run in-process
        return None
    forward = getattr(client, "forward", None)
    if not callable(forward):
        return None
    try:
        answer = forward(list(args), cwd=os.getcwd())
    except Exception:  # noqa: BLE001 - a daemon problem never fails the call: run in-process
        return None
    if answer is None:
        return None
    from cad_for_ai.cli.format import write_line

    code, text = answer
    write_line(str(text))
    return int(code)


def _run(args: list[str]) -> int:
    from cad_for_ai.cli import commands
    from cad_for_ai.cli.args import ArgumentParser, UsageError, add_call_flags
    from cad_for_ai.cli.format import write_line

    verbosity = 0
    while args and args[0] in ("-v", "-vv", "--verbose"):
        verbosity += 2 if args.pop(0) == "-vv" else 1
    if verbosity:
        try:
            from cad_for_ai.core.log import configure

            configure(min(verbosity, 2))
        except NotImplementedError:
            pass
    if not args or args[0] in ("-h", "--help", "help"):
        write_line(_usage())
        return 0
    if args[0] in ("--version", "-V", "version"):
        import cad_for_ai

        write_line(f"cadforai {cad_for_ai.__version__}")
        return 0
    first = args[0]
    if "." in first and not first.startswith("-"):
        forwarded = _forward(args)
        if forwarded is not None:
            return forwarded
        from cad_for_ai.cli.commands import call

        parser = ArgumentParser(prog=f"cadforai {first}", description=f"run op {first}")
        parser.add_argument(
            "params", metavar="k=v", nargs="*", help="parameters (JSON values, numeric identifiers stay text)"
        )
        add_call_flags(parser)
        ns = _parse(parser, args[1:])
        return call.run_ops([first], list(ns.params or ()), ns, multi=False)
    module = commands.find(first)
    if module is None:
        import difflib

        known = sorted(commands.load_all())
        close = difflib.get_close_matches(first, known, n=3, cutoff=0.6)
        raise UsageError(
            f"no command named {first!r} (op names contain a dot)",
            code="E_OP_UNKNOWN",
            fix=f"did you mean {close[0]}?" if close else "cadforai --help lists the commands; cadforai ops finds ops",
            did_you_mean=close,
        )
    if getattr(module, "NAME", first) == "call":
        forwarded = _forward(args)
        if forwarded is not None:
            return forwarded
    parser = ArgumentParser(prog=f"cadforai {module.NAME}", description=getattr(module, "HELP", None))
    module.add_arguments(parser)
    ns = _parse(parser, args[1:])
    if module.NAME == "serve":
        import atexit
        from pathlib import Path

        from cad_for_ai.core import link

        previous = os.environ.get("CADFORAI_VIA")
        os.environ["CADFORAI_VIA"] = ns.mode
        try:
            link.session_start(ns.transport if ns.mode == "mcp" else "jsonl", pin=Path(ns.ws) if ns.ws else None)
            atexit.register(link.session_stop)
            return int(module.run(ns) or 0)
        finally:
            link.session_stop()
            atexit.unregister(link.session_stop)
            if previous is None:
                os.environ.pop("CADFORAI_VIA", None)
            else:
                os.environ["CADFORAI_VIA"] = previous
    return int(module.run(ns) or 0)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line (argv defaults to sys.argv[1:]) and return the exit code of section 5.1: 0 ok (verdict
    pass, warn or none), 1 verdict fail or incomplete or a failed assertion, 2 usage, 3 model or reference,
    4 missing dependency, tool or plugin, 5 external tool failed, 6 timeout, cancel or size limit, 7 planned op,
    10 internal."""
    from cad_for_ai.cli.args import UsageError
    from cad_for_ai.cli.format import error_envelope, exit_code, format_envelope, write_line
    from cad_for_ai.core import link
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.stdio import is_protected, protect_stdout, restore_stdout

    args = list(sys.argv[1:] if argv is None else argv)
    was_protected = is_protected()
    protect_stdout()
    try:
        with link.via("cli"):
            return _run(args)
    except UsageError as err:
        env = error_envelope("cadforai", err.to_error())
        write_line(format_envelope(env))
        return exit_code(env)
    except CadError as err:
        env = error_envelope("cadforai", err)
        write_line(format_envelope(env))
        return exit_code(env)
    except SystemExit as stop:  # argparse --help
        return stop.code if isinstance(stop.code, int) else 0
    except KeyboardInterrupt:
        env = error_envelope("cadforai", CadError("E_CANCELLED", "interrupted", "run the command again"))
        write_line(format_envelope(env))
        return 6
    except Exception as exc:  # noqa: BLE001 - one JSON error line instead of a traceback on stdout
        import traceback

        from cad_for_ai.core.errors import wrap

        traceback.print_exc(file=sys.stderr)
        env = error_envelope("cadforai", wrap(exc, op="cadforai"))
        write_line(format_envelope(env))
        return exit_code(env)
    finally:
        if argv is not None and not was_protected:
            restore_stdout()
