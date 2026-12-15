"""Serialize geometry jobs to reusable Python children launched in a clean working directory."""

from __future__ import annotations

import contextlib
import errno
import json
import os
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from cad_for_ai.runner.cpu import kill_tree

_MAX_REPLY = 40 * 1024**2
_MAX_INSPECTIONS = 8
_POLL = 0.2
SLICER_ENV = {"orca": "CADFORAI_VIEWER_ORCA_EXE", "prusa": "CADFORAI_VIEWER_PRUSA_EXE"}
SLICER_DIGEST = {name: key.removesuffix("_EXE") + "_SHA256" for name, key in SLICER_ENV.items()}


def _disconnected(connection: socket.socket) -> bool:
    """Peek only after the HTTP thread has consumed the request. Never consume a pipelined byte."""
    try:
        ready, _, _ = select.select([connection], [], [], 0)
        return bool(ready) and not connection.recv(1, socket.MSG_PEEK)
    except (OSError, ValueError):
        return True


class ViewerError(Exception):
    def __init__(self, status: int, code: str, msg: str, fix: str = ""):
        self.status = status
        self.error = {"code": code, "msg": msg, "fix": fix}
        super().__init__(msg)


def storage_error(exc: OSError) -> ViewerError:
    """Keep local paths private and give the caller a useful recovery action."""
    if exc.errno in {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)} or getattr(exc, "winerror", None) in (
        39,
        112,
    ):
        return ViewerError(
            507,
            "E_VIEW_STORAGE_FULL",
            "There is not enough space to finish this operation.",
            "Free space on the project and temporary drives, then try again.",
        )
    if isinstance(exc, PermissionError) or exc.errno == errno.EROFS:
        return ViewerError(
            403,
            "E_VIEW_ACCESS",
            "Access was denied or another application is holding the file open.",
            "Check folder permissions or close the other application and try again.",
        )
    return ViewerError(
        422,
        "E_VIEW_STORAGE",
        "A required file could not be read or written.",
        "Check that the project and drive are still available, then reopen the project.",
    )


class WorkQueue:
    """Serialize jobs, limiting outstanding browser inspections and discarding abandoned work."""

    def __init__(self):
        self.lock = threading.Lock()
        self._inspections = threading.BoundedSemaphore(_MAX_INSPECTIONS)

    @contextlib.contextmanager
    def slot(self, connection: socket.socket | None):
        if connection is None:
            with self.lock:
                yield
            return
        if not self._inspections.acquire(blocking=False):
            raise ViewerError(503, "E_VIEW_BUSY", "Too many pending inspections.", "Retry after the current analysis.")
        try:
            while not self.lock.acquire(timeout=_POLL):
                if _disconnected(connection):
                    raise ConnectionAbortedError
            try:
                if _disconnected(connection):
                    raise ConnectionAbortedError
                yield
            finally:
                self.lock.release()
        finally:
            self._inspections.release()


class Worker:
    def __init__(self, directory: Path, timeout: float = 120):
        self.directory = directory
        self.timeout = timeout
        self.queue = WorkQueue()
        self._scratch: tempfile.TemporaryDirectory | None = None
        self.process: subprocess.Popen | None = None
        self.closed = False

    def _launch(self) -> subprocess.Popen:
        env = dict(os.environ)
        for k in list(env):
            if k in SLICER_ENV.values() or k in SLICER_DIGEST.values():
                continue  # explicit viewer launch choices, validated again by the slicing worker
            if k.startswith("CADFORAI_") or k in ("PYTHONPATH", "PYTHONHOME"):
                env.pop(k)
        env.update(
            CADFORAI_ALLOW_PLUGINS="0",
            CADFORAI_ALLOW_SCRIPTS="0",
            CADFORAI_VIA="viewer",
            CADFORAI_WORKSPACE=str(self.directory),
            PYTHONUTF8="1",
            OMP_NUM_THREADS="1",
            OPENBLAS_NUM_THREADS="1",
        )
        command = [sys.executable]
        if sys.version_info >= (3, 11):
            command.append("-P")
        # A terminated geometry worker cannot clean up its per-job temporary directories.
        # Keep them separate from the published blobs, uploads and the other workers.
        self._scratch = tempfile.TemporaryDirectory(dir=self.directory)
        try:
            return subprocess.Popen(
                [*command, "-m", "cad_for_ai.viewer.worker"],
                cwd=self._scratch.name,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError:
            self._cleanup()
            raise

    def _cleanup(self):
        if self._scratch is not None:
            with contextlib.suppress(OSError):
                self._scratch.cleanup()
            self._scratch = None

    def _watch(self, p: subprocess.Popen, finished: threading.Event, connection: socket.socket | None):
        deadline = time.monotonic() + self.timeout
        while True:
            remaining = deadline - time.monotonic()
            if finished.wait(remaining if connection is None else min(remaining, _POLL)):
                return
            if time.monotonic() >= deadline or (connection is not None and _disconnected(connection)):
                self._stop(p)
                return

    def submit(self, job: str, *, connection: socket.socket | None = None, **params: Any) -> dict:
        # Abandoning a tab must never interrupt a workspace write, even if a future route
        # starts passing sockets to the shared submission path for all jobs.
        if job not in {
            "export",
            "measure",
            "surface-map",
            "section",
            "pose",
            "motion",
            "props",
            "compare",
            "download",
            "slice",
            "plate/check",
            "plate/open",
        }:
            connection = None
        with self.queue.slot(connection):
            if self.closed:
                raise ViewerError(503, "E_VIEW_CLOSED", "The viewer has closed.")
            if self.process and self.process.poll() is not None:
                self._dispose(self.process)
                self._cleanup()
                self.process = None
            if self.process is None:
                self.process = self._launch()
            p = self.process
            finished = threading.Event()
            watcher = threading.Thread(target=self._watch, args=(p, finished, connection), daemon=True)
            watcher.start()
            try:
                try:
                    assert p.stdin and p.stdout
                    p.stdin.write(json.dumps({"job": job, **params}, allow_nan=False) + "\n")
                    p.stdin.flush()
                    line = p.stdout.readline(_MAX_REPLY + 1)
                finally:
                    finished.set()
                    # The next caller can reuse this process only once its watchdog has exited.
                    watcher.join()
                if len(line) > _MAX_REPLY:
                    raise ViewerError(413, "E_TOO_LARGE", "Inspection result too large.", "Inspect a smaller region.")
                response = json.loads(line)
            except (OSError, ValueError, ViewerError) as err:
                self._stop(p)
                self._dispose(p)
                self._cleanup()
                self.process = None
                if isinstance(err, ViewerError):
                    raise
                if connection is not None and _disconnected(connection):
                    raise ConnectionAbortedError from err
                raise ViewerError(
                    503, "E_VIEW_WORKER", "The geometry worker stopped or timed out.", "Try again with a smaller model."
                ) from err
            if response["ok"]:
                return response["out"]
            error = response["error"]
            status = {"E_VIEW_STALE_REV": 409, "E_VIEW_STORAGE_FULL": 507, "E_VIEW_ACCESS": 403, "E_WS_GONE": 410}
            raise ViewerError(status.get(error["code"], 422), **error)

    @staticmethod
    def _stop(p: subprocess.Popen):
        # A Windows venv launcher may own the Python process that holds the directory open.
        if p.poll() is None:
            kill_tree(p.pid, proc=p)

    @staticmethod
    def _dispose(p: subprocess.Popen):
        for pipe in (p.stdin, p.stdout):
            if pipe:
                with contextlib.suppress(OSError):
                    pipe.close()

    def close(self):
        self.closed = True
        if not self.queue.lock.acquire(timeout=0.25):
            p = self.process
            if p:
                self._stop(p)
            self.queue.lock.acquire()
        try:
            p = self.process
            if p:
                self._dispose(p)
                try:
                    p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self._stop(p)
                self._cleanup()
                self.process = None
        finally:
            self.queue.lock.release()
