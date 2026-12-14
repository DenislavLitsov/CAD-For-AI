"""Read local MCP presence and generate a configuration fragment. Never edit client settings."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import sysconfig
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cad_for_ai.core import link
from cad_for_ai.core.errors import CadError

SERVER = "cad-for-ai"


@dataclass(frozen=True)
class Client:
    label: str
    target: str
    group: str = "mcpServers"
    start: str | None = None
    stdio_type: bool = False


CLIENTS = {
    "claude-desktop": Client("Claude Desktop", "claude_desktop_config.json", start="-"),
    "claude-code": Client("Claude Code", ".mcp.json", start="env:CLAUDE_PROJECT_DIR"),
    "codex": Client("Codex", "config.toml", group="mcp_servers"),
    "vscode": Client("VS Code", ".vscode/mcp.json", group="servers", start="${workspaceFolder}", stdio_type=True),
    "copilot-cli": Client("GitHub Copilot CLI", "mcp-config.json", stdio_type=True),
    "cursor": Client("Grok Build / Cursor", ".cursor/mcp.json", start="${workspaceFolder}", stdio_type=True),
    "gemini": Client("Gemini CLI", "settings.json"),
    "generic": Client("Other local stdio client", "MCP server settings"),
}


def clients() -> list[dict[str, str]]:
    return [
        {"id": key, "label": spec.label, "target": spec.target, "format": "toml" if key == "codex" else "json"}
        for key, spec in CLIENTS.items()
    ]


def _launcher() -> tuple[str, list[str]]:
    """Use only the current installation. Looking up cadforai on PATH can select another environment."""
    scripts = Path(sysconfig.get_path("scripts"))
    entry = scripts / ("cadforai.exe" if os.name == "nt" else "cadforai")
    if entry.is_absolute() and entry.is_file() and os.access(entry, os.X_OK):
        return str(entry), ["serve", "mcp"]
    # Preserve the path of a venv Python symlink. Resolving it would leave the environment.
    executable = Path(sys.executable)
    if not executable.is_absolute() or not executable.is_file():
        raise CadError("E_DEP_MISSING", "CAD_For_AI launcher unavailable", "reinstall the package in this environment")
    return str(executable), ["-I", "-m", "cad_for_ai", "serve", "mcp"]


def settings(client: str) -> dict[str, Any]:
    """Build a fragment to merge into the client's server map. No shell expansion or inherited secrets."""
    spec = CLIENTS[client]
    command, args = _launcher()
    env = {"CADFORAI_CLIENT": client, "CADFORAI_ALLOW_SCRIPTS": "0", "CADFORAI_ALLOW_PLUGINS": "0"}
    if spec.start:
        env["CADFORAI_START_DIR"] = spec.start
    entry: dict[str, Any] = {"command": command, "args": args, "env": env}
    if spec.stdio_type:
        entry["type"] = "stdio"
    if client == "codex":
        entry["startup_timeout_sec"] = 60
    return {spec.group: {SERVER: entry}}


def setup(client: str, *, as_json: bool = False) -> str:
    """Return copyable native settings, or structured JSON for clients that generate their own configuration."""
    config = settings(client)
    if client != "codex" or as_json:
        return json.dumps(config, separators=(",", ":"), ensure_ascii=True)
    entry = config["mcp_servers"][SERVER]
    section = "mcp_servers." + SERVER
    # Double-quoted JSON strings escape quotes, backslashes and control characters for TOML basic strings.
    # Preserve non-BMP characters directly because TOML escapes cannot represent UTF-16 surrogate pairs.
    rows = [f"[{section}]"]
    for field in ("command", "args", "startup_timeout_sec"):
        rows.append(f"{field} = {json.dumps(entry[field], ensure_ascii=False)}")
    rows.extend(["", f"[{section}.env]"])
    rows.extend(f"{key} = {json.dumps(value)}" for key, value in entry["env"].items())
    return "\n".join(rows)


def _session(row: dict, viewer: link.ViewerActive | None) -> dict[str, Any]:
    """Return only explicit fields. Never expose workspace paths, client metadata, command lines or secrets."""
    mode = row.get("mode")
    workspace = row.get("workspace")
    same = None
    if viewer and isinstance(workspace, str) and workspace:
        # Compare recorded path strings without accessing any client-supplied network paths.
        same = os.path.normcase(os.path.normpath(workspace)) == os.path.normcase(os.path.normpath(viewer.workspace))
    return {
        "confirmed": bool(row.get("client_info")) or type(row.get("last_call")) in (float, int),
        "heartbeat_age_s": max(0, round(time.time() - row["heartbeat"], 1)),
        "mode": mode if mode in ("pinned", "chosen", "follow", "sticky", "default") else None,
        "viewer_folder": same,
        "scripts": row.get("scripts") is True,
        "workspace_plugins": row.get("plugins") is True,
    }


def status(client: str | None = None) -> dict[str, Any]:
    """Report observed MCP activity independently of whether a client may have saved a configuration."""
    available = importlib.util.find_spec("mcp") is not None
    sessions = link.sessions()
    viewer = link.viewer_active()
    rows = []
    for key in [client] if client else CLIENTS:
        active = [
            _session(item, viewer)
            for item in sessions
            if item.get("client") == key and item.get("via") == "mcp" and item.get("transport") == "stdio"
        ]
        confirmed = any(item["confirmed"] for item in active)
        rows.append(
            {
                "client": key,
                "state": "connected" if confirmed else "waiting" if active else "not_seen",
                "sessions": active,
            }
        )
    report = {
        "mcp_installed": available,
        "viewer_active": viewer is not None,
        "heartbeat_timeout_s": link.SESSION_STALE_S,
        "clients": rows,
    }
    if not available:
        report["fix"] = "Install the mcp extra in this environment."
    return report
