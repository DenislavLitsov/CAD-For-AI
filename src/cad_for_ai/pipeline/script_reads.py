"""What a design script reads while it runs (the child process of model.script), so that its stored answer is used again
only while all of it is unchanged (section 4.12).

- Files: Python reports every file it opens, copies, moves or deletes to an audit hook. The CAD libraries open theirs in
  C++, where no hook sees them, so their readers and writers are wrapped (NATIVE_FILES), and so are the questions about
  a file (os.path.exists, os.stat, Path.is_file ...).
- Names in the design's own texts and params that look like a file (one that a reader this module does not know may
  open): the file, or that it is not there.
- The sources of the design, wherever they lie, and the places where a module of an imported name would be found first.
  Installed packages count by their version.
- Folders whose content the script lists. A search of the whole project passes over the toolkit's own records.
- What the toolkit reads for the script (cad.load, cad.call, on any thread): models by name, settings, profiles, inner
  ops (core.reads.recording).

An answer is stored when a fresh run would find what this one found. What the script made, changed or removed itself
before it looked is its own work and the same in every run. But when it changed something after it had looked (it
counts up a number in a file, uses up its input, numbers its files after those in the folder), the next run finds
something else, and the answer is not stored.

Files the script writes are kept with their final content: when one is deleted or changed, the script runs again. A
script that starts a program, opens a network connection or uses a library of BLIND_LIBRARIES is never answered from the
store: what it read there is not seen. The clock, file times, random numbers and environment variables are not followed,
nor are files of the operating system, nor what a script learns from an error it catches when it moves, creates or
deletes a file (that the target of a rename exists).
"""

from __future__ import annotations

import ast
import contextlib
import contextvars
import functools
import glob
import hashlib
import os
import re
import stat
import sys
import tempfile
import threading
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from cad_for_ai.core import paths
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.reads import ABSENT, FOLDER, UNSURE, Deps, folder_names, note, recording

__all__ = [
    "BLIND_LIBRARIES",
    "COPIES",
    "FILE_EVENTS",
    "NATIVE_FILES",
    "REMOVALS",
    "ScriptReads",
    "record_reads",
    "writes",
]

# Module -> (class, method) of the functions that take the name of a file and read or write it outside Python ("" for a
# function of the module). Those that write have "Write" or "Save" in their name.
NATIVE_FILES: Mapping[str, tuple[tuple[str, str], ...]] = {
    "OCP.XSControl": (("XSControl_Reader", "ReadFile"),),  # IGES, and STEP where it has no own ReadFile
    "OCP.STEPControl": (("STEPControl_Reader", "ReadFile"), ("STEPControl_Writer", "Write")),
    "OCP.STEPCAFControl": (
        ("STEPCAFControl_Reader", "ReadFile"),
        ("STEPCAFControl_Reader", "Perform"),
        ("STEPCAFControl_Writer", "Write"),
        ("STEPCAFControl_Writer", "Perform"),
    ),
    "OCP.IGESControl": (("IGESControl_Writer", "Write"),),
    "OCP.IGESCAFControl": (
        ("IGESCAFControl_Reader", "ReadFile"),
        ("IGESCAFControl_Reader", "Perform"),
        ("IGESCAFControl_Writer", "Perform"),
    ),
    "OCP.BRepTools": (("BRepTools", "Read_s"), ("BRepTools", "Write_s")),
    "OCP.BinTools": (("BinTools", "Read_s"), ("BinTools", "Write_s")),
    "OCP.StlAPI": (("StlAPI_Reader", "Read"), ("StlAPI", "Read_s"), ("StlAPI_Writer", "Write"), ("StlAPI", "Write_s")),
    "OCP.RWStl": (("RWStl", "ReadFile_s"),),
    "OCP.RWGltf": (("RWGltf_CafWriter", "__init__"),),
    "OCP.RWMesh": (("RWMesh_CafReader", "Perform"),),  # glTF, OBJ
    "OCP.VrmlAPI": (("VrmlAPI_Writer", "Write"), ("VrmlAPI", "Write_s")),
    "OCP.TDocStd": (("TDocStd_Application", "Open"), ("TDocStd_Application", "SaveAs")),  # XBF
    "OCP.Font": (("Font_FontMgr", "CheckFont"),),
    "lib3mf.Lib3MF": (("Reader", "ReadFromFile"), ("Writer", "WriteToFile")),
    "PIL._imagingft": (("", "getfont"),),
}
_OCP_STRINGS = {"TCollection_AsciiString": "ToCString", "TCollection_ExtendedString": "ToExtString"}
# Libraries that open files by name where neither the hook nor the table sees it. One counts when the design imports it,
# or when a library loads it while it works for the design; not when a library loads it for its own use (trimesh and
# lxml). With those of _ANY_CODE a source can call anything, so they count in the design's own sources only.
BLIND_LIBRARIES = frozenset(
    "FreeCAD OCC cascadio cv2 duckdb fiona gmsh h5py ifcopenshell igl lxml netCDF4 netgen open3d osgeo polars pxr "  # noqa: SIM905
    "pyarrow pymeshlab pyogrio rasterio rhino3dm tables vtk vtkmodules win32com".split()
)
_ANY_CODE = frozenset(("cffi", "ctypes"))

# What a script can ask about a file without opening it: (owner, function, the os.path question it asks). The ones
# without a question tell its size too, so they count like reading it.
_QUESTIONS: tuple[tuple[Any, str, str | None], ...] = (
    (os.path, "exists", "exists"),
    (os.path, "isdir", "isdir"),
    (os.path, "isfile", "isfile"),
    (os.path, "lexists", "lexists"),
    (Path, "exists", "exists"),
    (Path, "is_dir", "isdir"),
    (Path, "is_file", "isfile"),
    (Path, "stat", None),  # Python 3.10 keeps an os.stat of its own there
    (os, "access", None),
    (os, "lstat", None),
    (os, "stat", None),
)
COPIES = ("_winapi.CopyFile2", "os.link", "shutil.copyfile")
_FOLDERS = ("os.mkdir", "os.rmdir", "shutil.rmtree")
_LISTING = ("os.listdir", "os.scandir")
_ELSEWHERE = (
    "_winapi.CreateProcess",
    "os.exec",
    "os.fork",
    "os.posix_spawn",
    "os.spawn",
    "os.startfile",
    "os.system",
    "socket.__new__",
    "subprocess.Popen",
)
# The arguments of these begin with the names of files.
FILE_EVENTS = frozenset(("open", "os.remove", "os.rename", "os.symlink", "os.truncate", "sqlite3.connect", *COPIES))
REMOVALS = ("os.remove", "os.rename", "shutil.rmtree")  # what the first one names is gone afterwards
_EVENTS = FILE_EVENTS | {*_FOLDERS, *_LISTING, *_ELSEWHERE}
_FILE_TEXT = re.compile(r"[^\x00-\x1f<>|?*\"]{1,200}\.(?:[A-Za-z][A-Za-z0-9]{0,7}|3mf)")
_PACKAGES = re.compile(r"(.*[\\/](?:site|dist)-packages)[\\/]", re.IGNORECASE)
# The parts of Python that look for modules and load them. (importlib.resources is not among them: it reads the data of a
# package for whoever asks.)
_IMPORTING = re.compile(r"<frozen (?:importlib|zipimport)|.*[\\/]importlib[\\/](?:__init__\.py|util\.py|metadata\b)")
# More parts of Python that import a module whose name they are given (functools stands between those of importlib).
_BY_NAME = re.compile(r"<frozen runpy|.*[\\/](?:importlib[\\/].*|functools|pkgutil|runpy)\.py$")
_TOOLKIT = os.path.normcase(str(Path(__file__).resolve().parent.parent)) + os.sep
_WRITING = os.O_WRONLY | os.O_RDWR | os.O_CREAT
_EMPTYING = os.O_TRUNC | os.O_EXCL
_stat = os.stat  # the real one, also while the questions of a script are watched


def _state(path: str) -> Any:
    """What is at `path`: [size, mtime_ns] of a file, FOLDER, or None for nothing."""
    try:
        st = _stat(path)
    except (OSError, ValueError):
        return None
    return FOLDER if stat.S_ISDIR(st.st_mode) else [st.st_size, st.st_mtime_ns]


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def _absolute(path: Any) -> str:
    """The full path of what a script names. Windows drops "folder/.." from a path before it looks for the file. Other
    systems go into the folder first: it can be a link to one somewhere else, and while it is missing there is nothing
    behind it, so the folder is what the script looks for in vain."""
    text = os.fsdecode(path)
    if os.name != "nt" and os.pardir in text.split(os.sep):
        folder, name = os.path.split(text)
        try:
            text = os.path.join(os.path.realpath(folder, strict=True), name)
        except OSError as err:
            text = err.filename or folder
    return os.path.abspath(text)


def _database(address: str) -> str:
    """The path in the address of an SQLite database ("sizes.db", "file:sizes.db?mode=ro", "file:///D:/sizes.db")."""
    if not address.startswith("file:"):
        return address
    return re.sub(r"^/+(?=[A-Za-z]:)", "", unquote(address[5:].partition("?")[0]))


def writes(mode: Any, flags: Any) -> bool:
    """Whether a file that Python opens so can be written: the arguments of the event `open` behind the path."""
    return any(c in mode for c in "wax+") if isinstance(mode, str) and mode else bool(int(flags or 0) & _WRITING)


def _is_compiled(path: str) -> bool:
    """Whether Python keeps a compiled module at `path`."""
    return os.path.basename(os.path.dirname(path)) == "__pycache__"


def _below(folders: Sequence[Any]) -> tuple[str, ...]:
    """The prefixes of the paths inside `folders`, as they are written and with links resolved."""
    real = [form(str(f)) for f in folders if f for form in (os.path.abspath, os.path.realpath)]
    return tuple({os.path.normcase(path).rstrip(os.sep) + os.sep for path in real})


def _swap(stack: contextlib.ExitStack, owner: Any, name: str, new: Any) -> None:
    """Put `new` in the place of owner.name until `stack` ends, also where Python keeps the function under another
    name (Path.glob asks os.path.lexists through a class of the glob module) and where it lists what a function can do
    (shutil asks os.supports_follow_symlinks for os.stat)."""
    old = getattr(owner, name)
    places = [(owner, name, old, new)]
    for cls in vars(glob).values():
        for key, kept in vars(cls).items() if isinstance(cls, type) else ():
            if getattr(kept, "__func__", kept) is old:  # a static method
                places.append((cls, key, kept, staticmethod(new)))
    for place, key, before, after in places:
        setattr(place, key, after)
        stack.callback(setattr, place, key, before)
    for group in ("supports_dir_fd", "supports_effective_ids", "supports_fd", "supports_follow_symlinks"):
        functions = getattr(os, group, ())
        if old in functions:
            functions.add(new)
            stack.callback(functions.discard, new)


class ScriptReads:
    """What the code run inside `watching()` reads; `report()` lists it (JSON-safe). `root` is the workspace, `folder`
    the script's own, `work` the folder of the job (its results are no files of the design). `check` is the workspace
    when the script runs inside a check, where core.check_files has the say on the files that it goes to."""

    check: Any = None

    def __init__(self, root: Path, folder: Path, work: Path) -> None:
        self.root = root
        self.folder = folder
        self.found: dict[str, Any] = {}  # path -> what was there when the design first looked (_state)
        self.read: set[str] = set()  # of these, the files it looked into
        self.answers: dict[str, dict[str, bool]] = {}  # path -> the os.path questions it asked, with the answers
        self.changed: dict[str, Any] = {}  # file it wrote, replaced or deleted -> what it had found there (_before)
        self.folders: set[str] = set()  # folders it made or removed
        self.new: set[str] = set()  # of these, the ones that were not there before
        self.cleared: tuple[str, ...] = ()  # the paths below these it removed all at once
        self.listed: dict[str, tuple[list[str], list[str]]] = {}  # folder -> names in it, and its own among them
        self.passed: set[str] = set()  # folders of the toolkit's records that a search has come to (_is_record)
        self.imports: set[str] = set()  # modules the design asked for, also in vain
        self.itself: set[str] = set()  # files of the project that the design went to without the toolkit
        self.unseen: set[str] = set()  # why the reads cannot be complete
        self.deps = Deps(str(root))
        self._own = _below([root, folder])
        self._state = _below([root / ".cadforai"])
        self._outputs = _below([root / ".cadforai" / "out"])
        # Of Python's folder only the library is Python's (and its packages, see _PACKAGES): the project folder can be
        # the folder of the environment, or lie in it, and a design can keep files there as well.
        library = [os.path.dirname(tempfile.__file__), os.path.join(sys.base_prefix, "DLLs")]
        windows = os.name == "nt"
        system = ["/dev", "/etc", "/lib", "/proc", "/sys", "/usr", "/Library", "/System"]
        system = [os.environ.get("SYSTEMROOT")] if windows else system
        devices = ("\\\\.\\",) if windows else ()  # such as NUL
        self._others = (_TOOLKIT, *_below([work, *library]), *self._apart(system), *devices)  # no files of a design
        self._prefixes = self._apart([sys.prefix, sys.base_prefix])  # on sys.path, but no places for modules
        home = os.path.expanduser("~")
        self._private = _below(  # where libraries keep settings, caches and temporary files
            [tempfile.gettempdir(), os.environ.get("APPDATA"), os.environ.get("LOCALAPPDATA")]
            + [os.path.join(home, name) for name in (".cache", ".config", ".local", "Library")]
        )
        self._settings = _below([paths.config_dir(), paths.cache_dir(), paths.data_dir(), paths.state_dir()])
        self._path = list(sys.path)
        self._added: tuple[list[Any], tuple[str, ...]] = ([], ())  # what the script put on sys.path, as prefixes
        self._active = False
        self._busy = threading.local()
        self._kinds: dict[str, str] = {}  # source file of a stack frame -> what it belongs to

    def _apart(self, folders: Sequence[Any]) -> tuple[str, ...]:
        """The prefixes of `folders` without those that hold the project, such as /usr for /usr/src/app: these hold
        files of designs as well."""
        return tuple(path for path in _below(folders) if not any(own.startswith(path) for own in self._own))

    # -- watching ------------------------------------------------------------------------------------------------
    @contextlib.contextmanager
    def watching(self) -> Iterator[None]:
        """Watch the code run inside the block (once per process: an audit hook cannot be removed again)."""
        sys.addaudithook(self._hook)
        with contextlib.ExitStack() as stack:
            stack.enter_context(recording(self.deps))
            for owner, name, question in _QUESTIONS:
                _swap(stack, owner, name, self._asking(getattr(owner, name), question))
            start = threading.Thread.start

            def start_here(thread: threading.Thread) -> None:
                """A thread knows what the code that starts it knows: where to record, the defaults of a recipe."""
                thread.run = functools.partial(contextvars.copy_context().run, thread.run)  # type: ignore[method-assign]
                start(thread)

            _swap(stack, threading.Thread, "start", start_here)
            self._active = True
            try:
                yield
            finally:
                self._active = False

    def _quiet(self) -> bool:
        return not self._active or getattr(self._busy, "on", False)

    @contextlib.contextmanager
    def _noting(self, what: str) -> Iterator[None]:
        """Around the notes on one event: they must never disturb the script, and are not watched themselves."""
        self._busy.on = True
        try:
            yield
        except CadError:  # _stop
            raise
        except Exception as exc:  # noqa: BLE001 - what could not be noted is missing in the list
            self.unseen.add(f"{what}: {type(exc).__name__}")
        finally:
            self._busy.on = False

    def _asking(self, fn: Any, question: str | None) -> Any:
        """`fn(path, ...)`, one of _QUESTIONS; a design that asks about a file depends on the answer."""

        @functools.wraps(fn)
        def ask(*args: Any, **kwargs: Any) -> Any:
            path = args[0] if args else kwargs.get("path")
            if self._quiet() or not isinstance(path, (str, bytes, os.PathLike)) or kwargs.get("dir_fd") is not None:
                return fn(*args, **kwargs)
            answer = None
            if self.check is not None:
                with self._noting(fn.__name__):  # before it has an answer
                    self._stop(_absolute(path))
            if question is not None:
                self._busy.on = True  # the function asks os.stat itself
                try:
                    answer = fn(*args, **kwargs)
                finally:
                    self._busy.on = False
            with self._noting(fn.__name__):
                full = _absolute(path)
                if not self._is_record(full) and self._caller() == "design":
                    self.look(full, question, bool(answer))
            return answer if question is not None else fn(*args, **kwargs)

        return ask

    def _hook(self, event: str, args: tuple[Any, ...]) -> None:
        if event in _EVENTS and not self._quiet():
            with self._noting(event):
                self._see(event, args)

    def sought(self, name: str, places: Any, origin: str | None) -> None:
        """Python looks for module `name` in the folders `places` (those of its package, else sys.path) and has found it
        at `origin`, or nowhere; the finder of the worker calls this. When the design asks, by import,
        importlib.import_module or find_spec, the folders up to that one count: a module that somebody puts there later
        is found first."""
        if self._quiet():
            return
        with self._noting("import"):
            asker: Any = sys._getframe(2)  # who made the finder look
            while asker is not None and self._imports_for_others(str(asker.f_code.co_filename)):
                asker = asker.f_back
            if name.startswith("multiprocessing.popen_"):  # it loads the way to start a process when it starts one
                self.unseen.add("multiprocessing")
            if name in BLIND_LIBRARIES and origin and self._caller(asker) == "design":
                self.unseen.add(name)
            if self._caller(asker, importing=True) != "design":
                return
            self.imports.add(name)
            found = _absolute(origin or "")  # the module, or the __init__ file in the folder of the package
            home = os.path.dirname(os.path.dirname(found) if os.path.basename(found).startswith("__init__.") else found)
            for folder in map(_absolute, list(sys.path if places is None else places)):
                if folder.endswith(".zip") or os.path.normcase(folder) + os.sep in self._prefixes:
                    continue  # a zip counts with its content, and nobody keeps modules in the folder of Python
                module = os.path.join(folder, name.rpartition(".")[2])
                for file in (os.path.join(module, "__init__.py"), f"{module}.py", *(() if origin else (module,))):
                    self.look(file)
                if origin and folder == home:
                    return

    def _see(self, event: str, args: tuple[Any, ...]) -> None:
        if event in _LISTING:
            if not isinstance(args[0], int) and self._caller() == "design":  # a number: a folder opened before
                self._list("." if args[0] is None else args[0], entries=event == "os.scandir")
        elif event in _ELSEWHERE:
            if self._caller() == "design":
                self.unseen.add(event)
        elif isinstance(args[0], (str, bytes, os.PathLike)):
            paths = [_absolute(a) for a in args[:2] if isinstance(a, (str, bytes, os.PathLike))]
            if event == "open":
                self._opened(paths[0], args[1], args[2])
            elif event == "sqlite3.connect":
                self._opened(_absolute(_database(os.fsdecode(args[0]))), "r+")
            elif event in COPIES:
                self.look(paths[0])
                self._change(paths[1])
            elif event == "os.truncate":
                self._opened(paths[0], "r+")
            elif not any(isinstance(fd, int) and fd >= 0 for fd in args[2 if event == "os.mkdir" else 1 :]):
                self._moved(event, paths)  # else the names belong to a folder that is known by a number only

    def _opened(self, path: str, mode: Any, flags: Any = 0) -> None:
        text, flags = mode if isinstance(mode, str) else "", int(flags or 0)
        empty = ("w" in text or "x" in text) if text else bool(flags & _EMPTYING)
        if _is_compiled(path):  # the module it was compiled from counts
            if not writes(mode, flags) and path.endswith(".pyc") and not self._installed(path):
                import importlib.util

                self.look(importlib.util.source_from_cache(path))
            return
        if not empty:
            self.look(path)
        if writes(mode, flags):
            self._change(path)

    def _moved(self, event: str, paths: list[str]) -> None:
        """Files and folders the script moves, makes or removes."""
        path = paths[0]
        if _is_compiled(path):  # Python puts it in place
            return
        if self.check is not None and event in REMOVALS:
            from cad_for_ai.core import check_files

            self._stop(path)
            check_files.keep(self.check, path, who="the script")
            if event == "shutil.rmtree":
                check_files.forget(self.check, path, who="the script")
        if event == "os.rename":  # also the usual way to write a file at once
            if _state(path) != FOLDER:
                self.look(path)
                self._change(path)
                self._change(paths[1])
            elif not self._foreign(path):
                if path not in self.folders:
                    self.unseen.add("a folder it moved")
                inside = [p for p in self.changed if p.startswith(path + os.sep)]
                self.changed.update((paths[1] + p[len(path) :], None) for p in inside)
                self.folders.update(paths)
        elif event == "os.remove":
            if not self._is_cleared(path):
                self._change(path, deletes=True)
        elif event == "os.symlink":
            self._change(paths[1])
        elif event == "os.mkdir":
            if _state(path) is None:
                looked = path in self.listed or any(p.startswith(path + os.sep) for p in self.found)
                if path not in self.folders and not looked:
                    self.new.add(path)
                self.folders.add(path)
        else:
            self.folders.add(path)
            if event == "shutil.rmtree":
                self.cleared += (os.path.normcase(path) + os.sep,)
            if path in self.new:  # it came and went with the run, and with it what others have put there
                self.listed.pop(path, None)
                for notes in (self.found, self.changed, self.listed):
                    for inside in [p for p in notes if p.startswith(path + os.sep)]:
                        del notes[inside]
                if not self._is_cleared(path):  # it was not there: somebody else may make one of that name
                    self.found[path] = None
                    self.read.add(path)

    def _list(self, folder: Any, *, entries: bool) -> None:
        path = _absolute(folder)
        self._stop(path, listed=True)
        if path in self.listed and not entries:
            return
        if self._is_record(path):
            self.passed.add(path)
            if os.path.normcase(path) + os.sep in self._state:
                self.look(os.path.join(path, "out"))  # it comes with the first file that the toolkit puts out
            return
        if self._foreign(path + os.sep) or self._is_cleared(path + os.sep):
            return
        names = folder_names(path)
        if not names:
            self.look(path)  # the names of a missing folder are the same
        if path not in self.listed:
            own = [os.path.basename(p) for p in (*self.changed, *self.folders) if os.path.dirname(p) == path]
            self.listed[path] = (names, own)
        if entries and self._caller(importing=True) == "design":  # an entry of os.scandir tells its size by itself
            for name in names:
                self.look(os.path.join(path, name))

    def _is_record(self, path: str) -> bool:
        """Whether a search of the project has come to `path` among the toolkit's own records (results, logs, stored
        models): it had listed the project folder, met .cadforai there and went on from folder to folder. Every call
        adds to them, and they are no part of a design, unless the script asks for them by name or opens one. What the
        toolkit puts out for others (.cadforai/out) counts like any file."""
        name = os.path.normcase(path) + os.sep
        if not name.startswith(self._state) or name.startswith(self._outputs):
            return False
        above = os.path.dirname(path)
        return above in (self.listed if name in self._state else self.passed)

    def _is_cleared(self, path: str) -> bool:
        return os.path.normcase(path).startswith(self.cleared)

    def look(self, path: Any, question: str | None = None, answer: bool = False, *, named: bool = False) -> None:
        """Note what the design finds at `path`: what a file holds, or only the `answer` to a `question`. With `named`
        a text of the design names the file."""
        full = _absolute(path)
        if not named:
            self._stop(full)
        if full in self.changed or full in self.folders or self._is_cleared(full):
            return  # its own work
        if full not in self.found:
            if self._foreign(full, named=named):
                return
            if os.path.normcase(full).startswith(self._state) and self._caller() == "toolkit":
                return  # the workspace's own records: what they were read for is in `deps`
            self.found[full] = _state(full)
        if question is None:
            self.read.add(full)
        else:
            self.answers.setdefault(full, {}).setdefault(question, answer)
        own = not named and full not in self.itself and os.path.normcase(full).startswith(self._own)
        if own and self._caller() == "design":
            self.itself.add(full)

    def _stop(self, path: str, *, listed: bool = False) -> None:
        """Inside a check: the script is about to use or to list `path`. It is stopped, or finds what the project has."""
        if self.check is None:
            return
        from cad_for_ai.core import check_files

        if listed:
            check_files.refuse_list(self.check, path, who="the script")
            return
        check_files.refuse(self.check, path, who="the script")
        if self._caller() == "design":
            check_files.bring(self.check, path)

    def _change(self, path: str, *, deletes: bool = False) -> None:
        """The script writes, replaces or deletes the file `path` now."""
        self._stop(path)
        if self.check is not None and self._caller() == "design":
            from cad_for_ai.core import check_files

            check_files.goes_to(self.check, path, deletes=deletes)
        if path in self.changed or os.path.normcase(path).startswith(self._state) or self._foreign(path):
            return
        if _state(path) != FOLDER:  # tempfile opens the folder before it has a name for its file
            self.changed[path] = self._before(path)

    def _before(self, path: str) -> Any:
        """What the design had found at `path` before it changes it: the digest of what it read, else the answers to
        its questions; None when it had not looked."""
        if path not in self.found:
            return None
        state = self.found.pop(path)
        if path not in self.read:
            return self.answers[path]
        if state is None or state == FOLDER:
            return state or ABSENT
        return _sha256(path) if _state(path) == state else UNSURE

    def is_design(self, path: str) -> bool:
        """Whether a source file belongs to the design: any that is not installed, wherever it lies."""
        return not self._installed(os.path.abspath(path))

    def is_own(self, path: str) -> bool:
        """Whether a source file was written for this design: it lies in the workspace, or in a folder that the script
        has put on its path. The others are libraries in development (editable installs), which can be large."""
        added = [entry for entry in sys.path if entry not in self._path]
        if added != self._added[0]:
            self._added = (added, _below(added))
        full = os.path.abspath(path)
        return os.path.normcase(full).startswith(self._own + self._added[1]) and not self._installed(full)

    def _installed(self, path: str) -> bool:
        """Whether a file belongs to the system, Python, its packages or the toolkit, or to this job."""
        name = os.path.normcase(path)
        return name.startswith(self._others) or _PACKAGES.match(name) is not None

    def _foreign(self, path: str, *, named: bool = False) -> bool:
        """Whether a file is no part of the design: an installed one, or one that a library (while it is loaded) or the
        toolkit keeps for itself. Temporary and per-user folders hold files of a design as well."""
        if self._installed(path):
            return True
        name = os.path.normcase(path)
        if named or name.startswith(self._own) or name.endswith(".py"):
            return False
        if name.startswith(self._settings) and self._caller() == "toolkit":
            return True
        return name.startswith(self._private) and self._loading()

    def _loading(self) -> bool:
        """Whether a library does this while it is being loaded (not Python's import itself, for a module or the data of
        a package that the design asks for)."""
        frame, library = sys._getframe(1), False
        while frame is not None and (kind := self._kind(str(frame.f_code.co_filename))) not in ("design", "toolkit"):
            if kind == "import" and library:
                return True
            library = library or kind == "library"
            frame = frame.f_back
        return False

    def _caller(self, frame: Any = None, *, importing: bool = False) -> str:
        """Who does this: "design" (one of its sources, also through a library it calls or on a thread), "toolkit" or
        "import" (while a library is being loaded). With `importing`: who asks for it directly, "library" included."""
        frame = sys._getframe(1) if frame is None else frame
        while frame is not None:
            kind = self._kind(str(frame.f_code.co_filename))
            if kind in ("design", "toolkit") or kind == ("library" if importing else "import"):
                return kind
            frame = frame.f_back
        return "library" if importing else "design"  # a thread does not show who started it

    def _kind(self, filename: str) -> str:
        kind = self._kinds.get(filename)
        if kind is None:
            where = os.path.normcase(os.path.abspath(filename))
            if _IMPORTING.match(filename):
                kind = "import"
            elif filename.startswith("<frozen"):  # os, where os.walk is
                kind = "library"
            elif filename.startswith("<") or where == os.path.normcase(os.path.abspath(__file__)):
                kind = "none"
            elif where.startswith(_TOOLKIT):
                kind = "toolkit"
            else:
                kind = "design" if self.is_design(where) else "library"
            self._kinds[filename] = kind
        return kind

    def _imports_for_others(self, filename: str) -> bool:
        kind = self._kind(filename)
        return kind == "import" or (kind == "library" and _BY_NAME.match(filename) is not None)

    def observe(self, fullname: str, loader: Any) -> None:
        """Let `loader` wrap the native functions of module `fullname` once it is loaded (the finder of the worker
        calls it). OCP builds differ: its modules load one by one, or all with OCP itself."""
        if fullname != "OCP" and fullname not in NATIVE_FILES:
            return
        run = loader.exec_module

        def exec_module(module: Any) -> None:
            run(module)
            for name in NATIVE_FILES if fullname == "OCP" else (fullname,):
                self._wrap(sys.modules.get(name), NATIVE_FILES[name])

        loader.exec_module = exec_module

    def _wrap(self, module: Any, methods: Sequence[tuple[str, str]]) -> None:
        for owner, method in methods:
            cls = getattr(module, owner, None) if owner else module
            raw = vars(cls).get(method) if cls is not None else None
            if raw is None or getattr(raw, "_design_reads", False):
                continue
            fn = raw.__func__ if isinstance(raw, staticmethod) else raw
            see = self._change if any(word in owner + method for word in ("Write", "Save")) else self.look

            def observed(*args: Any, _fn: Any = fn, _see: Any = see, **kwargs: Any) -> Any:
                if not self._quiet():
                    with self._noting(_fn.__name__):
                        for value in (*args, *kwargs.values()):
                            text = _OCP_STRINGS.get(type(value).__name__)
                            text = value if text is None else getattr(value, text)()
                            if isinstance(text, (str, os.PathLike)):
                                _see(_absolute(text))
                return _fn(*args, **kwargs)

            wrapped = staticmethod(observed) if isinstance(raw, staticmethod) else observed
            wrapped._design_reads = True  # type: ignore[attr-defined]
            setattr(cls, method, wrapped)

    # -- the report ------------------------------------------------------------------------------------------------
    def report(self, script: Path, params: Mapping[str, Any], place: str) -> dict[str, Any]:
        """What was found, changed and listed, the installed packages, the toolkit's own dependencies, and why the
        list cannot be complete (empty when it is). `place` is where the text of the script lies."""
        files = [f for m in list(sys.modules.values()) if isinstance(f := getattr(m, "__file__", None), str)]
        asked, texts = set(self.imports), set(_strings(params))
        for source in sorted({str(script), *(f for f in files if self.is_design(f))}):
            self.look(source, named=True)
            for node in _nodes(place if source == str(script) else source) if self.is_own(source) else ():
                if isinstance(node, ast.Import):
                    asked.update(alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    asked.add(node.module)
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    texts.add(node.value)
        for text in texts:
            if _FILE_TEXT.fullmatch(text):
                for base in (self.folder, self.root):
                    self.look(base / text, named=True)
        places = [*files, *(f"{folder}{os.sep}" for folder in sys.path)]  # where a package is, or can be put later
        for name in {name.partition(".")[0] for name in asked}:
            if name in BLIND_LIBRARIES | _ANY_CODE and name in sys.modules:
                self.unseen.add(name)
            file = getattr(sys.modules.get(name), "__file__", None)
            if isinstance(file, str) and file.endswith(".py") and _PACKAGES.match(file):
                self.found[os.path.abspath(file)] = _state(file)  # one that was put there by hand has no version
        return {
            "found": [[p, state, None if p in self.read else self.answers.get(p)] for p, state in self.found.items()],
            "changed": [[path, before] for path, before in self.changed.items()],
            "listed": [[path, names, own] for path, (names, own) in self.listed.items()],
            "itself": sorted(self.itself & self.found.keys()),
            "packages": sorted({m[1] for place in places if (m := _PACKAGES.match(place))}),
            "deps": dict(self.deps),
            "names": self.deps.names,
            "unseen": sorted(self.unseen),
        }


def _nodes(source: str) -> Iterator[ast.AST]:
    try:
        yield from ast.walk(ast.parse(Path(source).read_bytes()))
    except (OSError, SyntaxError, ValueError):
        return


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for v in value.values():
            yield from _strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)


def record_reads(ctx: Any, read: Mapping[str, Any]) -> None:
    """In the parent process, once the child is gone (and its temporary files with it): make a `ScriptReads.report()`
    the dependencies of the model.script call. When a fresh run would find something else now, because the script or
    somebody else changed it in the meantime, the answer is not stored."""
    from cad_for_ai.core.cache import dep_digest, value_digest

    ws = ctx.workspace

    def keep(path: str) -> str:
        key = f"file:{ws.rel(path)}"
        digest = dep_digest(key, ws) or UNSURE
        note(ctx.deps, key, digest)
        return digest

    def differs(path: str) -> None:
        ctx.once(f"{ws.rel(path)} changed while the script ran")

    def same(path: str, answers: Mapping[str, bool] | None) -> bool:
        return bool(answers) and all(getattr(os.path, ask)(path) == said for ask, said in answers.items())

    for path, state, answers in read["found"]:
        if _state(path) == state or same(path, answers):
            keep(path)
        else:
            differs(path)
    for path in read[
        "itself"
    ]:  # where it lies counts too: a check can keep a file of that name elsewhere (check_files)
        if _state(path) != FOLDER:
            key = f"path:{ws.rel(path)}"
            note(ctx.deps, key, dep_digest(key, ws) or UNSURE)
    for path, before in read["changed"]:
        now = keep(path)
        if before is not None and not (same(path, before) if isinstance(before, Mapping) else before == now):
            differs(path)
    for path, names, own in read["listed"]:
        now_there = folder_names(path)
        if {*names} ^ {*now_there} <= {*own}:
            note(ctx.deps, f"folder:{ws.rel(path)}", value_digest(now_there))
        else:
            differs(path)
    for path in read["packages"]:
        key = f"packages:{Path(path).as_posix()}"
        note(ctx.deps, key, dep_digest(key, ws) or UNSURE)
    for key, digest in read["deps"].items():
        note(ctx.deps, key, digest)
    for reason in read["unseen"]:
        note(ctx.deps, f"once:the script used {reason}", UNSURE)
