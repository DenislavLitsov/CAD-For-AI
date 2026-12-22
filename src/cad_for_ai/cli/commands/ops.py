"""`cadforai ops [WORDS...] [--ns NS] [--planned] [--all]` (section 5.1).

No words: the namespace map with op counts and the planned namespaces; words: ranked signature lines
(Registry.find). --ns lists one namespace, --all every op, --planned includes reserved contracts (alone: lists
them). --format json prints the same as a JSON array.
"""

from __future__ import annotations

import argparse
from typing import Any

__all__ = ["HELP", "NAME", "add_arguments", "run"]

NAME = "ops"
HELP = "list namespaces, or find ops by task words"
_WIDTH = 118


def add_arguments(p: argparse.ArgumentParser) -> None:
    """Add this command's arguments to its subparser."""
    from cad_for_ai.cli.args import add_common_flags

    p.add_argument("words", nargs="*", help="task words, e.g. wall thickness")
    p.add_argument("--ns", metavar="NS", help="only this namespace")
    p.add_argument("--planned", action="store_true", help="include reserved contracts (wanted ops)")
    p.add_argument("--all", action="store_true", help="every op's signature line")
    p.add_argument("--limit", type=int, default=15, help="ranked lines for task words (default 15)")
    p.add_argument("--format", choices=("text", "json"), default="text")
    add_common_flags(p)


def _wrap(items: list[str]) -> list[str]:
    lines: list[str] = []
    current = ""
    for item in items:
        candidate = f"{current}  {item}" if current else item
        if len(candidate) > _WIDTH and current:
            lines.append(current)
            current = item
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def _namespace_map(fmt: str) -> str:
    from cad_for_ai.cli.format import dumps_line
    from cad_for_ai.core.registry import active

    rows = active().namespaces()
    shipped = [r for r in rows if r.status != "planned" or r.ops]
    planned_only = [r.namespace for r in rows if r.status == "planned" and not r.ops]
    reserved = sum(len(r.planned) for r in shipped)
    if fmt == "json":
        return dumps_line(
            [
                {
                    "namespace": r.namespace,
                    "domain": r.domain,
                    "status": r.status,
                    "ops": r.ops,
                    "planned": len(r.planned),
                }
                for r in rows
            ]
        )
    lines = _wrap([f"{r.namespace} {r.ops}" for r in shipped])
    tail = f"(+{reserved} reserved ops in shipped namespaces; --planned to list)"
    if not planned_only and not reserved:
        return "\n".join([*lines, "planned: none"])
    lines.append(f"planned: {' '.join(planned_only)} {tail}" if planned_only else f"planned: {tail}")
    return "\n".join(lines)


def run(args: argparse.Namespace) -> int:
    """Run the command and return its exit code (section 5.1)."""
    from cad_for_ai.cli import prepare
    from cad_for_ai.cli.format import dumps_line, write_line
    from cad_for_ai.core.registry import active

    prepare(args)
    words = " ".join(args.words or ()).strip()
    if not (words or args.ns or args.all or args.planned):
        write_line(_namespace_map(args.format))
        return 0
    limit = max(1, args.limit) if words else 100_000
    entries = active().find(words, namespace=args.ns or "", planned=args.planned, limit=limit)
    if args.planned and not (words or args.ns or args.all):
        entries = [e for e in entries if e.stability == "planned"]
    planned = [e.name for e in entries if e.stability == "planned"]
    providers = _providers(planned) if planned else {}
    if args.format == "json":
        rows: list[dict[str, Any]] = []
        for e in entries:
            row: dict[str, Any] = {
                "name": e.name,
                "sig": e.sig,
                "stability": e.stability,
                "available": e.available,
                "reason": e.reason,
            }
            if e.stability == "planned":
                row["providers"] = providers[e.name]
                row["provider"] = e.provider
            rows.append(row)
        write_line(dumps_line(rows))
        return 0
    if not entries:
        write_line("no op matches; cadforai ops lists the namespaces, cadforai ops --planned the wanted ones")
        return 0
    lines = []
    for e in entries:
        line = e.search_line()
        if providers.get(e.name):
            line += " providers: " + "; ".join(providers[e.name][:2])
        lines.append(line)
    write_line("\n".join(lines))
    return 0


def _providers(names: list[str]) -> dict[str, list[str]]:
    """Install hints of the known plugins implementing each reserved contract (section 7.4: the plugin index in its
    load order, CADFORAI_PLUGIN_INDEX > the refreshed copy > the shipped snapshot); empty lists when the index
    cannot be read."""
    try:
        from cad_for_ai.plugins import index

        idx = index.load_index()
        return {name: [str(h) for h in index.install_hints(name, idx)] for name in names}
    except Exception:  # noqa: BLE001 - an unreadable index leaves the lines as they are
        return {name: [] for name in names}
