"""Use the installed command in a disposable profile for the complete add, remove and undo loop."""

from __future__ import annotations

import json
import os
import subprocess
import sysconfig
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")


def test_review_changes_and_undo(tmp_path: Path):
    home = tmp_path.resolve() / "Fake profile"
    project = home / "working folder"
    project.mkdir(parents=True)
    env = {
        **os.environ,
        "HOME": str(home),
        "USERPROFILE": str(home),
        "APPDATA": str(home / "roaming"),
        "LOCALAPPDATA": str(home / "local"),
        "XDG_STATE_HOME": str(home / "state"),
        "XDG_CONFIG_HOME": str(home / "config"),
        "XDG_CACHE_HOME": str(home / "cache"),
        "XDG_DATA_HOME": str(home / "data"),
        "CODEX_HOME": str(home / ".codex"),
        "COPILOT_HOME": str(home / ".copilot"),
        "CADFORAI_WORKSPACE": str(project),
        "CADFORAI_ALLOW_PLUGINS": "0",
        "CADFORAI_ALLOW_SCRIPTS": "0",
        "CADFORAI_DAEMON": "off",
    }
    env.pop("FLATPAK_ID", None)
    destination = home / ".cursor/mcp.json"
    destination.parent.mkdir()
    raw = b'{\r\n    "mcpServers": {"other": {"token":"never-forward-this"}}\r\n}\r\n'
    destination.write_bytes(raw)

    def cli(*args, expected=0):
        proc = subprocess.run(
            [str(CLI), "connect", *args],
            cwd=project,
            env=env,
            encoding="utf-8",
            capture_output=True,
            timeout=90,
            check=False,
        )
        assert "never-forward-this" not in proc.stdout + proc.stderr
        assert proc.returncode == expected, (proc.returncode, proc.stdout, proc.stderr)
        return json.loads(proc.stdout)

    (info,) = cli("detect", "cursor")
    assert info["path"] == str(destination) and info["installed"]
    plan = cli("add", "cursor", "--dry-run")
    assert plan["change"] == "add" and destination.read_bytes() == raw
    assert cli("add", "cursor", "--allow-scripts", expected=2)["error"]["code"] == "E_VIEW_CONFIRM"
    assert destination.read_bytes() == raw
    outcome = cli("add", "cursor")
    assert outcome["changed"]
    after = destination.read_bytes()
    servers = json.loads(after)["mcpServers"]
    assert servers["cad-for-ai"]["env"]["CADFORAI_ALLOW_SCRIPTS"] == "0"
    assert servers["other"]["token"] == "never-forward-this"
    stamp = destination.stat().st_mtime_ns
    assert not cli("add", "cursor")["changed"]
    assert stamp == destination.stat().st_mtime_ns
    undo = cli("remove", "cursor")
    assert undo["changed"] and destination.read_bytes() == raw
    history = cli("backups", "cursor")
    assert history[0]["backup"] == undo["backup"]
    assert cli("restore", "cursor")["changed"] and destination.read_bytes() == after
    assert cli("restore-file", "cursor", "--backup", outcome["backup"], expected=2)["error"]["code"] == "E_VIEW_CONFIRM"
    assert cli("restore-file", "cursor", "--backup", outcome["backup"], "--yes")["changed"]
    assert destination.read_bytes() == raw
    assert not list(project.iterdir())
