"""The opt-in daemon (section 5.4): a warm process per workspace that runs forwarded CLI calls.

`cadforai daemon start` spawns `python -m cad_for_ai.serve.daemon --root ROOT` detached (Windows CREATE_NO_WINDOW |
CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB, retried without breakaway; POSIX start_new_session), which
listens with multiprocessing.connection on ("127.0.0.1", 0) with authkey = os.urandom(32) and writes
<state dir>/daemons/<sha256(normcase(realpath(root)))[:16]>.json {pid, port, authkey (hex), version, workspace,
started, nonce} owner-only (keyfile.py), never into the workspace; start() recognises its daemon by the nonce it
passed (on Windows a venv's python.exe is a launcher, so the daemon's pid is not the spawned pid). The CLI
(cli.main -> serve.client.forward) sends {"argv", "cwd", "env", "stdin"} and gets {"code", "out"}: the exact line
`cadforai <argv>` would print, because the daemon runs cli.main.main(argv) itself with its own descriptor 1 on a pipe
(the CLI's protected stdout) that a reader thread collects up to a sentinel line. Requests run one at a time, each
in the client's cwd and CADFORAI_* environment; a client that finds the daemon busy runs in-process. The daemon
exits after DAEMON_IDLE_S idle seconds (30 minutes) or on `cadforai daemon stop`, removing its file; a client of
another cad_for_ai version ignores it.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import hashlib
import io
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

__all__ = [
    "DAEMON_IDLE_S",
    "ENV_FORWARDED",
    "daemon_file",
    "main",
    "read_daemon",
    "start",
    "status",
    "stop",
]

DAEMON_IDLE_S = 1800.0
START_TIMEOUT_S = 60.0
ENV_FORWARDED = (
    "CADFORAI_WORKSPACE",
    "CADFORAI_WORKSPACE_ASSUMED",
    "CADFORAI_START_DIR",
    "CADFORAI_WORKERS",
    "CADFORAI_MAX_WORKERS",
    "CADFORAI_DETAIL",
    "CADFORAI_PLUGIN_PATH",
    "CADFORAI_ALLOW_SCRIPTS",
)
_CREATE_NO_WINDOW = 0x08000000
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_CREATE_BREAKAWAY_FROM_JOB = 0x01000000


def _version() -> str:
    import cad_for_ai

    return str(cad_for_ai.__version__)


def _key(root: Path) -> str:
    real = os.path.normcase(os.path.realpath(os.fspath(root)))
    return hashlib.sha256(real.encode("utf-8")).hexdigest()[:16]


def daemon_file(root: Path) -> Path:
    """<state dir>/daemons/<sha256(normcase(realpath(root)))[:16]>.json."""
    from cad_for_ai.core.paths import state_dir

    return state_dir() / "daemons" / f"{_key(Path(root))}.json"


def read_daemon(root: Path) -> dict[str, Any] | None:
    """The daemon record of a workspace, or None (no file, unreadable, or malformed)."""
    try:
        data = json.loads(daemon_file(root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    need = ("pid", "port", "authkey", "version", "workspace")
    return data if isinstance(data, dict) and all(k in data for k in need) else None


def _alive(pid: Any) -> bool:
    try:
        from cad_for_ai.runner.cpu import pid_alive

        return bool(pid_alive(int(pid)))
    except (ImportError, TypeError, ValueError):
        return False


def _connect(info: Mapping[str, Any]) -> Any:
    """An authenticated connection to the daemon of `info` (raises OSError or AuthenticationError)."""
    from multiprocessing.connection import Client

    return Client(("127.0.0.1", int(info["port"])), authkey=bytes.fromhex(str(info["authkey"])))


def _ask(info: Mapping[str, Any], message: Mapping[str, Any], timeout_s: float = 30.0) -> dict[str, Any]:
    conn = _connect(info)
    try:
        conn.send_bytes(json.dumps(message).encode("utf-8"))
        if not conn.poll(timeout_s):
            raise TimeoutError("the daemon did not answer")
        reply = json.loads(conn.recv_bytes().decode("utf-8"))
    finally:
        conn.close()
    return reply if isinstance(reply, dict) else {}


# ---------------------------------------------------------------------------------------------------------------
# start, stop, status (the `cadforai daemon` command)


def status(root: Path) -> dict[str, Any]:
    """{"running", "pid", "port", "version", "workspace", "started", "idle_s", "served", "same_version"} of the
    workspace's daemon; running false when there is none or it does not answer."""
    info = read_daemon(root)
    if info is None or not _alive(info["pid"]):
        return {"running": False, "workspace": Path(root).as_posix()}
    out = {k: info[k] for k in ("pid", "port", "version", "workspace", "started") if k in info}
    try:
        reply = _ask(info, {"cmd": "ping"}, timeout_s=5.0)
    except Exception:  # noqa: BLE001 - a daemon that does not answer is not running for us
        return {"running": False, **out}
    out.update(
        running=True,
        idle_s=reply.get("idle_s"),
        served=reply.get("served"),
        same_version=info["version"] == _version(),
    )
    return out


def _creationflags() -> list[int]:
    if sys.platform != "win32":
        return [0]
    base = _CREATE_NO_WINDOW | _CREATE_NEW_PROCESS_GROUP
    return [base | _CREATE_BREAKAWAY_FROM_JOB, base]


def start(root: Path, *, idle_s: float = DAEMON_IDLE_S, wait_s: float = START_TIMEOUT_S) -> dict[str, Any]:
    """Start the workspace's daemon detached (unless one of this version runs) and wait until it listens."""
    root = Path(root)
    current = status(root)
    if current.get("running") and current.get("same_version"):
        return {**current, "started_now": False}
    if current.get("running"):
        with contextlib.suppress(Exception):
            stop(root)
    from cad_for_ai.core.paths import state_dir
    from cad_for_ai.runner.cpu import reap_detached
    from cad_for_ai.serve.keyfile import private_dir

    folder = private_dir(state_dir() / "daemons")
    log = folder / f"{_key(root)}.log"
    # the record names this start by a nonce: on Windows sys.executable of a venv is a launcher whose child is the
    # real interpreter, so the daemon's pid is not proc.pid
    nonce = secrets.token_hex(8)
    argv = [sys.executable, "-m", "cad_for_ai.serve.daemon", "--root", root.as_posix(), "--idle-s", f"{idle_s:g}"]
    argv += ["--nonce", nonce]
    env = dict(os.environ)
    env["CADFORAI_DAEMON"] = "off"  # the daemon's own CLI runs never forward to a daemon
    env["PYTHONIOENCODING"] = "utf-8"
    proc = None
    with open(log, "ab") as out:
        for flags in _creationflags():
            kwargs: dict[str, Any] = {
                "stdin": subprocess.DEVNULL,
                "stdout": out,
                "stderr": out,
                "cwd": root.as_posix() if root.is_dir() else None,
                "env": env,
            }
            if sys.platform == "win32":
                kwargs["creationflags"] = flags
            else:
                kwargs["start_new_session"] = True
            try:
                proc = subprocess.Popen(argv, **kwargs)
                break
            except OSError:
                continue
    if proc is None:
        from cad_for_ai.core.errors import CadError

        raise CadError("E_INTERNAL", "the daemon process could not be started", "run cadforai doctor")
    reap_detached(proc)
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        info = read_daemon(root)
        if info is not None and info.get("nonce") == nonce:
            return {**status(root), "started_now": True}
        if proc.poll() is not None:
            break
        time.sleep(0.1)
    from cad_for_ai.core.errors import CadError

    with contextlib.suppress(Exception):
        proc.kill()
    raise CadError(
        "E_TIMEOUT",
        f"the daemon did not start within {wait_s:g} s (log: {log.as_posix()})",
        "read the log, or run without the daemon",
    )


def stop(root: Path, *, wait_s: float = 10.0) -> dict[str, Any]:
    """Stop the workspace's daemon (asked to exit; killed when it does not) and remove its file."""
    info = read_daemon(root)
    if info is None:
        return {"stopped": False, "running": False}
    pid = int(info["pid"])
    with contextlib.suppress(Exception):
        _ask(info, {"cmd": "stop"}, timeout_s=5.0)
    deadline = time.monotonic() + wait_s
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    if _alive(pid):
        with contextlib.suppress(Exception):
            from cad_for_ai.runner.cpu import kill_tree

            kill_tree(pid)
    with contextlib.suppress(OSError):
        path = daemon_file(root)
        current = read_daemon(root)
        if current is not None and int(current["pid"]) == pid:
            path.unlink()
    return {"stopped": True, "running": False, "pid": pid}


# ---------------------------------------------------------------------------------------------------------------
# the daemon process


class _Capture:
    """Collects what cli.main writes to the protected stdout (a pipe on descriptor 1 before protect_stdout)."""

    def __init__(self) -> None:
        read_fd, write_fd = os.pipe()
        os.dup2(write_fd, 1)
        os.close(write_fd)
        self._reader = io.FileIO(read_fd, "r", closefd=True)
        self._buf = bytearray()
        self._cond = threading.Condition()
        threading.Thread(target=self._read, name="cadforai-daemon-capture", daemon=True).start()

    def _read(self) -> None:
        while True:
            chunk = self._reader.read(65536)
            if not chunk:
                return
            with self._cond:
                self._buf += chunk
                self._cond.notify_all()

    def take(self, stream: Any, timeout_s: float = 30.0) -> str:
        """Everything written since the last take: a sentinel line is written through `stream` and awaited."""
        token = f"<cadforai-daemon-{secrets.token_hex(8)}>"
        stream.write(token + "\n")
        stream.flush()
        marker = (token + "\n").encode("ascii")
        deadline = time.monotonic() + timeout_s
        with self._cond:
            while marker not in self._buf:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._cond.wait(remaining)
            data = bytes(self._buf)
            cut = data.find(marker)
            if cut < 0:
                self._buf.clear()
                return data.decode("utf-8", "replace")
            del self._buf[: cut + len(marker)]
        return data[:cut].decode("utf-8", "replace")


class _Daemon:
    def __init__(self, root: Path, idle_s: float, nonce: str = "") -> None:
        self.root = root
        self.idle_s = idle_s
        self.nonce = nonce
        self.served = 0
        self.lock = threading.Lock()
        self.last = time.monotonic()
        self.stopping = threading.Event()
        self.capture = _Capture()
        from cad_for_ai.core.stdio import protect_stdout

        self.stream = protect_stdout()
        self.authkey = os.urandom(32)
        from multiprocessing.connection import Listener

        self.listener = Listener(("127.0.0.1", 0), authkey=self.authkey)

    def write_file(self) -> None:
        from cad_for_ai.serve.keyfile import write_private

        record = {
            "pid": os.getpid(),
            "port": int(self.listener.address[1]),
            "authkey": self.authkey.hex(),
            "version": _version(),
            "workspace": self.root.as_posix(),
            "started": time.time(),
            "nonce": self.nonce,
        }
        write_private(daemon_file(self.root), json.dumps(record).encode("utf-8"))

    def warm(self) -> None:
        from cad_for_ai.core.registry import active
        from cad_for_ai.plugins.loader import load_plugins

        active().manifest()
        with contextlib.suppress(Exception):
            load_plugins(workspace=self.root)
        with contextlib.suppress(Exception):
            import cad_for_ai.cli.commands.call
            import cad_for_ai.cli.main  # noqa: F401

    def watchdog(self) -> None:
        while not self.stopping.wait(1.0):
            if not self.lock.locked() and time.monotonic() - self.last > self.idle_s:
                self.shutdown()
                return

    def shutdown(self) -> None:
        if self.stopping.is_set():
            return
        self.stopping.set()
        with contextlib.suppress(OSError):
            current = read_daemon(self.root)
            if current is not None and int(current["pid"]) == os.getpid():
                daemon_file(self.root).unlink()
        # On POSIX, closing a socket from the watchdog does not wake an accept()
        # already blocked in the main thread. Connect and immediately drop the local
        # socket so the accept loop sees the stop event even when there are no clients.
        if os.name == "posix":
            import socket

            with contextlib.suppress(OSError):
                socket.create_connection(self.listener.address, timeout=1).close()
        with contextlib.suppress(Exception):
            self.listener.close()

    def serve(self) -> int:
        self.last = time.monotonic()  # idle time counts from the moment it listens, not from before warm()
        self.write_file()
        threading.Thread(target=self.watchdog, name="cadforai-daemon-idle", daemon=True).start()
        while not self.stopping.is_set():
            try:
                conn = self.listener.accept()
            except Exception:  # noqa: BLE001 - a wrong authkey (AuthenticationError) or a closed listener
                if self.stopping.is_set():
                    break
                continue
            threading.Thread(target=self.handle, args=(conn,), name="cadforai-daemon-conn", daemon=True).start()
        with contextlib.suppress(Exception):
            from cad_for_ai.runner.pool import shutdown_pool

            shutdown_pool(wait=False)
        return 0

    def handle(self, conn: Any) -> None:
        try:
            message = json.loads(conn.recv_bytes().decode("utf-8"))
            cmd = message.get("cmd")
            self.last = time.monotonic()
            if cmd == "ping":
                reply = {"version": _version(), "pid": os.getpid(), "idle_s": self._idle(), "served": self.served}
                conn.send_bytes(self._json(reply))
            elif cmd == "stop":
                conn.send_bytes(self._json({"stopping": True}))
                self.shutdown()
            elif cmd == "call":
                if not self.lock.acquire(blocking=False):
                    conn.send_bytes(self._json({"busy": True}))
                    return
                try:
                    conn.send_bytes(self._json({"ready": True}))
                    request = json.loads(conn.recv_bytes().decode("utf-8"))
                    code, out = self.run(request)
                    self.served += 1
                    conn.send_bytes(self._json({"code": code, "out": out}))
                finally:
                    self.last = time.monotonic()
                    self.lock.release()
            else:
                conn.send_bytes(self._json({"error": f"unknown cmd {cmd!r}"}))
        except Exception:  # noqa: BLE001 - one broken connection never stops the daemon
            import traceback

            traceback.print_exc(file=sys.stderr)
        finally:
            with contextlib.suppress(Exception):
                conn.close()

    def _idle(self) -> float:
        return round(time.monotonic() - self.last, 1)

    @staticmethod
    def _json(obj: Any) -> bytes:
        return json.dumps(obj, ensure_ascii=True).encode("utf-8")

    def run(self, request: Mapping[str, Any]) -> tuple[int, str]:
        """Run `cadforai <argv>` as the client would, in its cwd and CADFORAI_* environment."""
        from cad_for_ai.cli.main import main as cli_main
        from cad_for_ai.core.workspace import forget_history

        forget_history()
        argv = [str(a) for a in request.get("argv") or ()]
        cwd = str(request.get("cwd") or self.root)
        env = request.get("env") or {}
        data = request.get("stdin")
        saved_env = {k: os.environ.get(k) for k in ENV_FORWARDED}
        saved_cwd = os.getcwd()
        saved_stdin = sys.stdin
        try:
            for k in ENV_FORWARDED:
                if isinstance(env, Mapping) and isinstance(env.get(k), str):
                    os.environ[k] = env[k]
                else:
                    os.environ.pop(k, None)
            if os.path.isdir(cwd):
                os.chdir(cwd)
            if isinstance(data, str):
                raw = base64.b64decode(data.encode("ascii"))
                sys.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8")
            code = int(cli_main(argv))
        except SystemExit as stop_exc:
            code = stop_exc.code if isinstance(stop_exc.code, int) else 0
        finally:
            sys.stdin = saved_stdin
            with contextlib.suppress(OSError):
                os.chdir(saved_cwd)
            for k, v in saved_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        out = self.capture.take(self.stream)
        return code, out.rstrip("\n")


def main(argv: Sequence[str] | None = None) -> int:
    """The daemon process: serve the workspace ROOT until idle or stopped."""
    parser = argparse.ArgumentParser(prog="python -m cad_for_ai.serve.daemon")
    parser.add_argument("--root", required=True)
    parser.add_argument("--idle-s", type=float, default=DAEMON_IDLE_S)
    parser.add_argument("--nonce", default="", help="written into the record so that start() finds this process")
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    os.environ["CADFORAI_DAEMON"] = "off"
    root = Path(args.root)
    daemon = _Daemon(root, max(1.0, float(args.idle_s)), str(args.nonce))
    daemon.warm()
    try:
        return daemon.serve()
    finally:
        daemon.shutdown()


if __name__ == "__main__":
    sys.exit(main())
