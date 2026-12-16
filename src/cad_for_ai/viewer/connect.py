"""Generate MCP settings and manage explicitly reviewed local client connections."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import sysconfig
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cad_for_ai.core import link
from cad_for_ai.core.errors import CadError
from cad_for_ai.serve.keyfile import write_private

from . import connect_store as store
from .connect_edit import SERVER, toml_block
from .connect_targets import DOWNLOAD, RESTART, Target, desktop_bundle, install_url, profile, target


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


def _launcher(*, managed: bool = True) -> tuple[str, list[str]]:
    """Use only the current installation. Looking up cadforai on PATH can select another environment."""
    scripts = Path(sysconfig.get_path("scripts"))
    entry = scripts / ("cadforai.exe" if os.name == "nt" else "cadforai")
    env = scripts.parent
    if managed and env.name == "venv" and env.parent.parent.name == "engine":
        desktop = env.parent.parent.parent
        stable = desktop / "launcher" / "venv" / scripts.name / entry.name
        if (desktop / "engine/current.json").is_file() and stable.is_file() and os.access(stable, os.X_OK):
            return str(stable), ["serve", "mcp"]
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
    from cad_for_ai.mcp import dependency

    available = dependency.installed()
    sessions = link.sessions()
    viewer = link.viewer_active()
    rows = []
    for key in [client] if client else CLIENTS:
        records = [
            item
            for item in sessions
            if item.get("client") == key and item.get("via") == "mcp" and item.get("transport") == "stdio"
        ]
        try:
            updates = store.history(key) if records else []
        except (CadError, OSError):
            updates = []
        modified = updates[0]["time"] if updates else 0
        active = []
        for item in records:
            session = _session(item, viewer)
            started = item.get("started")
            session["restart_required"] = bool(modified and (type(started) not in (int, float) or started < modified))
            active.append(session)
        fresh = [row for row in active if not row["restart_required"]]
        confirmed = any(item["confirmed"] for item in fresh)
        rows.append(
            {
                "client": key,
                "state": "connected" if confirmed else "waiting" if fresh else "restart" if active else "not_seen",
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


def _require_client(client: str) -> Target:
    if client not in CLIENTS:
        raise CadError("E_PARAM_RANGE", "Unknown AI client.", "Use cadforai connect list.")
    try:
        return target(client)
    except OSError:
        raise CadError("E_VIEW_INPUT", "Cannot locate client settings.", "Copy the settings manually.") from None


def _generated(client: str, allow_scripts: bool = False) -> dict:
    item = settings(client)[CLIENTS[client].group][SERVER]
    if client in ("vscode", "copilot-cli"):
        item["env"].pop("CADFORAI_START_DIR", None)
        item["tools"] = ["*"]
    if allow_scripts:
        item["env"]["CADFORAI_ALLOW_SCRIPTS"] = "1"
    return item


def _details(dest: Target) -> dict[str, Any]:
    return {
        "id": dest.client,
        "client": dest.client,
        "method": dest.method,
        "installed": dest.installed,
        "path": str(dest.path) if dest.path else None,
        "restart": RESTART[dest.client],
        "download": DOWNLOAD.get(dest.client),
    }


def detect(client: str | None = None) -> list[dict]:
    """Inspect known user entries. Never start a client or inspect the current project's settings."""
    results = []
    for key in [client] if client else CLIENTS:
        try:
            dest = _require_client(key)
            info = _details(dest)
            if dest.installed and dest.method in ("toml", "json"):
                change = store.prepare(dest, "add", _generated(key), None)
                info["entry_state"] = _state(change)
                info["scripts_enabled"] = change.current == _generated(key, True)
                info["matches_launcher"] = info["entry_state"] == "managed" or info["scripts_enabled"]
            else:
                info["entry_state"] = "unknown" if dest.installed else "missing"
            results.append(info)
        except (CadError, OSError, ValueError):
            results.append(
                {
                    "id": key,
                    "client": key,
                    "installed": False,
                    "entry_state": "unavailable",
                    "method": "manual",
                    "restart": RESTART.get(key, ""),
                }
            )
    return results


def _state(plan: store.Edit) -> str:
    if plan.current is None:
        return "missing"
    if plan.foreign:
        return "foreign"
    return "managed" if plan.current == _generated(plan.target.client) else "different"


def preview(
    client: str,
    action: str = "add",
    *,
    allow_scripts: bool = False,
    backup: str | None = None,
    entry_only: bool = False,
) -> dict:
    """Preview only our intended entry. Never return another server's settings, environment or backup bytes."""
    if action not in store.ACTIONS or (allow_scripts and action != "add"):
        raise CadError("E_PARAM_RANGE", "Unknown connection change.", "Choose add, remove, restore or restore-file.")
    if entry_only and (action != "restore" or not isinstance(backup, str) or not backup):
        raise store.conflict()
    dest = _require_client(client)
    desired = _generated(client, allow_scripts)
    result = {
        **_details(dest),
        "action": action,
        "entry_state": "unknown",
        "web_allowed": False,
        "requires_confirmation": allow_scripts,
        "revision": None,
        "change": "manual",
        "settings": toml_block(desired, "\n")
        if client == "codex"
        else json.dumps({"mcpServers": {SERVER: desired}}, indent=2),
        "install_url": install_url(client, settings(client)[CLIENTS[client].group][SERVER]),
    }
    if dest.method == "cli":
        if dest.installed:
            result["change"] = "cli"
            if action in ("add", "remove"):
                result["argv"] = [str(dest.path), "mcp", *_claude_argv(action, desired)]
        return result
    if not dest.installed or dest.method == "manual":
        return result
    try:
        change = store.prepare(dest, action, desired, backup, entry_only=entry_only)
    except (OSError, ValueError, RecursionError):
        raise CadError("E_VIEW_INPUT", "Cannot read client settings.", "Copy the settings manually.") from None
    state = _state(change)
    operation = (
        "unchanged"
        if not change.changed
        else (
            "restore-file"
            if action == "restore-file"
            else "remove"
            if change.desired is None
            else "add"
            if change.current is None
            else "replace"
        )
    )
    result.update(
        path=str(change.path),
        entry_state=state,
        # A recognizable filename alone does not establish that the launcher,
        # arguments and environment came from this application.
        matches_launcher=change.current in (_generated(client), _generated(client, True)),
        scripts_enabled=change.current == _generated(client, True),
        change=operation,
        revision=change.revision,
        requires_confirmation=change.confirm,
        web_allowed=(action in ("add", "remove") or entry_only) and not allow_scripts and change.web_allowed(desired),
        backup=change.restoring,
    )
    if action != "add" and not (entry_only and result["web_allowed"] and change.desired == desired):
        result.pop("settings", None)
    if entry_only:
        result.pop("install_url", None)
    if action == "restore-file":
        from .connect_edit import parse

        before = parse(change.original or b"", dest.toml)
        after = parse(change.updated or b"", dest.toml)
        result["affected_sections"] = sum(before.get(key) != after.get(key) for key in before.keys() | after.keys())
        result["removes_file"] = change.updated is None
    return result


def reviewed(client: str, action: str, revision: str, backup: str | None = None) -> dict:
    """Browser-safe operation. Re-derive every target, permission and value before applying a reviewed plan."""
    if (
        action not in ("add", "remove", "restore")
        or (action != "restore" and backup is not None)
        or not isinstance(revision, str)
        or not re.fullmatch("[a-f0-9]{64}", revision)
    ):
        raise store.conflict()
    plan = preview(client, action, backup=backup, entry_only=action == "restore")
    if not plan["web_allowed"] or plan["revision"] != revision:
        raise store.conflict()
    return apply(client, action, revision=revision, backup=backup)


def backups(client: str) -> list[dict]:
    _require_client(client)
    return store.backups(client)


def bundle(client: str, *, dry_run: bool = False) -> dict:
    """Build the desktop extension locally, without opening or installing it."""
    if client != "claude-desktop":
        raise CadError("E_PARAM_RANGE", "This bundle targets Claude Desktop.", "Use bundle claude-desktop.")
    command, args = _launcher()
    if args != ["serve", "mcp"]:
        raise CadError("E_DEP_MISSING", "A standalone cadforai command is required.", "Reinstall CAD_For_AI.")
    path = store._location("connect/cad-for-ai.mcpb")
    if not dry_run:
        write_private(path, desktop_bundle(command), private_parent=False)
    return {
        "client": client,
        "path": str(path),
        "dry_run": dry_run,
        "next": "Review and install the extension in Claude Desktop.",
    }


def _desktop_stopped() -> None:
    try:
        import psutil
    except ImportError:
        raise CadError(
            "E_DEP_MISSING", "Cannot check whether Claude Desktop is closed.", "Install psutil or use the extension."
        ) from None
    if any((row.info.get("name") or "").lower() in ("claude", "claude.exe") for row in psutil.process_iter(["name"])):
        raise CadError("E_VIEW_CONFIRM", "Claude may still be running.", "Quit Claude Desktop completely, then retry.")


def _claude_argv(action: str, server: dict) -> list[str]:
    if action == "remove":
        return ["remove", SERVER, "--scope", "user"]
    arguments = [token for key, value in server["env"].items() for token in ("--env", f"{key}={value}")]
    return [
        "add",
        *arguments,
        "--transport",
        "stdio",
        "--scope",
        "user",
        SERVER,
        "--",
        server["command"],
        *server["args"],
    ]


def _claude_policy(result: subprocess.CompletedProcess[str], server: dict) -> str | None:
    """Return the exact script policy for a recognized user entry, or None for a confirmed absence."""
    if result.returncode:
        absent = f"No MCP server found with name: {SERVER}"
        if result.returncode == 1 and absent in (result.stdout.strip(), result.stderr.strip()):
            return None
        raise CadError(
            "E_VIEW_INPUT", "Claude Code could not read the entry.", "Check claude mcp get cad-for-ai before retrying."
        )
    conflict = CadError(
        "E_VIEW_CONFIRM", "Claude Code already has an unrecognized entry.", "Review the entry in Claude Code."
    )
    lines = result.stdout.strip().splitlines()
    if not lines or lines[0].strip() != f"{SERVER}:":
        raise conflict
    fields: dict[str, str] = {}
    settings: dict[str, str] = {}
    for line in lines[1:]:
        if not line.strip() or line.startswith("To remove this server"):
            continue
        if "Environment" in fields:
            match = re.fullmatch(r"([A-Z_0-9]+)(?:=|: *)(.*)", line.strip())
            if not match or match[1] in settings:
                raise conflict
            settings[match[1]] = match[2]
        else:
            key, sep, value = line.strip().partition(":")
            if not sep or key not in {"Scope", "Status", "Type", "Command", "Args", "Environment"} or key in fields:
                raise conflict
            fields[key] = value.strip()
    policy = settings.get("CADFORAI_ALLOW_SCRIPTS")
    if (
        not re.fullmatch(r"User config(?: \([^()]*\))?", fields.get("Scope", ""))
        or fields.get("Type") != "stdio"
        or fields.get("Command") != server["command"]
        or fields.get("Args") != " ".join(server["args"])
        or fields.get("Environment") != ""
        or policy not in ("0", "1")
        or settings != {**server["env"], "CADFORAI_ALLOW_SCRIPTS": policy}
    ):
        raise conflict
    return policy


def _claude(dest: Target, action: str, allow_scripts: bool) -> dict:
    """Claude Code owns its user settings. Never edit its file or forward any client output."""
    if not dest.path:
        raise CadError("E_DEP_MISSING", "Claude Code was not found.", "Copy the server settings manually.")
    if action not in ("add", "remove"):
        raise CadError("E_VIEW_INPUT", "Claude Code manages its own history.", "Use the inverse add or remove command.")

    def invoke(*args: str):
        try:
            return subprocess.run(
                [str(dest.path), "mcp", *args],
                cwd=profile(),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=30,
                check=False,
                encoding="utf-8",
                errors="replace",
            )
        except (OSError, subprocess.TimeoutExpired):
            raise CadError("E_VIEW_INPUT", "Claude Code did not finish.", "Check the client installation.") from None

    server = _generated(dest.client, allow_scripts)
    policy = _claude_policy(invoke("get", SERVER), server)
    desired = server["env"]["CADFORAI_ALLOW_SCRIPTS"] if action == "add" else None
    if (policy is not None) == (action == "add"):
        if policy != desired:
            raise CadError(
                "E_VIEW_CONFIRM",
                "The existing script policy differs or is unknown.",
                "Review the current entry before replacing it.",
            )
        return {"changed": False}
    result = invoke(*_claude_argv(action, server))
    if result.returncode or _claude_policy(invoke("get", SERVER), server) != desired:
        raise CadError("E_VIEW_INPUT", "Claude Code could not confirm the change.", "Check claude mcp get cad-for-ai.")
    return {"changed": True}


def apply(
    client: str,
    action: str,
    *,
    yes: bool = False,
    allow_scripts: bool = False,
    backup: str | None = None,
    revision: str | None = None,
    expected_revision: str | None = None,
) -> dict:
    """Apply one client-specific change. Privileged options are only available from the local CLI."""
    dest = _require_client(client)
    if action not in store.ACTIONS or (allow_scripts and action != "add"):
        raise CadError("E_PARAM_RANGE", "Invalid connection options.", "Review cadforai connect --help.")
    if allow_scripts and not yes:
        raise CadError(
            "E_VIEW_CONFIRM",
            "Python scripts can execute code on this computer.",
            "Review --dry-run before using --yes.",
        )
    if revision is not None and (dest.method not in ("toml", "json") or yes or allow_scripts):
        raise store.conflict()
    if expected_revision is not None and (
        revision is not None
        or dest.method not in ("toml", "json")
        or not re.fullmatch("[a-f0-9]{64}", expected_revision)
    ):
        raise store.conflict()
    if client == "claude-desktop":
        _desktop_stopped()
    if dest.method == "cli":
        result = _claude(dest, action, allow_scripts)
    else:
        try:
            result = store.apply_file(
                dest,
                action,
                _generated(client, allow_scripts),
                backup=backup,
                yes=yes,
                revision=revision,
                expected_revision=expected_revision,
            )
        except (OSError, ValueError, RecursionError):
            raise CadError(
                "E_VIEW_INPUT",
                "Could not safely finish the settings update.",
                "Check client permissions and preview again.",
            ) from None
    return {"client": client, "action": action, "restart": RESTART[client], **result}
