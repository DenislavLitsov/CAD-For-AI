"""What an op run reads besides its cache key (section 4.12): the recorder the runtime installs around each run.

Whatever code reads a name, a file, a setting or a table calls `record` with a dependency key and its digest, so an op
gets its dependencies without doing anything. core.cache lists the kinds of keys and compares the digests before a
stored answer is used again. The standard library is all this module imports: the child process of a design script
starts with it.
"""

from __future__ import annotations

import contextlib
import contextvars
import os
from collections.abc import Iterator, Mapping
from typing import Any

__all__ = [
    "ABSENT",
    "FOLDER",
    "UNSURE",
    "Deps",
    "absorb",
    "elsewhere",
    "folder_names",
    "installed_packages",
    "note",
    "record",
    "record_names",
    "record_saved",
    "record_session",
    "recorder",
    "recording",
]

ABSENT = "absent"  # the digest of a dependency that was looked for and is not there
FOLDER = "folder"  # the digest of a file that turned out to be a folder (its content is a dependency of its own)
UNSURE = "unsure"  # the digest of one that cannot be compared later: nothing matches it, so the answer is not reused

_RECORDER: contextvars.ContextVar[dict[str, str] | None] = contextvars.ContextVar("cadforai_deps", default=None)


class Deps(dict[str, str]):
    """What one run read besides its key (dependency key -> digest, 4.12), and in `saved` the versions it saved itself
    (model name -> content hashes): reading those back is no dependency. `names` tells which content the run left under
    each name on its way (None: not known): a check goes on from there, also when the answer comes from the store. `root`
    is the workspace the answer is stored in: what a run read in another one cannot be compared there. `session` are the
    session defaults (JSON) the run chose itself, if it did (a design script that calls cad.session): what its calls take
    from the configuration from then on is compared under these, not under the session around the run. For core.check_files:
    `made` are the files that somebody's own code has made in the run, `searched` whether it went through .cadforai."""

    def __init__(self, root: str | None = None) -> None:
        super().__init__()
        self.root = root
        self.session: str | None = None
        self.saved: dict[str, set[str]] = {}
        self.names: dict[str, str] | None = {}
        self.made: set[str] = set()
        self.searched = False


@contextlib.contextmanager
def recording(deps: dict[str, str] | None) -> Iterator[dict[str, str] | None]:
    """Record what is read inside the block into `deps` (the runtime's op runs); None records nothing (looking
    whether a stored answer still holds is no read of the running op)."""
    token = _RECORDER.set(deps)
    try:
        yield deps
    finally:
        _RECORDER.reset(token)


def recorder() -> dict[str, str] | None:
    """The dependencies of the op run this code belongs to, or None outside one."""
    return _RECORDER.get()


def note(deps: dict[str, str], key: str, digest: str) -> None:
    """Add a dependency to `deps`. When two reads of one run differ (another process changed it in between), the
    answer belongs to neither state: the entry becomes UNSURE."""
    session = getattr(deps, "session", None)
    if session is not None and key.startswith(("defaults:", "setting:defaults")):
        key = f"session:{session} {key}"
    if deps.setdefault(key, digest) != digest:
        deps[key] = UNSURE


def record(key: str, digest: str) -> None:
    """Record one dependency digest into the active recorder (no-op outside an op run)."""
    deps = _RECORDER.get()
    if deps is not None and digest and not _own(deps, key, digest):
        note(deps, key, digest)


def record_saved(name: str, digest: str, root: str | os.PathLike[str]) -> None:
    """Tell the active recorder that the run saved content `digest` as a version of model `name` in workspace `root`."""
    deps = _RECORDER.get()
    if isinstance(deps, Deps):
        deps.saved.setdefault(name, set()).add(digest)
        if not elsewhere(deps, root):
            record_names({name: digest})


def record_names(names: Mapping[str, str] | None) -> None:
    """Tell the active recorder which content a call of the run has left under model names (None: not known)."""
    deps = _RECORDER.get()
    if isinstance(deps, Deps) and deps.names is not None:
        if names is None:
            deps.names = None
        else:
            deps.names.update(names)  # in place: calls on several threads (Ctx.map) report here


def record_session(defaults: str) -> None:
    """Tell the active recorder that the run chose the session defaults (JSON) of the calls that follow."""
    deps = _RECORDER.get()
    if isinstance(deps, Deps):
        deps.session = defaults


def absorb(deps: dict[str, str], inner: Mapping[str, str]) -> None:
    """Take over what an inner run read and saved: its answer became part of the outer one. What it read before it saved
    the very same content under that name (a repair with nothing to repair) stays a dependency."""
    for key, digest in list(inner.items()):
        if not _own(deps, key, digest):
            note(deps, key, digest)
    if isinstance(inner, Deps):
        with recording(deps):
            record_names(inner.names)
    for name, digests in getattr(inner, "saved", {}).items():
        saved = getattr(deps, "saved", None)
        if saved is not None:
            saved.setdefault(name, set()).update(digests)


def elsewhere(deps: Mapping[str, str] | None, root: str | os.PathLike[str]) -> bool:
    """Whether `root` is another workspace than the one the answer with these dependencies is stored in. That one
    cannot tell later whether something changed there."""
    own = getattr(deps, "root", None)
    return own is not None and os.path.normcase(own) != os.path.normcase(os.fspath(root))


def _own(deps: dict[str, str], key: str, digest: str) -> bool:
    """True for the dependency "model:<name>[@<version>]" on a version the run saved itself."""
    kind, _, ref = key.partition(":")
    return kind == "model" and digest in getattr(deps, "saved", {}).get(ref.partition("@")[0], ())


def folder_names(path: str | os.PathLike[str]) -> list[str]:
    """The names in a folder that count for a design (the dependency "folder:<path>"): without the toolkit's and
    Python's own folders."""
    try:
        return sorted(name for name in os.listdir(path) if name not in (".cadforai", "__pycache__"))
    except OSError:
        return []


def installed_packages(path: str | os.PathLike[str]) -> list[list[Any]]:
    """The packages in a site-packages folder (the dependency "packages:<path>"): the record folder of each, named
    after the package and its version, and when it was made (the same version can be installed again with changes)."""
    try:
        with os.scandir(path) as entries:
            records = [e for e in entries if e.name.endswith((".dist-info", ".egg-info"))]
            return sorted([e.name, e.stat().st_mtime_ns] for e in records)
    except OSError:
        return []
