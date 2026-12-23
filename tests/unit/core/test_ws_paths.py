"""Workspace path confinement (section 4.11, acceptance 8.1 Workspace): path_in accepts paths whose
normcase(realpath(p)) lies under normcase(realpath(root)) or an allow_roots entry (os.path.commonpath) and rejects
'..' escapes, symlink (or junction) escapes, prefix tricks and case variants of outside paths with E_PATH_OUTSIDE.
Reads of file refs are confined inside `workspace.confined()` (servers); writes always stay in the workspace."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.workspace import Workspace, confined


def _link(target: Path, link: Path) -> bool:
    """A directory symlink, else (Windows without the privilege) a junction; False when neither works."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError):
        pass
    if sys.platform == "win32":
        import _winapi

        try:
            _winapi.CreateJunction(str(target), str(link))
            return True
        except OSError:
            return False
    return False


def _outside(ws: Workspace, path: str | os.PathLike[str]) -> None:
    with pytest.raises(CadError) as info:
        ws.path_in(path)
    assert info.value.code == "E_PATH_OUTSIDE"
    assert "allow_roots" in (info.value.fix or "")


def test_inside_paths_are_accepted(ws: Workspace) -> None:
    (ws.root / "parts").mkdir()
    inside = ws.root / "parts" / "x.stl"
    assert ws.path_in(inside) == Path(os.path.realpath(inside))
    assert ws.path_in("parts/x.stl") == Path(os.path.realpath(inside))  # relative paths are read from the root
    assert ws.path_in(ws.root) == Path(os.path.realpath(ws.root))
    assert ws.path_in(ws.root / "parts" / ".." / "y.step") == Path(os.path.realpath(ws.root / "y.step"))


def test_dot_dot_escapes_are_rejected(ws: Workspace) -> None:
    _outside(ws, ws.root / ".." / "secret.txt")
    _outside(ws, "../secret.txt")
    _outside(ws, "parts/../../secret.txt")
    _outside(ws, ws.root.parent)


def test_prefix_tricks_are_rejected(ws: Workspace) -> None:
    """commonpath, not startswith: <root>_evil is not inside <root>."""
    sibling = ws.root.parent / (ws.root.name + "_evil")
    sibling.mkdir()
    _outside(ws, sibling / "x.stl")


def test_symlink_escapes_are_rejected(ws: Workspace, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.stl").write_text("solid x\nendsolid x\n", encoding="utf-8")
    if not _link(outside, ws.root / "link"):
        pytest.skip("this system creates neither directory symlinks nor junctions")
    _outside(ws, ws.root / "link" / "secret.stl")
    _outside(ws, "link/secret.stl")
    _outside(ws, ws.root / "link")


@pytest.mark.skipif(sys.platform != "win32", reason="case-insensitive paths are a Windows (and default macOS) trait")
def test_case_variants(ws: Workspace, tmp_path: Path) -> None:
    """A case variant of the root is the root; a case variant of an outside path stays outside."""
    swapped = str(ws.root).swapcase()
    assert os.path.normcase(str(ws.path_in(Path(swapped) / "a.stl"))) == os.path.normcase(str(ws.root / "a.stl"))
    other = tmp_path / "Other"
    other.mkdir()
    _outside(ws, str(other).upper())
    _outside(ws, str(ws.root.parent / (ws.root.name + "_EVIL")).swapcase())


def test_allow_roots_extend_the_workspace(ws: Workspace, tmp_path: Path) -> None:
    extra = tmp_path / "library"
    extra.mkdir()
    _outside(ws, extra / "bolt.step")
    (ws.root / "cadforai.json").write_text(
        json.dumps({"cadforai": 1, "settings": {"allow_roots": [extra.as_posix(), "shared"]}}), encoding="utf-8"
    )
    assert ws.path_in(extra / "bolt.step") == Path(os.path.realpath(extra / "bolt.step"))
    assert ws.path_in(ws.root / "shared" / "x.stl")  # relative entries are read from the root (inside anyway)
    _outside(ws, tmp_path / "elsewhere" / "x.stl")


def test_file_refs_are_confined_only_inside_confined(ws: Workspace, tmp_path: Path) -> None:
    outside = tmp_path / "far.stl"
    outside.write_bytes(b"solid x\nendsolid x\n")
    assert ws.file_path(outside.as_posix()) == Path(os.path.abspath(outside))  # the CLI reads the user's files
    with confined(), pytest.raises(CadError) as info:
        ws.file_path(outside.as_posix())
    assert info.value.code == "E_PATH_OUTSIDE"
    inside = ws.root / "near.stl"
    inside.write_bytes(b"solid x\nendsolid x\n")
    with confined():
        assert ws.file_path("near.stl") == Path(os.path.realpath(inside))


def test_a_file_name_means_the_projects_file_first(
    ws: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative name is read where io.write puts it, in the project folder, and only then in the folder the program
    was started in. `file_warning` names the other file when there are two."""
    start = tmp_path / "start"
    start.mkdir()
    for folder, names in ((ws.root, ("part.stl", "ours.stl")), (start, ("part.stl", "theirs.stl"))):
        for name in names:
            (folder / name).write_bytes(folder.name.encode())
    monkeypatch.chdir(start)
    assert ws.file_path("part.stl") == ws.root / "part.stl"
    assert ws.file_path("./part.stl") == ws.root / "part.stl"
    note = ws.file_warning("part.stl")
    assert note["code"] == "W_FILE_SHADOWED" and note["msg"].endswith((start / "part.stl").as_posix())
    assert ws.file_path("theirs.stl") == start / "theirs.stl" and ws.file_warning("theirs.stl") is None
    assert ws.file_path("ours.stl") == ws.root / "ours.stl" and ws.file_warning("ours.stl") is None
    assert ws.file_path("nowhere.stl") == ws.root / "nowhere.stl" and ws.file_warning("nowhere.stl") is None
    full = (start / "part.stl").as_posix()
    assert ws.file_path(full) == start / "part.stl" and ws.file_warning(full) is None
    monkeypatch.chdir(ws.root)
    assert ws.file_warning("part.stl") is None  # one and the same file


def test_a_path_that_leaves_the_project_starts_at_the_current_directory(
    ws: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Seen from the project folder ../part.stl lies outside, so it is no file of the project. A program started in
    parts/ means the project's own part.stl by it, also when another one lies above the project."""
    parts = ws.root / "parts"
    parts.mkdir()
    (ws.root / "part.stl").write_bytes(b"ours")
    monkeypatch.chdir(parts)
    assert ws.file_path("../part.stl") == ws.root / "part.stl" and ws.file_warning("../part.stl") is None
    (tmp_path / "part.stl").write_bytes(b"theirs")
    assert ws.file_path("../part.stl") == ws.root / "part.stl"
    msg = ws.file_warning("../part.stl")["msg"]
    assert msg.startswith(
        f"read {(ws.root / 'part.stl').as_posix()}, which is ../part.stl seen from the current directory"
    )
    assert msg.endswith((tmp_path / "part.stl").as_posix()) and "project's" not in msg
    # A path that comes back into the project is one of its own files, wherever the program was started.
    (parts / "part.stl").write_bytes(b"a part")
    assert ws.file_path("parts/../part.stl") == ws.root / "part.stl"
    assert ws.file_path("../parts/part.stl") == parts / "part.stl"
    monkeypatch.chdir(tmp_path)
    assert ws.file_path("ws/part.stl") == ws.root / "part.stl"
    assert ws.file_path("../nowhere.stl") == tmp_path.parent / "nowhere.stl"


def test_a_folder_does_not_hide_a_file(ws: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    start = tmp_path / "start"
    start.mkdir()
    (ws.root / "thing.stl").mkdir()
    (start / "thing.stl").write_bytes(b"x")
    monkeypatch.chdir(start)
    assert ws.file_path("thing.stl") == start / "thing.stl" and ws.file_warning("thing.stl") is None


def test_a_server_skips_files_outside_the_project(
    ws: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Inside confined() a file of the start folder counts only when it lies in the project: the project's file of
    that name is read without an error, and without it the reply still names the file outside."""
    start = tmp_path / "start"
    start.mkdir()
    for path in (ws.root / "part.stl", start / "part.stl", start / "theirs.stl"):
        path.write_bytes(b"x")
    monkeypatch.chdir(start)
    with confined():
        assert ws.file_path("part.stl") == Path(os.path.realpath(ws.root / "part.stl"))
        assert ws.file_warning("part.stl") is None
        with pytest.raises(CadError) as info:
            ws.file_path("theirs.stl")
        assert info.value.code == "E_PATH_OUTSIDE" and (start / "theirs.stl").as_posix() in info.value.msg
        with pytest.raises(CadError) as info:
            ws.file_path("../start/part.stl")
        assert info.value.code == "E_PATH_OUTSIDE"
    parts = ws.root / "parts"
    parts.mkdir()
    (parts / "part.stl").write_bytes(b"y")
    monkeypatch.chdir(parts)
    with confined():
        assert Path(os.path.realpath(parts / "part.stl")).as_posix() in ws.file_warning("part.stl")["msg"]
        assert ws.file_path("../part.stl") == Path(os.path.realpath(ws.root / "part.stl"))


def test_out_paths_have_no_colon_and_stay_inside(ws: Workspace) -> None:
    path = ws.out_path("r:91ab03c4", "Plate Top!", "GCODE")
    assert path.name == "r-91ab03c4-plate_top.gcode"
    assert ":" not in ws.rel(path)
    assert ws.path_in(path) == Path(os.path.realpath(path))
    with pytest.raises(CadError) as info:
        ws.out_path("r:91ab03c4", "x", "g/../code")
    assert info.value.code == "E_PARAM_TYPE"
    with pytest.raises(CadError) as info:
        ws.out_path("91ab03c4", "x", "json")  # not an id: no path is ever built from it
    assert info.value.code == "E_REF_SYNTAX"
