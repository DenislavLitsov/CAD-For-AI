"""`cadforai call OP[,OP2,...] [k=v ...] [flags]` (section 5.1).

Multi-call through core.execute.split_multicall: a shared k=v goes to every op that declares k; OP.k=v goes to
one op; the output is a JSON array of envelopes. The single-op form `cadforai <op> [k=v ...]` uses the same
flags (cli.args) and prints one envelope. --parallel runs a multi-call's ops concurrently in the worker pool;
--job starts each op as a detached job and prints {"job": "j:...", "op": ..., "state": "queued"}. The exit code of
a multi-call is the highest of its envelopes.
"""

from __future__ import annotations

import argparse
import dataclasses
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from cad_for_ai.core.execute import CallOptions
    from cad_for_ai.core.result import Envelope

__all__ = ["HELP", "NAME", "add_arguments", "run", "run_ops"]

NAME = "call"
HELP = "run one or several ops on shared parameters (OP1,OP2 k=v ...)"


def add_arguments(p: argparse.ArgumentParser) -> None:
    """Add this command's arguments to its subparser."""
    from cad_for_ai.cli.args import add_call_flags

    p.add_argument("ops", metavar="OP[,OP2,...]", help="op name, or several separated by commas")
    p.add_argument("params", metavar="k=v", nargs="*", help="parameters (JSON values, numeric identifiers stay text)")
    add_call_flags(p)


def run(args: argparse.Namespace) -> int:
    """Run the command and return its exit code (section 5.1)."""
    names = [n.strip() for n in str(args.ops).split(",") if n.strip()]
    return run_ops(names, list(args.params or ()), args, multi="," in str(args.ops))


def _job_line(op: str, jid: str, opts: CallOptions) -> dict[str, Any]:
    from cad_for_ai.runner.jobs import status

    line: dict[str, Any] = {"job": jid, "op": op, "state": "queued"}
    try:
        st = status(jid, workspace=opts.workspace)  # the workspace start_job used
    except Exception:  # noqa: BLE001 - the id is what matters; the status is informative
        return line
    line["state"] = st.state
    if not st.detached:
        line["detached"] = False
        line["warn"] = [{"code": w.get("code"), "msg": w.get("msg")} for w in st.warn]
    return line


def _execute_all(pairs: Sequence[tuple[str, dict[str, Any]]], opts: CallOptions) -> list[Envelope]:
    from cad_for_ai.core.execute import execute, folder_of, name_folder

    if opts.parallel and len(pairs) > 1:
        from cad_for_ai.runner.pool import get_pool

        pool = get_pool()
        serial = dataclasses.replace(opts, parallel=False)
        futures = [pool.submit(op, params, serial) for op, params in pairs]
        envs = [f.result() for f in futures]
        name_folder(envs[0], *folder_of(opts)[1:])
        return envs
    return [execute(op, params, opts) for op, params in pairs]


def _fix_unknown(env: Envelope, op: str) -> Envelope:
    """An unknown x.<plugin>.* op whose plugin is broken reports the plugin's error instead."""
    from cad_for_ai.cli import broken_plugin_error
    from cad_for_ai.cli.format import error_envelope
    from cad_for_ai.core.execute import name_folder

    if env.ok or env.error is None or env.error.code != "E_OP_UNKNOWN":
        return env
    err = broken_plugin_error(op)
    if err is None:
        return env
    fixed = error_envelope(op, err)
    name_folder(fixed, env.meta.get("workspace"), env.warn)  # the replaced answer had said where it looked
    return fixed


def _call_pairs(
    names: Sequence[str], params: dict[str, Any], words: Sequence[str], multi: bool
) -> list[tuple[str, dict[str, Any]]]:
    """Keep the original spelling of a numeric k=v when the receiving parameter accepts only text or null.

    Split the source keys first. Two ops sharing a key can declare different types. Explicit JSON input,
    boolean values, and parameters that accept numbers always retain their parsed types.
    """
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.execute import split_multicall
    from cad_for_ai.core.registry import active

    numeric = {}
    for word in words:
        key, _, raw = word.partition("=")
        if type(params.get(key.strip())) in (int, float):
            numeric[key.strip()] = raw.strip()
    sources = {key: key for key in params}
    pairs = split_multicall(names, sources) if multi else [(names[0], sources)]
    result = []
    for op, keys in pairs:
        values = {key: params[source] for key, source in keys.items()}
        if any(source in numeric for source in keys.values()):
            try:
                properties = active().get(op).params_schema.get("properties", {})
            except CadError:
                # Let normal execution report unknown ops and broken plugins.
                properties = {}
            for key, source in keys.items():
                if source in numeric:
                    schema = properties.get(key, {})
                    types = [item.get("type") for item in schema.get("anyOf", [schema])]
                    if "string" in types and all(t in ("string", "null") for t in types):
                        values[key] = numeric[source]
        result.append((op, values))
    return result


def run_ops(names: Sequence[str], words: Sequence[str], args: argparse.Namespace, *, multi: bool) -> int:
    """Run one op (one envelope) or a multi-call (an array of envelopes) and print the result line."""
    from cad_for_ai.cli import prepare, say_folder
    from cad_for_ai.cli.args import call_options, call_params
    from cad_for_ai.cli.format import dumps_line, error_envelope, exit_code, format_envelope, write_line
    from cad_for_ai.core.errors import CadError

    label = ",".join(names) or "call"
    try:
        params = call_params(args, words)
        opts = call_options(args, params)
        prepare(args)
        pairs = _call_pairs(names, params, words, multi)
    except CadError as err:
        env = say_folder(error_envelope(label, err), args.ws)
        write_line(format_envelope(env, fmt=getattr(args, "format", "json")))
        return exit_code(env)
    if opts.job:
        from cad_for_ai.runner.jobs import start_job

        lines = []
        for op, p in pairs:
            try:
                lines.append(_job_line(op, start_job(op, p, opts), opts))
            except CadError as err:
                env = say_folder(error_envelope(op, err, p), opts.workspace)
                write_line(format_envelope(env))
                return exit_code(env)
        say_folder(lines[0], opts.workspace)
        write_line(dumps_line(lines if multi else lines[0]))
        return 0
    envs = [_fix_unknown(env, op) for env, (op, _) in zip(_execute_all(pairs, opts), pairs)]
    fmt = getattr(args, "format", "json")
    texts = [
        format_envelope(env, fmt=fmt, detail=opts.detail, fields=opts.fields, budget_tokens=opts.budget_tokens)
        for env in envs
    ]
    if not multi:
        write_line(texts[0])
    elif fmt == "text":
        write_line("\n\n".join(texts))
    else:
        write_line("[" + ",".join(texts) + "]")
    return max(exit_code(env) for env in envs)
