"""Preview settings, manage one local MCP connection or check its activity."""

from __future__ import annotations

import argparse

NAME = "connect"
HELP = "find AI clients, review or edit local MCP settings, and check recent sessions"


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "action",
        nargs="?",
        choices=(
            "list",
            "setup",
            "self-test",
            "status",
            "check",
            "detect",
            "preview",
            "add",
            "remove",
            "backups",
            "restore",
            "restore-file",
            "bundle",
        ),
        default="list",
    )
    p.add_argument("client", nargs="?", help="client ID from cadforai connect list")
    p.add_argument("--format", choices=("native", "json"), help="setup only, defaults to the client's format")
    p.add_argument("--json", action="store_true", help="machine-readable output, including Codex setup")
    p.add_argument(
        "--engine-only", action="store_true", help="self-test this engine directly before launcher activation"
    )
    p.add_argument("--dry-run", action="store_true", help="preview the requested change without writing")
    p.add_argument("--allow-scripts", action="store_true", help="allow model.script for this client (add with --yes)")
    p.add_argument("--yes", action="store_true", help="confirm a reviewed replacement, restore or script policy")
    p.add_argument("--expected-revision", help="require the file revision returned by this action's dry run")
    p.add_argument("--backup", help="backup ID from connect backups CLIENT")


def run(args: argparse.Namespace) -> int:
    from cad_for_ai.cli.args import UsageError
    from cad_for_ai.cli.format import dumps_line, write_line
    from cad_for_ai.core.stdio import protect_stdout
    from cad_for_ai.viewer import connect

    if args.engine_only and args.action != "self-test":
        raise UsageError("--engine-only applies to connect self-test")
    if args.client is not None and args.client not in connect.CLIENTS:
        raise UsageError("unknown MCP client", fix="choose a client ID from cadforai connect list", param="client")
    if args.action not in ("list", "detect", "status", "self-test") and not args.client:
        raise UsageError(
            f"connect {args.action} requires a client", fix="choose a client ID from cadforai connect list"
        )
    if (args.action != "setup" or args.json) and args.format == "native":
        raise UsageError("native output is available only for connect setup")
    if args.allow_scripts and args.action not in ("preview", "add"):
        raise UsageError("--allow-scripts applies to preview or add")
    if args.backup and args.action not in ("restore", "restore-file"):
        raise UsageError("--backup applies to restore or restore-file")
    if args.expected_revision is not None and (
        args.action not in ("add", "remove", "restore", "restore-file") or args.dry_run
    ):
        raise UsageError("--expected-revision applies to a reviewed file change")
    if args.dry_run and args.action not in ("preview", "add", "remove", "restore", "restore-file", "bundle"):
        raise UsageError("--dry-run requires an action that can change settings")
    if args.action == "self-test":
        from cad_for_ai.core.errors import exit_for
        from cad_for_ai.viewer.connection_probe import run_check

        if args.client or args.yes:
            raise UsageError("connect self-test takes no client or settings approval")
        proof = run_check(engine_only=args.engine_only)
        write_line(dumps_line(proof))
        return 0 if proof["ok"] else exit_for(proof["error"]["code"])
    if args.action == "list":
        if args.client:
            raise UsageError("connect list takes no client ID")
        write_line(dumps_line(connect.clients()))
        return 0
    if args.action == "setup":
        stream = protect_stdout()
        stream.write(connect.setup(args.client, as_json=args.json or args.format == "json") + "\n")
        stream.flush()
        return 0
    if args.action == "detect":
        write_line(dumps_line(connect.detect(args.client)))
        return 0
    if args.action == "backups":
        write_line(dumps_line(connect.backups(args.client)))
        return 0
    if args.action == "bundle":
        write_line(dumps_line(connect.bundle(args.client, dry_run=args.dry_run)))
        return 0
    if args.action in ("preview", "add", "remove", "restore", "restore-file"):
        if args.action == "preview" or args.dry_run:
            action = "add" if args.action == "preview" else args.action
            result = connect.preview(args.client, action, allow_scripts=args.allow_scripts, backup=args.backup)
        else:
            result = connect.apply(
                args.client,
                args.action,
                yes=args.yes,
                allow_scripts=args.allow_scripts,
                backup=args.backup,
                expected_revision=args.expected_revision,
            )
        write_line(dumps_line(result))
        return 0
    report = connect.status(args.client)
    write_line(dumps_line(report))
    if args.action == "check" and report["clients"][0]["state"] != "connected":
        return 1 if report["mcp_installed"] else 4
    return 0
