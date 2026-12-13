"""Stdout protection (section 5.1): the CLI, `serve mcp` (stdio) and `serve jsonl` call protect_stdout() first, so
prints from ops, OCCT, build123d or plugins cannot corrupt the result or protocol stream.

protect_stdout() keeps a duplicate of the real stdout (os.dup) for results, points file descriptor 1 at stderr
(os.dup2), and reconfigures sys.stdout and sys.stderr to UTF-8 with backslash escapes, so a print of any text from
any library lands on stderr instead of the result line. Child processes started afterwards inherit the redirected
descriptor 1 as well. The returned stream writes UTF-8 with "\\n" line ends to the real stdout.
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
import threading
from typing import TextIO

__all__ = ["is_protected", "protect_stdout", "restore_stdout"]

_LOCK = threading.RLock()
_REAL: TextIO | None = None  # the text stream on the duplicated real stdout
_SAVED_FD: int | None = None  # the duplicate of the original descriptor 1 (owned by _REAL)
_PREV_STDOUT: TextIO | None = None


def _reconfigure(stream: object) -> None:
    reconfigure = getattr(stream, "reconfigure", None)
    if callable(reconfigure):
        with contextlib.suppress(ValueError, OSError, io.UnsupportedOperation, AttributeError):
            reconfigure(encoding="utf-8", errors="backslashreplace")


def _fd_ok(fd: int) -> bool:
    try:
        os.fstat(fd)
    except OSError:
        return False
    return True


def is_protected() -> bool:
    """True while protect_stdout() is in effect."""
    return _REAL is not None


def protect_stdout() -> TextIO:
    """Keep a duplicate of the real stdout for results and redirect file descriptor 1 to stderr (os.dup, os.dup2);
    the returned UTF-8 text stream writes to the real stdout. Idempotent."""
    global _REAL, _SAVED_FD, _PREV_STDOUT
    with _LOCK:
        if _REAL is not None:
            return _REAL
        with contextlib.suppress(Exception):
            if sys.stdout is not None:
                sys.stdout.flush()
        if not _fd_ok(1):
            # no real stdout (a GUI interpreter, a closed descriptor): results go to stderr, or nowhere
            target = sys.stderr if sys.stderr is not None else open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115
            _REAL = target
            return target
        saved = os.dup(1)
        if _fd_ok(2):
            os.dup2(2, 1)
        else:
            devnull = os.open(os.devnull, os.O_WRONLY)
            try:
                os.dup2(devnull, 1)
            finally:
                os.close(devnull)
        raw = io.FileIO(saved, "w", closefd=True)
        real = io.TextIOWrapper(raw, encoding="utf-8", errors="strict", newline="\n", write_through=True)
        _SAVED_FD = saved
        _REAL = real
        _PREV_STDOUT = sys.stdout
        # Python-level prints follow sys.stdout: point it at stderr too (a console stdout object would otherwise
        # keep its own console handle); C-level writes to descriptor 1 already go to stderr.
        if sys.stderr is not None:
            sys.stdout = sys.stderr
        _reconfigure(sys.stdout)
        _reconfigure(sys.stderr)
        return real


def restore_stdout() -> None:
    """Undo protect_stdout (tests and embedding); a no-op when stdout is not protected."""
    global _REAL, _SAVED_FD, _PREV_STDOUT
    with _LOCK:
        if _REAL is None:
            return
        real, saved = _REAL, _SAVED_FD
        _REAL, _SAVED_FD = None, None
        if saved is None:  # protect_stdout found no real stdout and lent stderr
            return
        with contextlib.suppress(Exception):
            if sys.stdout is not None:
                sys.stdout.flush()
        with contextlib.suppress(Exception):
            real.flush()
        with contextlib.suppress(OSError):
            os.dup2(saved, 1)
        with contextlib.suppress(Exception):
            real.close()  # closes the duplicate descriptor
        if _PREV_STDOUT is not None:
            sys.stdout = _PREV_STDOUT
        _PREV_STDOUT = None
