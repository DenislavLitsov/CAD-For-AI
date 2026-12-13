"""`cadforai doctor` (section 5.1).

Python, platform, version, kernels, extras, tools, CPUs and workers, workspace, plugins and cache size
(core.doctor.collect), as one JSON line. The CLI loads every plugin source first, so broken workspace plugins are
listed with their E_PLUGIN error and log path; the runner adds the CPU slots other cadforai processes hold now.
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import platform
import sys
from collections.abc import Mapping, Sequence
from typing import Any

__all__ = ["HELP", "NAME", "add_arguments", "run"]

NAME = "doctor"
HELP = "report the environment: kernels, extras, tools, CPUs, plugins"


def add_arguments(p: argparse.ArgumentParser) -> None:
    """Add this command's arguments to its subparser."""
    from cad_for_ai.cli.args import add_common_flags

    add_common_flags(p)


def _fallback(root: Any) -> dict[str, Any]:
    """A minimal report while core.doctor.collect is not available."""
    import cad_for_ai
    from cad_for_ai.core.tools import describe_tools
    from cad_for_ai.runner.cpu import allowed_cpus, plan_workers

    cpus = allowed_cpus()
    return {
        "python": platform.python_version(),
        "platform": f"{sys.platform}-{platform.machine()}",
        "version": cad_for_ai.__version__,
        "cpus": cpus,
        "workers": len(plan_workers(cpus)),
        "workspace": root.as_posix(),
        "tools": describe_tools(),
    }


def _merge_plugins(table: Any, loaded: Sequence[Any]) -> dict[str, Any]:
    """The plugin table of the report plus the plugins this CLI process loaded (workspace files, --plugin):
    {"cols": ["name", "origin", "status", "ops", "error"], "rows"}; a broken plugin's error names its log."""
    cols = ["name", "origin", "status", "ops", "error"]
    rows: list[list[Any]] = []
    if isinstance(table, Mapping) and isinstance(table.get("rows"), list):
        cols = list(table.get("cols") or cols)
        rows = [list(r) for r in table["rows"]]
    elif isinstance(table, list):
        rows = [[p.get(c) for c in cols] for p in table if isinstance(p, Mapping)]
    index = {c: i for i, c in enumerate(cols)}
    known = {(r[index["name"]], r[index["origin"]]) for r in rows if "name" in index and "origin" in index}
    for rec in loaded:
        if (rec.name, rec.origin) in known:
            continue
        values = dataclasses.asdict(rec)
        values["ops"] = len(rec.ops)
        if rec.log:
            values["error"] = f"{rec.error} (log {rec.log})"
        rows.append([values.get(c) for c in cols])
    return {"cols": cols, "rows": rows}


def run(args: argparse.Namespace) -> int:
    """Run the command and return its exit code (section 5.1)."""
    from cad_for_ai.cli import prepare
    from cad_for_ai.cli.format import dumps_line, error_envelope, exit_code, format_envelope, write_line
    from cad_for_ai.core import doctor
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.workspace import Workspace
    from cad_for_ai.plugins.loader import records
    from cad_for_ai.runner.lease import CpuLease

    try:
        root = prepare(args)
        try:
            report: dict[str, Any] = dict(doctor.collect(Workspace.find(explicit=root)))
        except NotImplementedError:
            report = _fallback(root)
        report["plugins"] = _merge_plugins(report.get("plugins"), records())
        lease = CpuLease()
        report["cpu_slots"] = {"slots": len(lease.slots), "per_slot": lease.per_slot, "busy": lease.busy()}
        report.setdefault("pid", os.getpid())
    except CadError as err:
        env = error_envelope("doctor", err)
        write_line(format_envelope(env))
        return exit_code(env)
    write_line(dumps_line(report))
    return 0
