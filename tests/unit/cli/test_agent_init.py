"""Behavior of project onboarding in existing user directories."""

from pathlib import Path

import pytest

from cad_for_ai.cli.commands.init import install
from cad_for_ai.core.errors import CadError

ROOT = Path(__file__).resolve().parents[3]


def test_update_is_scoped_and_repeatable(tmp_path):
    root = tmp_path / "project with spaces"
    root.mkdir()
    original = "My own project instructions – preserve\r\n".encode()
    agents = root / "AGENTS.md"
    agents.write_bytes(original)
    claude = root / "CLAUDE.md"
    claude.write_bytes(b"before\n<!-- cad-for-ai:start -->\nold\n<!-- cad-for-ai:end -->\nafter\n")
    first = install(root, agents=True, skill=True)
    assert len(first["updated"]) == 3
    assert agents.read_bytes().startswith(original)
    assert b"\n" not in agents.read_bytes().replace(b"\r\n", b"")
    assert b"\nold\n" not in claude.read_bytes() and claude.read_bytes().endswith(b"\nafter\n")
    assert claude.read_bytes().startswith(b"before\n")
    assert agents.read_bytes().count(b"<!-- cad-for-ai:start -->") == 1
    skill = root / ".claude/skills/cad-for-ai/SKILL.md"
    assert skill.read_text("utf8") == (ROOT / "skills/cad-for-ai/SKILL.md").read_text("utf8")
    before = [(p.read_bytes(), p.stat().st_mtime_ns) for p in (agents, claude, skill)]
    repeated = install(root, agents=True, skill=True)
    assert repeated["unchanged"] == first["updated"]
    assert before == [(p.read_bytes(), p.stat().st_mtime_ns) for p in (agents, claude, skill)]


@pytest.mark.parametrize(
    "name,body",
    [
        ("CLAUDE.md", "<!-- cad-for-ai:start -->\nkeep"),
        ("CLAUDE.md", "<!-- cad-for-ai:end -->\n<!-- cad-for-ai:start -->"),
        (".claude/skills/cad-for-ai/SKILL.md", "custom skill"),
    ],
)
def test_conflicts_leave_project_untouched(tmp_path, name, body):
    target = tmp_path / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body, encoding="utf-8")
    with pytest.raises(CadError) as err:
        install(tmp_path, agents=True, skill=True)
    assert err.value.code == "E_PARAM_CONFLICT"
    assert target.read_text("utf8") == body
    assert not (tmp_path / "AGENTS.md").exists()


def test_install_skill_without_instructions(tmp_path):
    result = install(tmp_path, agents=False, skill=True)
    assert result["updated"] == [".claude/skills/cad-for-ai/SKILL.md"]
    assert not (tmp_path / "AGENTS.md").exists()
    assert not (tmp_path / "CLAUDE.md").exists()
