"""Local client identity for workspace change notifications."""

from __future__ import annotations

import contextlib
import contextvars
import os
from collections.abc import Iterator
from typing import Any

_VIA: contextvars.ContextVar[str] = contextvars.ContextVar("cadforai_via", default="python")
call_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("cadforai_call", default=None)
_CHANNELS = frozenset({"mcp", "jsonl", "cli", "python", "worker", "job", "viewer"})
_REPORTED: set[str] = set()


@contextlib.contextmanager
def via(channel: str) -> Iterator[None]:
    """Attribute a call without changing the environment of other threads."""
    token = _VIA.set(channel)
    try:
        yield
    finally:
        _VIA.reset(token)


def actor() -> dict[str, Any]:
    """Identification only. Never use these fields for authorization."""
    channel = os.environ.get("CADFORAI_VIA", "")
    client = os.environ.get("CADFORAI_CLIENT", "")
    return {"via": channel if channel in _CHANNELS else _VIA.get(), "client": client[:128] or None, "pid": os.getpid()}


def report_once(hook: str, exc: Exception) -> None:
    """Optional integrations should neither fail a call nor log its parameters."""
    if hook in _REPORTED:
        return
    _REPORTED.add(hook)
    with contextlib.suppress(Exception):
        from cad_for_ai.core.log import get_logger

        get_logger(__name__).debug("Skipped %s after %s", hook, type(exc).__name__)
