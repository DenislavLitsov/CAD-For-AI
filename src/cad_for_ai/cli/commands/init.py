"""Install the optional project instructions without replacing unrelated content."""

from __future__ import annotations

import argparse
import os
import tempfile
from pathlib import Path

from cad_for_ai.core.errors import CadError

NAME = "init"
HELP = "add CAD instructions to project agent files and optionally install the CAD skill"
_START = b"<!-- cad-for-ai:start -->"
_END = b"<!-- cad-for-ai:end -->"
_DATA = Path(__file__).resolve().parents[2] / "data"


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--agents", action="store_true", help="update AGENTS.md and CLAUDE.md")
    p.add_argument("--skill", action="store_true", help="install .claude/skills/cad-for-ai/SKILL.md")
    p.add_argument("--dir", type=Path, default=Path.cwd(), help="target project directory")


def _merge(old: bytes, body: bytes, path: Path) -> bytes:
    newline = b"\r\n" if b"\r\n" in old else b"\n"
    section = newline.join([_START, *body.strip().splitlines(), _END])
    if _START not in old and _END not in old:
        sep = b"" if not old else newline if old.endswith(b"\n") else newline * 2
        return old + sep + section + newline
    if old.count(_START) != 1 or old.count(_END) != 1 or old.index(_END) <= old.index(_START):
        raise CadError(
            "E_PARAM_CONFLICT",
            f"ambiguous CAD markers in {path.name}",
            "keep one complete start/end pair or remove both markers",
            param="dir",
        )
    return old[: old.index(_START)] + section + old[old.index(_END) + len(_END) :]


def _replace(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
    try:
        temp.write_bytes(data)
        if path.exists():
            temp.chmod(path.stat().st_mode)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def install(root: Path, *, agents: bool, skill: bool) -> dict[str, list[str]]:
    if not agents and not skill:
        raise CadError("E_PARAM_MISSING", "no installation selected", "pass --agents or --skill", param="agents")
    root = root.resolve()
    files = ["AGENTS.md", "CLAUDE.md"] if agents else []
    if skill:
        files.append(".claude/skills/cad-for-ai/SKILL.md")
    changes = {}
    unchanged = []
    for name in files:
        path = root / name
        if path.resolve() != path:
            raise CadError(
                "E_PATH_OUTSIDE", f"{name} follows a link", "use regular files in the target directory", param="dir"
            )
        old = path.read_bytes() if path.exists() else b""
        if name.endswith("SKILL.md"):
            new = (_DATA / "skill" / "SKILL.md").read_bytes()
            if old and old.splitlines() != new.splitlines():
                raise CadError(
                    "E_PARAM_CONFLICT",
                    f"{name} has different contents",
                    "review or move the existing skill first",
                    param="skill",
                )
        else:
            new = _merge(old, (_DATA / "agents_section.md").read_bytes(), path)
        if old == new:
            unchanged.append(name)
        else:
            changes[name] = new
    for name, content in changes.items():
        _replace(root / name, content)
    return {"updated": list(changes), "unchanged": unchanged}


def run(args: argparse.Namespace) -> int:
    from cad_for_ai.cli.format import dumps_line, write_line

    try:
        result = install(args.dir, agents=args.agents, skill=args.skill)
    except OSError as err:
        raise CadError(
            "E_PARAM_RANGE",
            f"cannot write project instructions: {err}",
            "choose a writable project with --dir",
            param="dir",
        ) from err
    write_line(dumps_line(result))
    return 0
