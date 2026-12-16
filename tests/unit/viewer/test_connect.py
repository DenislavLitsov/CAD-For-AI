"""MCP setup, safe defaults and read-only local presence summaries."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

from cad_for_ai.cli.main import main
from cad_for_ai.core import link
from cad_for_ai.viewer import connect


def cli(capfd, *args):
    capfd.readouterr()
    code = main(["connect", *args])
    return code, capfd.readouterr().out


@pytest.mark.parametrize("client", list(connect.CLIENTS))
def test_settings_are_actionable_and_read_only(client, tmp_path, monkeypatch, capfd):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("CADFORAI_WORKSPACE", "unrelated-project")
    monkeypatch.setenv("CADFORAI_ALLOW_SCRIPTS", "1")
    monkeypatch.setenv("EXAMPLE_SECRET", "private-value")
    before = sorted(tmp_path.rglob("*"))
    code, text = cli(capfd, "setup", client, "--format", "json")
    assert code == 0
    config = json.loads(text)
    group = {"vscode": "servers", "codex": "mcp_servers"}.get(client, "mcpServers")
    entry = config[group]["cad-for-ai"]
    assert entry["args"][-2:] == ["serve", "mcp"]
    assert Path(entry["command"]).is_absolute() and Path(entry["command"]).is_file()
    assert "private-value" not in text and "unrelated-project" not in text
    assert "CADFORAI_WORKSPACE" not in text
    env = entry["env"]
    assert env["CADFORAI_ALLOW_SCRIPTS"] == env["CADFORAI_ALLOW_PLUGINS"] == "0"
    assert env["CADFORAI_CLIENT"] == client
    if client == "codex":
        assert entry["startup_timeout_sec"] == 60
    elif client == "claude-code":
        assert env["CADFORAI_START_DIR"] == "env:CLAUDE_PROJECT_DIR"
    elif client == "claude-desktop":
        assert env["CADFORAI_START_DIR"] == "-"
    elif client in ("vscode", "cursor"):
        assert env["CADFORAI_START_DIR"] == "${workspaceFolder}"
    assert sorted(tmp_path.rglob("*")) == before


def test_native_codex_toml(monkeypatch, capfd):
    tomllib = pytest.importorskip("tomli" if sys.version_info < (3, 11) else "tomllib")

    exe = "Tools for AI\\O’Neil 🛠\\cadforai.exe"
    monkeypatch.setattr(connect, "_launcher", lambda: (exe, ["serve", "mcp"]))
    code, text = cli(capfd, "setup", "codex")
    assert code == 0 and tomllib.loads(text) == connect.settings("codex")


def test_launcher_uses_current_environment(monkeypatch, tmp_path):
    monkeypatch.setattr(connect.sysconfig, "get_path", lambda name: str(tmp_path))
    exe, args = connect._launcher()
    assert exe == sys.executable and args == ["-I", "-m", "cad_for_ai", "serve", "mcp"]


def test_candidate_command_does_not_redirect_to_an_old_or_interrupted_launcher(tmp_path, monkeypatch):
    import os

    root = tmp_path / "Desktop"
    scripts = root / "engine" / "new" / "venv" / ("Scripts" if os.name == "nt" else "bin")
    command = scripts / ("cadforai.exe" if os.name == "nt" else "cadforai")
    stable = root / "launcher" / "venv" / scripts.name / command.name
    for path in (command, stable):
        path.parent.mkdir(parents=True)
        path.write_bytes(b"fixture")
        path.chmod(0o700)
    (root / "engine/current.json").write_text('{"version":"old"}', encoding="utf-8")
    (root / "engine/.repair.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(connect.sysconfig, "get_path", lambda name: str(scripts))
    assert connect._launcher() == (str(stable), ["serve", "mcp"])
    assert connect._launcher(managed=False) == (str(command), ["serve", "mcp"])


def test_presence_and_redaction(tmp_path, monkeypatch, capfd):
    now = time.time()
    active = link.ViewerActive(tmp_path, 1, "id", "example", "1", now)
    monkeypatch.setattr(link, "viewer_active", lambda: active)
    record = {
        "client": "generic",
        "via": "mcp",
        "transport": "stdio",
        "mode": "pinned",
        "workspace": tmp_path.as_posix(),
        "heartbeat": now,
        "scripts": False,
        "plugins": False,
    }
    monkeypatch.setattr(link, "sessions", lambda: [record, {**record, "transport": "jsonl", "last_call": now}])
    from cad_for_ai.mcp import dependency

    monkeypatch.setattr(dependency, "installed", lambda: True)
    code, text = cli(capfd, "check", "generic")
    assert code == 1
    (row,) = json.loads(text)["clients"]
    assert row["state"] == "waiting" and len(row["sessions"]) == 1
    record.update(last_call=now, client_info={"name": "sensitive-info"}, scripts=True)
    code, text = cli(capfd, "check", "generic")
    assert code == 0 and "sensitive-info" not in text and tmp_path.as_posix() not in text
    (row,) = json.loads(text)["clients"]
    assert row["state"] == "connected"
    (session,) = row["sessions"]
    assert session["viewer_folder"] and session["scripts"] and not session["workspace_plugins"]
    record.update(workspace=str(tmp_path / "other"))
    assert not connect.status("generic")["clients"][0]["sessions"][0]["viewer_folder"]
    monkeypatch.setattr(dependency, "installed", lambda: False)
    code, text = cli(capfd, "check", "vscode")
    assert code == 4 and json.loads(text)["clients"][0]["state"] == "not_seen"


def test_expired_records_and_foreign_settings(tmp_path, monkeypatch):
    from cad_for_ai.core.paths import state_dir

    monkeypatch.setenv("HOME", str(tmp_path))
    root = state_dir() / "mcp" / "sessions"
    root.mkdir(parents=True)
    stale = {"cadforai": 1, "client": "codex", "transport": "stdio", "via": "mcp", "pid": 52, "heartbeat": 1}
    (root / "52.json").write_text(json.dumps(stale), encoding="utf-8")
    (root / "53.json").write_text("{", encoding="utf-8")
    before = sorted((p.name, p.stat().st_mtime_ns) for p in root.iterdir())
    assert connect.status("codex")["clients"][0]["state"] == "not_seen"
    assert before == sorted((p.name, p.stat().st_mtime_ns) for p in root.iterdir())


@pytest.mark.parametrize(
    "args", [["setup"], ["setup", "other"], ["check"], ["list", "codex"], ["status", "--format", "native"]]
)
def test_command_usage(capfd, args):
    code, text = cli(capfd, *args)
    assert code == 2 and not json.loads(text)["ok"]
