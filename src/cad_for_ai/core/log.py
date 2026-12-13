"""Logging: logs and progress go to stderr, never stdout (section 5.1); tracebacks and tool logs go to files under
.cadforai/logs/<fs id>.txt and are referenced by path, never inlined.

The "cad_for_ai" logger gets one handler that writes to the current sys.stderr (looked up at every record, so
stdout protection and test capture see it) and does not propagate to the root logger.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from cad_for_ai.core.workspace import Workspace

__all__ = ["configure", "get_logger", "write_log"]

_ROOT = "cad_for_ai"
_LOCK = threading.Lock()
_CONFIGURED = False
_LEVELS = {0: logging.WARNING, 1: logging.INFO}


class _StderrHandler(logging.StreamHandler):  # type: ignore[type-arg]
    """A StreamHandler bound to whatever sys.stderr is when a record is emitted."""

    def __init__(self) -> None:
        super().__init__(sys.stderr)

    @property  # type: ignore[override]
    def stream(self):  # type: ignore[no-untyped-def]
        return sys.stderr

    @stream.setter
    def stream(self, value: object) -> None:
        pass


def configure(verbosity: int = 0) -> None:
    """Set up stderr logging once per process: 0 warnings, 1 info, 2 debug."""
    global _CONFIGURED
    level = _LEVELS.get(int(verbosity), logging.DEBUG) if verbosity >= 0 else logging.ERROR
    with _LOCK:
        logger = logging.getLogger(_ROOT)
        if not _CONFIGURED:
            handler = _StderrHandler()
            handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
            logger.addHandler(handler)
            logger.propagate = False
            _CONFIGURED = True
        logger.setLevel(level)


def get_logger(name: str) -> logging.Logger:
    """The logger of a cad_for_ai module ("cad_for_ai.<area>"); its handlers write to stderr."""
    if not _CONFIGURED:
        configure(0)
    if name == _ROOT or name.startswith(_ROOT + "."):
        return logging.getLogger(name)
    return logging.getLogger(f"{_ROOT}.{name}")


def write_log(rid: str, text: str, *, workspace: Workspace | None = None) -> str:
    """Append `text` to .cadforai/logs/<fs id>.txt and return its workspace-relative POSIX path (Error.log)."""
    from cad_for_ai.core.workspace import _retry, current_or_find

    ws = workspace if workspace is not None else current_or_find()
    path = ws.log_path(rid)
    ws.ensure()
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
    body = f"--- {stamp}Z {rid}\n{text.rstrip()}\n"

    def append() -> None:
        with open(path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(body)

    _retry(append)
    return ws.rel(path)
