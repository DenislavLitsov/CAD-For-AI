"""Local client identity, signed annotations and viewer presence."""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
import hmac
import json
import math
import os
import secrets
import stat
import threading
import time
import unicodedata
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from cad_for_ai.core.errors import CadError

_VIA: contextvars.ContextVar[str] = contextvars.ContextVar("cadforai_via", default="python")
call_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("cadforai_call", default=None)
_CHANNELS = frozenset({"mcp", "jsonl", "cli", "python", "worker", "job", "viewer"})
_REPORTED: set[str] = set()
ENGINE_STALE_S = 30.0
ACTIVE_STALE_S = 30.0
SESSION_HEARTBEAT_S = 30.0
SESSION_STALE_S = 90.0
_RESTRICTED: contextvars.ContextVar[bool | None] = contextvars.ContextVar("cadforai_restricted", default=None)
_ASSUMED: contextvars.ContextVar[tuple[Path, str] | None] = contextvars.ContextVar("cadforai_assumed", default=None)
ASSUMED_ENV = "CADFORAI_WORKSPACE_ASSUMED"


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
                write_private(path, secrets.token_bytes(32), private_parent=False)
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
        try:
            return os.path.samestat(a.stat(), b.stat())
        except (ValueError, OSError):
            return False


def _name(path: Path) -> str:
    return unicodedata.normalize("NFC", path.absolute().as_posix())


def _store(path: Path, data: Mapping[str, Any]) -> None:
    from cad_for_ai.serve.keyfile import write_private

    write_private(path, json.dumps(data, allow_nan=False, separators=(",", ":")).encode("ascii"), private_parent=False)


@contextlib.contextmanager
def _locked(path: Path) -> Iterator[None]:
    from cad_for_ai.core.workspace import _os_lock

    lock = _os_lock(path.with_suffix(".lock"))
    lock.acquire(timeout_s=2)
    try:
        yield
    finally:
        lock.release()


@lru_cache(maxsize=12)
def _parsed(content: bytes) -> dict[str, Any]:
    data = json.loads(content)
    return data if isinstance(data, dict) else {}


def _read(path: Path, limit: int = 65536) -> dict[str, Any]:
    """Read a bounded snapshot. Reused inodes and coarse clocks cannot distinguish rapid writes."""
    try:
        info = path.lstat()
        if stat.S_ISREG(info.st_mode) and info.st_size <= limit:
            with path.open("rb") as stream:
                size = os.fstat(stream.fileno()).st_size
                if size > limit:
                    return {}
                content = stream.read(size + 1)
                if len(content) != size:
                    return {}
            if len(content) <= 65536:
                return _parsed(content)
            if len(content) <= limit:
                data = json.loads(content)
                return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError, RecursionError, OverflowError):
        pass
    return {}


def _fresh(stamp: Any, max_age: float) -> bool:
    try:
        return type(stamp) in (float, int) and math.isfinite(stamp) and 0 <= time.time() - stamp <= max_age
    except OverflowError:
        return False


def _absolute(value: Any) -> Path | None:
    if isinstance(value, str) and "\x00" not in value and Path(value).is_absolute():
        return Path(value)
    return None


@dataclass(frozen=True)
class ViewerActive:
    workspace: Path
    pid: int
    inst: str
    app: str
    version: str
    updated: float


def viewer_active(max_age_s: float = ACTIVE_STALE_S) -> ViewerActive | None:
    data = _read(_state() / "active.json")
    root = _absolute(data.get("workspace"))
    if (
        data.get("cadforai") != 1
        or root is None
        or type(data.get("pid")) is not int
        or data["pid"] <= 0
        or not all(isinstance(data.get(k), str) and data[k] for k in ("inst", "app", "version"))
        or not _fresh(data.get("updated"), max_age_s)
    ):
        return None
    return ViewerActive(root, data["pid"], data["inst"], data["app"], data["version"], data["updated"])


def last_ai() -> Path | None:
    data = _read(_state() / "last_ai.json")
    return _absolute(data.get("workspace")) if data.get("cadforai") == 1 else None


def write_active(workspace: Path, *, pid: int, inst: str, app: str, version: str, take: bool) -> bool:
    """Acquire ownership explicitly or renew it conditionally, serialized with other windows."""
    path = _state() / "active.json"
    with _locked(path):
        current = _read(path)
        if not take and (current.get("pid"), current.get("inst")) != (pid, inst):
            return False
        t = time.time()
        base = {"cadforai": 1, "workspace": _name(workspace)}
        _store(path, {**base, "pid": pid, "inst": inst, "app": app, "version": version, "updated": t})
        previous = last_ai()
        if previous is None or not same_folder(workspace, previous):
            _store(path.with_name("last_ai.json"), {**base, "t": t})
        return True


def clear_active(pid: int, inst: str) -> None:
    path = _state() / "active.json"
    with _locked(path):
        current = _read(path)
        if (current.get("pid"), current.get("inst")) == (pid, inst):
            path.unlink(missing_ok=True)


def is_ai_folder(target: Path) -> bool:
    active = viewer_active()
    return active is not None and same_folder(target, active.workspace)


def start_dir() -> Path | None:
    value = os.environ.get("CADFORAI_START_DIR", "")
    if value == "-":
        return None
    if value.startswith("env:"):
        value = os.environ.get(value[4:], "")
    path = _absolute(value)
    if path and "${" not in value:
        with contextlib.suppress(OSError):
            if path.is_dir():
                return path
    with contextlib.suppress(OSError):
        return Path.cwd()
    return None


def publish_viewer(record: Mapping[str, Any]) -> None:
    """Write an owner-only presence record, separate from project data."""
    path = _state() / "engines" / f"{os.getpid()}.json"
    data = {**record, "cadforai": 1, "pid": os.getpid(), "heartbeat": time.time()}
    _store(path, data)


def remove_viewer(inst: str) -> None:
    path = _state() / "engines" / f"{os.getpid()}.json"
    with contextlib.suppress(OSError, ValueError):
        data = json.loads(path.read_bytes())
        if isinstance(data, dict) and data.get("inst") == inst:
            path.unlink()


def viewers(max_age_s: float = ENGINE_STALE_S) -> list[dict[str, Any]]:
    """Fresh, well-formed engine heartbeats, with credentials excluded."""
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
                or not _fresh(stamp, max_age_s)
            ):
                continue
            public = ("folder", "port", "inst", "pid", "last_focus", "heartbeat", "sse_clients")
            records.append({k: data[k] for k in public if k in data})
        except (OSError, ValueError, TypeError, RecursionError, OverflowError):
            continue
    return sorted(records, key=lambda item: item["heartbeat"], reverse=True)


_SESSION_LOCK = threading.RLock()
_SESSION: dict[str, Any] = {}
_STOP: threading.Event | None = None
_SESSION_PATH: Path | None = None


def _session_dir() -> Path:
    return _state().parent / "mcp" / "sessions"


def sessions(max_age_s: float = SESSION_STALE_S) -> list[dict[str, Any]]:
    """Local, live servers only. Expired records from abruptly killed processes are ignored."""
    records = []
    with contextlib.suppress(OSError):
        for path in _session_dir().glob("*.json"):
            record = _read(path)
            if (
                record.get("cadforai") == 1
                and type(record.get("pid")) is int
                and str(record["pid"]) == path.stem
                and _fresh(record.get("heartbeat"), max_age_s)
            ):
                records.append(record.copy())
    return sorted(records, key=lambda item: item["heartbeat"], reverse=True)


def _publish_session() -> None:
    if _SESSION_PATH is not None:
        _SESSION["heartbeat"] = time.time()
        try:
            _store(_SESSION_PATH, _SESSION)
        except OSError as exc:
            report_once("session heartbeat", exc)


def _heartbeat(stop: threading.Event) -> None:
    while not stop.wait(SESSION_HEARTBEAT_S):
        with _SESSION_LOCK:
            if _STOP is not stop:
                return
            _publish_session()


def session_running() -> bool:
    return _SESSION_PATH is not None


def session_start(transport: str, *, pin: Path | None = None) -> None:
    """Publish the startup pin separately from the mutable working folder."""
    from cad_for_ai import __version__
    from cad_for_ai.core.workspace import Workspace, discover

    global _STOP, _SESSION_PATH
    with _SESSION_LOCK:
        session_stop()
        if pin is None:
            discovery = discover()
            ws, mode = discovery.workspace, discovery.mode
        else:
            ws, mode = Workspace.find(explicit=pin), "pinned"
        _SESSION.update(
            actor(),
            cadforai=1,
            started=time.time(),
            client_info=None,
            transport=transport,
            workspace=_name(ws.root),
            mode=mode,
            following=mode in ("follow", "sticky"),
            pin=_name(ws.root) if mode == "pinned" else None,
            scripts=False,
            plugins=False,
            engine=__version__,
            last_call=None,
        )
        _SESSION_PATH = _session_dir() / f"{os.getpid()}.json"
        _STOP = threading.Event()
        _publish_session()
        threading.Thread(target=_heartbeat, args=(_STOP,), name="cadforai-heartbeat", daemon=True).start()


def session_stop() -> None:
    global _STOP, _SESSION_PATH
    with _SESSION_LOCK:
        if _STOP is not None:
            _STOP.set()
            _STOP = None
        if _SESSION_PATH is not None:
            with contextlib.suppress(OSError):
                _SESSION_PATH.unlink(missing_ok=True)
            _SESSION_PATH = None
        _SESSION.clear()


def session_touch(workspace: Path, mode: str) -> None:
    if not session_running():
        return
    with _SESSION_LOCK:
        if not _SESSION:
            return
        now = time.time()
        last = _SESSION["last_call"]
        root = _name(workspace)
        if last is not None and 0 <= now - last < 1 and _SESSION["workspace"] == root and _SESSION["mode"] == mode:
            return
        _SESSION.update(workspace=root, mode=mode, last_call=now)
        _publish_session()


def session_update(*, scripts: bool, plugins: bool, following: bool) -> None:
    flags = {"scripts": scripts, "plugins": plugins, "following": following}
    with _SESSION_LOCK:
        if _SESSION and any(_SESSION[k] != v for k, v in flags.items()):
            _SESSION.update(flags)
            _publish_session()


def note_client(name: str | None, version: str | None) -> None:
    with _SESSION_LOCK:
        if _SESSION and not _SESSION["client_info"] and (name or version):
            _SESSION["client_info"] = {"name": name and name[:128], "version": version and version[:128]}
            _publish_session()


def _within(root: Path, parent: Path) -> bool:
    try:
        target = root.resolve()
        return any(same_folder(p, parent) for p in (target, *target.parents))
    except (OSError, RuntimeError, ValueError):
        return False


def check_call(root: Path, mode: str, *, pin: Path | None = None) -> CadError | None:
    """A session choice cannot move the agent outside its startup project or the active project."""
    from cad_for_ai.core.errors import CadError

    if mode != "chosen":
        return None
    active = viewer_active()
    pin = pin or _absolute(_SESSION.get("pin"))
    if active and not same_folder(root, active.workspace) and not (pin and _within(root, pin)):
        return CadError(
            "E_PATH_OUTSIDE",
            f"the CAD_For_AI viewer shows {_name(active.workspace)}. The AI's CAD tools stay in the folder the user opened",
            f"ask the user to open {_name(root)} in the CAD_For_AI viewer, or call cad_session() without workspace to keep following the viewer",
            param="workspace",
        )
    return None


def _trust_file() -> Path:
    from cad_for_ai.core.paths import config_dir

    return config_dir() / "trusted_folders.json"


def trust_mtime() -> float:
    with contextlib.suppress(OSError):
        return _trust_file().lstat().st_mtime
    return 0.0


def _trust_entries() -> Iterator[tuple[Path, dict]]:
    data = _read(_trust_file(), 1024 * 1024)
    if data.get("cadforai") == 1 and isinstance(data.get("folders"), list):
        for entry in data["folders"]:
            if isinstance(entry, dict) and (folder := _absolute(entry.get("path"))) is not None:
                yield folder, entry


def trusted(folder: Path) -> bool:
    return any(_within(folder, parent) for parent, _ in _trust_entries())


def set_trusted(folder: Path, on: bool) -> None:
    path = _trust_file()
    root = folder.resolve(strict=on)
    if on and not root.is_dir():
        raise NotADirectoryError(root)
    with _locked(path):
        entries = [e for p, e in _trust_entries() if p != root and not same_folder(p, root)]
        if on:
            entries.append({"path": _name(root), "t": time.time()})
        _store(path, {"cadforai": 1, "folders": entries})


def restricted(root: Path, mode: str) -> bool:
    if mode not in ("follow", "sticky", "chosen"):
        return False
    from cad_for_ai.core.workspace import followed, start_pin

    if mode == "chosen" and not followed(root) and not is_ai_folder(root):
        return False
    for pin in (_absolute(_SESSION.get("pin")), start_pin()):
        if pin is not None and same_folder(pin, root):
            return False
    return not trusted(root)


@contextlib.contextmanager
def policy(value: bool) -> Iterator[None]:
    token = _RESTRICTED.set(value)
    try:
        yield
    finally:
        _RESTRICTED.reset(token)


@contextlib.contextmanager
def assume(folder: tuple[Path, str] | None) -> Iterator[None]:
    """Remember for a call and everything inside it that nobody named its folder (None: somebody did), and the channel
    it came through, which decides how to name one. Steps, jobs and pool workers get the folder handed on with their
    options, where it looks like a named one."""
    token = _ASSUMED.set(folder)
    try:
        yield
    finally:
        _ASSUMED.reset(token)


def assumed() -> tuple[Path, str] | None:
    """The folder of the running call and its channel when nobody named the folder (assume)."""
    return _ASSUMED.get()


def hand_on(env: dict[str, str], root: str, *, assumed: bool) -> None:
    """Give a child process its folder. When nobody named that one, say so: whatever the child runs or starts would take
    CADFORAI_WORKSPACE for a name that somebody gave (named_by_env)."""
    env["CADFORAI_WORKSPACE"] = root
    env.pop(ASSUMED_ENV, None)
    if assumed:
        env[ASSUMED_ENV] = root


def named_by_env() -> bool:
    """Whether CADFORAI_WORKSPACE names a folder, and is not just the one that was handed on to this process."""
    env = os.environ.get("CADFORAI_WORKSPACE", "").strip()
    return env not in ("", os.environ.get(ASSUMED_ENV, "").strip())


def restriction(root: Path | None = None) -> bool:
    """Keep one policy throughout execution. Fall back to discovery for CLI configuration queries."""
    value = _RESTRICTED.get()
    if value is not None or root is None:
        return bool(value)
    from cad_for_ai.core.workspace import followed

    return followed(root) and restricted(root, "follow")


def program_key(settings: Mapping[str, Any], keys: tuple[str, ...]) -> str | None:
    """Look inside native preset sections without including command values in diagnostics."""
    for key, value in settings.items():
        name = str(key).strip().lower()
        if name in keys:
            return name
        if isinstance(value, Mapping) and (nested := program_key(value, keys)):
            return nested
    return None


def restricted_content(root: Path) -> list[str]:
    data = _read(root / "cadforai.json", 1024 * 1024)
    items = [f"cadforai.json: {k}" for k in ("tools", "plugins", "providers") if k in data]
    settings = data.get("settings")
    if isinstance(settings, dict):
        items.extend(
            f"cadforai.json: settings.{k}" for k in ("allow_roots", "allow_scripts", "allow_plugins") if k in settings
        )
    with contextlib.suppress(OSError):
        for path in (root / "cadforai_plugins").glob("*.py"):
            if not path.name.startswith(("_", "test_")) and path.name != "conftest.py":
                items.append(f"cadforai_plugins/{path.name}")
        folder = root / "cadforai_profiles"
        for kind in ("slicer", "printer", "material"):
            for path in (folder / kind).glob("*.json"):
                if program_key(_read(path, 1024 * 1024), ("post_process",)):
                    items.append(path.relative_to(root).as_posix())
    return items


def viewer_hint(root: Path, last: tuple[int, int] | None) -> tuple[str | None, tuple[int, int] | None]:
    """Return counts and age only. Never copy workspace text into the automatic prompt."""
    if not any(same_folder(root, Path(v["folder"])) for v in viewers()):
        return None, last
    folder = root / ".cadforai" / "viewer"
    try:
        if not folder.resolve().is_relative_to(root.resolve()):
            return None, last
    except (OSError, RuntimeError):
        return None, last
    sel = _read(folder / "selection.json", 16 * 1024 * 1024)
    notes = _read(folder / "notes.json", 16 * 1024 * 1024)
    sr, nr = sel.get("rev", 0), notes.get("rev", 0)
    pair = (sr if type(sr) is int else 0, nr if type(nr) is int else 0)
    if pair == last:
        return None, pair
    parts = []
    items = sel.get("items")
    if isinstance(items, list) and items and sel.get("active") is True and _fresh(sel.get("t"), 600) and verify(sel):
        kind = items[0].get("kind") if isinstance(items[0], dict) else None
        noun = (
            kind
            if len(items) == 1 and kind in ("face", "edge", "point", "finding")
            else "item"
            if len(items) == 1
            else "items"
        )
        parts.append(f"{len(items)} {noun} selected {int(time.time() - sel['t'])} s ago")
    rows = notes.get("notes")
    if isinstance(rows, list):
        n = sum(isinstance(row, dict) and row.get("status") == "open" and verify(row) for row in rows)
        if n:
            parts.append(f"{n} open note{'s' if n != 1 else ''}")
    return ("viewer: " + ", ".join(parts) + " -> viewer.selection / viewer.notes" if parts else None), pair
