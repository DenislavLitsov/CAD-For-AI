"""An MCP client can still display a setup error when there is no runnable engine."""

from __future__ import annotations

import json
import os
import sys
import threading

MAX_LINE = 256 * 1024
SETUP_ERROR = 41001


def stdio(args: list[str]) -> bool:
    if args[:2] != ["serve", "mcp"] or set(args[2:]) & {"--help", "-h"}:
        return False
    for i, flag in enumerate(args[2:], 2):
        if flag == "--transport" and args[i + 1 : i + 2] != ["stdio"]:
            return False
        if flag.startswith("--transport=") and flag != "--transport=stdio":
            return False
    return True


def _unique(items: list[tuple]) -> dict:
    obj = dict(items)
    if len(items) != len(obj):
        raise ValueError("Duplicate key")
    return obj


def _constant(_: str) -> None:
    raise ValueError("Invalid JSON number")


def reply(line: bytes, message: str, action: str) -> tuple[str, str] | None:
    """Only respond to a complete request. Do not copy client parameters into diagnostics."""
    if len(line) > MAX_LINE or not line.endswith(b"\n"):
        return None
    try:
        req = json.loads(line.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_constant)
    except (ValueError, RecursionError):
        return None
    if (
        not isinstance(req, dict)
        or req.get("jsonrpc") != "2.0"
        or not isinstance(req.get("method"), str)
        or not req["method"]
        or "result" in req
        or "error" in req
    ):
        return None
    token = req.get("id")
    if type(token) is int:
        if abs(token) > 2**53 - 1:
            return None
    elif not isinstance(token, str) or len(token) > 256:
        return None
    error = {"code": SETUP_ERROR, "message": message, "data": {"action": action}}
    encoded = json.dumps({"jsonrpc": "2.0", "id": token, "error": error}, separators=(",", ":"), ensure_ascii=True)
    return req["method"], encoded


def report(message: str, action: str) -> None:
    """Answer one request and a possible discover-to-initialize fallback, only after failed startup."""
    try:
        if sys.stdin is None or sys.stdin.isatty():
            return
        output = sys.stdout.fileno()
        fd = os.dup(sys.stdin.fileno())
    except (AttributeError, OSError, ValueError):
        return

    def read() -> None:
        # Use raw reads on our own descriptor. A partial line must never hold
        # the interpreter's buffered stdin lock while the launcher is exiting.
        try:
            buffer = bytearray()
            for attempt in range(2):
                while b"\n" not in buffer:
                    chunk = os.read(fd, min(MAX_LINE - len(buffer), 8192))
                    if not chunk:
                        return
                    buffer.extend(chunk)
                data, end, buffer = buffer.partition(b"\n")
                response = reply(bytes(data + end), message, action)
                if response is None:
                    return
                method, encoded = response
                if attempt and method != "initialize":
                    return
                os.write(output, encoded.encode("ascii") + b"\n")
                if method != "server/discover":
                    return
        except OSError:
            pass
        finally:
            os.close(fd)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(0.5)
