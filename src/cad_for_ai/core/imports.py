"""Imports made by calls that run at the same time: parallel tool calls of a server, a script with threads.

The parts of a package often import each other (scipy, shapely, pyvista, build123d, our own kernel). Two threads that
begin with different parts then wait for each other. Python ends that by letting one import fail or go on with
half-loaded modules, and some packages stay broken until the process ends. `in_turn` keeps calls out of each other's
way. It loads no outside package that no call asks for, so a call that needs little stays fast.
"""

from __future__ import annotations

import contextlib
import contextvars
import sys
import threading
from collections.abc import Callable, Iterator
from typing import Any

__all__ = ["in_turn"]

_WAIT_S = 120.0  # no package takes this long to load, and waiting without end would be worse than a failed import
_TURN = threading.RLock()  # held while a call loads an outside package with everything it needs
_WAITS: contextvars.ContextVar[bool] = contextvars.ContextVar("cadforai_imports_in_turn", default=False)
_SETUP = threading.Lock()
_ready = False


@contextlib.contextmanager
def in_turn(*, prepare: bool = True) -> Iterator[None]:
    """Every call runs in this block. Outside packages that it imports, also in threads of ctx.map, are loaded by one
    call at a time. In a process with several threads the first block sets this up and loads the kernel as a whole.
    With prepare=False the block only waits for calls that are running already. That is for code that can come before
    the first call, such as a plugin file at the start of a server."""
    token = _WAITS.set(True)
    try:
        if prepare and not _ready and threading.active_count() > 1:
            _get_ready()
        yield
    finally:
        _WAITS.reset(token)


def _get_ready() -> None:
    global _ready
    with _SETUP:
        if not _ready:
            _wait_before_loading()
            with contextlib.suppress(Exception):  # an op that needs the kernel reports what is wrong with it
                import cad_for_ai.kernel  # noqa: F401
            _ready = True


def _wait_before_loading() -> None:
    """Let imports wait for their turn, in front of the function of Python that loads every module not loaded yet.

    An import hook would come too late: it runs while its module is locked, and two threads that wait there can block
    each other for good. Not waiting are

    - threads without a call: the event loop of a server, and threads that a package starts while it is being loaded;
    - our own modules, so a call that needs nothing from outside is not held up by one that loads build123d."""
    from importlib import _bootstrap  # type: ignore[attr-defined]

    load: Callable[..., Any] | None = getattr(_bootstrap, "_find_and_load", None)
    code = getattr(load, "__code__", None)
    if load is None or code is None:  # a Python that works differently: imports stay as they are
        return
    waits, turn, loaded = _WAITS.get, _TURN, sys.modules

    def find_and_load(name: str, *args: Any) -> Any:
        if not waits() or name in loaded or name.partition(".")[0] == "cad_for_ai":
            return load(name, *args)
        mine = turn.acquire(timeout=_WAIT_S)
        # What this package imports in turn belongs to it: no second wait, not even in a thread that it starts and that
        # takes over our context (an option of Python 3.14, the rule in free-threaded builds).
        token = _WAITS.set(False)
        try:
            return load(name, *args)
        finally:
            _WAITS.reset(token)
            if mine:
                turn.release()

    # Python leaves the frames of its import system out of tracebacks and never blames them for a warning.
    find_and_load.__code__ = find_and_load.__code__.replace(co_filename=code.co_filename)
    _bootstrap._find_and_load = find_and_load
