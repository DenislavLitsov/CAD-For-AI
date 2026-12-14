"""Local new-project naming, collision handling and boundary checks."""

import pytest

from cad_for_ai.viewer.samples import new_project


def test_new_and_repeated_sample(tmp_path):
    parent = tmp_path / "Projects"
    assert new_project(parent, "Desk hinge") == parent / "Desk hinge"
    assert (parent / "Desk hinge").is_dir()
    with pytest.raises(ValueError, match="already exists"):
        new_project(parent, "Desk hinge")
    assert new_project(parent) == parent / "Gearbox"
    assert new_project(parent) == parent / "Gearbox 2"


def test_nested_empty_project_has_its_own_workspace(ws, monkeypatch):
    from cad_for_ai.core.workspace import Workspace

    (ws.root / "cadforai.json").write_text('{"cadforai": 1}', encoding="utf-8")
    nested = new_project(ws.root, "Desk hinge")
    monkeypatch.delenv("CADFORAI_WORKSPACE", raising=False)
    monkeypatch.chdir(nested)
    assert Workspace.find().root == nested


@pytest.mark.parametrize(
    "name", ["", "../elsewhere", "bad/part", r"bad\part", "C:cad", ".git", " aux", "CON", "LPT1.txt", "bad.", "x" * 81]
)
def test_bad_names_leave_the_parent_untouched(tmp_path, name):
    parent = tmp_path / "Projects"
    with pytest.raises(ValueError):
        new_project(parent, name)
    assert not parent.exists()
