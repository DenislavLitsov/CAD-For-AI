"""The files of a check (sections 4.11 and 8.15): a check that runs what somebody has given it (execute.JUDGES) changes no
file of the project, not even for a moment.

- What one of its calls is to write goes to .cadforai/out/check-<key>/ (`place`). The calls after it look for it there,
  under the name that was given (`seen`, by the names in Workspace.private). Below its folder a file has the path that it
  was to have in the project, so an assertion or a text can say the name that was asked for (`as_named`). A name has one
  place in a case: what is written under it later goes there as well, and the answer that told the place stays right.
- A design script and an op of a plugin open files by themselves. The answer of a call tells them where the file is. One
  that opens it by its name in the project is stopped (`refuse`), because what lies there is not what the check has
  written. So is one that is about to delete an export of the user, because the new one does not take its place (`keep`).
  What was asked is not judged then, whatever the code around it makes of the error (`stop_if_refused`).
- Beside the file that it was told, such code finds what it would find in the folder of the project. What it puts there is
  found under its name from then on (`goes_to`, `made_beside`). A file that only the project has is copied there when the
  code asks for it (`bring`). A list of the files that would lack one is refused (`refuse_list`)."""

from __future__ import annotations

import contextlib
import contextvars
import functools
import hashlib
import os
import re
import secrets
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

from cad_for_ai.core import reads
from cad_for_ai.core.errors import CadError, code_info

if TYPE_CHECKING:
    from cad_for_ai.core.workspace import Workspace

__all__ = [
    "APART",
    "BEGAN",
    "OWN",
    "as_in_project",
    "as_judged",
    "as_named",
    "begins",
    "bring",
    "clear",
    "folders",
    "forget",
    "goes_to",
    "in_project",
    "keep",
    "long_paths",
    "lying",
    "made_beside",
    "name_of",
    "names_in",
    "note",
    "own_begins",
    "own_code",
    "place",
    "refuse",
    "refuse_list",
    "renew",
    "seen",
    "stop_if_refused",
    "written",
]

APART = "E_FILE_APART"  # the code of `refuse`
_NOTE = f"once:{APART} "  # and the text and the advice: a refusal among the dependencies of a run
# Among the names that only one case, requirement or rule sees:
BEGAN = "began:"  # when it began (`begins`)
OWN = "own:"  # somebody's own code runs in it, which can make files without a word
KEPT_S = 24 * 3600.0  # the files in .cadforai/out stay so long after their last use
# What the toolkit exports without a writer of its own (@writer): records and materials beside a model, drawings, CNC.
_EXPORTS = (".cadforai.json", ".cnc", ".gco", ".gcode", ".mtl", ".nc", ".ngc", ".pdf", ".tap")
# The folder of `place`. For a file that was to go beside the project it ends in the sign of the folder there (_beside).
_FOLDER = re.compile(r"\.cadforai[\\/]out[\\/]check-[0-9a-f]{16}-\d+(?:-([0-9a-f]{8}))?[\\/]")
_OUTPUT = re.compile(r"r-[0-9a-f]{8,64}-")  # how the names of Ctx.out_path begin
_OWN_CODE: contextvars.ContextVar[Workspace | None] = contextvars.ContextVar("cadforai_own_code", default=None)


# ---------------------------------------------------------------------------------------------------------------
# a place of their own


def as_named(value: Any) -> Any:
    """`value` (a path, a text, a whole answer) with every file of a check under the name that the call gave it."""
    if isinstance(value, str):
        return _FOLDER.sub(_asked_for, value) if "check-" in value else value
    if isinstance(value, Mapping):
        return {key: as_named(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [as_named(item) for item in value]
    return value


def _asked_for(folder: re.Match[str]) -> str:
    from cad_for_ai.core.workspace import current

    if not folder[1]:
        return ""
    ws = current()
    above = None if ws is None else _beside(ws).get(folder[1])
    return folder[0] if above is None else f"{above}/"


def _beside(ws: Workspace) -> dict[str, str]:
    """The folders that a file with a full path can lie in (settings.allow_roots, and the project when a link leads to it),
    by a short sign for each: Windows takes no long paths."""
    folders = [Path(os.path.realpath(folder)).as_posix().rstrip("/") for folder in (*ws.allow_roots(), ws.root)]
    return {hashlib.sha256(os.path.normcase(folder).encode()).hexdigest()[:8]: folder for folder in folders}


def as_judged(value: Any) -> Any:
    """`value` for an assertion or a text: `as_named` inside a check, unchanged outside of one."""
    from cad_for_ai.core.execute import judged

    return as_named(value) if judged() else value


def place(ws: Workspace, key: str, path: Path) -> str | None:
    """Where a check writes in place of the file `path` (its links are resolved): where the running case (the first 8
    digits of `key`) has written that file before, or where an op puts it that has made the name from the place of another
    one. Else in a folder of the call (`key`), always the same for the same call in the same case, so an answer about the
    file can be used again. The folder is there, as in the project; those that no check has used for a day go. None: a
    file that an op puts among the outputs of the toolkit (Ctx.out_path) is none of the user's. Settings and plugins are
    read from the project alone, so a call that writes them has no place (E_FILE_APART)."""
    from cad_for_ai.core.config import load_settings

    left = _apart(ws, path) or _given(ws, path)
    if left is None or _folder(ws, left).name[6:14] != key[:8]:
        path = in_project(ws, path)
        if _OUTPUT.match(path.name) and _same(path.parent, ws.state / "out"):
            return None
        name = ws.rel(path)
        plugin = path.suffix.lower() in (".py", ".json", ".yaml", ".yml") and any(
            _same(path.parent, ws.root / folder) for folder in load_settings(ws.root).plugin_dirs
        )
        if plugin or (path.name.lower() == "cadforai.json" and _same(path, ws.root / "cadforai.json")):
            _stop(
                f"{name}: a check changes no file of the project, and settings and plugins are read from there alone",
                "leave that step out of the case",
            )
        if os.path.isabs(name):
            start = os.path.normcase(f"{name}/").startswith
            sign, above = next(item for item in _beside(ws).items() if start(os.path.normcase(f"{item[1]}/")))
            key, name = f"{key}-{sign}", name[len(above) + 1 :]
        left = ws.rel(ws.state / "out" / f"check-{key}" / name)
    with long_paths(ws, left):
        (ws.root / left).parent.mkdir(parents=True, exist_ok=True)
    renew(ws, left)
    clear(ws, KEPT_S)
    return left


@contextlib.contextmanager
def long_paths(ws: Workspace, left: str) -> Iterator[None]:
    """Around what a call does with the file at the place `left`, whose path is some 40 characters longer than the one in
    the project. When it is too long, Windows says that there is no such file, and a writer of the CAD kernel says only
    that it could not write."""
    try:
        yield
    except (FileNotFoundError, CadError) as err:
        path = str(getattr(err, "filename", None) or ws.root / left)
        if os.name != "nt" or not _FOLDER.search(path) or not _too_long(path, err):
            raise
        _stop(
            f"the path is too long for Windows ({len(path)} characters), because a check keeps its own file in "
            f"{'/'.join(left.split('/')[:3])}: {as_named(left)}",
            "give the file a shorter name, or keep the project in a folder with a shorter path",
        )


def _too_long(path: str, err: Exception) -> bool:
    if isinstance(err, FileNotFoundError):
        return len(path) >= 260 or getattr(err, "winerror", None) == 206
    if getattr(err, "code", "") != "E_MODEL_LOAD" or len(path) < 260 or os.path.exists(path):
        return False
    try:  # some computers take long paths
        open(path, "xb").close()
    except FileNotFoundError:
        return True
    os.unlink(path)
    return False


def lying(ws: Workspace, left: str) -> dict[str, list[int]]:
    """The files in the folder of the place `left` with their size and time. An earlier check may have left some there."""
    from cad_for_ai.pipeline.script_reads import _state

    found = {ws.rel(path): _state(str(path)) for path in _folder(ws, left).rglob("*")}
    return {file: state for file, state in found.items() if isinstance(state, list)}


def written(ws: Workspace, left: str, before: Mapping[str, list[int]]) -> dict[str, str]:
    """What a call has written at the place `left` and beside it (a sidecar), when the files in `before` were `lying`
    there: `name_of` each file and where it is."""
    files = [file for file, state in lying(ws, left).items() if file == left or before.get(file) != state]
    return {name_of(ws, ws.root / file): file for file in files}


def made_beside(ws: Workspace, path: str | os.PathLike[str] | None = None) -> dict[str, str]:
    """The same for what nobody has told the check: the files that a program, a thread or a library of somebody's own code
    has made beside those of the running case, or only the one that stands for the file `path`."""
    files, found = _files(ws), {}
    known, wanted = {*files.values()}, None if path is None else ws.rel(in_project(ws, path))
    for folder in dict.fromkeys(_folder(ws, left) for left in files.values()):
        above = as_named(f"{ws.rel(folder)}/")  # empty, or a folder beside the project
        if wanted is None:
            there: Iterator[Path] | list[Path] = folder.rglob("*")
        elif os.path.isabs(wanted) == bool(above) and os.path.normcase(wanted).startswith(os.path.normcase(above)):
            there = [folder / wanted[len(above) :]]
        else:
            continue
        for file in there:
            left = ws.rel(file)
            if left not in known and (name := name_of(ws, file)) not in files and _made_now(ws, file):
                found[name] = left
    return found


def _made_now(ws: Workspace, file: Path) -> bool:
    """Whether a file in the folder of a place has been made since the running case began. Else it is a copy of the
    project's file (`bring`), or an earlier run of the case has left it."""
    from cad_for_ai.pipeline.script_reads import _state

    state = _state(str(file))
    return isinstance(state, list) and state[1] > _began(ws) and state != _state(str(in_project(ws, file)))


def begins(ws: Workspace) -> str:
    """When a case begins (BEGAN), by the clock of the drive. No file that is there by then has a later time, except one
    that comes from somewhere else."""
    return str(_latest(ws))


def own_begins(ws: Workspace) -> None:
    """Somebody's own code is about to run in the case. A file that the user has exported just before the case can have the
    same time as one that is made now, because the clock of the drive goes in steps. So wait for its next step: what the
    code makes from now on is later than BEGAN, also what nobody is told about. On a drive without a clock nothing is:
    the code may not delete what it has made there by a program then."""
    names, wait, waited = ws.private, 0.001, 0.0
    if names is None:
        return
    names[OWN] = "1"
    while waited < 3 and _file_time(ws) <= _began(ws):
        time.sleep(wait)
        waited, wait = waited + wait, min(2 * wait, 0.05)


def _began(ws: Workspace) -> int:
    return int((ws.private or {}).get(BEGAN, 0))


def _latest(ws: Workspace) -> int:
    """The latest time that a file can have by now. Some programs, such as touch, give it the exact time of this computer,
    which is up to one step later than that of a new file. A drive that differs by more has a clock of its own."""
    made, now = _file_time(ws), time.time_ns()
    return now if made <= now < made + 20_000_000 else made


def _file_time(ws: Workspace) -> int:
    """The time (ns) that a new file gets now. Windows takes that of its last tick, up to 16 ms ago, and some drives keep
    even seconds only. A network drive has a clock of its own."""
    from cad_for_ai.pipeline.script_reads import _state

    path = ws.state / f".clock-{secrets.token_hex(8)}"
    made = None
    with own_code(None), contextlib.suppress(OSError):
        with open(path, "xb"):
            made = _state(str(path))
        os.unlink(path)
    return made[1] if made else time.time_ns()


def name_of(ws: Workspace, path: str | os.PathLike[str]) -> str:
    """What a file of the project is called among the names that only a check sees, also when `path` is a place that a
    check has given it. No model name holds a colon."""
    return "file:" + os.path.normcase(ws.rel(_real(in_project(ws, path)))).replace("\\", "/")


def in_project(ws: Workspace, path: str | os.PathLike[str]) -> Path:
    """The file of the project that `path` stands for when it is a place in a check, else `path`."""
    return ws.root / as_named(ws.rel(path))


def names_in(ws: Workspace, folder: str | os.PathLike[str]) -> list[str]:
    """The names in a folder of the project as the running call would find them there (reads.folder_names): with those of
    the files that the check around it has written below that folder."""
    names, files = reads.folder_names(folder), _files(ws)
    here, known = name_of(ws, os.path.join(folder, "x"))[:-1] if files else "", {*map(os.path.normcase, names)}
    for name, left in files.items():
        first = as_named(left)[len(here) - len(name) :].partition("/")[0]  # as it is written, which `name` is not
        if name.startswith(here) and os.path.normcase(first) not in known and (ws.root / left).is_file():
            known.add(os.path.normcase(first))
            names.append(first)
    return sorted(names)


def seen(ws: Workspace, path: Path, *, to_read: bool = False) -> Path:
    """Where the running call finds the file `path` of the project: the one that the check around it has written, else the
    project's own. That is the one `to_read` as well when an op has made its name from the place of another file."""
    left = _apart(ws, path)
    if left is None and OWN in (ws.private or {}):
        left = next(iter(made_beside(ws, path).values()), None)
    if left is not None:
        return ws.root / left
    return in_project(ws, path) if to_read and _unwritten(ws, path) else path


def _left(ws: Workspace, path: str | os.PathLike[str]) -> str | None:
    """Where the check around the running call has written the file `path`, if it has."""
    files = _files(ws)
    return files.get(name_of(ws, path)) if files else None


def _apart(ws: Workspace, path: str | os.PathLike[str]) -> str | None:
    """The same, unless that is `path` itself."""
    left = _left(ws, path)
    return left if left is None or not _same(path, ws.root / left) else None


def _given(ws: Workspace, path: str | os.PathLike[str]) -> str | None:
    """The place that `path` is, as `_files` notes it, also when the project is opened through a link."""
    if "check-" not in os.fspath(path):  # own code opens many files
        return None
    full, out = _real(path), os.path.join(_real(ws.state / "out"), "")
    left = (
        ws.rel(ws.state / "out" / full[len(out) :]) if os.path.normcase(full).startswith(os.path.normcase(out)) else ""
    )
    return left if as_named(left) != left else None


def _unwritten(ws: Workspace, path: str | os.PathLike[str]) -> str | None:
    """The place that `path` is when it lies beside a file of the running check and the check has not written it. What
    lies there is a copy of the project's file (`bring`), or an earlier run of the case has left it."""
    left, files = _given(ws, path), _files(ws)
    if left is None or name_of(ws, path) in files:
        return None
    return left if _folder(ws, left) in {_folder(ws, other) for other in files.values()} else None


def _real(path: str | os.PathLike[str]) -> str:
    """The full path of a file with links resolved, one for every way to write it: Windows allows a sign before a long
    path, which stays otherwise."""
    full = os.path.realpath(path)
    return f"\\\\{full[8:]}" if full.startswith("\\\\?\\UNC\\") else full.removeprefix("\\\\?\\")


def _same(a: str | os.PathLike[str], b: str | os.PathLike[str]) -> bool:
    return os.path.normcase(_real(a)) == os.path.normcase(_real(b))


def folders(ws: Workspace, name: str) -> list[Path]:
    """What stands for the folder `name` of the project in the places of the files that the check around the running call
    has written below it. Who looks through that folder by itself looks here first."""
    files = _files(ws)
    here = name_of(ws, ws.root / name / "x")[:-1] if files else ""
    lefts = [left for file, left in files.items() if file.startswith(here)]
    return [folder / name for folder in dict.fromkeys(_folder(ws, left) for left in lefts)]


def _files(ws: Workspace) -> dict[str, str]:
    """The files that the check around the running call has written so far: `name_of` each one and where it is."""
    names = [*(ws.private or {}).items()]  # at once: calls on other threads add to them
    return {name: left for name, left in names if name.startswith("file:")}


def _folder(ws: Workspace, left: str) -> Path:
    """The folder check-<key> of a place."""
    return ws.root.joinpath(*Path(left).parts[:3])


def renew(ws: Workspace, left: str) -> bool:
    """Whether a file that a stored call has written is still there. It is used again, so it stays for another day."""
    with contextlib.suppress(OSError):
        os.utime(_folder(ws, left))
    return (ws.root / left).is_file()


def clear(ws: Workspace, unused_s: float) -> int:
    """Delete the folders of `place` that no check has used for so long; the bytes that were in them. A file of `_file_time`
    goes too, when another program has had it open and it is still there."""
    import shutil

    def old(folder: Any) -> bool:
        return time.time() - folder.stat().st_mtime > unused_s

    folders: list[Path] = []
    with contextlib.suppress(OSError), os.scandir(ws.state / "out") as entries:  # there can be many
        folders = [Path(entry.path) for entry in entries if entry.name.startswith("check-") and old(entry)]
    for file in ws.state.glob(".clock-*"):
        with contextlib.suppress(OSError):
            if old(file):
                file.unlink()
    freed = 0
    for folder in folders:
        with contextlib.suppress(OSError):
            if old(folder):
                size = sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())
                shutil.rmtree(folder)
                freed += size
    return freed


# ---------------------------------------------------------------------------------------------------------------
# somebody's own code


@contextlib.contextmanager
def own_code(ws: Workspace | None) -> Iterator[None]:
    """Around the run of an op inside a check: somebody's own code in the workspace `ws` is watched, and the toolkit (None)
    that it calls is not. Threads and programs that the code starts by itself are not noticed. When the code has caught
    a refusal, it is raised at its end."""
    if ws is not None:
        own_begins(ws)
    token = _OWN_CODE.set(ws)
    try:
        with contextlib.nullcontext() if ws is None else _WATCHED:
            yield
    finally:
        _OWN_CODE.reset(token)
        if ws is not None:
            stop_if_refused(reads.recorder() or {})


class _Watched:
    """While own code of a check runs in this process. Nobody is told when it asks for a file, whether that exists or how
    large it is (`_watch` sees the rest), so the functions that tell are replaced meanwhile."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.runs = 0
        self.back = contextlib.ExitStack()  # puts them back

    def __enter__(self) -> None:
        from cad_for_ai.pipeline.script_reads import _QUESTIONS, _swap

        _watch()
        with self.lock:
            for owner, name, _ in () if self.runs else _QUESTIONS:
                _swap(self.back, owner, name, self.stopping(getattr(owner, name)))
            self.runs += 1

    def __exit__(self, *_: object) -> None:
        with self.lock:
            self.runs -= 1
            if not self.runs:
                self.back.close()

    @staticmethod
    def stopping(question: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(question)
        def ask(*args: Any, **kwargs: Any) -> Any:
            ws = _OWN_CODE.get()
            if ws is not None and _caller() != "posixpath":  # os.path.realpath asks about every link on the way
                path = args[0] if args else kwargs.get("path")
                refuse(ws, path)
                bring(ws, path)
            return question(*args, **kwargs)

        return ask


_WATCHED = _Watched()


def _caller() -> str:
    """The module that calls the function which asks here."""
    return str(sys._getframe(2).f_globals.get("__name__", ""))


@functools.cache
def _watch() -> None:
    """Let this process ask `refuse` before own code opens, moves or deletes a file. Python tells an audit hook. Nobody
    can remove that again: it does nothing unless own code of a check runs. The CAD libraries open files in C++, so their
    functions are wrapped as for a design script."""
    from cad_for_ai.pipeline.script_reads import COPIES, FILE_EVENTS, NATIVE_FILES, REMOVALS, ScriptReads, writes

    running = _OWN_CODE.get

    def hook(event: str, args: tuple[Any, ...]) -> None:
        ws = running()
        if ws is None:
            return
        if event in FILE_EVENTS or event in REMOVALS:
            if event in REMOVALS and any(isinstance(fd, int) and fd >= 0 for fd in args[1:]):
                return  # the name belongs to a folder that is known by a number only: shutil.rmtree has named it before
            paths = args[: 1 if event in ("open", "shutil.rmtree") else 2]
            for path in paths:
                refuse(ws, path)
                bring(ws, path)
            if event in REMOVALS:
                keep(ws, args[0])
            if event == "shutil.rmtree":
                forget(ws, args[0])
            elif event != "open" or writes(*args[1:3]):
                for path in paths[1:] if event in (*COPIES, "os.symlink") else paths:
                    goes_to(ws, path, deletes=event == "os.remove")
        elif event in ("os.listdir", "os.scandir"):
            asks = _caller()
            if not asks.startswith(("_frozen", "importlib", "pkgutil")):
                # An entry of os.scandir tells the size and the time of the file. glob, os.walk and pathlib hand on names.
                entries = event == "os.scandir" and asks.partition(".")[0] not in sys.stdlib_module_names
                refuse_list(ws, args[0], entries=entries)

    class NativeFiles(ScriptReads):
        """Wraps the functions as ScriptReads does, and notes nothing."""

        def __init__(self) -> None:
            for name, functions in NATIVE_FILES.items():
                self._wrap(sys.modules.get(name), functions)

        def find_spec(self, name: str, path: Any = None, target: Any = None) -> Any:
            """Python looks for a library that is not loaded yet."""
            if name != "OCP" and name not in NATIVE_FILES:
                return None
            others = [finder for finder in sys.meta_path if finder is not self and hasattr(finder, "find_spec")]
            spec = next((spec for finder in others if (spec := finder.find_spec(name, path, target))), None)
            if spec is not None and spec.loader is not None:
                self.observe(name, spec.loader)
            return spec

        def _quiet(self) -> bool:
            return running() is None

        def _noting(self, what: str) -> Any:
            return contextlib.nullcontext()

        def look(self, path: Any, *_: Any, **__: Any) -> None:
            refuse(running(), path)
            bring(running(), path)

        def _change(self, path: Any) -> None:
            self.look(path)
            goes_to(running(), path)

    sys.addaudithook(hook)
    sys.meta_path.insert(0, NativeFiles())  # type: ignore[arg-type]


def refuse(ws: Workspace | None, path: Any, did: str | None = None, who: str | None = None) -> None:
    """Stop code that is about to use the file `path` of the project without the toolkit, when the check around it has
    written that file in a place apart. The project has another file of that name, or none. The reason says `who` (else
    the running op) `did` what."""
    left = None
    if ws is not None and isinstance(path, (str, bytes, os.PathLike)):
        with contextlib.suppress(OSError, ValueError):  # what is no path fails by itself
            left = _apart(ws, os.fsdecode(path))
    if ws is None or left is None:
        return
    name, folder = as_named(left), "/".join(left.split("/")[:3])
    beside = as_named(ws.rel(os.fsdecode(path))) != ws.rel(os.fsdecode(path))
    did = did or f"looked for it {'beside another file of the check' if beside else 'in the project'}"
    _stop(f"{name}: this check has written its own {os.path.basename(name)}, which lies in {folder}; {_who(who)} {did}")


def _who(who: str | None) -> str:
    from cad_for_ai.core.execute import calls_around

    return who or calls_around()[-1].split(" ")[0]


def refuse_list(ws: Workspace, folder: Any, who: str | None = None, *, entries: bool = False) -> None:
    """The same for a list of the files in `folder`: when it lacks one that the check has written elsewhere, or one that
    only the project has beside a file of the check, or when its `entries` tell about more than names. Code that looks
    through the whole project comes to the folders of all places: there it does not expect the files."""
    from cad_for_ai.core.cache import value_digest
    from cad_for_ai.pipeline.script_reads import _state

    files = _files(ws) if not isinstance(folder, int) else {}  # else the folder is open already
    if not files:
        return
    folder, run = os.path.abspath(os.fsdecode(folder or ".")), reads.recorder()
    if isinstance(run, reads.Deps) and os.path.basename(folder) == ws.state.name:
        run.searched = True
    if getattr(run, "searched", False) and _FOLDER.search(os.path.join(folder, "")):
        return
    here = name_of(ws, os.path.join(folder, "x"))[:-1]
    with own_code(None):
        for name, left in files.items():
            file = name.removeprefix(here)
            first = file.partition("/")[0]
            if file == name or not (ws.root / left).is_file():
                continue
            if (entries and file == first) or _state(os.path.join(folder, first)) is None:
                refuse(ws, os.path.join(folder, file), "listed a folder that does not hold it", who)
        beside = _given(ws, os.path.join(folder, "x"))
        if beside is None or _folder(ws, beside) not in {_folder(ws, left) for left in files.values()}:
            return
        own = in_project(ws, os.path.join(folder, "x")).parent
        for file in Path(folder).iterdir() if _state(folder) == reads.FOLDER else ():
            state = _state(str(file))
            unknown = isinstance(state, list) and name_of(ws, file) not in files and not _made_now(ws, file)
            if unknown and state != _state(str(own / file.name)):
                with _or_stop(ws.rel(own / file.name)):
                    file.unlink()  # an earlier run of the case has left it
        for name in reads.folder_names(own):
            if name_of(ws, own / name) not in files and _state(os.path.join(folder, name)) is None:
                _stop(
                    f"{ws.rel(own / name)}: only the project has this file; {_who(who)} listed the folder "
                    f"{'/'.join(beside.split('/')[:3])}, where the check keeps its own",
                    "list the folder in the project before the export, and ask ctx.workspace.path_in for each file",
                )
        reads.record(f"folder:{ws.rel(own)}", value_digest(names_in(ws, own)))


def bring(ws: Workspace | None, path: Any) -> None:
    """Somebody's own code is about to look at the file or folder `path` beside a file of the check: let it find what the
    project has there."""
    if ws is None or not isinstance(path, (str, bytes, os.PathLike)):
        return
    with contextlib.suppress(ValueError):  # what is no path fails by itself
        left = _unwritten(ws, os.fsdecode(path))
        with own_code(None):
            if left is not None and not _made_now(ws, ws.root / left):
                as_in_project(ws, left)


def as_in_project(ws: Workspace, left: str) -> None:
    """Put at the place `left` what the running call finds under its name so far: the file with its time and its sidecar, an
    empty folder for a folder, or nothing, because an earlier run of the case can have left a file there. What the
    running op answers depends on that from now on."""
    from cad_for_ai.core.cache import dep_digest
    from cad_for_ai.core.workspace import atomic_write, read_bytes
    from cad_for_ai.pipeline.script_reads import _state

    named = in_project(ws, ws.root / left)
    key, own = f"file:{ws.rel(named)}", seen(ws, named)
    reads.record(key, dep_digest(key, ws) or reads.UNSURE)
    for end in ("", _EXPORTS[0]):
        here, there = Path(f"{ws.root / left}{end}"), Path(f"{own}{end}")
        has, wanted = _state(str(here)), _state(str(there))
        with _or_stop(ws.rel(named)), long_paths(ws, left):
            if wanted == reads.FOLDER:
                here.mkdir(parents=True, exist_ok=True)
            elif wanted is not None and has != wanted:
                atomic_write(here, read_bytes(there))
                os.utime(here, ns=(wanted[1], wanted[1]))
            elif wanted is None and isinstance(has, list):
                here.unlink(missing_ok=True)


@contextlib.contextmanager
def _or_stop(name: str) -> Iterator[None]:
    """Around the work on the check's copy of the project's file `name`. Own code takes an OSError for a missing file."""
    try:
        yield
    except OSError as err:
        _stop(
            f"{name}: the check could not make or delete its copy of this file: {err.strerror or type(err).__name__}",
            "close the program that has the file open, then run the check again",
        )


def goes_to(ws: Workspace | None, path: Any, *, deletes: bool = False) -> None:
    """Somebody's own code is about to write the file `path`, or it `deletes` it. When nothing is there yet, the file is its
    own (`keep`). Beside a file of the check it is one of the check from now on. In the user's own run an export makes its
    folder, so that is there for a file that the code puts beside it by its name."""
    from cad_for_ai.core.execute import take_names
    from cad_for_ai.pipeline.script_reads import _state

    if ws is None or not isinstance(path, (str, bytes, os.PathLike)):
        return
    path, made = os.fsdecode(path), getattr(reads.recorder(), "made", None)
    left = _unwritten(ws, path)
    if left is not None:
        take_names(ws, {name_of(ws, path): left})
    if made is not None and _state(path) is None:
        made.add(_in_its_folder(path))
    folder, files = os.path.dirname(os.path.abspath(path)), _files(ws)
    if files and not deletes and _state(folder) is None:
        here = name_of(ws, os.path.join(folder, "x"))[:-1]
        if any(name.startswith(here) for name in files):
            os.makedirs(folder, exist_ok=True)


def _in_its_folder(path: Any) -> str:
    """The full path of a file or a link, one for every way to write it."""
    folder, name = os.path.split(os.path.abspath(os.fsdecode(path)))
    return os.path.normcase(os.path.join(_real(folder), name))


def keep(ws: Workspace, path: Any, who: str | None = None) -> None:
    """Stop somebody's own code that is about to delete the file or folder `path` or to move it away, when that is or holds
    a file of the project which was there before the case began and which the toolkit exports. What the code has made
    itself, or a program or another step meanwhile, is left to it, and so are files of other kinds (logs, caches)."""
    from cad_for_ai.core.registry import active
    from cad_for_ai.pipeline.script_reads import _state

    made = getattr(reads.recorder(), "made", ())
    with own_code(None):
        endings = (*_EXPORTS, *(key for key in active().extension_keys("writer") if key[0] == "."))
        root, state = (os.path.normcase(_real(folder)) + os.sep for folder in (ws.root, ws.state))
        full = Path(os.path.abspath(os.fsdecode(path)))
        for file in [full, *(full.rglob("*") if full.is_dir() else ())]:
            if not file.name.lower().endswith(endings):
                continue
            here, found = _in_its_folder(file), _state(str(file))
            if not here.startswith(root) or here.startswith(state) or here in made:
                continue
            if isinstance(found, list) and not _began(ws) < found[1] <= _latest(ws):
                _stop(
                    f"{ws.rel(file)}: {_who(who)} would delete or move it, and a check changes no file of the project",
                    "leave the deletion out: an export replaces the file by itself",
                )


def forget(ws: Workspace, folder: Any, who: str | None = None) -> None:
    """Somebody's own code deletes a whole folder: what the check has written below it goes as well, wherever it lies."""
    folder = os.path.abspath(os.fsdecode(folder))
    if _given(ws, os.path.join(folder, "x")) is not None:
        refuse_list(ws, folder, who)  # the folder of the project can hold more
    here, names = name_of(ws, os.path.join(folder, "x"))[:-1], ws.private or {}
    with own_code(None):
        for name, left in _files(ws).items():
            if name.startswith(here):
                (ws.root / left).unlink(missing_ok=True)
                names.pop(name, None)


def _stop(msg: str, fix: str | None = None) -> NoReturn:
    info = code_info(APART)
    err = CadError(APART, msg, fix or (info.fix if info is not None else None))
    note(err)
    raise err


def note(err: CadError) -> None:
    """Note a refusal in the run of the op that made the refused call: it can come from another process."""
    if err.code == APART:
        reads.record(f"{_NOTE}{err.msg}\n{err.fix}", reads.UNSURE)


def stop_if_refused(read: Mapping[str, str]) -> None:
    """Fail with the first refusal among the dependencies of a run. Whatever the code has answered without the file, or
    whatever has failed without it, says nothing about the part."""
    for key in read:
        if key.startswith(_NOTE):
            raise CadError(APART, *key.removeprefix(_NOTE).split("\n", 1))
