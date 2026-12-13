"""Parallel runner (section 5.3): CPU-affinity worker plans, cross-process CPU-slot leases, the module-launched worker
pool with progress and cancel, and detached jobs.

Task hooks. Pool workers and job runners run every op through `core.execute.execute`, inside `task_hooks(...)`: a
context variable holding the task's progress callback and cancel event. execute reads it (`current_task()`) when it
builds the top-level Ctx of a call, so `ctx.progress` reaches the parent (pool) or status.json (job) and
`Pool.cancel` / `cadforai job cancel` reach `ctx.check_cancel`; calls inside a task also run in-process.
"""

from __future__ import annotations

import contextlib
import contextvars
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass

__all__ = ["TaskHooks", "current_task", "task_hooks"]


@dataclass(frozen=True)
class TaskHooks:
    """What a runner gives the top-level Ctx of the op it runs: progress callback and cancel event."""

    on_progress: Callable[[float, str], None] | None = None
    cancel: threading.Event | None = None


_TASK: contextvars.ContextVar[TaskHooks | None] = contextvars.ContextVar("cadforai_task_hooks", default=None)


def current_task() -> TaskHooks | None:
    """The hooks of the task running in this context, or None."""
    return _TASK.get()


@contextlib.contextmanager
def task_hooks(
    *, on_progress: Callable[[float, str], None] | None = None, cancel: threading.Event | None = None
) -> Iterator[TaskHooks]:
    """Run the block as one runner task: core.execute gives the top-level Ctx of every call inside it these hooks."""
    hooks = TaskHooks(on_progress=on_progress, cancel=cancel)
    token = _TASK.set(hooks)
    try:
        yield hooks
    finally:
        _TASK.reset(token)
