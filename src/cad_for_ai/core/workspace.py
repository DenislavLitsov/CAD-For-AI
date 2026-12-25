"""The workspace (section 4.11): discovery, versioned model names, content-addressed objects, results and indexes.

Discovery prefers an explicit workspace or CADFORAI_WORKSPACE, then the nearest marked project or suitable start
directory. Only unpinned callers follow the live or last viewer project before falling back to <data dir>/workspace.
Inside a running call, `Workspace.find()` without arguments returns that call's workspace (`using` / `current`).

Writes use a temp file + os.replace (a Windows PermissionError is retried with backoff: 10 ms doubling up to 1 s, 8
tries; reads too); names.json, baselines.json, workspace.json and index files are updated under workspace.lock
(msvcrt.locking on Windows, fcntl.flock elsewhere, reentrant within a process). Every stored path is POSIX, relative
to the root, and every stored id goes through paths.fs_id, so no ":" reaches the filesystem.

An op that checks, measures or reports leaves names.json as it is: what the calls it makes save is stored as an object,
and only those calls find it under its name (`with_names`, `apart`). Everybody can load it as "<name>@<hash>". A file
that a stored case is to write goes to out/check-<key>/ in the same way (core.check_files).

Layout of .cadforai/: workspace.json (format, run_counter), names.json (name -> versions), objects/<hh>/<hash>.*
(immutable, content-addressed models), results/r-<hex>.json, cache.sqlite, runs/r-<hex>/run.json,
jobs/j-<hex>/, scripts/<sha256>.py, index/<name>.json, out/r-<hex>-<stem>.<ext>, out/check-<key>/<path>,
logs/<fs id>.txt, baselines.json, workspace.lock and the optional events.jsonl change log with its own events.lock.
"""

from __future__ import annotations

import contextlib
import contextvars
import copy
import difflib
import hashlib
import json
import math
import os
import re
import secrets
import stat
import sys
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal
from weakref import WeakValueDictionary

from cad_for_ai.core import check_files, link
from cad_for_ai.core.errors import CadError

if TYPE_CHECKING:
    from cad_for_ai.core.cache import Cache
    from cad_for_ai.core.op import Kind
    from cad_for_ai.kernel.model import Intent, Model

__all__ = [
    "CONFIG_FILE",
    "NAME_MAX",
    "PROFILES_DIR",
    "STATE_DIR",
    "Discovery",
    "IndexStore",
    "ModelHandle",
    "Workspace",
    "apart",
    "atomic_write",
    "confined",
    "copies",
    "copies_from",
    "current",
    "current_or_find",
    "discover",
    "fixture_ref",
    "private_names",
    "read_bytes",
    "read_json",
    "read_record",
    "reads_confined",
    "sanitize_name",
    "using",
    "visible_copies",
    "with_names",
]

NAME_MAX = 64  # model names: [a-z][a-z0-9_-]{0,63}
STATE_DIR = ".cadforai"
CONFIG_FILE = "cadforai.json"
PROFILES_DIR = "cadforai_profiles"
PLUGINS_DIR = "cadforai_plugins"
FORMAT = 1  # workspace.json "cadforai"

RETRY_TRIES = 8  # PermissionError retries of os.replace and reads (section 4.11)
RETRY_FIRST_S = 0.01
RETRY_MAX_S = 1.0
LOCK_TIMEOUT_S = 120.0
GC_GRACE_S = 60.0  # objects younger than this are never collected (a concurrent save may not have named them yet)

_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
_NAME_CLEAN = re.compile(r"[^a-z0-9_-]")
_INDEX_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")
_HEX_PREFIX_RE = re.compile(r"^[0-9a-f]{8,64}$")
_STEM_CLEAN = re.compile(r"[^a-z0-9_-]")
_EXT_RE = re.compile(r"^[a-z0-9]{1,16}$")
_RID_RE = re.compile(r"\br:[0-9a-f]{8,64}\b")
# a whole model among the inputs of a record: "lid@v2", or its hash when it was passed in memory
_GIVEN_MODEL_RE = re.compile(r'"(?:model:)?([a-z][a-z0-9_-]{0,63}@v\d+|[0-9a-f]{64})"')
_MODELS_KEPT = 32  # loaded models memoised per workspace (models are immutable)
_EVENT_LIMIT = 4096
_EVENT_ROTATE = 8 * 1024 * 1024
_EVENT_WAIT = 0.05
_EVENT_LOSS: dict[Path, int] = {}

_CURRENT: contextvars.ContextVar[Workspace | None] = contextvars.ContextVar("cadforai_workspace", default=None)
_CONFINE: contextvars.ContextVar[bool] = contextvars.ContextVar("cadforai_confine_reads", default=False)
_PRIVATE: contextvars.ContextVar[Mapping[str, dict[str, str]]] = contextvars.ContextVar(
    "cadforai_names", default=MappingProxyType({})
)
_COPIES: contextvars.ContextVar[tuple[dict[tuple[str, str], str], ...]] = contextvars.ContextVar(
    "cadforai_copies", default=()
)


# ---------------------------------------------------------------------------------------------------------------
# names


def sanitize_name(s: str) -> str:
    """A NAME: lowercase, characters outside [a-z0-9_-] replaced by "_", at most 64 characters, starting with a
    letter (default names of section 4.11: file stems, fixture names, "<base>-<role>")."""
    name = _NAME_CLEAN.sub("_", str(s).lower())[:NAME_MAX]
    if not name or not name[0].isalpha() or not name[0].isascii():
        name = ("m" + name)[:NAME_MAX]
    return name


def _check_name(name: str) -> None:
    if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
        raise CadError(
            "E_REF_SYNTAX",
            f"model name {name!r} must match [a-z][a-z0-9_-]{{0,63}}",
            "use lowercase letters, digits, '_' and '-', starting with a letter",
            param="name",
            retry={"name": sanitize_name(str(name))} if isinstance(name, str) and name else None,
        )


def _trashed(entries: list[dict[str, Any]]) -> bool:
    return bool(entries and entries[-1].get("trashed") is True)


def _check_not_trashed(name: str, entries: list[dict[str, Any]]) -> None:
    if _trashed(entries):
        from cad_for_ai.core import reads

        reads.record(f"once:{name} is in the Trash", reads.UNSURE)  # an op may go on without saving
        raise CadError(
            "E_PARAM_CONFLICT",
            f"Model {name!r} is in Trash and its name is reserved.",
            "Restore the model in the viewer or choose a different name.",
            param="save_as",
        )


def _validate_names(data: Any) -> None:
    """Reject ambiguous histories before resolving a ref, collecting objects or publishing a snapshot."""
    if not isinstance(data, dict):
        raise TypeError("invalid name map")
    for name, entries in data.items():
        if not _NAME_RE.fullmatch(name) or not isinstance(entries, list) or not entries:
            raise ValueError("invalid model name or empty history")
        previous = 0
        for row in entries:
            if (
                not isinstance(row, dict)
                or type(row.get("v")) is not int
                or row["v"] <= previous
                or not isinstance(row.get("hash"), str)
                or not _HASH_RE.fullmatch(row["hash"])
                or not isinstance(row.get("kind"), str)
                or not isinstance(row.get("op"), (str, type(None)))
                or not isinstance(row.get("parent"), (str, type(None)))
                or not isinstance(row.get("result"), (str, type(None)))
                or type(row.get("time", 0)) not in (int, float)
                or ("trashed" in row and (row["trashed"] is not True or row is not entries[-1]))
            ):
                raise ValueError("invalid version record")
            previous = row["v"]


# ---------------------------------------------------------------------------------------------------------------
# file helpers: atomic writes and reads retried on PermissionError


def _retry(fn: Callable[..., Any], *args: Any) -> Any:
    delay = RETRY_FIRST_S
    for attempt in range(RETRY_TRIES):
        try:
            return fn(*args)
        except PermissionError:
            if attempt == RETRY_TRIES - 1:
                raise
            time.sleep(delay)
            delay = min(delay * 2.0, RETRY_MAX_S)
    raise AssertionError("unreachable")  # pragma: no cover


def atomic_write(
    path: str | os.PathLike[str], data: bytes, *, before_replace: Callable[[], None] | None = None
) -> Path:
    """Write `data` to `path` through a temp file and os.replace; a PermissionError (Windows: another process has
    the file open) is retried with backoff, 10 ms doubling up to 1 s, 8 tries."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.cfa-{secrets.token_hex(8)}.tmp")

    def publish() -> None:
        if before_replace is not None:
            before_replace()
        _replace(tmp, target)

    # Never truncate or remove an existing file in case of a collision. Include write, flush and close
    # in the cleanup scope, since any of them can be the first report of a full disk.
    created = False
    try:
        with open(tmp, "xb") as stream:
            created = True
            if stream.write(data) != len(data):
                raise OSError("incomplete workspace write")
        _retry(publish)
    except BaseException:
        if created:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        raise
    return target


def _replace(src: Path, dst: Path) -> None:
    os.replace(src, dst)  # looked up at call time, so a test can simulate a sharing violation


def read_bytes(path: str | os.PathLike[str]) -> bytes:
    """A file's bytes, retried on PermissionError like writes."""
    return _retry(Path(path).read_bytes)  # type: ignore[no-any-return]


def read_json(path: str | os.PathLike[str], default: Any = None) -> Any:
    """Parse a JSON file (UTF-8); `default` when it does not exist."""
    try:
        data = read_bytes(path)
    except FileNotFoundError:
        return default
    return json.loads(data.decode("utf-8"))


def _finite(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("nonfinite number in a workspace record")
    return number


def read_record(path: Path) -> Any:
    """Read a record that must round-trip through the viewer's strict JSON wire format."""
    return parse_record(read_bytes(path))


def parse_record(data: bytes) -> Any:
    """Parse the same strict JSON from an already captured revision."""
    return json.loads(data, parse_float=_finite, parse_constant=_finite)


def _json_default(value: Any) -> Any:
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        return tolist()
    if isinstance(value, (set, frozenset, tuple)):
        return list(value)
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, os.PathLike):
        return Path(value).as_posix()
    return str(value)


def _dumps(data: Any, *, pretty: bool = False) -> bytes:
    if pretty:
        text = json.dumps(data, ensure_ascii=True, indent=1, sort_keys=True, default=_json_default)
    else:
        text = json.dumps(data, ensure_ascii=True, separators=(",", ":"), default=_json_default)
    return text.encode("ascii")


def _stat_key(path: Path) -> tuple[int, int, int] | None:
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return (st.st_size, st.st_mtime_ns, st.st_ino)


def _event_info(path: Path) -> os.stat_result | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise OSError("the workspace event log must be a regular file")
    return info


@contextlib.contextmanager
def _locked_event_log(
    lock: _OsLock, path: Path, previous: tuple[int, int, int] | None
) -> Iterator[tuple[os.stat_result | None, bool | None]]:
    """Hold the append lock and report an already checked final newline if available.

    On Windows, opening a changed log for reading can take longer than the entire lock
    budget. Release the lock for that open only. Recheck the file and its current tail
    after reacquiring, sharing one wait budget between both acquisitions.
    """
    started = time.monotonic()
    lock.acquire(_EVENT_WAIT, bounded=True)
    try:
        info = _event_info(path)
        if (
            sys.platform != "win32"
            or not info
            or not 0 < info.st_size <= _EVENT_ROTATE
            or previous == (info.st_size, info.st_mtime_ns, info.st_ino)
        ):
            yield info, None
            return
    finally:
        lock.release()

    remaining = max(0.0, _EVENT_WAIT - (time.monotonic() - started))
    with contextlib.ExitStack() as stack:
        try:
            reader = stack.enter_context(path.open("rb", buffering=0))
        except FileNotFoundError:
            reader = None  # The writer that won the race may have rotated the file.
        lock.acquire(remaining, bounded=True)
        try:
            info = _event_info(path)
            newline = None
            if reader is not None:
                if info and info.st_size and os.path.samestat(info, os.fstat(reader.fileno())):
                    reader.seek(info.st_size - 1)
                    newline = reader.read(1) == b"\n"
                reader.close()  # A Windows reader must not block our own rotation.
            yield info, newline
        finally:
            lock.release()


def _directory_id(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    return st.st_dev, st.st_ino


# ---------------------------------------------------------------------------------------------------------------
# workspace.lock: an OS lock (released by the OS when the holder dies), reentrant within one process


class _OsLock:
    """msvcrt.locking / fcntl.flock on one lock file; nested acquisitions in a process share one OS lock."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._thread_lock = threading.RLock()
        self._depth = 0
        self._fd: int | None = None

    def acquire(self, timeout_s: float = LOCK_TIMEOUT_S, *, bounded: bool = False) -> None:
        deadline = time.monotonic() + timeout_s if bounded else None
        if not self._thread_lock.acquire(timeout=timeout_s if bounded else -1):
            raise TimeoutError(self.path)
        if self._depth == 0:
            try:
                self._fd = self._lock_os(timeout_s, deadline)
            except BaseException:
                self._thread_lock.release()
                raise
        self._depth += 1

    def release(self) -> None:
        self._depth -= 1
        if self._depth == 0 and self._fd is not None:
            fd, self._fd = self._fd, None
            try:
                if sys.platform == "win32":
                    import msvcrt

                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            finally:
                os.close(fd)
        self._thread_lock.release()

    def _lock_os(self, timeout_s: float, deadline: float | None = None) -> int:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o644)
        bounded = deadline is not None
        if deadline is None:
            deadline = time.monotonic() + timeout_s
        # A writer can reacquire an events lock in well under a millisecond.
        # Sleep briefly enough for a contending process to see the gap.
        delay = 0.0002 if bounded else 0.002
        while True:
            try:
                if sys.platform == "win32":
                    import msvcrt

                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return fd
            except OSError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    os.close(fd)
                    if bounded:
                        raise TimeoutError(self.path) from None
                    raise CadError(
                        "E_TIMEOUT",
                        f"workspace.lock stayed held by another process for {timeout_s:g} s",
                        "retry; if no other cadforai process runs, delete .cadforai/workspace.lock",
                    ) from None
                time.sleep(min(delay, remaining))
                if not bounded:
                    delay = min(delay * 2.0, 0.05)


_LOCKS: dict[str, _OsLock] = {}
_LOCKS_GUARD = threading.Lock()


def _os_lock(path: Path) -> _OsLock:
    key = os.path.normcase(os.path.abspath(path))
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = _LOCKS[key] = _OsLock(path)
        return lock


# ---------------------------------------------------------------------------------------------------------------
# the current workspace of a running call


def current() -> Workspace | None:
    """The workspace of the call running in this context (set by the runtime with `using`), else None."""
    return _CURRENT.get()


def current_or_find() -> Workspace:
    """The running call's workspace, else the one discovered from the environment and current directory."""
    ws = _CURRENT.get()
    return ws if ws is not None else Workspace.find()


@contextlib.contextmanager
def using(ws: Workspace) -> Iterator[Workspace]:
    """Make `ws` the current workspace of this context (profile, data and log lookups, Workspace.find())."""
    token = _CURRENT.set(ws)
    try:
        yield ws
    finally:
        _CURRENT.reset(token)


@contextlib.contextmanager
def confined(on: bool = True) -> Iterator[None]:
    """Confine file refs read in this context to the workspace and settings.allow_roots (path_in): servers that
    take requests from agents (MCP, section 6) run calls inside it. The CLI and the Python API read the files
    their user names; produced files are always written inside the workspace."""
    token = _CONFINE.set(bool(on))
    try:
        yield
    finally:
        _CONFINE.reset(token)


def reads_confined() -> bool:
    """True inside `confined()`."""
    return _CONFINE.get()


def private_names() -> Mapping[str, dict[str, str]]:
    """What the calls inside the running check have saved: project folder -> model name -> content hash, and what they
    have written: project folder -> `check_files.name_of` -> where the file is; and when the check began
    (`check_files.BEGAN`). A folder that is not listed keeps the names it is given; outside a check none is listed."""
    return _PRIVATE.get()


def copies() -> tuple[dict[tuple[str, str], str], ...]:
    """The copies of models that ops of somebody have made for themselves (execute._inner_call), those of the innermost op
    first: (project folder, model name) -> content hash. The calls of such an op find its copy before what the project
    has under that name, until something is saved there for good (`Workspace.forget_copies`)."""
    return _COPIES.get()


def visible_copies() -> list[list[str]]:
    """`copies` for another process that works for the running call: [project folder, model name, content hash]."""
    seen = {key: content for made in reversed(_COPIES.get()) for key, content in made.items()}
    return [[*key, content] for key, content in seen.items()]


def copies_from(rows: Sequence[Sequence[str]] | None) -> tuple[dict[tuple[str, str], str], ...]:
    """What `with_names` takes, from `visible_copies` of the process that sent the call."""
    return ({(folder, name): content for folder, name, content in rows},) if rows else ()


def apart(
    names: Mapping[str, dict[str, str]], ws: Workspace, made: Sequence[Mapping[tuple[str, str], str]] = ()
) -> dict[str, dict[str, str]]:
    """The names for a call that must not change those of `ws`: the private names so far and the copies `made`, so that
    what the call saves is forgotten with it."""
    own = {folder: dict(known) for folder, known in names.items()}
    mine = own.setdefault(ws._folder_key, {})
    for several in reversed(made):
        mine.update({name: content for (folder, name), content in several.items() if folder == ws._folder_key})
    return own


@contextlib.contextmanager
def with_names(names: Mapping[str, dict[str, str]], made: Sequence[dict[tuple[str, str], str]] = ()) -> Iterator[None]:
    """Save and look up models among these private names inside the block, and look first among the copies `made`. The
    runtime opens it around each call that a check makes, and again where such a call goes on: on another thread, in a
    pool worker, in a script's process."""
    tokens = _PRIVATE.set(names), _COPIES.set(tuple(made))
    try:
        yield
    finally:
        _PRIVATE.reset(tokens[0])
        _COPIES.reset(tokens[1])


# ---------------------------------------------------------------------------------------------------------------
# discovery


def _system_dirs() -> list[str]:
    if sys.platform == "win32":
        names = ("WINDIR", "SYSTEMROOT", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "APPDATA")
        dirs = [os.environ.get(n, "") for n in names]
    elif sys.platform == "darwin":
        dirs = ["/System", "/Applications", "/Library"]
    else:
        dirs = ["/usr", "/etc", "/opt", "/bin", "/sbin"]
    return [os.path.normcase(os.path.abspath(d)) for d in dirs if d]


def _unsuitable(root: Path, *, implicit: bool = False) -> bool:
    """A filesystem root, the home directory, or one of the system or application directories of section 4.11.

    `implicit` (the current-directory fallback: nothing named the directory and it holds no .cadforai/ or
    cadforai.json) also covers every directory inside a system or application directory, e.g. C:/Windows/System32,
    the usual working directory of services and scheduled tasks, or an application's install folder: a workspace
    is never created there by accident. A directory named by --ws, a session or CADFORAI_WORKSPACE, or found
    holding .cadforai/ or cadforai.json, is used as it is unless it is one of the listed directories itself."""
    r = os.path.normcase(os.path.abspath(root))
    if os.path.dirname(r) == r:
        return True
    try:
        home = os.path.normcase(os.path.abspath(Path.home()))
    except (RuntimeError, KeyError, OSError):
        home = ""
    if home and r == home:
        return True
    for d in _system_dirs():
        if r == d or (implicit and r.startswith(d.rstrip("\\/") + os.sep)):
            return True
    if implicit:
        extras = [os.environ.get("LOCALAPPDATA", "")]
        if home:
            extras.extend(os.path.join(home, d) for d in (".local", ".config", ".cache"))
            library = os.path.join(home, "Library")
            sync = (os.path.join(library, d) for d in ("CloudStorage", "Mobile Documents"))
            if not any(r == os.path.normcase(d) or r.startswith(os.path.normcase(d) + os.sep) for d in sync):
                extras.append(library)
        for path in extras:
            if path:
                d = os.path.normcase(os.path.abspath(path))
                if r == d or r.startswith(d.rstrip("\\/") + os.sep):
                    return True
    return False


def _ancestor(base: Path) -> Path | None:
    for d in (base, *base.parents):
        if (d / STATE_DIR).is_dir() or (d / CONFIG_FILE).is_file():
            return d
    return None


_INSTANCES: dict[tuple[str, bool], Workspace] = {}
_INSTANCES_GUARD = threading.Lock()


def _instance(root: Path, default: bool) -> Workspace:
    key = (os.path.normcase(os.path.abspath(root)), default)
    with _INSTANCES_GUARD:
        ws = _INSTANCES.get(key)
        if ws is None:
            ws = _INSTANCES[key] = Workspace(root, is_default=default)
        return ws


@dataclass(frozen=True)
class Discovery:
    workspace: Workspace
    mode: Literal["pinned", "chosen", "follow", "sticky", "default"]
    source: str


@dataclass
class Told:
    """What the replies to one caller (this process, or one client of a server) have said about its folder."""

    folder: Path | None = None
    started: set[Path] = field(default_factory=set)
    restricted: set[Path] = field(default_factory=set)


@dataclass
class _History:
    followed: set[Path] = field(default_factory=set)
    last: Path | None = None
    reopened: Path | None = None
    started: set[Path] = field(default_factory=set)  # unmarked start folders: the first write makes them projects
    told: Told = field(default_factory=Told)  # in replies
    warned: Told = field(default_factory=Told)  # in Python warnings, by functions that have no reply


@lru_cache(maxsize=8)
def _history(state_dir: Path) -> _History:
    return _History()


def forget_history() -> None:
    """Go on as a new process would: the daemon runs each command line as if it were a program of its own."""
    _history.cache_clear()


_LAST: contextvars.ContextVar[Discovery | None] = contextvars.ContextVar("cadforai_discovery", default=None)


def last_discovery() -> Discovery | None:
    return _LAST.get()


def followed(root: Path) -> bool:
    from cad_for_ai.core.paths import state_dir

    roots = _history(state_dir()).followed
    return root in roots or any(link.same_folder(root, p) for p in roots.copy())


def folder_label(ws: Workspace) -> str:
    """The folder as a reply names it (meta.workspace): its path, marked when it is the per-user default."""
    return ws.root.as_posix() + (" (per-user default workspace)" if ws.is_default else "")


_WARNING_LOCK = threading.Lock()
_CHOOSE = {"cli": "--ws DIR", "mcp": "cad_session(workspace=DIR)", "jsonl": "the workspace of a session request"}


def folder_notes(
    ws: Workspace,
    mode: str,
    restricted: bool,
    *,
    named: bool,
    told: Told | None = None,
    via: str = "python",
    reply: bool = True,
) -> tuple[str | None, list[dict[str, str]]]:
    """What a reply says about the folder it comes from, once per caller (`told`, by default this process). Python
    warnings (reply=False) are counted apart: they can go unseen, so the first reply after them says it all the same.

    - when nobody named the folder, its label, so no second call is needed to see where the files are;
    - a warning that says how to choose another one when it is the project of the viewer (W_FOLDER_ASSUMED,
      W_VIEWER_CLOSED), was made a project just now or replaces a named folder that cannot hold one, such as the home
      directory (W_FOLDER_ASSUMED): nobody would look for models there;
    - W_FOLDER_RESTRICTED when its plugins or settings were ignored.

    Transient client notices. Never store these as a property of a cached CAD result."""
    from cad_for_ai.core.paths import state_dir

    root, label, warnings = ws.root, None, []
    with _WARNING_LOCK:
        history = _history(state_dir())
        if told is None:
            told = history.told if reply else history.warned
        if restricted and root not in told.restricted and (items := link.restricted_content(root)):
            told.restricted.add(root)
            warnings.append(
                {
                    "code": "W_FOLDER_RESTRICTED",
                    "msg": "this folder's plugins or settings were ignored because the user has not trusted the folder in the CAD_For_AI viewer ("
                    + ", ".join(items[:3])
                    + ")",
                }
            )
        if named and not ws.is_default:
            return None, warnings
        code, text = "W_FOLDER_ASSUMED", ""
        choose = f"Choose another with {_CHOOSE.get(via, 'cad.session(workspace=DIR)')}"
        if told.folder != root:
            told.folder, label = root, folder_label(ws)
            if named:
                text = f"a drive, home or system folder cannot hold a project: working in {root.as_posix()} instead"
            elif mode == "sticky" and history.reopened == root:
                code = "W_VIEWER_CLOSED"
                text = f"the CAD_For_AI viewer is closed. Working in {root.as_posix()}, the folder it showed last"
            elif mode in ("follow", "sticky"):
                text = f"no folder was named: working in {root.as_posix()}, the project of the CAD_For_AI viewer"
                if mode == "follow" and via in ("mcp", "jsonl"):  # a session stays in the project the user opened
                    choose = "The user chooses another one there"
        if not named and root in history.started and root not in told.started and ws.state.is_dir():
            told.started.add(root)
            text = f"no folder was named: started a new project in {root.as_posix()}"
        if text:
            warnings.append({"code": code, "msg": f"{text}. {choose}"})
    return label, warnings


def need_named_folder(ws: Workspace, action: str) -> None:
    """Refuse an action that deletes for good in a folder that nobody named (link.assume): it may be the project of the
    viewer or one above the current directory, and the reply that says so would come too late."""
    folder, via = link.assumed() or (None, "")
    if folder != ws.root:
        return
    root = ws.root.as_posix()
    name = {
        "cli": f'--ws "{root}"',
        "mcp": f'cad_session(workspace="{root}")',
        "server": f'start the server with --ws "{root}"',
        "jsonl": f'a session request with "workspace": "{root}"',
    }.get(via, f'cad.session(workspace="{root}")')
    raise CadError(
        "E_WS_NOT_NAMED",
        f"{action} deletes for good, and nobody named the folder. It would be {root}",
        f"when this is the folder to clean up, name it and repeat the call: {name}",
    )


def _start(start: Path | None = None) -> tuple[Path | None, str]:
    base = start if start is not None else link.start_dir()
    if base is not None:
        base = Path(os.path.abspath(base))
        project = _ancestor(base)
        if project is not None and not _unsuitable(project):
            return project, "project"
        if not _unsuitable(base, implicit=True):
            return base, "start"
    return None, "default"


def start_pin() -> Path | None:
    env = os.environ.get("CADFORAI_WORKSPACE", "").strip()
    return Workspace.find(explicit=Path(env)).root if env else _start()[0]


def _available(folder: Path | None) -> bool:
    try:
        return folder is not None and folder.is_dir() and not _unsuitable(folder, implicit=True)
    except (OSError, ValueError):
        return False


def discover(start: Path | None = None, *, following: bool = False) -> Discovery:
    """Resolve once per call. A startup pin always beats an implicit request to follow the viewer."""
    from cad_for_ai.core.paths import data_dir, state_dir

    env = os.environ.get("CADFORAI_WORKSPACE", "").strip()
    if env:
        result = Discovery(Workspace.find(explicit=Path(env)), "pinned", "environment")
        _LAST.set(result)
        return result
    if not following:
        pin, source = _start(start)
        if pin is not None:
            result = Discovery(_instance(pin, False), "pinned", source)
            if source == "start":
                _history(state_dir()).started.add(result.workspace.root)
            _LAST.set(result)
            return result
    history = _history(state_dir())
    active = link.viewer_active()
    recent = history.last
    if active and _available(active.workspace):
        result = Discovery(_instance(active.workspace, False), "follow", "active")
        history.reopened = None
    elif recent is not None and _available(recent):
        result = Discovery(_instance(recent, False), "sticky", "process")
    elif recent is not None and link.session_running() and link.viewers():
        raise CadError(
            "E_WS_GONE",
            f"the folder {recent.as_posix()} was moved or deleted",
            "ask the user to open the project again in the CAD_For_AI viewer",
        )
    elif (last := link.last_ai()) is not None and _available(last):
        result = Discovery(_instance(last, False), "sticky", "last_ai")
        history.reopened = last
    else:
        result = Discovery(_instance(data_dir() / "workspace", True), "default", "default")
    if result.mode in ("follow", "sticky"):
        history.followed.add(result.workspace.root)
        history.last = result.workspace.root
    _LAST.set(result)
    return result


# ---------------------------------------------------------------------------------------------------------------
# model handles


@dataclass(frozen=True)
class ModelHandle:
    """A resolved model reference: workspace name and version, or an unsaved file; never loads geometry."""

    name: str | None
    version: int | None
    hash: str
    kind: Kind
    path: Path

    def __str__(self) -> str:
        """The display form: "bracket@v3", or "file:parts/x.step" for unsaved files."""
        if self.name is not None:
            return f"{self.name}@v{self.version}" if self.version is not None else f"{self.name}@{self.hash[:8]}"
        if self.path != Path() and self.path.suffix != "":
            ws = current()
            shown = ws.rel(self.path) if ws is not None else self.path.as_posix()
            return f"file:{shown}"
        return f"model:{self.hash[:12]}"


# ---------------------------------------------------------------------------------------------------------------
# the workspace


@dataclass
class _ModelBatch:
    """Private to the writer holding workspace.lock. Existing history rows stay immutable."""

    names: dict[str, list[dict[str, Any]]]
    changes: list[tuple[str, list[dict[str, Any]], tuple[int, int] | None, Any]] = field(default_factory=list)

    def add(self, name: str, entry: dict[str, Any], *, race: tuple[int, int] | None = None, ctx: Any = None) -> None:
        # Copy only the affected list. Two roles can resolve to the same name and
        # each notification must describe the version that role actually wrote.
        versions = [*self.names.get(name, []), entry]
        self.names[name] = versions
        self.changes.append((name, versions, race, ctx))


class Workspace:
    """One workspace root and its .cadforai/ runtime state (layout in section 4.11)."""

    root: Path

    def __init__(self, root: str | os.PathLike[str], *, is_default: bool = False) -> None:
        self.root = Path(os.path.abspath(os.path.expanduser(os.fspath(root))))
        self.is_default = bool(is_default)  # the per-user default replaced an unsuitable directory
        self.state = self.root / STATE_DIR
        self._root_id = _directory_id(self.root)
        self._state_id = _directory_id(self.state)
        self._startup_checked = False
        self._history_seen = (self.state / "names.json").is_file()
        self._lock = _os_lock(self.state / "workspace.lock")
        self._event_tail: tuple[int, int, int] | None = None
        self._memo_guard = threading.RLock()
        self._names_memo: tuple[Any, dict[str, list[dict[str, Any]]]] | None = None
        self._model_batch: _ModelBatch | None = None
        self._models: OrderedDict[str, Model] = OrderedDict()
        # every loaded model that somebody still holds: read again it would be a second object without a past
        self._in_use: WeakValueDictionary[str, Model] = WeakValueDictionary()

    def __repr__(self) -> str:
        return f"Workspace({self.root.as_posix()!r}{', default' if self.is_default else ''})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Workspace) and os.path.normcase(str(self.root)) == os.path.normcase(str(other.root))

    def __hash__(self) -> int:
        return hash(self._folder_key)

    @property
    def _folder_key(self) -> str:
        return os.path.normcase(str(self.root))

    @property
    def private(self) -> dict[str, str] | None:
        """The names that only the running check sees (name -> content hash). None: a save makes a new version."""
        return _PRIVATE.get().get(self._folder_key)

    @classmethod
    def find(cls, start: Path | None = None, explicit: Path | None = None) -> Workspace:
        """Discover the workspace by the rules above (explicit = --ws or a session's workspace). Without arguments
        inside a running call, the call's workspace."""
        if explicit is None:
            running = _CURRENT.get()
            if start is None and running is not None:
                return running
            return discover(start).workspace
        root = Path(os.path.abspath(os.path.expanduser(os.fspath(explicit))))
        if _unsuitable(root):
            from cad_for_ai.core import paths

            return _instance(paths.data_dir() / "workspace", True)
        return _instance(root, False)

    # -- paths ---------------------------------------------------------------------------------------------------
    def rel(self, path: str | os.PathLike[str]) -> str:
        """`path` relative to the root with forward slashes; absolute (forward slashes) when outside the root."""
        p = os.path.abspath(os.fspath(path))
        r = os.path.abspath(self.root)
        try:
            inside = os.path.commonpath([os.path.normcase(p), os.path.normcase(r)]) == os.path.normcase(r)
        except ValueError:
            inside = False
        if inside:
            rel = os.path.relpath(p, r)
            return "." if rel == "." else rel.replace("\\", "/")
        return p.replace("\\", "/")

    def object_stem(self, hash: str) -> Path:
        """objects/<hh>/<hash>: the stem of a content-addressed model (<stem>.<ext> + <stem>.meta.json)."""
        if not _HASH_RE.match(hash):
            raise CadError("E_MODEL_LOAD", f"not a version hash: {hash!r}", "use a full 64-hex version hash")
        return self.state / "objects" / hash[:2] / hash

    def has_object(self, hash: str) -> bool:
        """True when the object `hash` is stored (its meta record and a geometry file exist)."""
        stem = self.object_stem(hash)
        meta = stem.with_name(stem.name + ".meta.json")
        if not meta.is_file():
            return False
        return any(p.name != meta.name for p in stem.parent.glob(stem.name + ".*") if not p.name.endswith(".tmp"))

    def result_path(self, rid: str) -> Path:
        """results/<fs id>.json of result `rid`."""
        return self.state / "results" / f"{_fs(rid)}.json"

    def out_path(self, rid: str, stem: str, ext: str) -> Path:
        """out/<fs id>-<stem>.<ext>: a produced file of result `rid` (the directory is created)."""
        clean = _STEM_CLEAN.sub("_", str(stem).lower()).strip("_") or "out"
        e = str(ext).lower().lstrip(".")
        if not _EXT_RE.match(e):
            raise CadError("E_PARAM_TYPE", f"file extension {ext!r} must be 1-16 of [a-z0-9]", "pass e.g. 'json'")
        path = self.state / "out" / f"{_fs(rid)}-{clean[:48]}.{e}"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def log_path(self, rid: str) -> Path:
        """logs/<fs id>.txt of a result or job id."""
        return self.state / "logs" / f"{_fs(rid)}.txt"

    def run_dir(self, rid: str) -> Path:
        """runs/<fs id>/ of a pipeline run."""
        return self.state / "runs" / _fs(rid)

    def job_dir(self, jid: str) -> Path:
        """jobs/<fs id>/ of a job (spec.json, status.json, result.json)."""
        return self.state / "jobs" / _fs(jid)

    # -- creation and locking ----------------------------------------------------------------------------------
    def _check_location(self) -> None:
        """A disconnected project must not be silently recreated as an empty workspace at the old path."""
        if self._state_id is not None:
            moved = _directory_id(self.state) != self._state_id
        else:
            moved = self._root_id is not None and _directory_id(self.root) != self._root_id
        if moved:
            raise CadError(
                "E_WS_GONE",
                f"The project folder at {self.root.as_posix()} disappeared or was replaced",
                "Reconnect the project drive or reopen the project at its new location.",
            )

    def _metadata_stages(self) -> Iterator[Path]:
        """Only files written under workspace.lock. Other .tmp files may be live or belong to the user."""
        for directory, names in (
            (self.state, r"(?:names|workspace|baselines)"),
            (self.state / "index", r"imports"),
            (self.state / "viewer", r"(?:notes|selection|views|focus)"),
        ):
            if directory.is_symlink() or (hasattr(directory, "is_junction") and directory.is_junction()):
                continue
            for path in directory.glob(".*.json.cfa-*.tmp"):
                if re.fullmatch(rf"\.{names}\.json\.cfa-[a-f0-9]{{16}}\.tmp", path.name):
                    yield path

    def ensure(self) -> Path:
        """Create local state, including a Git exclusion for generated results and inline inputs."""
        self._check_location()
        meta = self.state / "workspace.json"
        ignore = self.state / ".gitignore"
        if meta.is_file() and ignore.is_file() and (self._startup_checked or not any(self._metadata_stages())):
            if self._state_id is None:
                self._state_id = _directory_id(self.state)
            self._startup_checked = True
            return self.state
        with self.lock():
            if not self._startup_checked:
                # The OS releases workspace.lock when a process dies, including during an import or save.
                for path in self._metadata_stages():
                    with contextlib.suppress(OSError):
                        if stat.S_ISREG(path.lstat().st_mode):
                            path.unlink()
                self._startup_checked = True
            if not ignore.exists():
                # Upgrade old workspaces without replacing their own rules, even across a concurrent init.
                with contextlib.suppress(FileExistsError), ignore.open("xb") as stream:
                    stream.write(b"*\n")
            if not meta.is_file():
                from cad_for_ai.core.registry import _package_version

                atomic_write(meta, _dumps({"cadforai": FORMAT, "created_with": _package_version(), "run_counter": 0}))
        return self.state

    def init(self) -> dict[str, Any]:
        """`cadforai ws init`: create .cadforai/ and workspace.json (idempotent); returns info()."""
        self.ensure()
        return self.info()

    def append_event(self, ev: Mapping[str, Any]) -> None:
        """Best-effort notification. A dropped line flags the next successful append for a full resync."""
        lost = 0
        try:
            self.ensure()
            record = dict(ev)
            record.setdefault("t", round(time.time(), 3))
            if "by" not in record:
                record["by"] = link.actor()
            lock = _os_lock(self.state / "events.lock")
            with _LOCKS_GUARD:
                lost = _EVENT_LOSS.pop(self.state, 0)
            if lost:
                record["lost"] = lost
            line = _event_line(record)
            path = self.state / "events.jsonl"
            with _locked_event_log(lock, path, self._event_tail) as (info, newline):
                # Leaf lock. Do not acquire other locks, invoke user code or retry rotation here.
                if info and info.st_size > _EVENT_ROTATE:
                    with contextlib.suppress(OSError):
                        os.replace(path, self.state / "events.1.jsonl")
                        info = None
                if info and newline is False:
                    line = b"\n" + line
                check = bool(
                    info
                    and info.st_size
                    and newline is None
                    and self._event_tail != (info.st_size, info.st_mtime_ns, info.st_ino)
                )
                with path.open("a+b" if check else "ab", buffering=0) as stream:
                    if check and stream.seek(0, os.SEEK_END):
                        stream.seek(-1, os.SEEK_END)
                        if stream.read(1) != b"\n":
                            line = b"\n" + line
                    if stream.write(line) != len(line):
                        raise OSError("short event log write")
                self._event_tail = _stat_key(path)
        except Exception as exc:  # noqa: BLE001 - event hooks must not fail the operation
            with _LOCKS_GUARD:
                _EVENT_LOSS[self.state] = _EVENT_LOSS.get(self.state, 0) + lost + 1
            link.report_once("workspace change notification", exc)

    def _model_event(self, name: str, entries: list[dict[str, Any]], *, race: bool = False) -> None:
        """The names file has committed, including a version renewed from the cache."""
        current = entries[-1]
        parent = current.get("parent")
        parent_v = next((e["v"] for e in reversed(entries[:-1]) if e["hash"] == parent), None) if parent else None
        self.append_event(
            {
                "ev": "model",
                "name": name,
                "v": current["v"],
                "hash": current["hash"],
                "kind": current["kind"],
                "op": current.get("op"),
                "parent_v": parent_v,
                "race": race,
                "result": current.get("result"),
            }
        )

    @contextlib.contextmanager
    def lock(self, timeout_s: float = LOCK_TIMEOUT_S) -> Iterator[None]:
        """Hold workspace.lock (reentrant within this process)."""
        self._check_location()
        self._lock.acquire(timeout_s)
        try:
            if self._state_id is None:
                self._state_id = _directory_id(self.state)
            self._check_location()
            yield
        finally:
            self._lock.release()

    def next_run_counter(self) -> int:
        """Increment and return workspace.json's run_counter (fresh ids of uncached runs, 4.12)."""
        self.ensure()
        meta = self.state / "workspace.json"
        with self.lock():
            data = read_json(meta, {}) or {}
            counter = int(data.get("run_counter", 0)) + 1
            data["run_counter"] = counter
            data.setdefault("cadforai", FORMAT)
            atomic_write(meta, _dumps(data))
        return counter

    # -- names.json ----------------------------------------------------------------------------------------------
    def _names(self) -> dict[str, list[dict[str, Any]]]:
        path = self.state / "names.json"
        with self._memo_guard:
            key = _stat_key(path)
            if key is None and self._history_seen:
                self._check_location()
                raise CadError(
                    "E_MODEL_LOAD", "Model history disappeared from .cadforai/names.json", "Restore it from a backup."
                )
            if key is not None:
                self._history_seen = True
            memo = self._names_memo
            if memo is not None and memo[0] == key:
                return memo[1]
            try:
                data = read_record(path) if key is not None else {}
                _validate_names(data)
            except (ValueError, TypeError, RecursionError) as exc:
                raise CadError(
                    "E_MODEL_LOAD", "Invalid model history in .cadforai/names.json", "Restore it from a backup."
                ) from exc
            self._names_memo = (key, data)
            return data

    def _name_snapshot(self) -> tuple[dict[str, list[dict[str, Any]]], tuple[int, int, int] | None]:
        """The read-only histories and matching file identity. Caller holds workspace.lock."""
        with self._memo_guard:
            names = self._names()
            assert self._names_memo is not None
            return names, self._names_memo[0]

    def _edit_names(self) -> tuple[dict[str, list[dict[str, Any]]], tuple[int, int, int] | None]:
        """A writable copy for operations that change existing history entries."""
        names, key = self._name_snapshot()
        return copy.deepcopy(names), key

    def _commit_names(self, names: dict[str, list[dict[str, Any]]], expected: tuple[int, int, int] | None) -> None:
        path = self.state / "names.json"

        def verify() -> None:
            # A sync client can replace the file without observing our advisory workspace lock.
            self._check_location()
            if _stat_key(path) != expected:
                raise CadError(
                    "E_MODEL_LOAD",
                    "Model history changed outside the workspace while saving",
                    "Wait for syncing to finish, check the project history and retry the save.",
                )

        atomic_write(path, _dumps(names, pretty=True), before_replace=verify)
        with self._memo_guard:
            self._history_seen = True
            self._names_memo = None

    def names(self, *, include_trashed: bool = False) -> dict[str, list[dict[str, Any]]]:
        """A copy of the active name histories. Include Trash for recovery and storage management."""
        self._listed()
        names = self._names()
        if not include_trashed:
            names = {name: entries for name, entries in names.items() if not _trashed(entries)}
        return copy.deepcopy(names)

    def _listed(self) -> None:
        """An op that lists the names depends on every later save (4.12)."""
        from cad_for_ai.core import reads

        if reads.recorder() is not None:
            from cad_for_ai.core.cache import file_digest

            path = self.state / "names.json"
            digest = file_digest(path) if path.is_file() else reads.ABSENT
            self._record(f"file:{STATE_DIR}/names.json", digest)

    def trashed_names(self) -> set[str]:
        """Names reserved by recoverable histories."""
        return {name for name, entries in self._names().items() if _trashed(entries)}

    @contextlib.contextmanager
    def _model_writes(self) -> Iterator[_ModelBatch]:
        """Publish the complete output set once, then notify readers in save order."""
        with self.lock():
            # A save or renewal inside saving_names joins the outer writer. The
            # lock is reentrant. Readers of _names() never consult this draft.
            if self._model_batch is not None:
                yield self._model_batch
                return
            names, prior_key = self._name_snapshot()
            batch = _ModelBatch(dict(names))
            self._model_batch = batch
            try:
                yield batch
            finally:
                self._model_batch = None
            if not batch.changes:
                return
            self._commit_names(batch.names, prior_key)
            for name, entries, race, ctx in batch.changes:
                self._model_event(name, entries, race=race is not None)
                _warn_race(ctx, name, entries[-1]["v"], race)

    @contextlib.contextmanager
    def saving_names(self, targets: list[str]) -> Iterator[None]:
        """Preflight all roles and publish their versions in one atomic history replacement.

        Immutable object files can be written earlier. If a later save fails,
        those unreferenced objects remain eligible for normal garbage collection.
        """
        if len(targets) < 2 or self.private is not None:
            yield
            return
        with self._model_writes() as batch:
            for name in targets:
                _check_not_trashed(name, batch.names.get(name, []))
            yield

    def set_trashed(self, name: str, *, v: int, expected: str, trashed: bool) -> bool:
        """Change only the visibility of the exact reviewed history. False indicates a stale request.

        The marker shares the atomic names.json commit with the complete version history. Neither trashing
        nor restoring a name renumbers versions, removes files, or changes pinned references.
        """
        _check_name(name)
        with self.lock():
            names, prior_key = self._edit_names()
            entries = names.get(name)
            if not entries or _trashed(entries) == trashed:
                return False
            latest = entries[-1]
            if latest["v"] != v or latest["hash"] != expected:
                return False
            if trashed:
                latest["trashed"] = True
            else:
                latest.pop("trashed")
            self._commit_names(names, prior_key)
            self.append_event({"ev": "trash", "name": name, "v": v, "trashed": trashed})
        return True

    def named_object_hashes(self) -> set[str]:
        """All named objects, including archived versions and their component dependencies."""
        versions = [entry for entries in self._names().values() for entry in entries]
        assemblies = {str(entry["hash"]) for entry in versions if entry.get("kind") == "asm"}
        return {str(entry["hash"]) for entry in versions} | self._closure(assemblies)

    def models(self, name: str | None = None, kind: str | None = None) -> list[dict[str, Any]]:
        """Rows {name, v, kind, hash, op, time} of every stored version (ws.models), optionally of one name or
        kind, sorted by name and version."""
        self._listed()
        rows = []
        for n, entries in sorted(self._names().items()):
            if _trashed(entries):
                continue
            if name is not None and n != name:
                continue
            for e in entries:
                if kind is not None and e.get("kind") != kind:
                    continue
                rows.append(
                    {
                        "name": n,
                        "v": e.get("v"),
                        "kind": e.get("kind"),
                        "hash": e.get("hash"),
                        "op": e.get("op"),
                        "time": e.get("time"),
                    }
                )
        return rows

    def was_called(self, name: str, intent: Intent, models: Iterable[str]) -> bool:
        """Whether the part with this requirement has had `name` at some time. The way back begins at `models`
        ("lid@v2", or the hash of a model that was passed in memory) and follows the requirement: a version has it from
        what its call was given, the tool of a cut as well. From the model that it was stored for, the way goes on along
        the main input of each call, which is the part itself. The name of a version that ws.gc has removed counts as
        well. Two equal plates are two parts: a hash that several names share says nothing. The parts of an assembly are
        no versions of it."""
        versions = {f"{n}@v{e['v']}": e for n, entries in self._names().items() for e in entries}
        holders: dict[str, list[str]] = {}
        for ref, entry in versions.items():
            holders.setdefault(entry["hash"], []).append(ref)

        def read(path: Path) -> Mapping[str, Any]:
            with contextlib.suppress(OSError, ValueError):
                data = read_json(path)
                return data if isinstance(data, Mapping) else {}
            return {}

        def has(ref: str) -> bool:
            digest = versions[ref]["hash"] if ref in versions else ref
            if not _HASH_RE.match(digest):
                return False  # a version that is not there any more
            stem = self.object_stem(digest)
            stored = read(stem.with_name(stem.name + ".meta.json")).get("intents") or ()
            return any(i.get("kind") == intent.kind and tuple(i.get("targets") or ()) == intent.targets for i in stored)

        todo, done = [(ref, True) for ref in models], set()  # True: this model has the requirement
        while todo:
            ref, holds = todo.pop()
            if ref in done:
                continue
            done.add(ref)
            if ref.partition("@")[0] == name:
                return True
            if ref not in versions:
                same = holders.get(ref, [])
                if holds or len({r.partition("@")[0] for r in same}) == 1:
                    todo += [(r, holds) for r in same]
                continue
            entry = versions[ref]
            inputs = read(self.result_path(entry["result"])).get("inputs") if entry.get("result") else None
            if isinstance(inputs, Mapping):
                given = {key: _GIVEN_MODEL_RE.findall(json.dumps(value)) for key, value in inputs.items()}
                main = given.get(_main_input(str(entry.get("op"))), [])
            else:  # a script has saved it, or the record is gone
                given, main = {}, [entry.get("parent") or entry["hash"]]
            others = [] if entry.get("kind") == "asm" else [r for refs in given.values() for r in refs]
            before = [(r, True) for r in (*main, *others) if has(r)] if holds else []
            todo += before or [(r, False) for r in main]
        return False

    # -- resolve and load ------------------------------------------------------------------------------------------
    def resolve(self, ref: str) -> ModelHandle:
        """Resolve a model ref without loading geometry; files are imported once and cached by digest. Names give
        their version (latest by default); files their path and sha256 digest; r:ID[.models.<role>] the result's
        model; fixtures a handle hashed from their canonical ref."""
        from cad_for_ai.core.refs import parse_model_ref

        parsed = parse_model_ref(ref)
        if parsed.kind == "name":
            return self._read_name(parsed.value, parsed.version)
        if parsed.kind == "file":
            path = self.file_path(parsed.value)
            if not path.is_file():
                raise CadError(
                    "E_REF_NOT_FOUND",
                    f"no file {parsed.value}",
                    "check the path (a relative path is looked up in the project folder, then in the current directory)",
                )
            from cad_for_ai.core.cache import file_digest

            return ModelHandle(None, None, file_digest(path), _file_kind(path), path)
        if parsed.kind == "result":
            return self.resolve(self._result_model_ref(parsed.value, parsed.path))
        if parsed.kind == "fixture":
            canonical = fixture_ref(parsed.value, parsed.params or {})
            digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            return ModelHandle(None, None, digest, _fixture_kind(parsed.value, parsed.params or {}), Path())
        raise CadError(
            "E_REF_SYNTAX",
            f"{ref!r} is a pipeline step ref; $<step> refs resolve inside design.run only",
            "pass a model name, file, fixture or r:ID ref",
        )

    def _result_model_ref(self, hex_id: str, path: str | None) -> str:
        rid = f"r:{hex_id}"
        full = self.result(rid)
        role = "out"
        if path:
            parts = path.split(".")
            if parts[0] != "models" or len(parts) != 2:
                raise CadError(
                    "E_REF_SYNTAX",
                    f"r:{hex_id}.{path} is not a model: model refs of results are r:ID or r:ID.models.<role>",
                    "use r:ID.models.<role>",
                )
            role = parts[1]
        models = dict(full.get("models") or {})
        ref = models.get(role)
        if not isinstance(ref, str):
            raise CadError(
                "E_REF_NOT_FOUND",
                f"{rid} produced no model with role {role!r}",
                "use one of the roles in allowed",
                allowed=sorted(models),
            )
        return ref

    def _read_name(self, name: str, version: str | None) -> ModelHandle:
        """_resolve_name, recorded as a dependency of the running op (4.12): the content the name stands for now,
        ABSENT when there is none. A ref by its whole content hash (assembly parts) can never mean anything else."""
        if version is not None and _HASH_RE.match(version):
            return self._resolve_name(name, version)
        from cad_for_ai.core import reads

        key = f"model:{name}" if version in (None, "latest") else f"model:{name}@{version}"
        try:
            handle = self._resolve_name(name, version)
        except CadError as err:
            self._record(key, reads.ABSENT if err.code == "E_REF_NOT_FOUND" else reads.UNSURE)
            raise
        self._record(key, handle.hash)
        return handle

    def _record(self, key: str, digest: str) -> None:
        """Record what an op read in this workspace. The answer of an op that belongs to another one is not reused."""
        from cad_for_ai.core import reads

        reads.record(key, reads.UNSURE if reads.elsewhere(reads.recorder(), self.root) else digest)

    def _resolve_name(self, name: str, version: str | None) -> ModelHandle:
        if version in (None, "latest"):
            mine = next((made for made in _COPIES.get() if (self._folder_key, name) in made), None)
            version = mine[self._folder_key, name] if mine is not None else (self.private or {}).get(name, version)
        entries = self._names().get(name) or []
        if not entries and version is not None and _HEX_PREFIX_RE.match(version):
            found = self._object_by_prefix(version)  # name@<hash> of an object no version lists (assembly parts)
            if found is not None:
                return ModelHandle(name, None, found[0], found[1], self.object_stem(found[0]))
        if not entries:
            known = sorted(n for n, history in self._names().items() if not _trashed(history))
            close = difflib.get_close_matches(name, known, n=3, cutoff=0.6)
            raise CadError(
                "E_REF_NOT_FOUND",
                f"no model named {name!r} in the workspace",
                f"did you mean {close[0]}?" if close else "save a model first, or list names with cadforai ws models",
                did_you_mean=close,
            )
        if version is None or version == "latest":
            if _trashed(entries):
                raise CadError(
                    "E_REF_NOT_FOUND",
                    f"Model {name!r} is in Trash.",
                    "Restore the model in the viewer or use a pinned version.",
                )
            entry = entries[-1]
        elif version.startswith("v"):
            wanted = int(version[1:])
            matches = [e for e in entries if e.get("v") == wanted]
            if not matches:
                versions = [f"v{e.get('v')}" for e in entries]
                removed = 1 <= wanted < int(entries[0].get("v", 1))  # numbering starts at v1 and never repeats
                raise CadError(
                    "E_REF_NOT_FOUND",
                    f"{name}@{version} does not exist" + (" (removed by ws.gc)" if removed else ""),
                    f"use one of {name}@{versions[0]}..{name}@{versions[-1]}",
                    allowed=versions[-12:],
                )
            entry = matches[-1]
        else:
            matches = [e for e in entries if str(e.get("hash", "")).startswith(version)]
            hashes = sorted({str(e["hash"]) for e in matches})
            if len(hashes) > 1:
                raise CadError(
                    "E_REF_AMBIGUOUS",
                    f"{name}@{version} matches {len(hashes)} versions",
                    "give more hash digits or use name@vN",
                    candidates=[{"ref": f"{name}@v{e['v']}", "hash": e["hash"][:16]} for e in matches[:5]],
                )
            if not matches:
                found = self._object_by_prefix(version)
                if found is None:
                    raise CadError(
                        "E_REF_NOT_FOUND",
                        f"no version of {name} has a hash starting {version}",
                        "use name@vN or a hash listed by cadforai ws models",
                    )
                h, kind = found
                return ModelHandle(name, None, h, kind, self.object_stem(h))
            entry = matches[-1]
        h = str(entry["hash"])
        return ModelHandle(name, int(entry["v"]), h, str(entry.get("kind", "")), self.object_stem(h))

    def _object_by_prefix(self, prefix: str) -> tuple[str, str] | None:
        if not _HEX_PREFIX_RE.match(prefix):
            return None
        folder = self.state / "objects" / prefix[:2]
        hits = sorted({p.name[:64] for p in folder.glob(prefix + "*.meta.json")}) if folder.is_dir() else []
        if len(hits) != 1:
            return None
        record = read_json(self.object_stem(hits[0]).with_name(hits[0] + ".meta.json"), {}) or {}
        return hits[0], str(record.get("kind", ""))

    def file_path(self, value: str) -> Path:
        """The path of a file ref. A relative name means the file of the project, where io.write puts it; only a name
        the project does not have is read from the current directory. A path that leads out of the project folder
        (../part.stl) is no file of the project: it starts at the current directory. Inside `confined()` the path_in
        rules decide which files count (E_PATH_OUTSIDE when they leave none). Asked by an op, the file becomes a
        dependency of the call (4.12)."""
        from cad_for_ai.core import reads

        found = self._files_named(value)[0]
        if reads.recorder() is not None:
            self._record(f"path:{value}", self._state_of(found))
        return found

    def file_state(self, value: str) -> str:
        """What a file text stands for now (the dependency "path:<text>"): the file it leads to and its sha256,
        ABSENT when there is none."""
        return self._state_of(self.file_path(value))

    def _state_of(self, path: Path) -> str:
        from cad_for_ai.core.cache import file_digest
        from cad_for_ai.core.reads import ABSENT, UNSURE

        if path.is_file():
            return f"{self.rel(path)}:{file_digest(path)}"
        return UNSURE if path.exists() else ABSENT  # a folder can change without a sign

    def file_warning(self, value: str) -> dict[str, str] | None:
        """W_FILE_SHADOWED when a relative name means two files, one seen from the project folder and one seen from the
        current directory: the caller may have meant the one that `file_path` passes over. It depends on the place a
        call is made from, so it never belongs into a stored answer."""
        found = self._files_named(value)
        if len(found) < 2 or link.same_folder(*found):
            return None
        name, read, other = Path(value).as_posix(), *(p.as_posix() for p in found)
        if self._leads_out(name):
            msg = f"read {read}, which is {name} seen from the current directory; seen from the project folder it is "
        else:
            msg = f"read the project's {name}; the current directory has another one, read it by its full path "
        return {"code": "W_FILE_SHADOWED", "msg": msg + other}

    def _leads_out(self, value: str) -> bool:
        """Whether a relative path, seen from the project folder, lies outside of it."""
        return os.path.isabs(self.rel(self.root / value))

    def _files_named(self, value: str) -> list[Path]:
        """The files a file ref can mean, the one to read first (without any: the path that was looked for)."""
        raw = Path(value)
        candidates = [raw if raw.is_absolute() else self.root / raw]
        if not raw.is_absolute():
            with contextlib.suppress(OSError):  # a current directory that was deleted
                candidates.insert(0 if self._leads_out(value) else 1, Path.cwd() / raw)
        # What the running check has written goes first.
        candidates = [check_files.seen(self, c, to_read=True) for c in candidates]
        # A folder of that name hides no file.
        found = [c for c in candidates if c.is_file()] or [c for c in candidates if c.exists()] or candidates[:1]
        if not _CONFINE.get():
            return [Path(os.path.abspath(c)) for c in found]
        from cad_for_ai.core import reads

        allowed, refused = [], None
        for c in found:
            try:
                with reads.recording(None):  # no part of the answer when another one is allowed
                    allowed.append(self.path_in(c))
            except CadError as err:
                refused = refused or err
        if refused is not None and not allowed:
            self._record(f"once:{value} lies outside", reads.UNSURE)
            raise refused
        return allowed

    def load(self, ref: str | ModelHandle, *, ctx: Any = None) -> Model:
        """Load a model by ref or handle (workspace names and hashes, files imported once and cached by digest,
        fixtures, r:ID refs)."""
        if isinstance(ref, str):
            from cad_for_ai.core.refs import parse_model_ref

            parsed = parse_model_ref(ref)
            if parsed.kind == "fixture":
                from cad_for_ai.kernel.fixtures import get_fixture

                model, _ = get_fixture(parsed.value, **dict(parsed.params or {}))
                return model
            handle = self.resolve(ref)
            if parsed.kind == "file" and _CURRENT.get() is None and (note := self.file_warning(parsed.value)):
                _warn(ctx, note["code"], note["msg"])  # inside a call its envelope says it
        else:
            handle = ref
        if handle.name is None and handle.path != Path() and not self._is_object_path(handle.path):
            return self.import_file(handle.path, ctx=ctx)
        if handle.name is None and handle.path == Path():
            raise CadError(
                "E_MODEL_LOAD",
                "a fixture handle has no stored geometry",
                "load the fixture by its ref (fixture:<name>:<k=v>)",
            )
        return self.load_object(handle.hash)

    def _is_object_path(self, path: Path) -> bool:
        objects = os.path.normcase(os.path.abspath(self.state / "objects"))
        try:
            return os.path.commonpath([os.path.normcase(os.path.abspath(path)), objects]) == objects
        except ValueError:
            return False

    def load_object(self, hash: str) -> Model:
        """The stored model with version hash `hash` (memoised; models are immutable). Assemblies are bound to this
        workspace (AsmModel.bind_workspace), so their parts load from here."""
        with self._memo_guard:
            found = self._models.get(hash)
            if found is None and (found := self._in_use.get(hash)) is not None:
                self._keep(hash, found)
            if found is not None:
                self._models.move_to_end(hash)
                return self._bound(found)
        if not self.has_object(hash):
            raise CadError(
                "E_MODEL_LOAD",
                f"model object {hash[:12]} is missing from the workspace (removed by ws.gc?)",
                "re-run the op that produced it, or use a kept version (cadforai ws models)",
            )
        from cad_for_ai.kernel.model import load_model

        model = self._bound(load_model(self.object_stem(hash)))
        with self._memo_guard:
            self._keep(hash, model)
        return model

    def _keep(self, hash: str, model: Model) -> None:
        """Keep a model in memory (under _memo_guard), instead of the one used longest ago when there are many."""
        from cad_for_ai.kernel.trace import trace_of

        trace_of(model).finished = True
        self._in_use[hash] = self._models[hash] = model
        self._models.move_to_end(hash)
        while len(self._models) > _MODELS_KEPT:
            self._models.popitem(last=False)

    def _bound(self, model: Model) -> Model:
        bind = getattr(model, "bind_workspace", None)
        if callable(bind):  # assemblies load their parts from the workspace they were loaded from
            bind(self)
        return model

    def import_file(self, path: str | os.PathLike[str], *, ctx: Any = None) -> Model:
        """Read a model file once: the registered reader for its extension (WP-io), or the core STL reader; the
        result is stored as an object and indexed by the file's path and digest (index/imports.json), so later loads
        skip the import and replay its warnings.

        The reader gets the call's Ctx, or (loads outside a call: cad.load, Envelope.model, assembly parts) a Ctx
        with this workspace's settings; the index key holds the unitless_files setting that reader sees. What the
        reader recorded as dependencies (ctx.deps: sidecars, textures, includes, files it found missing, the program
        that rendered the file) is kept with the index entry: an entry whose dependency changed is read again, and a
        reuse adds them to the calling Ctx's dependencies, so the call's cache entry follows them too (core issue
        fix-io/C1)."""
        from cad_for_ai.core.cache import dep_digest, file_digest
        from cad_for_ai.core.reads import note, recorder

        p = Path(path)
        caller = getattr(ctx, "deps", None)  # a load without a Ctx still belongs to the running op
        caller = caller if isinstance(caller, dict) else recorder()
        digest = file_digest(p)
        spec = _reader_for(p)
        fmt = spec.fmt if spec is not None else ("stl-core" if p.suffix.lower() == ".stl" else None)
        if fmt is None:
            raise CadError(
                "E_MODEL_LOAD",
                f"no reader is registered for {p.suffix or 'files without an extension'} ({p.name})",
                "convert the file to a format with a reader (cadforai ops io lists the readers), or to STL",
            )
        reader_ctx = ctx if ctx is not None or spec is None else _reader_ctx(self)
        units = _unit_of(getattr(reader_ctx, "settings", None)) if reader_ctx is not None else _unitless(self)
        code = _module_digest(spec.module) if spec is not None else _module_digest("cad_for_ai.kernel.stl")
        key = hashlib.sha256(f"{self.rel(p)}|{digest}|{fmt}|{code}|{units}".encode()).hexdigest()
        index = self.index("imports")
        rec = index.get(key)
        if isinstance(rec, Mapping) and isinstance(rec.get("hash"), str) and self.has_object(rec["hash"]):
            deps = rec.get("deps") if isinstance(rec.get("deps"), Mapping) else {}
            if all(dep_digest(str(k), self) == v for k, v in deps.items()):
                for w in rec.get("warn") or ():
                    _warn(ctx, str(w.get("code", "")), str(w.get("msg", "")))
                if caller is not None:
                    for k, v in deps.items():
                        note(caller, str(k), str(v))
                return self.load_object(rec["hash"])
        from cad_for_ai.kernel import guards

        direct: list[dict[str, Any]] = []  # warnings the reader already gave to `ctx`
        read_deps: dict[str, str] = {}  # dependencies the reader recorded
        with guards.collect_warnings() as sink:
            if spec is not None:
                before = len(getattr(reader_ctx, "warnings", []))
                known = dict(getattr(reader_ctx, "deps", None) or {})
                model = spec.func(p, units=None, ctx=reader_ctx)
                given = list(getattr(reader_ctx, "warnings", [])[before:])
                after = getattr(reader_ctx, "deps", None) or {}
                read_deps = {
                    str(k): str(v)
                    for k, v in after.items()
                    if str(k).startswith(("file:", "tool:")) and (k not in known or known[k] != v)
                }
                if caller is not None:
                    for k, v in read_deps.items():
                        note(caller, k, v)
                if ctx is not None:
                    direct = given
                else:
                    sink.extend(given)
            else:
                model = _read_stl_core(p, units, sink)
        # A sync client may have swapped the file between computing the cache key and opening the reader.
        # The digest cache makes this a stat call for an unchanged input.
        if file_digest(p) != digest:
            raise CadError(
                "E_MODEL_LOAD",
                f"{p.name} changed during import",
                "Wait for the file to finish syncing and import it again.",
            )
        h = self.store_object(model)
        index.put(
            key,
            {
                "hash": h,
                "kind": model.kind,
                "file": self.rel(p),
                "fmt": fmt,
                "warn": [{"code": w.get("code"), "msg": w.get("msg")} for w in [*direct, *sink]],
                "deps": dict(sorted(read_deps.items())),
            },
        )
        for w in sink:
            _warn(ctx, str(w.get("code", "")), str(w.get("msg", "")))
        return model

    # -- save --------------------------------------------------------------------------------------------------------
    def store_object(self, model: Model) -> str:
        """Store `model` content-addressed (objects/<hh>/<hash>.*) unless present; returns its version hash. An
        assembly's part models attached in memory (AsmModel.with_parts: a fixture's, a script's) are stored too, so
        the saved assembly places its parts in any later call (part_model loads "<name>@<hash>")."""
        attached = getattr(model, "_c", {}).get("models") if getattr(model, "kind", None) == "asm" else None
        for part in dict(attached or {}).values():
            self.store_object(part)
        h = model.version_hash()
        if not self.has_object(h):
            self.ensure()
            model.save(self.object_stem(h))
        with self._memo_guard:
            self._keep(h, model)
        return h

    def save(
        self,
        model: Model,
        name: str,
        *,
        op: str,
        result: str | None,
        parent: str | None = None,
        seen: Collection[str] | None = (),
        ctx: Any = None,
    ) -> ModelHandle:
        """Save a new version of `name`, atomic and locked; `parent` = the version hash the op read. When the name's
        latest version moved meanwhile, the save still succeeds and warns W_VERSION_RACE (trust-critical) with retry
        {"model": "<name>@v<parent's v>"} (the parameter of the op's main input), without a retry when the call named
        the older version itself. `seen`: the hashes of the other models in the result; nothing is missing when the
        latest version is among them. None: do not look. Saving the content of the latest version again returns that
        version, with the same warning as the first time."""
        from cad_for_ai.core.reads import record_saved

        _check_name(name)
        h = self.store_object(model)
        record_saved(name, h, self.root)  # reading it back is no dependency of the running op
        self.forget_copies([name])
        private = self.private
        if private is not None:
            private[name] = h
            return ModelHandle(name, None, h, model.kind, self.object_stem(h))
        with self._model_writes() as batch:
            if not self.has_object(h):  # a concurrent gc removed an old, then unnamed, copy meanwhile
                model.save(self.object_stem(h))
            entries = batch.names.get(name, [])
            _check_not_trashed(name, entries)
            race = _race(entries, h, parent, seen)
            if entries and entries[-1].get("hash") == h:
                e = entries[-1]
                _warn_race(ctx, name, int(e["v"]), race)
                return ModelHandle(name, int(e["v"]), h, model.kind, self.object_stem(h))
            v = int(entries[-1]["v"]) + 1 if entries else 1
            batch.add(
                name,
                {
                    "v": v,
                    "hash": h,
                    "kind": model.kind,
                    "op": op,
                    "parent": parent,
                    "result": result,
                    **({"intermediate": True} if getattr(ctx, "intermediate", False) is True else {}),
                    "time": round(time.time(), 3),
                },
                race=race,
                ctx=ctx,
            )
        return ModelHandle(name, v, h, model.kind, self.object_stem(h))

    def forget_copies(self, names: Iterable[str]) -> None:
        """Something has been saved under these names for good: from now on they stand for that (`copies`)."""
        for made in _COPIES.get():
            for name in names:
                made.pop((self._folder_key, name), None)

    def renew_name(
        self,
        ref: str,
        *,
        result: str | None = None,
        expected_hash: str | None = None,
        parent: str | None = None,
        seen: Collection[str] | None = None,
        ctx: Any = None,
    ) -> str:
        """Make the name of a version ref "name@vN" point at that version's object again, as saving the same model
        would (a cache hit names what a fresh run names, 4.12): when the name's latest version holds another
        object, a new version with vN's object is added (kind, op and parent copied, `result` the hit's id).
        Returns the ref of the version now holding the object (unchanged when the name still points at it); refs of
        another form, unknown names and versions are returned as given. A verified cache binding must still
        match the version in the snapshot used for the write. `parent`, `seen` and `ctx` are those of the call that is
        answered, as in save: W_VERSION_RACE tells what is missing now. Inside a check only the
        check sees the name move."""
        from cad_for_ai.core.reads import record_saved

        private = self.private
        self.forget_copies([str(ref).partition("@")[0]])
        if private is not None:
            name, _, version = str(ref).partition("@")
            if _NAME_RE.fullmatch(name) and version:
                private[name] = self._resolve_name(name, version).hash
                record_saved(name, private[name], self.root)
            return ref
        match = re.fullmatch(r"([a-z][a-z0-9_-]{0,63})@v(\d+)", ref) if isinstance(ref, str) else None
        if match is None:
            return ref
        name, wanted = match.group(1), int(match.group(2))

        def find_version(entries: list[dict[str, Any]]) -> dict[str, Any] | None:
            entry = next((e for e in reversed(entries) if e["v"] == wanted), None)
            if expected_hash is not None and (
                entry is None or entry["hash"] != expected_hash or not self.has_object(expected_hash)
            ):
                raise CadError(
                    "E_MODEL_LOAD",
                    f"Model data changed after checking cached version {ref}",
                    "Check the restored project and its versions before retrying.",
                )
            if entry is not None:
                record_saved(name, str(entry["hash"]), self.root)
            return entry

        if self._model_batch is None:  # single-output cache hits usually need no write lock
            current = self._names().get(name) or []
            _check_not_trashed(name, current)
            version = find_version(current)
            if version is None:
                return ref
            if current[-1]["hash"] == version["hash"]:
                v = int(current[-1]["v"])
                _warn_race(ctx, name, v, _race(current, version["hash"], parent, seen))
                return f"{name}@v{v}"
        with self._model_writes() as batch:
            entries = batch.names.get(name) or []
            _check_not_trashed(name, entries)
            entry = find_version(entries)
            if entry is None or (expected_hash is None and not self.has_object(entry["hash"])):
                return ref
            race = _race(entries, entry["hash"], parent, seen)
            if entries[-1].get("hash") == entry.get("hash"):
                _warn_race(ctx, name, int(entries[-1]["v"]), race)
                return f"{name}@v{int(entries[-1]['v'])}"
            v = int(entries[-1]["v"]) + 1
            batch.add(
                name,
                {
                    "v": v,
                    "hash": entry["hash"],
                    "kind": entry.get("kind", ""),
                    "op": entry.get("op"),
                    "parent": entry.get("parent"),
                    "result": result if result is not None else entry.get("result"),
                    **({"intermediate": True} if entry.get("intermediate") is True else {}),
                    "time": round(time.time(), 3),
                },
                race=race,
                ctx=ctx,
            )
        return f"{name}@v{v}"

    # -- results, runs, baselines, scripts --------------------------------------------------------------------------
    def store_result(self, rid: str, full: Mapping[str, Any], *, model_inputs: Mapping[str, str] | None = None) -> None:
        """Write results/<fs id>.json: the full-precision envelope and the coerced params."""
        self.ensure()
        atomic_write(self.result_path(rid), _dumps(dict(full)))
        # Only the typed model-reference projection from the execution path is safe to log.
        findings = full.get("findings")
        self.append_event(
            {
                "ev": "result",
                "id": rid,
                "op": full.get("op"),
                "ok": full.get("ok"),
                "verdict": full.get("verdict"),
                "inputs": dict(model_inputs or {}),
                "findings": len(findings) if isinstance(findings, list) else 0,
                "call": link.call_id.get(),
            }
        )

    def has_result(self, rid: str) -> bool:
        """True when results/<fs id>.json exists."""
        return self.result_path(rid).is_file()

    def result(self, rid: str) -> Mapping[str, Any]:
        """Read a stored full envelope; unknown id -> E_REF_NOT_FOUND without `param` (the caller names the
        parameter that held the id: execute's since=, ctx.load the op parameter of an r:ID model ref)."""
        path = self.result_path(rid)
        data = read_json(path)
        if not isinstance(data, dict):
            from cad_for_ai.core import reads

            self._record(f"once:no result {rid}", reads.UNSURE)  # the same call can make it again
            raise CadError(
                "E_REF_NOT_FOUND",
                f"no stored result {rid}",
                "pass the id of an earlier result of this workspace",
            )
        return data

    def store_run(self, rid: str, run: Mapping[str, Any]) -> Path:
        """Write runs/<fs id>/run.json (pipeline runs); the "runs" index keeps the last run per pipeline name (a run
        inside a check is not the last one: the user's next run is compared with the user's own)."""
        self.ensure()
        path = atomic_write(self.run_dir(rid) / "run.json", _dumps(dict(run)))
        name = run.get("name") or run.get("pipeline")
        if isinstance(name, str) and name and self.private is None:
            self.index("runs").put(name, rid)
        return path

    def load_run(self, rid: str) -> Mapping[str, Any]:
        """Read runs/<fs id>/run.json; unknown -> E_REF_NOT_FOUND."""
        data = read_json(self.run_dir(rid) / "run.json")
        if not isinstance(data, dict):
            raise CadError("E_REF_NOT_FOUND", f"no stored run {rid}", "pass the id of a pipeline run (design.run)")
        return data

    def last_run(self, name: str) -> str | None:
        """The id of the last stored run of pipeline `name` (baseline: last), or None."""
        rid = self.index("runs").get(name)
        return rid if isinstance(rid, str) and (self.run_dir(rid) / "run.json").is_file() else None

    def baselines(self) -> dict[str, str]:
        """baselines.json: baseline name -> run id."""
        data = read_json(self.state / "baselines.json", {}) or {}
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}

    def baseline(self, name: str) -> str:
        """The run id of baseline `name`; unknown -> E_REF_NOT_FOUND."""
        found = self.baselines().get(name)
        if found is None:
            known = sorted(self.baselines())
            raise CadError(
                "E_REF_NOT_FOUND",
                f"no baseline named {name!r}",
                "use last, none, r:<run id> or a baseline listed in allowed",
                allowed=known,
                did_you_mean=difflib.get_close_matches(name, known, n=3, cutoff=0.6),
            )
        return found

    def set_baseline(self, name: str, rid: str) -> None:
        """Name a run as a baseline (under workspace.lock)."""
        self.ensure()
        with self.lock():
            data = self.baselines()
            data[str(name)] = str(rid)
            atomic_write(self.state / "baselines.json", _dumps(data, pretty=True))

    def store_script(self, source: str) -> Path:
        """scripts/<sha256>.py: an inline model.script source, content-addressed."""
        data = source.encode("utf-8")
        path = self.state / "scripts" / f"{hashlib.sha256(data).hexdigest()}.py"
        if not path.is_file():
            self.ensure()
            atomic_write(path, data)
        return path

    # -- indexes, cache, confinement --------------------------------------------------------------------------------
    def index(self, name: str) -> IndexStore:
        """The locked JSON key-value store .cadforai/index/<name>.json."""
        return IndexStore(self, name)

    @property
    def cache(self) -> Cache:
        """The result cache of this workspace (.cadforai/cache.sqlite)."""
        from cad_for_ai.core.cache import Cache

        return Cache(self)

    def allow_roots(self) -> list[Path]:
        """settings.allow_roots as absolute paths (relative entries are read from the root)."""
        try:
            from cad_for_ai.core.config import load_settings

            roots = load_settings(self.root).allow_roots
        except NotImplementedError:
            roots = ()
        return [Path(r) if os.path.isabs(r) else self.root / r for r in roots]

    def path_in(self, p: str | os.PathLike[str], *, as_given: bool = False) -> Path:
        """Confine a path: normcase(realpath(p)) must lie under normcase(realpath(root)) or an allow_roots entry
        (os.path.commonpath); else E_PATH_OUTSIDE. Relative paths are read from the root. A file that the running check
        has written lies elsewhere (check_files.seen); `as_given` gives the path in the project all the same."""
        raw = os.fspath(p)
        full = raw if os.path.isabs(raw) else os.path.join(self.root, raw)
        real = os.path.realpath(full)
        target = os.path.normcase(real)
        for base in [self.root, *self.allow_roots()]:
            b = os.path.normcase(os.path.realpath(base))
            try:
                if os.path.commonpath([target, b]) == b:
                    found = Path(real) if as_given else check_files.seen(self, Path(real))
                    if found != Path(real):  # as file_path: the next check can have another file under this name
                        self._record(f"path:{self.rel(real)}", self._state_of(found))
                    return found
            except ValueError:  # another drive
                continue
        from cad_for_ai.core import reads

        self._record(f"once:{raw} lies outside", reads.UNSURE)  # for this caller, and until the settings allow it
        raise CadError(
            "E_PATH_OUTSIDE",
            f"{str(raw).replace(chr(92), '/')} lies outside the workspace",
            "move the file into the workspace, or add its folder to settings.allow_roots in cadforai.json",
        )

    # -- reports and gc --------------------------------------------------------------------------------------------
    def info(self) -> dict[str, Any]:
        """ws.info: root, default, models, versions, results, cache_mb, jobs_running."""
        names = {name: entries for name, entries in self._names().items() if not _trashed(entries)}
        results = self.state / "results"
        jobs_running = 0
        jobs = self.state / "jobs"
        if jobs.is_dir():
            for status in jobs.glob("*/status.json"):
                with contextlib.suppress(OSError, ValueError):
                    if (read_json(status, {}) or {}).get("state") in ("queued", "running"):
                        jobs_running += 1
        return {
            "root": self.root.as_posix(),
            "default": self.is_default,
            "models": len(names),
            "versions": sum(len(v) for v in names.values()),
            "results": sum(1 for _ in results.glob("*.json")) if results.is_dir() else 0,
            "cache_mb": round(_tree_bytes(self.state) / 1e6, 3),
            "jobs_running": jobs_running,
        }

    def gc(self, keep_versions: int = 5, *, grace_s: float = GC_GRACE_S) -> dict[str, float]:
        """Remove unreferenced objects. Roots: the newest keep_versions of active names, all of Trash, every object a kept model
        references (assembly parts by hash), results named by baselines and indexes (their models and run steps).
        Retire old versions from names.json before reclaiming storage. Objects younger than grace_s are kept. The files
        that checks have written go as well, unless one has been used in that time."""
        if not isinstance(keep_versions, int) or keep_versions < 1:
            raise CadError(
                "E_PARAM_RANGE",
                f"keep_versions must be an integer >= 1, not {keep_versions!r}",
                "pass keep_versions >= 1",
                param="keep_versions",
                allowed=[1, None],
            )
        objects_dir = self.state / "objects"
        freed = check_files.clear(self, grace_s)
        if not objects_dir.is_dir():
            return {"objects_removed": 0, "freed_mb": round(freed / 1e6, 6), "versions_removed": 0}
        with self.lock():
            names, prior_key = self._edit_names()
            keep = {
                str(e["hash"])
                for entries in names.values()
                for e in (entries if _trashed(entries) else entries[-keep_versions:])
            }
            keep |= self._indexed_roots(names)
            keep = self._closure(keep)
            now = time.time()
            removed = 0
            candidates = {}
            for meta in objects_dir.glob("*/*.meta.json"):
                h = meta.name[:64]
                if h in keep or not _HASH_RE.match(h):
                    continue
                try:
                    if now - meta.stat().st_mtime < grace_s:
                        continue
                except OSError:
                    continue
                candidates[h] = meta
            dropped = []
            for name in list(names):
                kept = []
                for e in names[name]:
                    h = str(e["hash"])
                    if h in keep or (h not in candidates and self.has_object(h)):
                        kept.append(e)
                    else:
                        dropped.append([name, e["v"]])
                if kept:
                    names[name] = kept
                else:
                    del names[name]
            versions_removed = len(dropped)
            if dropped:
                self._commit_names(names, prior_key)
                self.append_event({"ev": "gc", "dropped": dropped})
            # A failed history write must leave every published version loadable. A crash
            # after this point can leave unreferenced blobs for the next collection.
            for h, meta in candidates.items():
                with contextlib.suppress(OSError):
                    size = meta.stat().st_size
                    meta.unlink()
                    removed += 1
                    freed += size
                    for f in meta.parent.glob(h + ".*"):
                        with contextlib.suppress(OSError):
                            size = f.stat().st_size
                            f.unlink()
                            freed += size
                    with self._memo_guard:
                        self._models.pop(h, None)
                        self._in_use.pop(h, None)
        return {"objects_removed": removed, "freed_mb": round(freed / 1e6, 6), "versions_removed": versions_removed}

    def _indexed_roots(self, names: Mapping[str, list[dict[str, Any]]]) -> set[str]:
        """Objects named by baselines and indexes: object hashes in index values, and the models of results (and
        of runs' steps) whose ids appear in baselines.json or an index."""
        hashes: set[str] = set()
        rids: set[str] = set(self.baselines().values())
        index_dir = self.state / "index"
        texts: list[str] = []
        if index_dir.is_dir():
            for f in index_dir.glob("*.json"):
                with contextlib.suppress(OSError, ValueError):
                    texts.append(read_bytes(f).decode("utf-8"))
        for text in texts:
            hashes |= set(re.findall(r"\b[0-9a-f]{64}\b", text))
            rids |= set(_RID_RE.findall(text))
        refs: set[str] = set()
        for rid in rids:
            with contextlib.suppress(CadError, OSError, ValueError):
                refs |= {str(v) for v in (self.result(rid).get("models") or {}).values()}
            with contextlib.suppress(CadError, OSError, ValueError):
                refs |= set(re.findall(r"[a-z][a-z0-9_-]{0,63}@v[0-9]+", json.dumps(self.load_run(rid))))
        for ref in refs:
            name, _, version = ref.partition("@")
            for e in names.get(name, ()):
                if version in (f"v{e.get('v')}",) or (version and str(e.get("hash", "")).startswith(version)):
                    hashes.add(str(e["hash"]))
        return hashes

    def _closure(self, keep: set[str]) -> set[str]:
        """Add every object a kept model references (assembly parts by hash)."""
        out = set(keep)
        todo = list(keep)
        while todo:
            h = todo.pop()
            if not _HASH_RE.match(h):
                continue
            stem = self.object_stem(h)
            record = read_json(stem.with_name(stem.name + ".meta.json"), {}) or {}
            if record.get("kind") != "asm":
                continue
            body = read_json(stem.with_name(stem.name + ".json"), {}) or {}
            for part in (body.get("parts") or {}).values():
                ph = part.get("hash") if isinstance(part, Mapping) else None
                if isinstance(ph, str) and ph not in out:
                    out.add(ph)
                    todo.append(ph)
        return out


# ---------------------------------------------------------------------------------------------------------------
# indexes


class IndexStore:
    """A small JSON key-value store at .cadforai/index/<name>.json, written atomically under workspace.lock
    (slices: the last slice per model, printer, material and slicer)."""

    def __init__(self, workspace: Workspace, name: str) -> None:
        if not isinstance(name, str) or not _INDEX_RE.match(name):
            raise CadError(
                "E_PARAM_TYPE",
                f"index name {name!r} must match [a-z][a-z0-9_.-]{{0,63}}",
                "use a lowercase index name such as 'slices'",
            )
        self.workspace = workspace
        self.name = name
        self.path = workspace.state / "index" / f"{name}.json"

    def _read(self) -> dict[str, Any]:
        data = read_json(self.path, {})
        return data if isinstance(data, dict) else {}

    def get(self, key: str, default: Any = None) -> Any:
        """The value stored under `key`, else `default`."""
        return self._read().get(key, default)

    def put(self, key: str, value: Any) -> None:
        """Store a JSON-safe value under `key` (read-modify-write under the lock)."""
        try:
            json.dumps(value, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise CadError(
                "E_INTERNAL", f"index {self.name}: value of {key!r} is not JSON ({exc})", "store JSON"
            ) from exc
        self.workspace.ensure()
        with self.workspace.lock():
            data = self._read()
            data[str(key)] = value
            atomic_write(self.path, _dumps(data, pretty=True))

    def delete(self, key: str) -> bool:
        """Remove `key`; True when it existed."""
        if not self.path.is_file():
            return False
        with self.workspace.lock():
            data = self._read()
            if key not in data:
                return False
            del data[key]
            atomic_write(self.path, _dumps(data, pretty=True))
        return True

    def keys(self) -> Iterator[str]:
        """The stored keys."""
        return iter(sorted(self._read()))

    def items(self) -> list[tuple[str, Any]]:
        """(key, value) pairs, sorted by key."""
        return sorted(self._read().items())


# ---------------------------------------------------------------------------------------------------------------
# helpers


def _event_line(record: dict[str, Any]) -> bytes:
    """Bound a complete ASCII JSON line, retaining identifiers before any payload."""

    def encode(data: dict[str, Any]) -> bytes:
        return json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii") + b"\n"

    line = encode(record)
    if len(line) <= _EVENT_LIMIT:
        return line
    reduced: dict[str, Any] = {"cut": True}
    for key in ("t", "ev", "by", "lost", "id", "call", "name", "v", "hash", "result", "job", "op", "kind"):
        if key in record:
            reduced[key] = record[key]
            if len(encode(reduced)) > _EVENT_LIMIT:
                del reduced[key]
    return encode(reduced)


def _fs(id_: str) -> str:
    from cad_for_ai.core.paths import fs_id

    try:
        return fs_id(id_)
    except ValueError:
        raise CadError(
            "E_REF_SYNTAX",
            f"{id_!r} is not a result or job id",
            "pass r:<8-64 hex digits> or j:<8-64 hex digits>",
        ) from None


def _tree_bytes(root: Path) -> int:
    total = 0
    for dirpath, _, files in os.walk(root):
        for f in files:
            with contextlib.suppress(OSError):
                total += os.path.getsize(os.path.join(dirpath, f))
    return total


def _main_input(op: str) -> str:
    """The parameter with the model that an op ("part.boolean@1.0.0") changes; `model` when it is not installed."""
    from cad_for_ai.core.registry import active

    with contextlib.suppress(CadError):
        return active().get(op.partition("@")[0]).main_input
    return "model"


def _race(
    entries: list[dict[str, Any]], made: str, parent: str | None, seen: Collection[str] | None
) -> tuple[int, int] | None:
    """(the version an op has read, the newest one) when the name of its result has moved on and the op has not read
    what is there now: the changes in between are not in what it made (hash `made`). When the newest version holds this
    already, the one before it counts. `entries`: the versions of the name; `parent`, `seen`: see Workspace.save."""
    if parent is None or seen is None or not entries or entries[-1]["hash"] in (parent, *seen):
        return None
    before = entries[:-1] if entries[-1]["hash"] == made else entries
    if not before or before[-1]["hash"] in (parent, *seen):
        return None
    read = [int(e["v"]) for e in entries if e["hash"] == parent]
    return (max(read), int(before[-1]["v"])) if read else None


def _warn_race(ctx: Any, name: str, v: int, race: tuple[int, int] | None) -> None:
    """W_VERSION_RACE for version `v` of a name, when there is a `race`."""
    if race is None or getattr(getattr(ctx, "opts", None), "step_id", None):
        return  # a recipe looks at all of its steps together (pipeline.variants): which one is saved last is chance
    read, latest = race
    main = getattr(getattr(ctx, "spec", None), "main_input", "model")
    given = (getattr(ctx, "params", None) or {}).get(main)
    if given in (None, name, f"{name}@latest"):
        retry = {main: f"{name}@v{read}"}
        msg = (
            f"{name} moved to v{latest} while this op read v{read}; saved as {name}@v{v} from v{read} "
            f"(retry {json.dumps(retry, separators=(',', ':'))} pins the version read)"
        )
        _warn(ctx, "W_VERSION_RACE", msg, retry=retry)
    else:
        # The call names this version itself. No retry: the newest version is the result of this very call by now, and
        # going on from it would make the change twice.
        msg = f"{name}@v{v} is made from v{read}, as asked: what changed up to v{latest} is not in it"
        _warn(ctx, "W_VERSION_RACE", msg)


def _warn(ctx: Any, code: str, msg: str, **data: Any) -> None:
    if not code:
        return
    from cad_for_ai.kernel import guards

    guards.warn(code, msg, ctx=ctx, **data)


def fixture_ref(name: str, params: Mapping[str, Any]) -> str:
    """The canonical spelling of a fixture ref: parameters sorted by name."""
    if not params:
        return f"fixture:{name}"
    return f"fixture:{name}:" + ",".join(f"{k}={params[k]}" for k in sorted(params))


def _fixture_kind(name: str, params: Mapping[str, Any]) -> str:
    kernel = params.get("kernel")
    if isinstance(kernel, str):
        return kernel
    try:
        from cad_for_ai.kernel.fixtures import _spec

        kernels = _spec(name).kernels
        return "mesh" if "mesh" in kernels else kernels[0]
    except (CadError, ImportError, IndexError):
        return "mesh"


def _reader_for(path: Path) -> Any:
    ext = path.suffix.lower()
    if not ext:
        return None
    try:
        from cad_for_ai.core.registry import active

        spec = active().extension("reader", ext)
    except Exception:  # noqa: BLE001 - a broken manifest leaves the core STL reader
        spec = None
    return spec if spec is not None and callable(getattr(spec, "func", None)) else None


def _file_kind(path: Path) -> str:
    spec = _reader_for(path)
    if spec is not None and getattr(spec, "produces", ()):
        return str(spec.produces[0])
    return "mesh" if path.suffix.lower() == ".stl" else "file"


def _module_digest(module: str) -> str:
    mod = sys.modules.get(module)
    file = getattr(mod, "__file__", None) if mod is not None else None
    if not file:
        return module
    from cad_for_ai.core.cache import file_digest

    try:
        return file_digest(Path(file))
    except OSError:
        return module


_UNIT_SCALE = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8}


def _unitless(ws: Workspace) -> str:
    """settings.unitless_files of the workspace's own configuration."""
    return _unit_of(_settings_of(ws))


def _unit_of(settings: Any) -> str:
    """The unitless_files setting of `settings` ("mm" when it is missing or unknown)."""
    unit = str(getattr(settings, "unitless_files", "mm") or "mm")
    return unit if unit in _UNIT_SCALE else "mm"


def _settings_of(ws: Workspace) -> Any:
    """The workspace's effective settings (config.load_settings), or None before the config module can tell."""
    try:
        from cad_for_ai.core.config import load_settings

        return load_settings(ws.root)
    except NotImplementedError:
        return None


def _read_stl_core(path: Path, units: str, warned: list[dict[str, Any]]) -> Model:
    """The core STL reader (kernel.stl): unitless, read in settings.unitless_files with W_UNITS_ASSUMED, labelled by
    segmentation as <stem>.f<k> (io.read of WP-io restores sidecar names)."""
    from cad_for_ai.kernel.segment import segment
    from cad_for_ai.kernel.stl import read_stl

    model = read_stl(path, scale=_UNIT_SCALE[units])
    warned.append(
        {"code": "W_UNITS_ASSUMED", "msg": f"{path.name} has no units: read as {units} (settings.unitless_files)"}
    )
    feature = re.sub(r"[^a-z0-9_]", "_", path.stem.lower()) or "import"
    if not feature[0].isalpha():
        feature = "m" + feature
    model = segment(model, feature=feature[:48])
    return model.evolve(meta={**dict(model.meta), "source": path.name, "units_source": "assumed"})


def _reader_ctx(ws: Workspace) -> Any:
    """The Ctx a reader gets for a load outside any call: this workspace and its settings (unitless_files)."""
    from cad_for_ai.core.ctx import Ctx

    return Ctx(op="io.read", workspace=ws, settings=_settings_of(ws))
