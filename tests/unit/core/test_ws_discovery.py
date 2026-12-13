"""Workspace discovery (section 4.11): --ws DIR > CADFORAI_WORKSPACE > the nearest ancestor holding .cadforai/ or
cadforai.json > the current directory, created on first write; a filesystem root, the home directory or a system or
application directory is replaced by the per-user default <data dir>/workspace (acceptance 8.1: started in the home
directory, the workspace is the per-user default), and so is the current-directory fallback anywhere inside a system
or application directory; a named or marked project there is used as it is. Inside a running call,
Workspace.find() is the call's workspace."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from cad_for_ai.core import paths
from cad_for_ai.core.workspace import STATE_DIR, Workspace, current, using


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fake home directory and per-user data directory; no CADFORAI_WORKSPACE."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "local"))
    monkeypatch.delenv("CADFORAI_WORKSPACE", raising=False)
    return home


def test_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    project = tmp_path / "project"
    (project / "a" / "b").mkdir(parents=True)
    (project / "cadforai.json").write_text("{}", encoding="utf-8")
    monkeypatch.chdir(project / "a" / "b")
    assert _same(Workspace.find().root, project)  # nearest ancestor with cadforai.json
    (project / "a" / STATE_DIR).mkdir()
    assert _same(Workspace.find().root, project / "a")  # a nearer ancestor holding .cadforai/
    env_ws = tmp_path / "env_ws"
    monkeypatch.setenv("CADFORAI_WORKSPACE", str(env_ws))
    assert _same(Workspace.find().root, env_ws)  # CADFORAI_WORKSPACE beats ancestors
    explicit = tmp_path / "explicit"
    assert _same(Workspace.find(explicit=explicit).root, explicit)  # --ws beats everything
    monkeypatch.delenv("CADFORAI_WORKSPACE")
    plain = tmp_path / "plain"
    plain.mkdir()
    assert _same(Workspace.find(start=plain).root, plain)  # the start directory when nothing else matches


def test_created_on_first_write(tmp_path: Path, home: Path) -> None:
    root = tmp_path / "fresh"
    ws = Workspace.find(explicit=root)
    assert not root.exists()  # discovery and reads create nothing
    assert ws.names() == {}
    assert ws.cache.get("0" * 64) is None
    assert not root.exists()
    ws.index("slices").put("a", 1)
    assert (root / STATE_DIR / "workspace.json").is_file()
    assert (root / STATE_DIR / "index" / "slices.json").is_file()


def test_home_directory_gives_the_per_user_default(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(home)
    ws = Workspace.find()
    assert ws.is_default
    assert _same(ws.root, paths.data_dir() / "workspace")
    assert not _same(ws.root, home)
    sub = home / "projects" / "box"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    found = Workspace.find()
    assert not found.is_default and _same(found.root, sub)  # a project below home is a normal workspace
    assert Workspace.find(explicit=home).is_default  # also when named explicitly


def test_filesystem_root_and_system_directories(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The listed directories themselves are always replaced; the current-directory fallback is also replaced
    anywhere inside them (C:/Windows/System32 is the working directory of services and scheduled tasks), so no
    workspace is created there by accident."""
    root = Path(os.path.abspath(os.sep))
    assert Workspace.find(explicit=root).is_default
    if sys.platform == "win32":
        system = os.environ.get("WINDIR") or os.environ.get("SYSTEMROOT")
        assert system
        assert Workspace.find(explicit=Path(system)).is_default
        assert Workspace.find(start=Path(system) / "System32").is_default
        appdata = home / "AppData" / "Roaming"
        (appdata / "SomeApp").mkdir(parents=True)
        monkeypatch.setenv("APPDATA", str(appdata))
        assert Workspace.find(explicit=appdata).is_default
        assert Workspace.find(start=appdata / "SomeApp").is_default
    elif sys.platform == "darwin":
        assert Workspace.find(explicit=Path("/Applications")).is_default
        assert Workspace.find(start=Path("/Applications/Some.app")).is_default
    else:
        assert Workspace.find(start=Path("/usr/local/share")).is_default
        assert Workspace.find(explicit=Path("/etc")).is_default
        assert Workspace.find(explicit=Path("/opt")).is_default


def test_a_named_or_marked_project_inside_an_application_directory_is_used(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A directory named by --ws or CADFORAI_WORKSPACE, or holding cadforai.json / .cadforai/, is the workspace even
    inside a system or application directory (a project below %APPDATA%, /usr/src/app or /opt/project in a
    container): only the listed directories themselves are replaced."""
    if sys.platform == "win32":
        appdata = tmp_path / "roaming"
        monkeypatch.setenv("APPDATA", str(appdata))
        project = appdata / "projects" / "bracket"
    else:
        project = Path("/opt/cadforai-test-project-that-does-not-exist")
    assert not Workspace.find(explicit=project).is_default
    assert _same(Workspace.find(explicit=project).root, project)
    monkeypatch.setenv("CADFORAI_WORKSPACE", str(project))
    assert _same(Workspace.find().root, project)
    monkeypatch.delenv("CADFORAI_WORKSPACE")
    if sys.platform == "win32":
        (project / "parts").mkdir(parents=True)
        assert Workspace.find(start=project / "parts").is_default  # nothing marks it yet: the per-user default
        (project / "cadforai.json").write_text("{}", encoding="utf-8")
        found = Workspace.find(start=project / "parts")
        assert not found.is_default and _same(found.root, project)  # the nearest ancestor with cadforai.json


def test_a_running_call_sees_its_own_workspace(tmp_path: Path, ws: Workspace) -> None:
    other = Workspace(tmp_path / "other")
    assert current() is None
    with using(other):
        assert current() is other
        assert Workspace.find() is other  # e.g. AsmModel.part_model loads parts from the call's workspace
        assert _same(Workspace.find(explicit=ws.root).root, ws.root)
    assert current() is None
    assert _same(Workspace.find().root, ws.root)  # CADFORAI_WORKSPACE of the ws fixture


def test_instances_are_shared_per_root(tmp_path: Path) -> None:
    a = Workspace.find(explicit=tmp_path / "w")
    b = Workspace.find(explicit=tmp_path / "w" / ".." / "w")
    assert a is b
    assert a == Workspace(tmp_path / "w")
    assert "Workspace(" in repr(a)
