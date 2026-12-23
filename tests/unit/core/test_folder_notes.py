"""Nobody named a folder: the first reply of a process says where it worked. A project of the viewer and a project that
the call starts come with a warning, because an agent would not expect its models there. Later replies, named folders
and stored answers stay as they are. Every test has its own per-user directories (tests/conftest.py)."""

from __future__ import annotations

import json
import warnings
from pathlib import Path

import pytest

import cad_for_ai as cad
from cad_for_ai import call
from cad_for_ai.core import link, paths
from cad_for_ai.core.workspace import Workspace, discover, forget_history
from cad_for_ai.kernel.guards import KernelWarning


@pytest.fixture
def viewer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A project the user opened in the viewer; this process starts nowhere in particular and names no folder."""
    monkeypatch.delenv("CADFORAI_WORKSPACE", raising=False)
    monkeypatch.setenv("CADFORAI_START_DIR", "-")
    root = tmp_path / "owner"
    root.mkdir()
    _open(root)
    _works_in(root)
    return root


def _open(root: Path) -> None:
    assert link.write_active(root, pid=1, inst="a", app="test", version="1", take=True)


def _works_in(root: Path) -> None:
    """Check the choice before anything is written: a mistake here would end in somebody's project."""
    assert discover().workspace.root == root
    forget_history()


def _reply(**options: object) -> dict:
    """What an agent sees of a call that nobody could ever confuse with another."""
    return json.loads(str(call("meta.units", value="1 in", **options)))


@pytest.mark.parametrize("closed", [False, True])
def test_the_viewers_project_is_named_once(viewer: Path, tmp_path: Path, closed: bool) -> None:
    if closed:
        link.clear_active(1, "a")
    first = _reply()
    (note,) = first["warn"]
    assert note["code"] == ("W_VIEWER_CLOSED" if closed else "W_FOLDER_ASSUMED")
    assert viewer.as_posix() in note["msg"] and note["msg"].endswith("Choose another with cad.session(workspace=DIR)")
    assert first["meta"]["workspace"] == viewer.as_posix()
    second = _reply()
    assert second["meta"]["cached"] and "warn" not in second and "workspace" not in second["meta"]
    stored = Workspace(viewer).result(first["id"])
    assert stored["warn"] == [] and "workspace" not in stored["meta"]
    forget_history()  # the next process gets the answer from the cache, and the note with it
    again = _reply()
    assert again["meta"] == {"cached": True, "v": 1, "workspace": viewer.as_posix()} and again["warn"] == [note]
    if not closed:
        (other := tmp_path / "other").mkdir()
        _open(other)
        moved = _reply()
        assert moved["meta"]["workspace"] == other.as_posix() and other.as_posix() in moved["warn"][0]["msg"]


def test_a_named_folder_needs_no_note(viewer: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    named = tmp_path / "named"
    replies = [_reply(workspace=named)]
    cad.session(workspace=named)
    replies.append(_reply())
    cad.session()
    monkeypatch.setenv("CADFORAI_WORKSPACE", str(named))
    replies.append(_reply())
    assert all("warn" not in reply and "workspace" not in reply["meta"] for reply in replies)
    monkeypatch.delenv("CADFORAI_WORKSPACE")
    assert _reply()["warn"][0]["code"] == "W_FOLDER_ASSUMED"  # the named calls have not used up the note
    assert (named / ".cadforai").is_dir()


def test_a_new_project_is_announced_and_an_old_one_only_named(
    viewer: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first call in an unmarked folder makes it a project that catches every later call from the folders below."""
    monkeypatch.delenv("CADFORAI_START_DIR")
    start = tmp_path / "scripts"
    below = start / "lamp" / "parts"
    below.mkdir(parents=True)
    monkeypatch.chdir(start)
    _works_in(start)
    first = _reply()
    (note,) = first["warn"]
    assert note["code"] == "W_FOLDER_ASSUMED" and f"new project in {start.as_posix()}" in note["msg"]
    assert (start / ".cadforai").is_dir() and first["meta"]["workspace"] == start.as_posix()
    assert "warn" not in _reply()
    forget_history()
    monkeypatch.chdir(below)
    later = _reply()
    assert "warn" not in later and later["meta"]["workspace"] == start.as_posix()


def test_the_per_user_default_is_named(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CADFORAI_WORKSPACE", raising=False)
    monkeypatch.setenv("CADFORAI_START_DIR", "-")
    _works_in(paths.data_dir() / "workspace")
    reply = _reply()
    assert reply["meta"]["workspace"] == f"{(paths.data_dir() / 'workspace').as_posix()} (per-user default workspace)"
    assert "warn" not in reply


def test_a_named_folder_that_cannot_hold_a_project_is_replaced_aloud(monkeypatch: pytest.MonkeyPatch) -> None:
    """The home directory, a drive and system folders never become a project. The caller named one, so it has to learn
    that its models are elsewhere."""
    default = (paths.data_dir() / "workspace").as_posix()
    for options in ({"workspace": Path.home()}, {}):
        forget_history()
        monkeypatch.setenv("CADFORAI_WORKSPACE", str(Path.home()))
        first = _reply(**options)
        (note,) = first["warn"]
        assert note["code"] == "W_FOLDER_ASSUMED" and f"working in {default} instead" in note["msg"]
        assert first["meta"]["workspace"] == f"{default} (per-user default workspace)"
        assert "warn" not in _reply(**options)


def test_every_form_of_a_reply_names_the_folder(viewer: Path) -> None:
    """The short forms show the code of the warning and the folder. An error keeps its whole explanation."""
    from cad_for_ai.cli.format import format_envelope

    for options in ({"detail": "summary"}, {"fields": ["data.value"]}):
        forget_history()
        reply = _reply(**options)
        assert reply["warn"] == ["W_FOLDER_ASSUMED"] and reply["meta"]["workspace"] == viewer.as_posix()
    plain = json.loads(str(call("meta.units", value="1 in", to="kg")))["error"]
    forget_history()
    failed = json.loads(str(call("meta.units", value="1 in", to="kg")))
    assert failed["error"] == plain and failed["warn"][0]["code"] == "W_FOLDER_ASSUMED"
    assert failed["meta"]["workspace"] == viewer.as_posix()
    forget_history()
    text = format_envelope(call("meta.units", value="1 in"), fmt="text").splitlines()
    assert f"workspace {viewer.as_posix()}" in text
    assert any(line.startswith("warn W_FOLDER_ASSUMED no folder was named: working in ") for line in text)


def test_functions_without_a_reply_warn(viewer: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """cad.save and cad.load return a name and a model. They write into and read from the viewer's project too, and a
    save can start a project. A Python warning can go unseen, so the first reply after them still says it."""
    from cad_for_ai.testing import fixture_model

    def save_and_load() -> str:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            assert cad.save(fixture_model("cube")[0], "bracket") == "bracket@v1"
            assert cad.load("bracket").kind == "mesh"
        (one,) = caught
        assert one.category is KernelWarning and "W_FOLDER_ASSUMED" in str(one.message)
        return str(one.message)

    assert viewer.as_posix() in save_and_load()
    first = _reply()
    assert [w["code"] for w in first["warn"]] == ["W_FOLDER_ASSUMED"]
    assert first["meta"]["workspace"] == viewer.as_posix() and "warn" not in _reply()
    monkeypatch.delenv("CADFORAI_START_DIR")
    start = tmp_path / "scripts"
    start.mkdir()
    monkeypatch.chdir(start)
    _works_in(start)
    assert f"new project in {start.as_posix()}" in save_and_load()


def test_a_project_found_above_is_named_after_a_save(
    viewer: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It needs no warning, so cad.save says nothing. The first reply is then the only place that shows the folder."""
    from cad_for_ai.testing import fixture_model

    project, below = tmp_path / "project", tmp_path / "project" / "parts"
    below.mkdir(parents=True)
    (project / ".cadforai").mkdir()
    monkeypatch.delenv("CADFORAI_START_DIR")
    monkeypatch.chdir(below)
    _works_in(project)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert cad.save(fixture_model("cube")[0], "bracket") == "bracket@v1"
        assert cad.load("bracket").kind == "mesh"
    first = _reply()
    assert first["meta"]["workspace"] == project.as_posix() and "warn" not in first
    assert "workspace" not in _reply()["meta"]


def test_a_pool_worker_and_its_caller_say_it_once(
    viewer: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A call that runs in a worker process: the folder, and the second file of the same name, once each. The stored
    answer has neither."""
    from cad_for_ai.runner.pool import shutdown_pool
    from cad_for_ai.testing import fixture_model

    monkeypatch.setenv("CADFORAI_WORKERS", "1")
    monkeypatch.chdir(tmp_path)
    Workspace(viewer).save(fixture_model("cube")[0], "cube", op="test", result=None)
    assert call("io.write", model="cube", path="cube.stl", sidecar=False, workspace=viewer).ok
    (tmp_path / "cube.stl").write_bytes((viewer / "cube.stl").read_bytes() + b" ")
    try:
        reply = json.loads(str(call("measure.volume", model="cube.stl", parallel=True)))
    finally:
        shutdown_pool()
    assert reply["data"]["volume_mm3"] == 1000
    assert [w["code"] for w in reply["warn"]] == ["W_FOLDER_ASSUMED", "W_FILE_SHADOWED", "W_UNITS_ASSUMED"]
    for kept in (Workspace(viewer).result(reply["id"])["warn"], json.loads(cad.show(reply["id"], "warn")["text"])):
        assert [w["code"] for w in kept] == ["W_UNITS_ASSUMED"]
