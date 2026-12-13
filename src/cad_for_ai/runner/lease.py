"""Cross-process CPU-slot leases (section 5.3), so concurrent cadforai processes never use more CPUs than the
affinity allows.

The allowed CPUs are split into slots of `cpus_per_worker` CPUs (`cpu.slots_of`); slot k is held by an OS lock on
`<cache dir>/cpu/<sha8 of the sorted CPU list>/slot<k>.lock` (msvcrt.locking on Windows, fcntl.flock elsewhere),
which the OS releases when the holder dies, so a crashed process never leaks a slot. Every pool task and every heavy
in-process call holds one slot while it runs; threads="all" ops hold every slot. Single-slot holders never wait
while holding, and multi-slot holders take their slots in ascending order, so leases cannot deadlock.

Pool workers receive their pool's CPU list in CADFORAI_LEASE_CPUS (and the slot size in CADFORAI_LEASE_PER_SLOT):
after pinning themselves to one slot their own affinity is smaller, but every lease they take must use the
machine-wide partition. `hold()` is reentrant within one context (the worker's task, or an exclusive op calling
other ops), so nested heavy calls never wait for a slot their caller already holds.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import os
import random
import sys
import threading
import time
from collections.abc import Iterator, Sequence
from pathlib import Path

__all__ = ["LEASE_CPUS_ENV", "LEASE_PER_SLOT_ENV", "CpuLease", "assume_held", "held_cpus", "hold", "partition"]

LEASE_CPUS_ENV = "CADFORAI_LEASE_CPUS"
LEASE_PER_SLOT_ENV = "CADFORAI_LEASE_PER_SLOT"
_WIN = sys.platform == "win32"
_HELD: contextvars.ContextVar[tuple[int, ...] | None] = contextvars.ContextVar("cadforai_held_cpus", default=None)


def _default_per_slot() -> int:
    raw = os.environ.get(LEASE_PER_SLOT_ENV, "").strip()
    if raw.isdigit() and int(raw) >= 1:
        return int(raw)
    try:
        from cad_for_ai.core.config import load_settings

        value = int(load_settings().cpus_per_worker)
    except Exception:  # noqa: BLE001 - incl. NotImplementedError before config lands: the package default applies
        value = 2
    return max(1, value)


def partition() -> tuple[list[int], int]:
    """(sorted CPU list, CPUs per slot) of the machine-wide slot partition this process leases from:
    CADFORAI_LEASE_CPUS / CADFORAI_LEASE_PER_SLOT inside pool workers, else the process affinity and
    settings.cpus_per_worker."""
    raw = os.environ.get(LEASE_CPUS_ENV, "").strip()
    cpus: list[int] = []
    if raw:
        with contextlib.suppress(ValueError):
            cpus = sorted({int(c) for c in raw.split(",") if c.strip()})
    if not cpus:
        from cad_for_ai.runner.cpu import allowed_cpus

        cpus = allowed_cpus()
    return cpus, _default_per_slot()


def _lock_dir(cpus: Sequence[int]) -> Path:
    from cad_for_ai.core import paths

    key = ",".join(str(c) for c in sorted(cpus))
    return paths.cache_dir() / "cpu" / hashlib.sha256(key.encode("ascii")).hexdigest()[:8]


def _try_lock(path: Path) -> int | None:
    """An fd holding an exclusive lock on `path`, or None when another holder has it."""
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags, 0o600)
    except OSError:
        return None
    try:
        if _WIN:
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def _unlock(fd: int) -> None:
    with contextlib.suppress(OSError):
        if _WIN:
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
    with contextlib.suppress(OSError):
        os.close(fd)


class CpuLease:
    """Cross-process CPU-slot leases. The allowed CPUs are split into slots by plan_workers; slot k is held by an OS
    lock on <cache dir>/cpu/<sha8 of the sorted CPU list>/slot<k>.lock (msvcrt.locking / fcntl.flock), which the OS
    releases when the holder dies. Every pool task and every heavy in-process call holds one slot while it runs
    (threads="all" ops hold every slot). Waiting for a slot counts toward the call's timeout.

    CpuLease(cpus=None, *, per_slot=None, root=None): `cpus` defaults to the partition of `partition()`, `per_slot`
    to settings.cpus_per_worker (2), `root` (the lock directory) to the per-user cache directory. One instance
    belongs to one holder (it is not shared between threads)."""

    def __init__(
        self,
        cpus: Sequence[int] | None = None,
        *,
        per_slot: int | None = None,
        root: str | os.PathLike[str] | None = None,
    ) -> None:
        from cad_for_ai.runner.cpu import slots_of

        if cpus is None:
            base, default_per = partition()
        else:
            base, default_per = sorted({int(c) for c in cpus}), _default_per_slot()
        self.cpus: list[int] = base
        self.per_slot = max(1, int(per_slot if per_slot is not None else default_per))
        self.slots: list[list[int]] = slots_of(self.cpus, self.per_slot)
        self.dir = Path(root) if root is not None else _lock_dir(self.cpus)
        self._held: list[tuple[int, int]] = []  # (slot index, fd)

    @property
    def held(self) -> list[int]:
        """The slot indexes this lease holds."""
        return [k for k, _ in self._held]

    def _path(self, k: int) -> Path:
        return self.dir / f"slot{k}.lock"

    def _take(self, k: int) -> bool:
        fd = _try_lock(self._path(k))
        if fd is None:
            return False
        self._held.append((k, fd))
        return True

    def acquire(
        self, n: int = 1, timeout_s: float | None = None, *, cancel: threading.Event | None = None
    ) -> list[int]:
        """Lease `n` slots (blocking up to timeout_s, then E_TIMEOUT) and return their CPUs; a set `cancel` event
        stops the wait with E_CANCELLED."""
        from cad_for_ai.core.errors import CadError

        if self._held:
            raise RuntimeError("CpuLease.acquire: this lease already holds slots; release() them first")
        if not self.slots:
            return []
        want = max(1, min(int(n), len(self.slots)))
        self.dir.mkdir(parents=True, exist_ok=True)
        deadline = None if timeout_s is None else time.monotonic() + max(0.0, float(timeout_s))
        delay = 0.01
        start = random.randrange(len(self.slots))
        while True:
            if want == 1:
                for i in range(len(self.slots)):
                    if self._take((start + i) % len(self.slots)):
                        return self.cpus_held()
            else:
                # ascending order: hold slots 0..want-1, taking the next one only while holding all before it
                while len(self._held) < want and self._take(len(self._held)):
                    pass
                if len(self._held) == want:
                    return self.cpus_held()
            if cancel is not None and cancel.is_set():
                self.release()
                raise CadError("E_CANCELLED", "cancelled while waiting for a CPU slot", "run the call again")
            if deadline is not None and time.monotonic() >= deadline:
                self.release()
                raise CadError(
                    "E_TIMEOUT",
                    f"no free CPU slot within {timeout_s:g} s ({want} of {len(self.slots)} slots wanted; other "
                    "cadforai processes hold them)",
                    "raise timeout_s, or wait for the other cadforai processes to finish",
                    retry={"timeout_s": max(1.0, float(timeout_s or 0)) * 4},
                )
            pause = delay if deadline is None else min(delay, max(0.0, deadline - time.monotonic()))
            time.sleep(pause)
            delay = min(delay * 1.5, 0.2)

    def cpus_held(self) -> list[int]:
        """The CPUs of the held slots, sorted."""
        return sorted(c for k, _ in self._held for c in self.slots[k])

    def release(self) -> None:
        """Release every slot this lease holds."""
        held, self._held = self._held, []
        for _, fd in reversed(held):
            _unlock(fd)

    def busy(self) -> list[int]:
        """The slot indexes some process holds right now (a probe: each free slot is locked and released)."""
        out = []
        for k in range(len(self.slots)):
            if k in self.held:
                out.append(k)
                continue
            fd = _try_lock(self._path(k)) if self.dir.is_dir() else None
            if fd is None and self.dir.is_dir():
                out.append(k)
            elif fd is not None:
                _unlock(fd)
        return out

    def __enter__(self) -> CpuLease:  # noqa: PYI034 - typing.Self needs Python 3.11
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()

    def __del__(self) -> None:  # the OS releases the locks anyway; this only closes the file descriptors early
        with contextlib.suppress(Exception):
            self.release()


def held_cpus() -> tuple[int, ...] | None:
    """The CPUs the current context holds through `hold()` (a pool task, a heavy in-process call), else None."""
    return _HELD.get()


@contextlib.contextmanager
def hold(
    n: int = 1,
    timeout_s: float | None = None,
    *,
    cpus: Sequence[int] | None = None,
    per_slot: int | None = None,
    root: str | os.PathLike[str] | None = None,
) -> Iterator[tuple[int, ...]]:
    """Hold `n` CPU slots for the block and yield their CPUs (E_TIMEOUT after timeout_s). Reentrant: inside a held
    block (the same context) it yields the outer CPUs without leasing again."""
    outer = _HELD.get()
    if outer is not None:
        yield outer
        return
    lease = CpuLease(cpus, per_slot=per_slot, root=root)
    got = tuple(lease.acquire(n, timeout_s))
    token = _HELD.set(got)
    try:
        yield got
    finally:
        _HELD.reset(token)
        lease.release()


@contextlib.contextmanager
def assume_held(cpus: Sequence[int]) -> Iterator[None]:
    """Mark `cpus` as held by the current context without leasing (a pool worker whose task lease is taken
    elsewhere), so nested `hold()` calls reuse them."""
    token = _HELD.set(tuple(cpus))
    try:
        yield
    finally:
        _HELD.reset(token)
