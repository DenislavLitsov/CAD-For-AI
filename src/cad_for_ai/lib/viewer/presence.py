"""Engine heartbeat records shared with the read-only selection operation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from cad_for_ai.core import link
from cad_for_ai.core.workspace import Workspace


def publish(ws: Workspace, *, inst: str, port: int = 0, **extra: Any) -> None:
    """Refresh at ten-second intervals while the engine is showing this workspace."""
    try:
        link.publish_viewer({**extra, "folder": ws.root.as_posix(), "inst": inst, "port": port})
    except (OSError, ValueError, TypeError) as exc:
        link.report_once("viewer presence", exc)


def remove(inst: str) -> None:
    link.remove_viewer(inst)


def status(ws: Workspace) -> tuple[str, str | None]:
    records = link.viewers()
    if not records:
        return "closed", None
    if any(link.same_folder(ws.root, Path(record["folder"])) for record in records):
        return "open", None
    return "elsewhere", records[0]["folder"]
