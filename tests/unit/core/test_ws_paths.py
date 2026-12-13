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
