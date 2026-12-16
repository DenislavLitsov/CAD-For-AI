"""Feed a generated desktop configuration to a real stdio client, then check session evidence."""

from __future__ import annotations

import json
import os
import subprocess
import sysconfig
from pathlib import Path

import pytest

from cad_for_ai.core import link

pytestmark = pytest.mark.integration
CLI = Path(sysconfig.get_path("scripts")) / ("cadforai.exe" if os.name == "nt" else "cadforai")


def _connect(cwd: Path, *args):
    run = subprocess.run(
        [str(CLI), "connect", *args], cwd=cwd, capture_output=True, encoding="utf-8", timeout=90, check=False
    )
    assert run.stdout and run.returncode in (0, 1), (run.returncode, run.stdout, run.stderr)
    return run.returncode, json.loads(run.stdout)


@pytest.mark.mcp
def test_self_test_reads_back_real_measurements_without_following_or_registering(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    project = tmp_path / "Confidential exterior"
    project.mkdir()
    original = project / "untouched.txt"
    original.write_text("unchanged", encoding="utf-8")
    monkeypatch.setenv("CADFORAI_WORKSPACE", str(project))
    monkeypatch.setenv("CADFORAI_CLIENT", "codex")
    monkeypatch.setenv("CADFORAI_ALLOW_PLUGINS", "1")
    monkeypatch.setenv("CADFORAI_ALLOW_SCRIPTS", "1")
    assert link.write_active(project, pid=1, inst="local", app="test", version="1", take=True)
    before = _connect(tmp_path, "status", "codex")[1]
    result = subprocess.run(
        [str(CLI), "connect", "self-test"], cwd=project, capture_output=True, encoding="utf-8", timeout=125, check=False
    )
    assert result.returncode == 0 and len(result.stdout.splitlines()) == 1, (result.stdout, result.stderr)
    report = json.loads(result.stdout)
    assert report["ok"] and report["step"] == "complete" and report["tools"] == 7
    assert report["engine"] and report["transport"] == "stdio" and report["elapsed_ms"] > 0
    assert report["operation"] == "measure.summary" and report["size_mm"] == [10, 10, 10]
    assert report["volume_mm3"] == 1000 and report["stored"] and report["watertight"]
    assert report["verified_tools"] == 7 and report["pipeline"] == "pass"
    assert report["target"] == "launcher"
    assert project.name not in result.stdout + result.stderr and "r:" not in result.stdout
    assert list(project.iterdir()) == [original] and original.read_text(encoding="utf-8") == "unchanged"
    after = _connect(tmp_path, "status", "codex")[1]
    assert after["viewer_active"] and after["clients"] == before["clients"]
    assert not link.sessions()


@pytest.mark.mcp
def test_candidate_self_test_runs_the_exact_engine_before_selection(tmp_path):
    pytest.importorskip("mcp")
    _, report = _connect(tmp_path, "self-test", "--engine-only")
    assert report["ok"] and report["target"] == "engine"
    assert report["verified_tools"] == 7 and report["stored"] and report["volume_mm3"] == 1000
    result = subprocess.run(
        [str(CLI), "connect", "setup", "codex", "--engine-only"],
        cwd=tmp_path,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 2 and "--engine-only" in result.stdout.decode("utf8")


@pytest.mark.parametrize(
    "extra", ["codex", "--yes", "--dry-run", "--allow-scripts", "--backup=private", "--format=native"]
)
def test_self_test_never_combines_with_connection_changes(tmp_path, extra):
    result = subprocess.run(
        [str(CLI), "connect", "self-test", extra], cwd=tmp_path, capture_output=True, timeout=35, check=False
    )
    assert result.returncode == 2
    assert "private" not in result.stdout.decode("utf8")


@pytest.mark.mcp
def test_desktop_setup_and_activity(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    import anyio
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    project = tmp_path / "Desk hook"
    project.mkdir()
    monkeypatch.delenv("CADFORAI_WORKSPACE", raising=False)
    monkeypatch.setenv("CADFORAI_DAEMON", "off")
    assert link.write_active(project, pid=1, inst="local", app="test", version="1", take=True)
    code, rows = _connect(tmp_path, "list")
    assert code == 0 and {row["id"] for row in rows} >= {"codex", "claude-desktop", "vscode"}
    code, config = _connect(tmp_path, "setup", "claude-desktop")
    assert code == 0 and _connect(tmp_path, "check", "claude-desktop")[0] == 1
    entry = config["mcpServers"]["cad-for-ai"]
    definition = StdioServerParameters(
        command=entry["command"], args=entry["args"], env={**os.environ, **entry["env"]}, cwd=str(tmp_path)
    )

    async def verify():
        async with stdio_client(definition) as streams, ClientSession(*streams) as client:
            await client.initialize()
            response = await client.call_tool(
                "cad_call",
                {
                    "op": "measure.mass",
                    "params": {"model": "fixture:box:x_mm=10,y_mm=20,z_mm=30", "density_g_cm3": 2.7},
                },
            )
            result = json.loads(response.content[0].text)
            assert result["data"]["mass_g"] == 16.2
            assert result["meta"]["workspace"] == project.as_posix()
            code, status = await anyio.to_thread.run_sync(_connect, tmp_path, "check", "claude-desktop")
            assert code == 0 and status["viewer_active"]
            assert project.as_posix() not in json.dumps(status)
            (row,) = status["clients"]
            assert row["state"] == "connected"
            (session,) = row["sessions"]
            assert session["viewer_folder"] and session["mode"] == "follow"
            assert session["scripts"] is False and session["workspace_plugins"] is False

    anyio.run(verify)
    code, final = _connect(tmp_path, "status", "claude-desktop")
    assert code == 0 and final["clients"][0]["state"] == "not_seen"
