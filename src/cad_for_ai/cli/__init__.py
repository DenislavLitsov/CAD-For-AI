"""The cadforai command line (section 5.1): one compact ASCII JSON line on the protected stdout, exit codes by verdict
and error code, commands as modules under cli/commands/.

Shared by the command modules: `workspace_root(ws)` (the workspace of --ws or discovery) and `prepare(args)`, which
reads (or builds) the warm manifest and then loads the file plugins of every source (CLI load policy: all sources:
installed distributions, the workspace's plugin dirs, CADFORAI_PLUGIN_PATH and --plugin), so workspace plugins never
enter the per-user manifest. Imports stay inside the functions (lazy-import rule of section 2.2).
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

__all__ = ["broken_plugin_error", "prepare", "workspace_root"]


def workspace_root(ws: str | None = None) -> Path:
    """The workspace root of --ws DIR, else CADFORAI_WORKSPACE, the nearest ancestor with .cadforai/ or
    cadforai.json, or the current directory (the per-user default replaces unsuitable directories)."""
    from cad_for_ai.core.workspace import Workspace

    try:
        return Path(Workspace.find(explicit=Path(ws) if ws else None).root)
    except NotImplementedError:
        return Path(ws).resolve() if ws else Path.cwd().resolve()


def prepare(args: argparse.Namespace) -> Path:
    """Warm the registry, then load every plugin source for this command; returns the workspace root."""
    from cad_for_ai.core.registry import active
    from cad_for_ai.plugins.loader import load_plugins

    root = workspace_root(getattr(args, "ws", None))
    active().manifest()  # read or build the manifest first: file plugins stay out of it
    load_plugins(
        workspace=root,
        extra_paths=list(getattr(args, "plugin", None) or ()),
        restricted=False if getattr(args, "ws", None) else None,
    )
    return root


def broken_plugin_error(op: str) -> Any:
    """The E_PLUGIN error of a broken file plugin that would have provided `op` (x.<plugin>.<name>), else None."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.plugins.loader import records

    parts = op.split("@")[0].split(".")
    if len(parts) != 3 or parts[0] != "x":
        return None
    for rec in records():
        if rec.name == parts[1] and rec.status != "ok":
            return CadError(
                "E_PLUGIN" if rec.status == "broken" else "E_PLUGIN_INCOMPATIBLE",
                f"plugin {rec.name} did not load: {rec.error or rec.status}",
                "fix the plugin and run cadforai plugin test on it" + (f"; log {rec.log}" if rec.log else ""),
                log=rec.log,
            )
    return None
