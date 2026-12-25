"""The result cache (section 4.12): keys with code digests, recorded dependency digests and verified hits.

cache.sqlite in .cadforai/ (WAL mode, busy_timeout 5000 ms) maps key -> rid, dependency digests and output digests.
A cacheable run gets the id "r:" + key[:8] (lengthened on collision); an uncached run, and a run whose earlier
answer was made from something that has changed since, gets "r:" + sha256(key + ":" + run_counter)[:8].
Nondeterministic ops are cached and warn W_CACHED_NONDETERMINISTIC.

The key covers the geometry settings of section 4.12 (tess_tol_mm, tess_angle_deg, max_tris, seed) and
settings.unitless_files, the unit the runtime and the readers give STL and other unitless files, so a changed unit
never serves a result computed in the old one (KEY_SETTINGS). KEY_FORMAT is raised when stored answers of the
versions before cannot be trusted; their results stay readable.

A hit is verified before it is served: every recorded dependency digest is recomputed (files memoised by path + size
+ mtime_ns; no geometry is loaded) and every output (stored model objects, produced files with their sha256) must
still exist; any mismatch drops the entry. A dependency is whatever a run read besides its key, recorded where it is
read (core.reads), inner calls included:

- "profile:<kind>:<id>" (after `inherits`), "table:<name>" and "<area>:<name>": profiles, std tables, data files;
- "model:<name>[@<version>]": a model the op looked up by itself (a zone, a part of a requirement): its content hash;
- "path:<text>": a file named by a text (Workspace.file_path), or one that a design script went to by itself: where it is
  found now, and its sha256;
- "file:<path>": a file read beside another (a sidecar, an include; workspace-relative POSIX or absolute: file_dep), or
  whatever a design script found under that name (FOLDER for a folder);
- "folder:<path>": the names in a folder that a design script listed (check_files.names_in);
- "packages:<path>": the packages installed in a site-packages folder a design script uses (installed_packages);
- "setting:<field>[.<name>]": a setting read through ctx.settings (currency, defaults.printer, tools.orca);
- "defaults:<parameters>": the configured defaults for the parameters a caller left open in an inner call;
- "session:<defaults> <one of the two above>": the same for a run that chose its own session defaults (cad.session);
- "op:<name>@<version>": the code of an inner op; "provider:<interface>": the op config picks for an interface;
- "fixture:<name>": the code of a plugin's fixture; "tool:<name>": an external program (file and configuration);
- "tool_data:<tool>": a ToolAdapter's data file given by path (core.tools).

The digest ABSENT records something that was looked for and is not there, so adding it later invalidates the entry.
Any other key, and the digest UNSURE, cannot be re-validated: an entry recording one is never served. Output keys:
"model:<hash>", "version:<name>@v<N>" and "file:<workspace-relative path>". The version binding catches a restored
history even if the blobs survived.

settings.cache_gb bounds the cache: `cadforai ws gc` evicts down to it, and the runtime checks it after storing a
result (at most once a minute per workspace and process; `evict` first compares the recorded total with the limit).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from cad_for_ai.core import check_files
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.reads import ABSENT, FOLDER, UNSURE, folder_names, installed_packages, recording

if TYPE_CHECKING:
    from cad_for_ai.core.config import Settings
    from cad_for_ai.core.op import OpSpec
    from cad_for_ai.core.workspace import Workspace

__all__ = [
    "ABSENT",
    "GEOMETRY_SETTINGS",
    "KEY_FORMAT",
    "KEY_SETTINGS",
    "UNSURE",
    "Cache",
    "Hit",
    "cache_key",
    "dep_digest",
    "file_dep",
    "file_digest",
    "kernel_versions",
    "value_digest",
]

KEY_FORMAT = 2  # 2: the names of the input models in the key, and every read outside it recorded
GEOMETRY_SETTINGS: tuple[str, ...] = ("tess_tol_mm", "tess_angle_deg", "max_tris", "seed")
# Every setting the key covers: the geometry settings and the unit unitless input files are read in.
KEY_SETTINGS: tuple[str, ...] = (*GEOMETRY_SETTINGS, "unitless_files")
BUSY_TIMEOUT_MS = 5000
_DATA_AREAS = ("std", "rules", "quirks", "tools", "index")
_KERNEL_DISTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("manifold3d", ("manifold3d",)),
    ("OCP", ("cadquery-ocp-novtk", "cadquery-ocp")),
    ("build123d", ("build123d",)),
)
_SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    key TEXT PRIMARY KEY,
    rid TEXT NOT NULL,
    op TEXT NOT NULL,
    size INTEGER NOT NULL,
    deterministic INTEGER NOT NULL,
    deps TEXT NOT NULL,
    outputs TEXT NOT NULL,
    created REAL NOT NULL,
    last_used REAL NOT NULL
)
"""


# ---------------------------------------------------------------------------------------------------------------
# digests


_DIGESTS: dict[str, tuple[tuple[int, ...], str]] = {}
_DIGESTS_LOCK = threading.Lock()


def file_digest(path: Path) -> str:
    """SHA-256 of file bytes. Keep only the most recent observed identity and timestamps for each path."""
    p = os.path.abspath(os.fspath(path))
    st = os.stat(p)
    key = os.path.normcase(p)
    identity = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    with _DIGESTS_LOCK:
        found = _DIGESTS.get(key)
    if found is not None and found[0] == identity:
        return found[1]
    h = hashlib.sha256()
    from cad_for_ai.core.workspace import _retry

    def read() -> None:
        with open(p, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)

    _retry(read)
    digest = h.hexdigest()
    with _DIGESTS_LOCK:
        if len(_DIGESTS) > 4096:
            _DIGESTS.clear()
        _DIGESTS[key] = (identity, digest)
    return digest


_KERNELS: dict[str, str | None] | None = None


def kernel_versions() -> dict[str, str | None]:
    """Installed versions of manifold3d, OCP and build123d from distribution metadata (nothing is imported)."""
    global _KERNELS
    if _KERNELS is None:
        found: dict[str, str | None] = {}
        for label, dists in _KERNEL_DISTS:
            found[label] = None
            for dist in dists:
                found[label] = dist_version(dist)
                if found[label] is not None:
                    break
        _KERNELS = found
    return dict(_KERNELS)


def dist_version(name: str) -> str | None:
    """The version of an installed distribution, or None. The Version header is read from its METADATA directly:
    importlib.metadata.version() parses the whole file with the email package, whose import alone costs tens of
    milliseconds in every cached call."""
    from importlib.metadata import PackageNotFoundError, distribution

    try:
        dist = distribution(name)
    except PackageNotFoundError:
        return None
    text = dist.read_text("METADATA") or dist.read_text("PKG-INFO") or ""
    for line in text.splitlines():
        if not line.strip():
            break  # the end of the header block
        if line.startswith("Version:"):
            return line.split(":", 1)[1].strip() or None
    return str(dist.version)


def _canonical(value: Any) -> str:
    from cad_for_ai.core.execute import _jsonable

    return json.dumps(_jsonable(value), sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def value_digest(value: Any) -> str:
    """sha256 of a value's canonical JSON (a setting, a set of defaults)."""
    return hashlib.sha256(_canonical(value).encode("ascii")).hexdigest()


def _setting(settings: Any, key: str) -> Any:
    if isinstance(settings, Mapping):
        return settings.get(key)
    return getattr(settings, key, None)


def cache_key(
    spec: OpSpec,
    params: Mapping[str, Any],
    *,
    inputs: Sequence[str],
    profiles: Sequence[str],
    settings: Mapping[str, Any],
    extra: Mapping[str, str] = MappingProxyType({}),
) -> str:
    """sha256 over: KEY_FORMAT; op name + spec.version + spec.code_digest; canonical JSON of coerced params with refs
    replaced by model names and version hashes; input version hashes; file digests (memoised by path + size +
    mtime_ns); profile digests after `inherits`; geometry settings (tess_tol_mm, tess_angle_deg, max_tris, seed) and
    unitless_files (the unit of unitless input files); kernel versions (manifold3d, OCP, build123d); the full
    cad_for_ai version (with its local VCS part); extra (tool version + effective config hash)."""
    from cad_for_ai.core.registry import _package_version

    doc = {
        "format": KEY_FORMAT,
        "op": spec.name,
        "version": spec.version,
        "code": spec.code_digest,
        "params": params,
        "inputs": list(inputs),
        "profiles": list(profiles),
        "settings": {k: _setting(settings, k) for k in KEY_SETTINGS},
        "kernels": kernel_versions(),
        "package": _package_version(),
        "extra": dict(sorted((str(k), str(v)) for k, v in extra.items())),
    }
    return hashlib.sha256(_canonical(doc).encode("ascii")).hexdigest()


# What the lookups below raise for something that is not there.
_NOT_THERE = ("E_REF_NOT_FOUND", "E_PROFILE_NOT_FOUND", "E_OP_UNKNOWN", "E_OP_VERSION")


def dep_digest(key: str, workspace: Workspace | None = None, settings: Settings | None = None) -> str | None:
    """The current digest of a recorded dependency: ABSENT for something that is not there (valid for a dependency
    recorded as missing), None when it cannot be told (a hit is then dropped). `settings` are the call's; without
    them the workspace's effective settings with the session defaults count. Looking records nothing."""
    kind, _, rest = key.partition(":")
    try:
        with recording(None):
            return _current_digest(kind, rest, workspace, settings)
    except CadError as err:
        return ABSENT if err.code in _NOT_THERE else None
    except (OSError, ValueError, NotImplementedError):
        return None


def _current_digest(kind: str, rest: str, workspace: Workspace | None, settings: Settings | None) -> str | None:
    if kind == "model":
        return workspace.resolve(rest).hash if workspace is not None else None
    if kind == "path":
        return workspace.file_state(rest) if workspace is not None else None
    chosen: Mapping[str, Any] = {}
    if kind == "session":
        from cad_for_ai.core import config

        chosen, end = json.JSONDecoder().raw_decode(rest)
        kind, _, rest = rest[end + 1 :].partition(":")
        settings = config.load_settings(workspace.root if workspace is not None else None, session=chosen)
    if kind in ("setting", "defaults", "tool"):
        from cad_for_ai.core import execute

        if settings is None:
            settings = execute._settings(execute.CallOptions(), workspace)
        if kind == "tool":
            return execute._program_digest(rest, settings)
        # What the run chose itself goes before the pipelines around it, as it did in the run.
        defaults = {**execute._defaults(settings), **chosen}
        if kind == "defaults":
            return execute._defaults_digest(rest.split(","), defaults)
        from cad_for_ai.core.config import setting_digest

        return setting_digest(settings, rest, defaults)
    if kind == "op":
        return _op_digest(rest)
    if kind == "provider":
        from cad_for_ai.core.registry import active

        entry = active().manifest().get(rest)
        return (entry.provider if entry is not None else None) or ABSENT
    if kind == "fixture":
        from cad_for_ai.core.execute import _fixture_digest

        return _fixture_digest(rest) or ABSENT
    if kind == "profile":
        from cad_for_ai.core.profiles import profile_digest

        return profile_digest(rest)
    if kind == "table":
        from cad_for_ai.core.resources import data_digest

        return data_digest("std", rest)
    if kind in _DATA_AREAS:
        from cad_for_ai.core.resources import data_digest

        return data_digest(kind, rest)  # type: ignore[arg-type]
    if kind == "file":
        path = Path(rest)
        if workspace is not None:
            path = check_files.seen(workspace, workspace.root / rest)
        if path.is_file():
            return file_digest(path)
        if path.is_dir():
            return FOLDER
        return ABSENT if not path.exists() else None
    if kind == "packages":
        return value_digest(installed_packages(rest))
    if kind == "folder":
        if workspace is None:
            return value_digest(folder_names(rest))
        return value_digest(check_files.names_in(workspace, workspace.root / rest))
    if kind == "tool_data":
        return _tool_data_digest(rest)
    return None


def file_dep(path: str | os.PathLike[str]) -> tuple[str, str]:
    """The dependency record of a file an op read besides its inputs, or looked for and did not find: ("file:<absolute
    POSIX path>", sha256 of its bytes, or ABSENT when no file is there). Recorded in ctx.deps (Ctx.file_dep), a cache
    hit is served only while the file still has that digest, or is still missing."""
    p = Path(os.path.abspath(os.fspath(path)))
    key = "file:" + p.as_posix()
    return key, (file_digest(p) if p.is_file() else ABSENT)


def _tool_data_digest(name: str) -> str | None:
    """The digest core.tools.ToolAdapter.data records for a data file given by path: sha256 of the data's JSON
    (sorted keys); None when the adapter or its data is gone."""
    from cad_for_ai.core.registry import active

    adapter = active().extension("tool", name)
    if adapter is None:
        return None
    data = adapter().data(None)
    if not data:
        return None
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode("utf-8")).hexdigest()


def _op_digest(name_version: str) -> str | None:
    """The code digest of op `name@version` as registered now (in-process specs win over the manifest). A name
    without a full version was asked for and missing: E_OP_UNKNOWN or E_OP_VERSION while it still is."""
    from cad_for_ai.core.registry import active

    name, _, version = name_version.rpartition("@")
    if not name or "." not in version:
        return str(active().get(name_version).code_digest)
    major = version.split(".")[0]
    entries = active().manifest()
    entry = entries.get(f"{name}@{major}") or entries.get(name)
    if entry is None or entry.version != version:
        return None
    return str(entry.code_digest)


# ---------------------------------------------------------------------------------------------------------------
# the cache


@dataclass(frozen=True)
class Hit:
    """A verified cache hit: the stored result id, its dependency digests and its output digests."""

    rid: str
    deps: Mapping[str, str]
    outputs: Mapping[str, str]
    deterministic: bool = True
    op: str = ""
    extra: Mapping[str, Any] = field(default_factory=dict)


class Cache:
    """The workspace's cache.sqlite; safe for concurrent processes (busy timeout). `settings` are those of the call
    that asks, for the dependencies on settings and defaults (dep_digest)."""

    def __init__(self, workspace: Workspace | str | os.PathLike[str], settings: Settings | None = None) -> None:
        from cad_for_ai.core.workspace import Workspace

        self.workspace = workspace if isinstance(workspace, Workspace) else Workspace(workspace)
        self.path = self.workspace.state / "cache.sqlite"
        self.settings = settings

    def _connect(self, *, create: bool) -> sqlite3.Connection | None:
        if not create and not self.path.is_file():
            return None
        if create:
            self.workspace.ensure()
        con = sqlite3.connect(str(self.path), timeout=BUSY_TIMEOUT_MS / 1000.0, isolation_level=None)
        try:
            con.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_MS}")
            _wal(con)
            con.execute(_SCHEMA)
        except BaseException:
            con.close()
            raise
        return con

    @contextlib.contextmanager
    def _db(self, *, create: bool) -> Any:
        con = self._connect(create=create)
        try:
            yield con
        finally:
            if con is not None:
                con.close()

    def get(self, key: str) -> Hit | None:
        """Updates last_used; re-validates every recorded dependency digest (dep_digest) and that every output object
        and file still exists with its recorded digest; any mismatch drops the entry and returns None (the entry of a
        changed dependency is kept under another key, for `evict` only)."""
        with self._db(create=False) as con:
            if con is None:
                return None
            row = con.execute(
                "SELECT rid, op, deps, outputs, deterministic FROM entries WHERE key = ?", (key,)
            ).fetchone()
            if row is None:
                return None
            rid, op, deps_text, outputs_text, deterministic = row
            try:
                deps = dict(json.loads(deps_text))
                outputs = dict(json.loads(outputs_text))
            except (TypeError, ValueError):
                deps, outputs = {}, {"corrupt": ""}
            reason = self.invalid(rid, deps, outputs)
            if reason is not None and reason.startswith("dependency"):
                # The next run gets an id of its own, so this result and its files stay until they are evicted.
                con.execute("UPDATE OR REPLACE entries SET key = ? WHERE key = ?", (f"past:{rid}", key))
                return None
            if reason is not None:
                con.execute("DELETE FROM entries WHERE key = ?", (key,))
                return None
            con.execute("UPDATE entries SET last_used = ? WHERE key = ?", (time.time(), key))
        return Hit(
            rid=str(rid),
            deps=MappingProxyType(deps),
            outputs=MappingProxyType(outputs),
            deterministic=bool(deterministic),
            op=str(op),
        )

    def outdated(self, rid: str) -> bool:
        """Whether something that result `rid` was made from had changed when its call was asked again (`get`)."""
        with self._db(create=False) as con:
            if con is None:
                return False
            return con.execute("SELECT 1 FROM entries WHERE key = ?", (f"past:{rid}",)).fetchone() is not None

    def stale(self, deps: Mapping[str, str]) -> str | None:
        """The first of the recorded dependencies `deps` that is not what it was, or None."""
        for dep, digest in deps.items():
            if digest == UNSURE or dep_digest(dep, self.workspace, self.settings) != digest:
                return dep
        return None

    def invalid(self, rid: str, deps: Mapping[str, str], outputs: Mapping[str, str]) -> str | None:
        """Why an entry can no longer be served (None when it can): its stored result, a dependency digest or an
        output changed or disappeared."""
        ws = self.workspace
        if not ws.has_result(rid):
            return f"result {rid} is gone"
        changed = self.stale(deps)
        if changed is not None:
            return f"dependency {changed} changed"
        for out, digest in outputs.items():
            kind, _, rest = out.partition(":")
            if kind == "model":
                if not ws.has_object(rest):
                    return f"model object {rest[:12]} is gone"
            elif kind == "version":
                if not re.fullmatch(r"[a-z][a-z0-9_-]{0,63}@v[1-9][0-9]{0,18}", rest):
                    return "invalid output version"
                try:
                    if ws.resolve(rest).hash != digest:
                        return f"output version {rest} changed"
                except (CadError, OSError):
                    return f"output version {rest} is unavailable"
            elif kind == "file":
                path = ws.root / rest if not os.path.isabs(rest) else Path(rest)
                try:
                    if not path.is_file() or file_digest(path) != digest:
                        return f"file {rest} changed or is gone"
                except OSError:
                    return f"file {rest} is unreadable"
            else:
                return f"unknown output {out}"
        return None

    def put(
        self,
        key: str,
        rid: str,
        *,
        op: str,
        size: int,
        deterministic: bool,
        deps: Mapping[str, str],
        outputs: Mapping[str, str],
    ) -> None:
        """Record a run under `key` with its dependency and output digests."""
        now = time.time()
        with self._db(create=True) as con:
            assert con is not None
            con.execute(
                "INSERT OR REPLACE INTO entries (key, rid, op, size, deterministic, deps, outputs, created, last_used)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    key,
                    rid,
                    op,
                    int(size),
                    1 if deterministic else 0,
                    json.dumps(dict(sorted(deps.items())), separators=(",", ":")),
                    json.dumps(dict(sorted(outputs.items())), separators=(",", ":")),
                    now,
                    now,
                ),
            )

    def delete(self, key: str) -> bool:
        """Drop one entry; True when it existed."""
        with self._db(create=False) as con:
            if con is None:
                return False
            cur = con.execute("DELETE FROM entries WHERE key = ?", (key,))
            return bool(cur.rowcount)

    def stats(self) -> dict[str, float]:
        """{"entries", "size_mb"} of the cache."""
        with self._db(create=False) as con:
            if con is None:
                return {"entries": 0, "size_mb": 0.0}
            n, total = con.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM entries").fetchone()
        return {"entries": int(n), "size_mb": round(float(total) / 1e6, 6)}

    def evict(self, max_gb: float, *, keep: Collection[str] = (), grace_s: float = 0.0) -> int:
        """LRU eviction down to `max_gb`; objects referenced by names.json are kept. Returns the entries removed.

        An evicted entry's produced files are deleted with it, and so are its model objects unless names.json (any
        version of any name) references them; stored results stay (they are the workspace's history). Entries whose
        key is in `keep` (the call that just stored its result) or that were used in the last `grace_s` seconds are
        never evicted. Under the limit only the recorded total is read."""
        if not isinstance(max_gb, (int, float)) or isinstance(max_gb, bool) or not max_gb >= 0:
            raise CadError("E_PARAM_RANGE", f"max_gb must be >= 0, not {max_gb!r}", "pass max_gb >= 0", param="max_gb")
        limit = float(max_gb) * 1e9
        recent = time.time() - max(0.0, float(grace_s))
        removed = 0
        with self._db(create=False) as con:
            if con is None:
                return 0
            (total,) = con.execute("SELECT COALESCE(SUM(size), 0) FROM entries").fetchone()
            if int(total) <= limit:
                return 0
            rows = con.execute(
                "SELECT key, size, outputs, last_used FROM entries ORDER BY last_used ASC, created ASC"
            ).fetchall()
            total = sum(int(r[1]) for r in rows)
            named = self.workspace.named_object_hashes()
            parsed = [(key, int(size), _outputs(text), float(used)) for key, size, text, used in rows]
            uses: Counter[str] = Counter()
            for _, _, outputs, _ in parsed:
                uses.update(outputs)
            for key, size, outputs, used in parsed:
                if total <= limit:
                    break
                if key in keep or (grace_s > 0 and used > recent):
                    continue
                con.execute("DELETE FROM entries WHERE key = ?", (key,))
                total -= size
                removed += 1
                uses.subtract(outputs)
                for out in outputs:
                    if uses[out] > 0:  # another entry still serves it
                        continue
                    kind, _, rest = out.partition(":")
                    if kind == "model" and rest not in named:
                        self._drop_object(rest)
                    elif kind == "file" and not os.path.isabs(rest):
                        with contextlib.suppress(OSError):
                            (self.workspace.root / rest).unlink()
        return removed

    def _drop_object(self, h: str) -> None:
        try:
            stem = self.workspace.object_stem(h)
        except CadError:
            return
        for f in stem.parent.glob(stem.name + "*"):
            with contextlib.suppress(OSError):
                f.unlink()


def _wal(con: sqlite3.Connection) -> None:
    """Put the database in WAL mode (persistent: done once per file). Switching needs the database to itself and
    SQLite may answer "database is locked" at once instead of waiting (processes creating the cache together), so
    the switch is retried, within the busy timeout, until this or another connection has made it."""
    deadline = time.monotonic() + BUSY_TIMEOUT_MS / 1000.0
    delay = 0.01
    while True:
        try:
            mode = con.execute("PRAGMA journal_mode").fetchone()
            if not mode or str(mode[0]).lower() != "wal":
                con.execute("PRAGMA journal_mode=WAL")
            return
        except sqlite3.OperationalError as exc:
            text = str(exc).lower()
            if ("locked" not in text and "busy" not in text) or time.monotonic() > deadline:
                raise
            time.sleep(delay)
            delay = min(delay * 2.0, 0.2)


def _outputs(text: str) -> list[str]:
    try:
        return [str(k) for k in json.loads(text)]
    except (TypeError, ValueError):
        return []
