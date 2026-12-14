"""Serialize geometry jobs to reusable Python children launched in a clean working directory."""

from __future__ import annotations

import contextlib
import json
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from cad_for_ai.runner.cpu import kill_tree


class ViewerError(Exception):
    def __init__(self, status: int, code: str, msg: str, fix: str = ""):
        self.status = status
        self.error = {"code": code, "msg": msg, "fix": fix}
        super().__init__(msg)


class Worker:
    def __init__(self, directory: Path, timeout: float = 120):
        self.directory = directory
        self.timeout = timeout
        self.lock = threading.Lock()
        self.process: subprocess.Popen | None = None
        self.closed = False

    def _launch(self) -> subprocess.Popen:
        env = dict(os.environ)
        for k in list(env):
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
        return subprocess.Popen(
            [*command, "-m", "cad_for_ai.viewer.worker"],
            cwd=self.directory,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def submit(self, job: str, **params: Any) -> dict:
        with self.lock:
            if self.closed:
                raise ViewerError(503, "E_VIEW_CLOSED", "The viewer has closed.")
            if self.process and self.process.poll() is not None:
                self._dispose(self.process)
                self.process = None
            if self.process is None:
                self.process = self._launch()
            p = self.process
            timer = threading.Timer(self.timeout, self._stop, args=(p,))
            timer.daemon = True
            timer.start()
            try:
                assert p.stdin and p.stdout
                p.stdin.write(json.dumps({"job": job, **params}, allow_nan=False) + "\n")
                p.stdin.flush()
                response = json.loads(p.stdout.readline())
            except (OSError, ValueError) as err:
                self._stop(p)
                self._dispose(p)
                self.process = None
                raise ViewerError(
                    503, "E_VIEW_WORKER", "The geometry worker stopped or timed out.", "Try again with a smaller model."
                ) from err
            finally:
                timer.cancel()
            if response["ok"]:
                return response["out"]
            error = response["error"]
            raise ViewerError(409 if error["code"] == "E_VIEW_STALE_REV" else 422, **error)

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
        if not self.lock.acquire(timeout=0.25):
            p = self.process
            if p:
                self._stop(p)
            self.lock.acquire()
        try:
            p = self.process
            if p:
                self._dispose(p)
                try:
                    p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self._stop(p)
                self.process = None
        finally:
            self.lock.release()
