"""The CLI side of the daemon (section 5.4): `forward(argv, cwd=...)`, the hook cli.main calls for op calls.

It finds the daemon file of the workspace the command would use (--ws, else CADFORAI_WORKSPACE and discovery from
cwd), ignores it when the daemon's version differs from this cad_for_ai's or its process is gone, connects with the
authkey, asks for the daemon ("busy" -> None: run in-process), then sends argv, cwd, the CADFORAI_* environment and,
for `--json -`, the bytes of stdin (read only once the daemon has accepted the call). Returns (exit code, output
line), or None to run in-process. A client whose environment turns plugin files off (CADFORAI_ALLOW_PLUGINS=0) always
runs in-process: the daemon loaded the workspace's plugin files when it warmed up. Everything is imported inside the
function (lazy-import rule of section 2.2).
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

__all__ = ["forward", "workspace_of"]


def workspace_of(argv: Sequence[str], cwd: str) -> Path:
    """The workspace root the CLI would use for argv in cwd (--ws DIR or --ws=DIR, else discovery)."""
    from cad_for_ai.core.workspace import Workspace

    explicit = None
    args = list(argv)
    for i, word in enumerate(args):
        if word == "--ws" and i + 1 < len(args):
            explicit = args[i + 1]
        elif word.startswith("--ws="):
            explicit = word[5:]
    if explicit is not None:
        path = Path(explicit)
        if not path.is_absolute():
            path = Path(cwd) / path
        return Workspace.find(explicit=path).root
    # CADFORAI_START_DIR replaces the current directory as the start of the search, here as in the daemon.
    return Workspace.find(start=None if os.environ.get("CADFORAI_START_DIR") else Path(cwd)).root


def _wants_stdin(argv: Sequence[str]) -> bool:
    args = list(argv)
    return any(
        (word == "--json" and i + 1 < len(args) and args[i + 1] == "-") or word == "--json=-"
        for i, word in enumerate(args)
    )


def forward(argv: list[str], *, cwd: str) -> tuple[int, str] | None:
    """Run argv in the workspace's live daemon of this version: (exit code, output line), or None."""
    import base64
    import json
    import sys

    from cad_for_ai.serve import daemon

    # plugins.loader.files_allowed() read without importing the loader (this path is the fast one): with plugin files
    # off for this client, never use a daemon, which loaded the workspace's plugin files when it warmed up
    if os.environ.get("CADFORAI_ALLOW_PLUGINS", "").strip().lower() in ("0", "false", "no", "off"):
        return None
    try:
        root = workspace_of(argv, cwd)
    except Exception:  # noqa: BLE001 - discovery problems are reported by the in-process run
        return None
    info = daemon.read_daemon(root)
    if info is None or str(info.get("version")) != daemon._version() or not daemon._alive(info.get("pid")):
        return None
    try:
        conn = daemon._connect(info)
    except Exception:  # noqa: BLE001 - incl. AuthenticationError: a stale or foreign file, run in-process
        return None
    try:
        conn.send_bytes(json.dumps({"cmd": "call"}).encode("utf-8"))
        reply: Any = json.loads(conn.recv_bytes().decode("utf-8"))
        if not isinstance(reply, dict) or not reply.get("ready"):
            return None
        stdin = None
        if _wants_stdin(argv):
            stream = getattr(sys.stdin, "buffer", None)
            raw = stream.read() if stream is not None else (sys.stdin.read() if sys.stdin else "").encode("utf-8")
            stdin = base64.b64encode(raw).decode("ascii")
        env = {k: os.environ[k] for k in daemon.ENV_FORWARDED if k in os.environ}
        start = env.get("CADFORAI_START_DIR", "")
        if start.startswith("env:"):  # a variable of this process, unknown to the daemon
            env["CADFORAI_START_DIR"] = os.environ.get(start[4:], "")
        request = {"argv": list(argv), "cwd": cwd, "env": env, "stdin": stdin, "version": daemon._version()}
        conn.send_bytes(json.dumps(request).encode("utf-8"))
        answer = json.loads(conn.recv_bytes().decode("utf-8"))
    except Exception:  # noqa: BLE001 - the daemon went away mid-call
        return None
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001, S110 - closing a broken connection
            pass
    if not isinstance(answer, dict) or "code" not in answer:
        return None
    return int(answer["code"]), str(answer.get("out", ""))
