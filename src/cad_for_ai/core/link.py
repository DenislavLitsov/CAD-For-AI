"""Local client identity, signed annotations and viewer presence."""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import hmac
import json
import os
import secrets
import stat
import time
from collections.abc import Iterator, Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

_VIA: contextvars.ContextVar[str] = contextvars.ContextVar("cadforai_via", default="python")
call_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("cadforai_call", default=None)
_CHANNELS = frozenset({"mcp", "jsonl", "cli", "python", "worker", "job", "viewer"})
_REPORTED: set[str] = set()
ENGINE_STALE_S = 30.0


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


def _state() -> Path:
    from cad_for_ai.core.paths import state_dir

    return state_dir() / "viewer"


@lru_cache(maxsize=1)
def _read_key(path: Path, identity: tuple[int, int, int]) -> bytes:
    from cad_for_ai.serve.keyfile import owner_only

    if not owner_only(path):
        raise PermissionError("The viewer signing key must be owner-only")
    key = path.read_bytes()
    if len(key) != 32:
        raise ValueError("Invalid viewer key length")
    return key


def _key(*, create: bool) -> bytes:
    from cad_for_ai.core.workspace import _os_lock
    from cad_for_ai.serve.keyfile import write_private

    path = _state() / "key"
    if create and not path.exists():
        lock = _os_lock(path.with_name("key.lock"))
        lock.acquire(timeout_s=2)
        try:
            if not path.exists():
                write_private(path, secrets.token_bytes(32))
        finally:
            lock.release()
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size != 32:
        raise ValueError("Invalid viewer signing key")
    return _read_key(path, (info.st_ino, info.st_mtime_ns, info.st_ctime_ns))


def _mac(obj: Mapping[str, Any], key: bytes) -> str:
    fields = {name: value for name, value in obj.items() if name != "sig"}
    content = json.dumps(fields, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    return hmac.new(key, content, hashlib.sha256).hexdigest()


def sign(obj: Mapping[str, Any]) -> str:
    """Sign the canonical object, excluding its own signature, using the local user's key."""
    return _mac(obj, _key(create=True))


def verify(obj: Mapping[str, Any]) -> bool:
    """Check a local signature without creating or replacing a missing key."""
    sig = obj.get("sig")
    if not isinstance(sig, str) or len(sig) != 64 or not sig.isascii():
        return False
    try:
        return hmac.compare_digest(sig, _mac(obj, _key(create=False)))
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        report_once("viewer signature check", exc)
        return False


def same_folder(a: Path, b: Path) -> bool:
    try:
        return a.samefile(b)
    except (ValueError, OSError):
        return False


def publish_viewer(record: Mapping[str, Any]) -> None:
    """Write an owner-only presence record, separate from project data."""
    from cad_for_ai.serve.keyfile import write_private

    path = _state() / "engines" / f"{os.getpid()}.json"
    data = {**record, "cadforai": 1, "pid": os.getpid(), "heartbeat": time.time()}
    write_private(path, json.dumps(data, allow_nan=False, separators=(",", ":")).encode("ascii"))


def remove_viewer(inst: str) -> None:
    path = _state() / "engines" / f"{os.getpid()}.json"
    with contextlib.suppress(OSError, ValueError):
        data = json.loads(path.read_bytes())
        if isinstance(data, dict) and data.get("inst") == inst:
            path.unlink()


def viewers(max_age_s: float = ENGINE_STALE_S) -> list[dict[str, Any]]:
    """Fresh, well-formed engine heartbeats, with credentials excluded."""
    now = time.time()
    records = []
    try:
        files = list((_state() / "engines").glob("*.json"))
    except OSError:
        return []
    for file in files:
        try:
            info = file.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > 65536:
                continue
            data = json.loads(file.read_bytes())
            if not isinstance(data, dict) or not isinstance(data.get("folder"), str):
                continue
            folder = Path(data["folder"])
            stamp = data.get("heartbeat")
            if (
                not folder.is_absolute()
                or not folder.is_dir()
                or type(stamp) not in (int, float)
                or not 0 <= now - stamp <= max_age_s
            ):
                continue
            public = ("folder", "port", "inst", "pid", "last_focus", "heartbeat", "sse_clients")
            records.append({k: data[k] for k in public if k in data})
        except (OSError, ValueError, TypeError, RecursionError, OverflowError):
            continue
    return sorted(records, key=lambda item: item["heartbeat"], reverse=True)
