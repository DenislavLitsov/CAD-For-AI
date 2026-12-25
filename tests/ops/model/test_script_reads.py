"""What a design script finds outside itself, and when its stored answer is used again (section 4.12).

A stored answer stands for a run only while a fresh run would find what that one found: in files of any folder, in the
answers to questions about them, in the names of a folder, in installed packages and in what the toolkit gave it. What
the script makes or changes itself before it looks is no difference. Most cases run a script, ask whether a repeat would
come from the store (which runs nothing), change one thing and ask again."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import sys
import venv
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.cache import file_digest
from cad_for_ai.core.execute import cache_status, execute, pipeline_defaults, set_session
from cad_for_ai.core.paths import config_dir
from cad_for_ai.kernel.stl import write_stl
from cad_for_ai.pipeline.script_reads import ScriptReads
from cad_for_ai.runner.pool import shutdown_pool
from cad_for_ai.testing import call, fixture_model


def _bar(body: str, *imports: str) -> str:
    """A script whose build() makes a bar of 5 x 5 mm; `body` sets its length `n`."""
    lines = ["import manifold3d as m3d", *imports, "", "def build(**params):", *(f"    {b}" for b in body.split("\n"))]
    return "\n".join([*lines, "    return m3d.Manifold.cube((float(n), 5, 5))", ""])


class Script:
    """One call of model.script, asked again and again."""

    def __init__(self, ws: Any, source: str, **params: Any) -> None:
        self.ws = ws
        self.call = {"source": source, "params": params, "save_as": "bar"}
        self.last = ""

    def length(self) -> float:
        """Call it; the length of the bar."""
        env = execute("model.script", self.call)
        assert env.ok, env.error
        self.last = env.id
        (x0, _, _), (x1, _, _) = self.ws.load(env.models["out"]).bbox()
        return round(x1 - x0, 6)

    def stored(self) -> bool:
        """Whether a repeat would come from the store."""
        return bool(cache_status("model.script", self.call)[0])

    def why(self) -> list[str]:
        """What keeps the last answer from being stored."""
        return [key for key, digest in self.ws.result(self.last)["deps"].items() if digest == "unsure"]


@pytest.mark.parametrize("kind", ["temporary", "per-user"])
def test_files_of_a_design_in_folders_of_the_user(
    ws: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """An agent keeps its tables and helpers in its scratch folder, which lies below the folder for temporary files, or
    in one below the settings of the user. Libraries keep files of their own there, but these belong to the design: a
    table, a helper module, a package that reads a table beside it while it is imported, tables of the package that
    Python's import system opens, a listed folder, a question whether a file exists, and a list the script writes. The
    lengths are the sums of what the files say."""
    folder = tmp_path / kind / "scratch"
    (folder / "rack").mkdir(parents=True)
    (folder / "parts").mkdir()
    for name in ("TMP", "TEMP", "TMPDIR") if kind == "temporary" else ("LOCALAPPDATA",):
        monkeypatch.setenv(name, str(tmp_path / kind))

    def write(name: str, text: str) -> Callable[[], Any]:
        return lambda: (folder / name).write_text(text, encoding="utf-8")

    pitch = "from pathlib import Path\n\nPITCH = float(Path(__file__).with_name('pitch.txt').read_text())\n"
    for name, text in {
        "sizes.json": '{"n": 1}',
        "hooks.py": "HOOKS = 2\n",
        "rack/__init__.py": pitch,
        "rack/pitch.txt": "4",
        "rack/deep.txt": "0",
        "rack/wide.txt": "0",
        "parts/a.csv": "1",
    }.items():
        write(name, text)()
    body = """folder = Path(params["folder"])
n = json.loads((folder / "sizes.json").read_text())["n"] + HOOKS + PITCH + 8 * len(list(folder.glob("parts/*.csv")))
n += 100 * (folder / "wide.flag").exists()
n += float(pkgutil.get_data("rack", "deep.txt")) + float(read_text("rack", "wide.txt"))
(folder / "cutlist.txt").write_text("4 x M3")"""
    path = f"import sys\nsys.path.append({str(folder)!r})\nfrom hooks import HOOKS\nfrom rack import PITCH"
    data = "import pkgutil\nfrom importlib.resources import read_text"
    script = Script(ws, _bar(body, "import json", "from pathlib import Path", path, data), folder=str(folder))
    assert (script.length(), script.stored()) == (15.0, True), script.why()
    for change, length in (
        (write("sizes.json", '{"n": 3}'), 17.0),
        (write("hooks.py", "HOOKS = 9\n"), 24.0),
        (write("rack/pitch.txt", "5"), 25.0),
        (write("parts/b.csv", "1"), 33.0),
        (write("wide.flag", ""), 133.0),
        (write("rack/deep.txt", "0.5"), 133.5),
        (write("rack/wide.txt", "0.25"), 133.75),
        ((folder / "cutlist.txt").unlink, 133.75),
    ):
        change()
        assert script.stored() is False
        assert (script.length(), script.stored()) == (length, True), script.why()
    assert (folder / "cutlist.txt").read_text(encoding="utf-8") == "4 x M3"


def test_a_reader_of_the_toolkit_in_the_temporary_folder(
    ws: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The toolkit keeps settings and temporary files of its own in these folders. A mesh in the agent's scratch folder
    that a script hands to one of the toolkit's functions is none of them."""
    for name in ("TMP", "TEMP", "TMPDIR"):
        monkeypatch.setenv(name, str(tmp_path / "temporary"))
    folder = tmp_path / "temporary" / "scratch"
    folder.mkdir(parents=True)

    def mesh(length: float) -> None:
        write_stl(fixture_model("box", x_mm=length, y_mm=5, z_mm=5)[0], folder / "blank.stl")

    body = "low, high = read_stl(Path(params['folder'], params['stem'] + '.stl')).bbox()\nn = high[0] - low[0]"
    imports = ("from pathlib import Path", "from cad_for_ai.kernel.stl import read_stl")
    mesh(10)
    script = Script(ws, _bar(body, *imports), folder=str(folder), stem="blank")
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    mesh(33)
    assert script.stored() is False
    assert script.length() == 33.0


@pytest.mark.parametrize("place", ["project", "scratch"])
def test_modules_that_come_later(ws: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, place: str) -> None:
    """The script takes a default while an optional helper module is missing. It asks by import, by a name it puts
    together, for a module of a package, for one in a plain folder, whether there is one, and through parts of Python
    that import what they are given by name. They can be put into the project or into a folder of the agent that the
    script has on its path."""
    for name in ("TMP", "TEMP", "TMPDIR"):
        monkeypatch.setenv(name, str(tmp_path / "temporary"))
    folder = Path(ws.root) if place == "project" else tmp_path / "temporary" / "scratch"
    (folder / "kit").mkdir(parents=True)
    (folder / "kit" / "__init__.py").write_text("", encoding="utf-8")
    body = """sys.path.insert(0, params["folder"])
def plain():
    from wide import N
    return N
ways = [plain, lambda: import_module("d" + "eep").N, lambda: import_module("kit." + "foot").N]
ways += [lambda: 40 if find_spec("ro" + "und") else import_module("round").N, lambda: import_module("shop.tools").N]
ways += [lambda: runpy.run_module("flat")["N"], lambda: pkgutil.resolve_name("tall:N")]
ways += [lambda: float(files("bolts").joinpath("n.txt").read_text()), lambda: float(read_text("nuts", "n.txt"))]
n = 0
for way in ways:
    try:
        n += way()
    except ImportError:
        n += 1"""
    imports = (
        "import pkgutil, runpy, sys",
        "from importlib import import_module",
        "from importlib.util import find_spec",
    )
    script = Script(ws, _bar(body, *imports, "from importlib.resources import files, read_text"), folder=str(folder))
    assert (script.length(), script.stored()) == (9.0, True), script.why()
    deps = ws.result(script.last)["deps"]
    modules = {"wide.py": 10, "deep.py": 20, "kit/foot.py": 30, "round.py": 40, "flat.py": 60, "tall.py": 70}
    for name, length in modules.items():
        (folder / name).write_text(f"N = {length}\n", encoding="utf-8")
        assert ws.cache.stale(deps) == f"file:{ws.rel(folder / name)}"
        (folder / name).unlink()
        assert ws.cache.stale(deps) is None
    for name in ("bolts", "nuts", "shop"):  # modules and texts in it can be found without an __init__.py
        (folder / name).mkdir()
        assert ws.cache.stale(deps) == f"file:{ws.rel(folder / name)}"
        (folder / name).rmdir()
    for name, length in {**modules, "shop/tools.py": 50}.items():
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text(f"N = {length}\n", encoding="utf-8")
    for name in ("bolts", "nuts"):
        (folder / name).mkdir()
        (folder / name / "n.txt").write_text("80", encoding="utf-8")
    assert (script.length(), script.stored()) == (440.0, True), script.why()


@pytest.mark.parametrize("name", ["gears.py", "gears/__init__.py"], ids=["a module", "a package"])
def test_a_module_that_hides_the_one_in_use(ws: Any, name: str) -> None:
    """The script has two folders with helpers on its path and finds the module in the second one. One of the same name
    that somebody puts into the first folder later is what Python finds from then on."""

    def helper(folder: str, length: int) -> None:
        path = Path(ws.root) / folder / name
        path.parent.mkdir(parents=True)
        path.write_text(f"N = {length}\n", encoding="utf-8")

    helper("lib", 10)
    script = Script(ws, _bar("n = N", "import sys", "sys.path += ['vendor', 'lib']", "from gears import N"))
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    helper("vendor", 33)
    assert script.stored() is False
    assert script.length() == 33.0


@pytest.mark.parametrize("temporary", [".", "elsewhere"], ids=["in the temporary folder", "in a folder of its own"])
def test_a_library_in_development(ws: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, temporary: str) -> None:
    """A parts library that Python finds outside its own packages (an editable install, a folder in PYTHONPATH) has no
    version that tells of a change, so its files count: a module, and a table it reads when it is asked. The compiled
    modules that Python puts beside them do not."""
    for name in ("TMP", "TEMP", "TMPDIR"):
        monkeypatch.setenv(name, str(tmp_path / temporary))
    (tmp_path / temporary).mkdir(exist_ok=True)
    folder = tmp_path / "dev"
    (folder / "partslib").mkdir(parents=True)
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, [str(folder), os.environ.get("PYTHONPATH")])))
    table = "from pathlib import Path\n\ndef extra():\n    return float(Path(__file__).with_name('extra.txt').read_text())\n"
    for name, text in {"__init__.py": "", "sizes.py": "LENGTH = 10\n", "table.py": table, "extra.txt": "0"}.items():
        (folder / "partslib" / name).write_text(text, encoding="utf-8")
    script = Script(
        ws, _bar("n = LENGTH + extra()", "from partslib.sizes import LENGTH", "from partslib.table import extra")
    )
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    for name, text, length in (("sizes.py", "LENGTH = 30.0\n", 30.0), ("extra.txt", "3.5", 33.5)):
        (folder / "partslib" / name).write_text(text, encoding="utf-8")
        assert script.stored() is False
        assert (script.length(), script.stored()) == (length, True), script.why()


@pytest.mark.parametrize("place", [".", "..", ".venv", "../env"])
def test_the_folder_of_the_python_environment(ws: Any, monkeypatch: pytest.MonkeyPatch, place: str) -> None:
    """The environment of Python can be the project folder itself (python -m venv . in it), a folder around it, in it or
    beside it, and its folder can hold files of a design as well: a table, a helper module, one that comes later, one in
    the folder that the environment has its packages in, and a table beside the project. Nothing in the folder of Python
    itself is a file of the design."""
    root = Path(ws.root)
    env = Path(os.path.abspath(root / place))
    venv.create(env, with_pip=False, symlinks=os.name != "nt")
    monkeypatch.setattr(sys, "executable", str(env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")))
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, sys.path)))
    lib = "Lib" if os.name == "nt" else "lib"
    table = env / "tables" / "pitch.txt"
    files = {root / "size.txt": "1", root / "dims.py": "WIDE = 2", root / lib / "gears.py": "TEETH = 3", table: "4"}
    for path, text in files.items():
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    body = "n = float(open('size.txt').read()) + WIDE + TEETH + float(open(params['table']).read()) + MORE"
    late = "try:\n    from extra import MORE\nexcept ImportError:\n    MORE = 0"
    script = Script(ws, _bar(body, "from dims import WIDE", f"from {lib}.gears import TEETH", late), table=str(table))
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    deps = ws.result(script.last)["deps"]
    assert deps["file:extra.py"] == "absent"
    for path, text in files.items():
        path.write_text(text + "5", encoding="utf-8")
        assert ws.cache.stale(deps) == f"file:{ws.rel(path)}"
        path.write_text(text, encoding="utf-8")
        assert ws.cache.stale(deps) is None
    for path, text in files.items():
        path.write_text(text + "5", encoding="utf-8")
    assert (script.length(), script.stored()) == (120.0, True), script.why()  # 15 + 25 + 35 + 45
    python = Path(sys.base_prefix).as_posix().lower()
    assert not [key for key in deps if key.startswith(("file:", "folder:")) and python in key.lower()]


def test_a_project_in_a_folder_of_the_system(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The project can lie in a folder of the system, such as /usr/src/app or the temporary folder of a Windows service.
    Its files and those beside it belong to designs, Python's library and the other files of the system do not."""
    system = tmp_path / "Windows" if os.name == "nt" else Path("/usr")
    monkeypatch.setenv("SYSTEMROOT", str(system))
    app = system / "src" / "app"
    inside = ScriptReads(app / "designs", app / "designs", tmp_path / "job")
    assert inside.is_design(str(app / "designs" / "plate.py")) and inside.is_design(str(app / "sizes.py"))
    outside = ScriptReads(tmp_path / "ws", tmp_path / "ws", tmp_path / "job")
    assert outside.is_design(str(tmp_path / "ws" / "plate.py")) and not outside.is_design(str(app / "sizes.py"))
    assert not inside.is_design(json.__file__) and not outside.is_design(json.__file__)


_FOLDER = object()
# How the script finds out about in/<name>, and what is there before and after the change (None: nothing).
_WAYS: dict[str, tuple[str, Any, Any]] = {
    "a copy with its dates": ("shutil.copy2('in/' + name, 'copy.txt')\nn = open('copy.txt').read()", "10", "33"),
    "a copy of the folder": (
        "shutil.copytree('in', 'copy', dirs_exist_ok=True)\nn = open('copy/' + name).read()",
        "10",
        "33",
    ),
    "a hard link": (
        "Path('link.txt').unlink(missing_ok=True)\nos.link('in/' + name, 'link.txt')\nn = Path('link.txt').read_text()",
        "10",
        "33",
    ),
    "the size of a file": ("n = os.path.getsize('in/' + name)", "x" * 10, "x" * 33),
    "os.stat": ("try:\n    os.stat('in/' + name)\n    n = 33\nexcept OSError:\n    n = 10", None, ""),
    "os.lstat": ("n = os.lstat('in/' + name).st_size", "x" * 10, "x" * 33),
    "os.access": ("n = 33 if os.access('in/' + name, os.R_OK) else 10", None, ""),
    "Path.stat": ("n = Path('in', name).stat().st_size", "x" * 10, "x" * 33),
    "the entries of os.scandir": ("n = sum(e.stat().st_size for e in os.scandir('in'))", "x" * 10, "x" * 33),
    "the entries of a folder listed before": (
        "assert os.listdir('in') == [name]\nn = sum(e.stat().st_size for e in os.scandir('in'))",
        "x" * 10,
        "x" * 33,
    ),
    "a search for one name": ("n = 10 + 23 * len(list(Path('in').glob(name)))", None, ""),
    "a search for one name in every folder": ("n = 10 + 23 * len(list(Path('.').glob('*/' + name)))", None, ""),
    "a search below every folder": ("n = 10 + 23 * len(list(Path('.').rglob(name)))", None, ""),
    "a search with the older module": ("n = 10 + 23 * len(glob.glob('*/' + name))", None, ""),
    "a folder that was there": ("n = 10 if os.path.isdir('in/' + name) else 33", _FOLDER, None),
    "a folder asked for by its path": ("n = 10 if Path('in', name).is_dir() else 33", _FOLDER, None),
    "a file that becomes a folder": ("n = 10 if os.path.isfile('in/' + name) else 33", "", _FOLDER),
    "a list of a missing folder": (
        "try:\n    n = 33 + len(os.listdir('in/' + name))\nexcept OSError:\n    n = 10",
        None,
        _FOLDER,
    ),
    "a list of an empty folder": (
        "try:\n    n = 10 + len(list(Path('in', name).iterdir()))\nexcept OSError:\n    n = 33",
        _FOLDER,
        None,
    ),
}


@pytest.mark.parametrize("way", _WAYS)
def test_ways_to_find_out_about_a_file(ws: Any, way: str) -> None:
    """A copy, a link and every question about a file or folder count like reading it. The name is put together at run
    time, so no text of the script shows it."""
    body, before, after = _WAYS[way]
    target = Path(ws.root) / "in" / "part.txt"

    def put(what: Any) -> None:
        if target.is_dir():
            target.rmdir()
        target.unlink(missing_ok=True)
        if what is _FOLDER:
            target.mkdir()
        elif what is not None:
            target.write_text(what, encoding="utf-8")

    target.parent.mkdir()
    put(before)
    imports = ("import glob", "import os", "import shutil", "from pathlib import Path")
    script = Script(ws, _bar(f"name = params['stem'] + '.txt'\n{body}", *imports), stem="part")
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    put(after)
    assert script.stored() is False
    assert script.length() == 33.0


@pytest.mark.skipif(os.name == "nt", reason="Windows drops 'folder/..' from a path before it looks for the file")
def test_the_folder_above_a_linked_folder(ws: Any, tmp_path: Path) -> None:
    """The folder "designs" of the project is a link to a shared one. "designs/../sizes.txt" is the file beside the
    shared folder then, not one in the project. While the link is missing there is no such file at all."""
    (tmp_path / "shared" / "designs").mkdir(parents=True)
    sizes = tmp_path / "shared" / "sizes.txt"
    sizes.write_text("20", encoding="utf-8")
    body = "path = 'designs/../' + params['stem'] + '.txt'\nn = open(path).read() if os.path.exists(path) else 10"
    script = Script(ws, _bar(body, "import os"), stem="sizes")
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    (Path(ws.root) / "designs").symlink_to(tmp_path / "shared" / "designs")
    assert script.stored() is False
    assert (script.length(), script.stored()) == (20.0, True), script.why()
    sizes.write_text("33", encoding="utf-8")
    assert script.stored() is False
    assert script.length() == 33.0


def test_a_change_that_is_taken_back(ws: Any) -> None:
    """The file says 10, then 33, then 10 again: three runs with an id each. The first result goes on naming the version
    that it made, although the last run was made from the same and says the same."""
    script, ids = Script(ws, _bar("n = open('n.txt').read()")), []
    for text in ("10", "33", "10"):
        (Path(ws.root) / "n.txt").write_text(text, encoding="utf-8")
        assert (script.length(), script.stored()) == (float(text), True), script.why()
        ids.append(script.last)
    assert [ws.result(rid)["models"]["out"] for rid in ids] == ["bar@v1", "bar@v2", "bar@v3"]


_SEARCHES = {
    "by a pattern": "n = 9 + len(list(Path('.').rglob('*.csv')))",
    "with a question about each file": "n = 9 + sum(p.is_file() and p.suffix == '.csv' for p in Path('.').rglob('*'))",
    "with the size of each file": (
        "n = 9 + sum(p.suffix == '.csv' for p in sorted(Path('.').rglob('*'), key=lambda p: p.stat().st_size))"
    ),
    "with os.walk": "n = 9 + sum(name.endswith('.csv') for _, _, names in os.walk('.') for name in names)",
    "folder by folder": (
        "folders, n = ['.'], 9\nwhile folders:\n    for entry in os.scandir(folders.pop()):\n"
        "        n += entry.name.endswith('.csv')\n        folders += [entry.path] * entry.is_dir()"
    ),
    "from the folder above": "n = 9 + len(list(Path('..').rglob('ws/**/*.csv')))",
}


@pytest.mark.parametrize("way", _SEARCHES)
def test_a_search_of_the_whole_project(ws: Any, way: str) -> None:
    """The toolkit keeps its records (results, logs, stored models) in the project folder and adds to them at every
    call. A search of the whole folder meets them, but they are no part of the design. What the toolkit puts out for
    others, in .cadforai/out, is, also the first file, which comes with its folder. A search that sees names only does
    not depend on what the files hold."""

    def other_work(length: float) -> None:
        call("mesh.primitive", shape="box", size_mm=[length, 5, 5], save_as="other")
        execute("measure.volume", {"model": "other"})

    root = Path(ws.root)
    out = root / ".cadforai" / "out"
    (root / "tables").mkdir()
    (root / "tables" / "a.csv").write_text("1", encoding="utf-8")
    other_work(4)
    script = Script(ws, _bar(_SEARCHES[way], "import os", "from pathlib import Path"))
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    other_work(7)
    assert script.stored() is True and not out.exists()
    for place, length in ((root / "tables" / "b.csv", 11.0), (out / "parts.csv", 12.0), (out / "more.csv", 13.0)):
        place.parent.mkdir(exist_ok=True)
        place.write_text("1", encoding="utf-8")
        assert script.stored() is False
        assert (script.length(), script.stored()) == (length, True), script.why()
    (root / "tables" / "a.csv").write_text("22", encoding="utf-8")
    assert script.stored() is (way in ("by a pattern", "with os.walk", "from the folder above"))


@pytest.mark.parametrize(
    "search",
    [
        "Path('.cadforai/results').glob('*.json')",
        "Path('.cadforai').rglob('*.json')",
        "Path('.cadforai/results').glob('*.json') if list(Path('.').glob('*')) else ()",
    ],
    ids=["in their folder", "in all folders", "after a look at the project"],
)
def test_records_a_script_asks_for_by_name(ws: Any, search: str) -> None:
    """A script that wants the records themselves counts them: every call adds one, so it runs every time."""
    call("measure.volume", model="fixture:cube")
    script = Script(ws, _bar(f"n = 10 + len(list({search}))", "from pathlib import Path"))
    first = script.length()
    assert script.stored() is False
    assert script.length() > first
    assert "folder:.cadforai/results" in ws.result(script.last)["deps"]


def test_a_database_opened_by_an_address(ws: Any) -> None:
    """SQLite opens the file itself; the script names it as "file:sizes.db?mode=ro"."""

    def table(length: int) -> None:
        with closing(sqlite3.connect(Path(ws.root) / "sizes.db")) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS sizes (n)")
            db.execute("DELETE FROM sizes")
            db.execute("INSERT INTO sizes VALUES (?)", (length,))

    table(10)
    body = "db = sqlite3.connect(f\"file:{params['stem']}.db?mode=ro\", uri=True)\nn = db.execute('SELECT n FROM sizes').fetchone()[0]"
    script = Script(ws, _bar(body, "import sqlite3"), stem="sizes")
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    table(33)
    assert script.length() == 33.0


_OWN_WORK = {
    "a named temporary file": (
        "with tempfile.NamedTemporaryFile('w+') as file:\n    file.write('10')\n    file.seek(0)\n    n = file.read()"
    ),
    "a temporary file without a name": (
        "with tempfile.TemporaryFile('w+') as file:\n    file.write('10')\n    file.seek(0)\n    n = file.read()"
    ),
    "a temporary folder with folders in it": (
        "with tempfile.TemporaryDirectory() as folder:\n    os.makedirs(folder + '/a/b')\n"
        "    Path(folder, 'a/b/n.txt').write_text('10')\n    assert os.listdir(folder) == ['a']\n"
        "    n = Path(folder, 'a/b/n.txt').read_text()"
    ),
    "a temporary folder that goes with the process": (
        "build.folder = tempfile.TemporaryDirectory()\nfile = Path(build.folder.name, 'n.txt')\nfile.write_text('10')\n"
        "assert os.listdir(build.folder.name) == ['n.txt']\nn = file.read_text()"
    ),
    "output that is thrown away": (
        "with open(os.devnull, 'w') as nothing, contextlib.redirect_stdout(nothing):\n    print('quiet')\nn = 10"
    ),
    "a copy": "shutil.copy('in.txt', 'copy.txt')\nn = open('copy.txt').read()",
    "an output folder that is emptied first": (
        "shutil.rmtree('out', ignore_errors=True)\nos.makedirs('out/parts')\nopen('out/parts/list.txt', 'w').write('x')\n"
        "assert os.listdir('out') == ['parts']\nn = 10"
    ),
    "a work folder that is made anew in an output folder that is emptied first": (
        "shutil.rmtree('out')\nos.makedirs('out/parts')\nshutil.rmtree('out/parts')\nos.mkdir('out/parts')\n"
        "open('out/parts/list.txt', 'w').write('x')\nn = 10"
    ),
    "an output folder that is put in place at the end": (
        "os.mkdir('new')\nopen('new/n.txt', 'w').write('10')\nshutil.rmtree('out')\nos.rename('new', 'out')\n"
        "n = open('out/n.txt').read()"
    ),
}


@pytest.mark.parametrize("case", _OWN_WORK)
def test_what_a_script_does_for_itself_is_no_difference(ws: Any, case: str) -> None:
    """Temporary files, copies and output folders of its own: a fresh run finds what the first one found, so the
    repeat comes from the store at once."""
    root = Path(ws.root)
    (root / "out").mkdir()
    for name in ("in.txt", "out/old.txt"):
        (root / name).write_text("10", encoding="utf-8")
    imports = ("import contextlib", "import os", "import shutil", "import tempfile", "from pathlib import Path")
    script = Script(ws, _bar(_OWN_WORK[case], *imports))
    assert (script.length(), script.stored()) == (10.0, True), script.why()


@pytest.mark.skipif(os.name != "nt", reason="writes with a function of Windows that Python does not report")
def test_a_folder_that_comes_and_goes_with_the_run(ws: Any) -> None:
    """A library writes a file where nobody sees it, the script reads it back, and the temporary folder goes with both.
    A folder of a fixed name counts all the same when the script had asked for something in it before."""
    body = """def write(path):
    handle = _winapi.CreateFile(path, _winapi.GENERIC_WRITE, 0, 0, 2, 0, 0)
    _winapi.WriteFile(handle, b'10')
    _winapi.CloseHandle(handle)
n = 0
if params.get('ask') and os.path.exists('work/order.txt'):
    n = float(open('work/order.txt').read())
else:
    os.mkdir('work')
    write('work/n.txt')
    n = float(open('work/n.txt').read())
shutil.rmtree('work')"""
    script = Script(ws, _bar(body, "import _winapi", "import os", "import shutil"))
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    script = Script(ws, _bar(body, "import _winapi", "import os", "import shutil"), ask=True)
    assert script.length() == 10.0
    (Path(ws.root) / "work").mkdir()
    (Path(ws.root) / "work" / "order.txt").write_text("33", encoding="utf-8")
    assert script.length() == 33.0


def test_a_folder_of_the_run_that_is_there_already(ws: Any) -> None:
    """The script makes a folder to work in and removes it at the end. When somebody else has put one of that name there,
    with an order in it, the script finds the order."""
    body = (
        "os.makedirs('work', exist_ok=True)\nos.mkdir('work/in')\n"
        "n = 33 if os.path.exists('work/order.txt') else 10\nshutil.rmtree('work')"
    )
    script = Script(ws, _bar(body, "import os", "import shutil"))
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    assert [key for key in ws.result(script.last)["deps"] if "work" in key] == ["file:work"]
    (Path(ws.root) / "work").mkdir()
    (Path(ws.root) / "work" / "order.txt").write_text("", encoding="utf-8")
    assert script.stored() is False
    assert [(script.length(), script.stored()) for _ in range(2)] == [(33.0, False), (10.0, True)]


def test_a_file_in_the_place_of_a_folder_of_the_run(ws: Any) -> None:
    """The script removes its work folder and leaves a file of that name. The next run could not make the folder."""
    body = "os.mkdir('work')\nshutil.rmtree('work')\nPath('work').write_text('done')\nn = 10"
    script = Script(ws, _bar(body, "import os", "import shutil", "from pathlib import Path"))
    assert (script.length(), script.stored()) == (10.0, False)
    assert script.why() == ["once:work changed while the script ran"]


def test_an_output_that_is_removed_before_it_is_written(ws: Any) -> None:
    """The second run finds the file of the first one, the third finds the same again: from then on the repeats come
    from the store, although the file holds another time after every run."""
    body = "if os.path.exists('out.txt'):\n    os.remove('out.txt')\nopen('out.txt', 'w').write(str(time.time_ns()))\nn = 10"
    script = Script(ws, _bar(body, "import os", "import time"))
    seen = [(script.length(), script.stored()) for _ in range(2)]
    assert seen == [(10.0, False), (10.0, True)]


@pytest.mark.parametrize(
    "body",
    [
        "p = Path('count.txt')\nn = int(p.read_text()) if p.exists() else 10\np.write_text(str(n + 1))",
        "n = 10 + len(list(Path('.').glob('part_*.txt')))\nPath(f'part_{n}.txt').write_text('x')",
        "Path('log.txt').open('a').write('x')\nn = 9 + os.path.getsize('log.txt')",
    ],
    ids=["counts in a file", "numbers its files", "adds to a log"],
)
def test_a_script_that_finds_something_else_every_time(ws: Any, body: str) -> None:
    """A script that counts its own runs is never answered from the store: every call is a new one."""
    script = Script(ws, _bar(body, "import os", "from pathlib import Path"))
    assert [script.length() for _ in range(3)] == [10.0, 11.0, 12.0]


def test_an_input_that_is_used_up(ws: Any) -> None:
    """The script moves its order away: without a new one it takes the default, with one the order counts again."""
    order = Path(ws.root) / "order.txt"
    order.write_text("33", encoding="utf-8")
    body = "p = Path('order.txt')\nn = p.read_text() if p.exists() else 10\nif p.exists():\n    p.replace('done.txt')"
    script = Script(ws, _bar(body, "from pathlib import Path"))
    assert [(script.length(), script.stored()) for _ in range(2)] == [(33.0, False), (10.0, True)]
    order.write_text("20", encoding="utf-8")
    assert script.length() == 20.0


_MESSAGE = """with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as line:
    line.bind(("127.0.0.1", 0))
    line.sendto(b"10", line.getsockname())
    n = line.recv(9)"""


@pytest.mark.parametrize(
    "body",
    [
        _MESSAGE,
        "process = multiprocessing.Process(target=print)\nprocess.start()\nprocess.join()\nn = 10",
        "with ProcessPoolExecutor(1) as pool:\n    n = pool.submit(int, 10).result()",
    ],
    ids=["a message", "a process", "a pool of processes"],
)
def test_a_script_that_asks_others_runs_every_time(ws: Any, body: str) -> None:
    """What comes through a network, or is read in another process, is not seen."""
    imports = ("import multiprocessing", "import socket", "from concurrent.futures import ProcessPoolExecutor")
    script = Script(ws, _bar(body, *imports))
    assert (script.length(), script.stored()) == (10.0, False)


def test_a_folder_that_is_used_up(ws: Any) -> None:
    """The same with a folder that stands for an order: once it is gone the script takes the default."""
    (Path(ws.root) / "order").mkdir()
    body = "p = Path('order')\nn = 33 if p.is_dir() else 10\nif n == 33:\n    p.rmdir()"
    script = Script(ws, _bar(body, "from pathlib import Path"))
    assert [(script.length(), script.stored()) for _ in range(2)] == [(33.0, False), (10.0, True)]


def test_files_in_a_folder_that_was_put_in_place(ws: Any) -> None:
    """The script writes its files into a new folder and gives it the final name at the end. When one is deleted there,
    the script runs again."""
    body = (
        "os.mkdir('new')\nopen('new/list.txt', 'w').write('4 x M3')\nshutil.rmtree('out', ignore_errors=True)\n"
        "os.rename('new', 'out')\nn = 10"
    )
    script = Script(ws, _bar(body, "import os", "import shutil"))
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    (Path(ws.root) / "out" / "list.txt").unlink()
    assert (script.stored(), script.length()) == (False, 10.0)
    assert (Path(ws.root) / "out" / "list.txt").read_text(encoding="utf-8") == "4 x M3"


def test_models_loaded_on_threads(ws: Any) -> None:
    """A script asks the toolkit on a thread of a pool and on one of its own: both parts count."""

    def part(name: str, length: float) -> None:
        call("mesh.primitive", shape="box", size_mm=[length, 5, 5], save_as=name)

    body = """with ThreadPoolExecutor(2) as pool:
    n = sum(pool.map(lambda name: cad.call("measure.bbox", model=name).data["size_mm"][0], ["left"]))
loaded = []
thread = threading.Thread(target=lambda: loaded.append(cad.load("right").bbox()))
thread.start()
thread.join()
n += loaded[0][1][0] - loaded[0][0][0]"""
    imports = ("import threading", "from concurrent.futures import ThreadPoolExecutor", "import cad_for_ai as cad")
    part("left", 4)
    part("right", 6)
    script = Script(ws, _bar(body, *imports))
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    for name, length, total in (("left", 7, 13.0), ("right", 26, 33.0)):
        part(name, length)
        assert script.stored() is False
        assert (script.length(), script.stored()) == (total, True)


# Ten times the mass of a 10 mm cube: 12.4 g in PLA (the default), 12.2 g in TPU, 12.7 g in PETG.
_WEIGH = """grams = lambda _: cad.call("measure.mass", model="fixture:cube:size_mm=10").data["mass_g"]
with ThreadPoolExecutor(1) as pool:
    assert list(pool.map(grams, [0])) == [grams(0)]
n = 10 * grams(0)"""
_WEIGH_IMPORTS = ("from concurrent.futures import ThreadPoolExecutor", "import cad_for_ai as cad")


def test_defaults_of_the_session_and_of_a_recipe_reach_a_script(ws: Any) -> None:
    """A script that asks for a mass without naming a material gets the default material of the session, or of the
    recipe it is a step of, like any other call there, also on a thread. Each answer is stored in turn."""
    script = Script(ws, _bar(_WEIGH, *_WEIGH_IMPORTS))
    assert (script.length(), script.stored()) == (12.4, True), script.why()
    set_session(None, {"material": "material:tpu95a"})
    assert script.stored() is False
    assert (script.length(), script.stored()) == (12.2, True), script.why()
    with pipeline_defaults({"material": "material:petg"}):  # a recipe goes before the session
        assert script.stored() is False
        assert (script.length(), script.stored()) == (12.7, True), script.why()
    assert script.length() == 12.2


def test_a_script_that_chooses_its_own_defaults(ws: Any) -> None:
    """cad.session(...) in a script takes the place of the session around it, for the calls the script makes. The repeat
    comes from the store, also after two choices in turn, and whatever the session around it says by then."""
    body = """def grams(material):
    cad.session(material=material)
    return cad.call("measure.mass", model="fixture:cube:size_mm=10").data["mass_g"]
n = 10 * (grams("material:tpu95a") + grams("material:petg"))"""
    script = Script(ws, _bar(body, "import cad_for_ai as cad"))
    assert (script.length(), script.stored()) == (24.9, True), script.why()
    set_session(None, {"material": "material:steel_generic"})
    assert script.stored() is True


def test_what_a_script_leaves_open_when_it_chooses_defaults(ws: Any) -> None:
    """A script that chooses a printer has no material from the session around it any more: it gets the one of the
    user's configuration, or of the recipe it is a step of. Neither change shows in the defaults of the call itself,
    where the session names the same material all the time."""
    set_session(None, {"material": "material:tpu95a"})
    script = Script(ws, _bar("cad.session(printer='printer:fdm_generic_0.6')\n" + _WEIGH, *_WEIGH_IMPORTS))
    assert (script.length(), script.stored()) == (12.4, True), script.why()
    config = config_dir() / "config.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text('{"cadforai": 1, "defaults": {"material": "material:petg"}}', encoding="utf-8")
    assert script.stored() is False
    assert (script.length(), script.stored()) == (12.7, True), script.why()
    with pipeline_defaults({"material": "material:tpu95a"}):
        assert script.stored() is False
        assert (script.length(), script.stored()) == (12.2, True), script.why()


@pytest.mark.parametrize("how", ["itself", "in a worker process", "in a script of its own"])
def test_a_script_goes_before_the_recipe_around_it(ws: Any, how: str) -> None:
    """A step sizes a counterweight of TPU and says so with cad.session(...); the recipe around it prints in PETG and
    doubles what is moved. The material is the choice of the script, the scale, which it leaves open, the recipe's. The
    processes that work for the script get both."""
    ask = f"cad.call('measure.mass', model='cube', parallel={how == 'in a worker process'}).data['mass_g']"
    length = f"10 * {ask}"
    if how == "in a script of its own":
        (Path(ws.root) / "inner.py").write_text(_bar(f"n = 10 * {ask}", "import cad_for_ai as cad"), encoding="utf-8")
        length = "cad.load(cad.call('model.script', script='inner.py').models['out']).bbox()[1][0]"
    body = f"""cad.session(material="material:tpu95a")
cad.call("model.transform", model="fixture:cube:size_mm=10", translate_mm=[1, 0, 0], save_as="cube")
n = round({length}, 6)"""
    script = Script(ws, _bar(body, "import cad_for_ai as cad"))
    assert (script.length(), script.stored()) == (12.2, True), script.why()
    with pipeline_defaults({"material": "material:petg"}):
        assert (script.stored(), script.length()) == (True, 12.2)
    with pipeline_defaults({"material": "material:petg", "scale": 2.0}):
        assert script.stored() is False
        assert (script.length(), script.stored()) == (97.6, True), script.why()
    assert script.length() == 12.2


def test_a_recipe_with_defaults_and_a_script_step(ws: Any) -> None:
    """The second run of an unchanged recipe takes the part of the script from the store."""
    shutdown_pool()  # workers that an earlier test has started have the environment, and so the project, of that test
    (Path(ws.root) / "part.py").write_text(_bar(_WEIGH, *_WEIGH_IMPORTS), encoding="utf-8")
    steps = {
        "part": {"op": "model.script", "with": {"script": "part.py"}},
        "mass": {"op": "measure.mass", "with": {"model": "$part"}},
    }
    recipe = {"cadforai": 1, "name": "r", "defaults": {"material": "material:petg"}, "steps": steps}
    (Path(ws.root) / "r.json").write_text(json.dumps(recipe), encoding="utf-8")
    seen = []
    for _ in range(2):
        env = execute("design.run", {"pipeline": "r.json"})
        assert env.ok, env.error
        cols, rows = env.data["steps"]["cols"], env.data["steps"]["rows"]
        seen.append([dict(zip(cols, row, strict=True))["cached"] for row in rows])
    assert seen == [[False, False], [True, True]]
    size = execute("measure.bbox", {"model": "part"}).data["size_mm"]
    assert size[0] == pytest.approx(12.7)


@pytest.fixture
def installed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str, dict[str, str]], Path]:
    """install("partslib-1.0", {file: text}): put a package into a site-packages folder of the child process, as an
    installer does; an earlier version goes away."""
    folder = tmp_path / "env" / "site-packages"
    folder.mkdir(parents=True)
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(filter(None, [str(folder), os.environ.get("PYTHONPATH")])))

    def install(release: str, files: dict[str, str]) -> Path:
        for old in folder.glob(f"{release.partition('-')[0]}-*.dist-info"):
            shutil.rmtree(old)
        if "-" in release:
            (folder / f"{release}.dist-info").mkdir()
        for name, text in files.items():
            (folder / name).parent.mkdir(exist_ok=True)
            (folder / name).write_text(text, encoding="utf-8")
        return folder

    return install


@pytest.mark.parametrize(
    ("imports", "body", "stored"),
    [
        ("import bigmesh", "n = 10", True),
        ("import bigmesh", "n = bigmesh.load(10)", False),
        ("import bigmesh\nfrom lxml import etree", "n = 10", False),
        ("import importlib", "n = 10 + 0 * len(importlib.import_module('h5' + 'py').__name__)", False),
        ("import ctypes", "n = 10", False),
    ],
    ids=["loaded by a library", "loaded at work", "used by the script", "used by name", "calls into system libraries"],
)
def test_libraries_that_read_out_of_sight(ws: Any, installed: Any, imports: str, body: str, stored: bool) -> None:
    """lxml and h5py open files where nobody sees it, so a script that uses one runs every time. That a mesh library
    loads lxml for its own readers when it is imported (as trimesh does) says nothing about the script; that it loads
    h5py when the script asks it for a file does. The three packages are stand-ins."""
    installed("lxml-6.0", {"lxml/__init__.py": "", "lxml/etree.py": ""})
    installed("h5py-3.0", {"h5py.py": ""})
    installed("bigmesh-1.0", {"bigmesh.py": "import lxml.etree\n\ndef load(n):\n    import h5py\n    return n\n"})
    script = Script(ws, _bar(body, imports))
    assert (script.length(), script.stored()) == (10.0, stored), script.why()


def test_files_a_library_keeps_for_itself(
    ws: Any, installed: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """While it is loaded, a library counts its starts in a file below the temporary folder. This is no part of the
    design: the repeat comes from the store, also after another program has used the library."""
    (tmp_path / "temporary").mkdir()
    for name in ("TMP", "TEMP", "TMPDIR"):
        monkeypatch.setenv(name, str(tmp_path / "temporary"))
    source = """import pathlib, tempfile
file = pathlib.Path(tempfile.gettempdir(), "starts.txt")
file.write_text(str(1 + int(file.read_text()) if file.exists() else 1))
"""
    installed("bigmesh-1.0", {"bigmesh.py": source})
    script = Script(ws, _bar("n = 10", "import bigmesh"))
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    starts = tmp_path / "temporary" / "starts.txt"
    assert starts.read_text(encoding="utf-8") == "1"
    starts.write_text("2", encoding="utf-8")
    assert script.stored() is True


def test_installed_packages_count_by_their_version(ws: Any, installed: Any) -> None:
    """A parts library in the Python environment: after an upgrade, after the same version was installed again with
    another content, and after a module that was only copied there was replaced, the script makes the new part. (The
    contents differ in size: within one second Python itself sees no other change in a module it has compiled.)"""
    library = {"partslib/__init__.py": "from partslib.sizes import LENGTH\n"}
    installed("partslib-1.0", {**library, "partslib/sizes.py": "LENGTH = 10\n"})
    installed("shelf", {"shelf.py": "EXTRA = 0\n"})
    imports = ("from importlib import import_module", "from partslib import LENGTH")
    script = Script(ws, _bar("n = LENGTH + import_module('she' + 'lf').EXTRA", *imports))
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    for release, files, length in (
        ("partslib-1.1", {"partslib/sizes.py": "LENGTH = 33.0\n"}, 33.0),
        ("partslib-1.1", {"partslib/sizes.py": "LENGTH = 34.5\n"}, 34.5),
        ("shelf", {"shelf.py": "EXTRA = 5.5\n"}, 40.0),
    ):
        installed(release, files)
        assert script.stored() is False
        assert (script.length(), script.stored()) == (length, True), script.why()


def test_a_package_that_is_installed_later(ws: Any, installed: Any) -> None:
    """A script goes on without an optional library, and nothing else comes from the folder where it is installed later:
    Python can have several folders of packages, such as one for all users and one for each of them. (The path that is no
    text on sys.path is a common slip. Python passes over it.)"""
    path = "import sys\nfrom pathlib import Path\nsys.path.append(Path('lib'))"
    script = Script(ws, _bar("n = N", path, "try:\n    from partslib import N\nexcept ImportError:\n    N = 10"))
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    installed("partslib-1.0", {"partslib/__init__.py": "N = 33\n"})
    assert script.stored() is False
    assert (script.length(), script.stored()) == (33.0, True), script.why()


@pytest.mark.brep
def test_files_the_cad_library_writes_in_other_formats(ws: Any) -> None:
    """IGES, VRML and XBF go through writers of their own. A deleted file is written again."""
    source = """
import build123d as bd
from OCP.BinXCAFDrivers import BinXCAFDrivers
from OCP.IGESControl import IGESControl_Writer
from OCP.TCollection import TCollection_ExtendedString as Text
from OCP.TDocStd import TDocStd_Document
from OCP.VrmlAPI import VrmlAPI_Writer
from OCP.XCAFApp import XCAFApp_Application
from OCP.XCAFDoc import XCAFDoc_DocumentTool

def build(stem="bar"):
    box = bd.Box(10, 5, 5)
    iges = IGESControl_Writer()
    iges.AddShape(box.wrapped)
    iges.Write(stem + ".igs")
    VrmlAPI_Writer().Write(box.wrapped, stem + ".wrl")
    app = XCAFApp_Application.GetApplication_s()
    BinXCAFDrivers.DefineFormat_s(app)
    document = TDocStd_Document(Text("BinXCAF"))
    app.NewDocument(Text("BinXCAF"), document)
    XCAFDoc_DocumentTool.ShapeTool_s(document.Main()).AddShape(box.wrapped)
    app.SaveAs(document, Text(stem + ".xbf"))
    return box
"""
    script = Script(ws, source)
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    files = [Path(ws.root) / f"bar.{suffix}" for suffix in ("igs", "wrl", "xbf")]
    deps = ws.result(script.last)["deps"]
    assert [deps.get(f"file:{file.name}") for file in files] == [file_digest(file) for file in files]
    for file in files:
        file.unlink()
    assert (script.stored(), script.length()) == (False, 10.0) and all(file.is_file() for file in files)


@pytest.mark.brep
def test_a_font_read_by_the_picture_library(ws: Any) -> None:
    """PIL hands the name of a font to a C library. The "I" of the first font is 0.25 em wide, that of the next 0.825
    em: 10 and 33 pixels at 40 pixels per em."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    def font(width: int) -> None:
        pen = TTGlyphPen(None)
        pen.moveTo((0, 0))
        for corner in ((0, 700), (width, 700), (width, 0)):
            pen.lineTo(corner)
        pen.closePath()
        made = FontBuilder(1000, isTTF=True)
        made.setupGlyphOrder([".notdef", "I"])
        made.setupCharacterMap({ord("I"): "I"})
        made.setupGlyf({".notdef": TTGlyphPen(None).glyph(), "I": pen.glyph()})
        made.setupHorizontalMetrics({".notdef": (500, 0), "I": (width, 0)})
        made.setupHorizontalHeader(ascent=800, descent=-200)
        made.setupNameTable({"familyName": "Bars", "styleName": "Regular"})
        made.setupOS2()
        made.setupPost()
        made.save(str(Path(ws.root) / "bars.ttf"))

    font(250)
    body = "n = ImageFont.truetype(params['stem'] + '.ttf', 40).getbbox('I')[2]"
    script = Script(ws, _bar(body, "from PIL import ImageFont"), stem="bars")
    assert (script.length(), script.stored()) == (10.0, True), script.why()
    font(825)
    assert script.length() == 33.0


@pytest.mark.brep
def test_the_wrapped_functions_exist() -> None:
    """A name that is misspelt in the table would leave a reader unwatched without a word."""
    import importlib

    from cad_for_ai.pipeline.script_reads import NATIVE_FILES

    for module, functions in NATIVE_FILES.items():
        found = importlib.import_module(module)
        for owner, function in functions:
            assert callable(getattr(getattr(found, owner) if owner else found, function)), (module, owner, function)


def test_watched_functions_work_as_before(ws: Any) -> None:
    """The script asks through wrapped functions: they take what the originals take (open files, bytes, names of
    arguments), raise the same errors, and Python's lists of what they support name them (shutil copies the dates of a
    link only then)."""
    (Path(ws.root) / "in.txt").write_text("10", encoding="utf-8")
    body = """with open('in.txt') as file:
    assert os.stat(file.fileno()).st_size == os.stat(path='in.txt', follow_symlinks=False).st_size == 2
assert os.path.isfile(b'in.txt') and os.access('in.txt', mode=os.R_OK) and Path('in.txt').stat().st_size == 2
for call, error in ((lambda: os.stat('no.txt'), FileNotFoundError), (lambda: os.stat(None), TypeError)):
    try:
        call()
    except error:
        continue
    raise AssertionError(error)
assert os.path.exists('no.txt') is False and Path('.').is_dir() is True
assert {os.stat} <= os.supports_follow_symlinks and {os.stat} <= os.supports_fd
assert os.stat.__name__ == 'stat' and threading.Thread(target=print).run
n = 10"""
    script = Script(ws, _bar(body, "import os", "import threading", "from pathlib import Path"))
    assert (script.length(), script.stored()) == (10.0, True), script.why()


def test_reads_are_json(ws: Any) -> None:
    """The report of the child process passes through a JSON file; the stored entries are plain texts."""
    script = Script(ws, _bar("n = json.load(open('sizes.json'))", "import json"))
    (Path(ws.root) / "sizes.json").write_text("10", encoding="utf-8")
    script.length()
    deps = ws.result(script.last)["deps"]
    assert json.loads(json.dumps(deps)) == deps and all(isinstance(v, str) for v in deps.values())
    assert len(deps["file:sizes.json"]) == 64
