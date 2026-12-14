"""`cadforai describe OP [--schema] [--examples]` (section 5.1).

Parameters (type, unit, default, range), returned metrics, errors, accuracy and an example
(Registry.describe(...).text(), the same text MCP cad_describe returns). An unknown op prints an E_OP_UNKNOWN
envelope with did_you_mean (exit 2).
"""

from __future__ import annotations

import argparse

__all__ = ["HELP", "NAME", "add_arguments", "run"]

NAME = "describe"
HELP = "show an op's parameters, metrics, errors and example"


def add_arguments(p: argparse.ArgumentParser) -> None:
    """Add this command's arguments to its subparser."""
    from cad_for_ai.cli.args import add_common_flags

    p.add_argument("op", help="op name, e.g. measure.thickness")
    p.add_argument("--schema", action="store_true", help="append the JSON Schema of the parameters")
    p.add_argument("--examples", action="store_true", help="every example instead of the first")
    p.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="json includes the full schema, metrics and all examples",
    )
    add_common_flags(p)


def run(args: argparse.Namespace) -> int:
    """Run the command and return its exit code (section 5.1)."""
    from cad_for_ai.cli import broken_plugin_error, prepare
    from cad_for_ai.cli.format import error_envelope, exit_code, format_envelope, write_line
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.registry import active

    try:
        prepare(args)
        description = active().describe(args.op)
    except CadError as err:
        if err.code == "E_OP_UNKNOWN":
            err = broken_plugin_error(args.op) or err
        env = error_envelope(args.op, err)
        write_line(format_envelope(env))
        return exit_code(env)
    if args.format == "json":
        from cad_for_ai.cli.format import dumps_line

        write_line(dumps_line(description.as_dict()))
    else:
        write_line(description.text(schema=args.schema, examples=args.examples))
    return 0
