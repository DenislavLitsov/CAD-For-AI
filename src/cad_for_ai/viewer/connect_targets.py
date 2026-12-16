"""Resolve user-scoped client settings. No paths or executable names come from browser input."""

from __future__ import annotations

import base64
import io
import json
import os
import stat
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from cad_for_ai.core.errors import CadError

from .connect_edit import SERVER

RESTART = {
    "claude-code": "Start a new Claude Code session and check /mcp.",
    "claude-desktop": "Quit Claude Desktop completely before changing the file. Reopen it afterward.",
    "codex": "Start a new Codex session or restart its extension.",
    "cursor": "Restart Grok Build or Cursor.",
    "vscode": "Reload the VS Code window.",
    "copilot-cli": "Start a new Copilot CLI session.",
    "gemini": "Restart Gemini CLI.",
    "generic": "Restart the MCP server in your client.",
}
DOWNLOAD = {
    "claude-code": "https://code.claude.com/docs/en/setup",
    "claude-desktop": "https://claude.ai/download",
    "codex": "https://developers.openai.com/codex/cli/",
    "cursor": "https://cursor.com/downloads",
    "vscode": "https://code.visualstudio.com/download",
    "copilot-cli": "https://docs.github.com/en/copilot/how-tos/copilot-cli",
    "gemini": "https://geminicli.com/",
}


def _local(path: Path) -> Path:
    if not path.is_absolute() or path.drive.startswith("\\\\") or ".." in path.parts or path == path.parent:
        raise CadError(
            "E_PATH_OUTSIDE", "Expected an absolute local profile path.", "Review your client home settings."
        )
    return path


def profile() -> Path:
    variable = "USERPROFILE" if os.name == "nt" else "HOME"
    return _local(Path(os.environ[variable]) if os.environ.get(variable) else Path.home()).resolve()


def _env(key: str, fallback: Path) -> Path:
    return _local(Path(os.environ[key]) if os.environ.get(key) else fallback)


def _mtime(path: Path) -> int:
    try:
        info = path.lstat()
        return info.st_mtime_ns if stat.S_ISREG(info.st_mode) else 0
    except OSError:
        return 0


def _desktop(home: Path) -> Path:
    name = "claude_desktop_config.json"
    if sys.platform == "darwin":
        return home / "Library/Application Support/Claude" / name
    if os.name != "nt":
        return _env("XDG_CONFIG_HOME", home / ".config") / "Claude" / name
    local = _env("LOCALAPPDATA", home / "AppData/Local")
    candidates = [_env("APPDATA", home / "AppData/Roaming") / "Claude"]
    for folder in (local / "Claude-Data").glob("*"):
        if folder.is_dir() and not folder.is_symlink():
            candidates.append(folder)
    for folder in (local / "Packages").glob("Claude_*/LocalCache/Roaming/Claude"):
        if folder.is_dir():
            candidates.append(folder)

    def freshness(folder: Path) -> tuple[int, int, bool]:
        updated = max((_mtime(p) for p in (folder / "logs").glob("mcp*.log")), default=0)
        return updated, _mtime(folder / name), folder.is_dir()

    return max(candidates, key=freshness) / name


def _claude_binary(home: Path) -> Path | None:
    name = "claude.exe" if os.name == "nt" else "claude"
    candidates = [home / ".local/bin", home / ".claude/local"]
    candidates += [Path(p) for p in os.get_exec_path() if Path(p).is_absolute()]
    if os.name != "nt":
        candidates += [Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    for folder in candidates:
        command = folder / name
        if folder != Path.cwd() and command.is_file() and os.access(command, os.X_OK):
            return command
    return None


@dataclass(frozen=True)
class Target:
    client: str
    method: str
    path: Path | None

    @property
    def installed(self) -> bool:
        return bool(self.path and (self.path.is_file() if self.method == "cli" else self.path.parent.is_dir()))

    @property
    def toml(self) -> bool:
        return self.method == "toml"

    def destination(self) -> Path:
        if self.path is None or not self.installed or self.method not in ("json", "toml"):
            raise CadError(
                "E_DEP_MISSING", "Client settings folder unavailable.", "Start the client first or copy settings."
            )
        folder = self.path.parent
        target = self.path.resolve()
        if folder.resolve() != folder or target.parent != folder or (target != self.path and not target.is_file()):
            raise CadError(
                "E_PATH_OUTSIDE", "Settings redirect outside their directory.", "Copy the settings manually."
            )
        return target


def target(client: str) -> Target:
    home = profile()
    if client == "codex":
        return Target(client, "toml", _env("CODEX_HOME", home / ".codex") / "config.toml")
    if client in ("vscode", "copilot-cli"):
        return Target(client, "json", _env("COPILOT_HOME", home / ".copilot") / "mcp-config.json")
    if client == "cursor":
        return Target(client, "json", home / ".cursor/mcp.json")
    if client == "gemini":
        return Target(client, "json", home / ".gemini/settings.json")
    if client == "claude-desktop":
        return Target(client, "json", _desktop(home))
    if client == "claude-code":
        return Target(client, "cli", _claude_binary(home))
    return Target(client, "manual", None)


def install_url(client: str, server: dict) -> str | None:
    if client == "cursor":
        code = base64.b64encode(json.dumps(server).encode()).decode("ascii")
        return "cursor://anysphere.cursor-deeplink/mcp/install?name=" + SERVER + "&config=" + quote(code, safe="")
    if client == "vscode":
        return "vscode:mcp/install?" + quote(json.dumps({"name": SERVER, **server}), safe="")
    return None


_NODE = r"""'use strict';
const { spawn } = require('node:child_process');
const command = process.env.CADFORAI_COMMAND;

function failed(message, action) {
  process.exitCode = 3;
  console.error(message);
  if (process.stdin.isTTY) return;
  const chunks = [];
  let length = 0;
  let fallback = false;
  // Only an absent or unstartable command uses this reader. Successful
  // engines inherit the original pipes and own the entire conversation.
  const timer = setTimeout(finish, 500);
  function finish() {
    clearTimeout(timer);
    process.stdin.destroy();
  }
  process.stdout.on('error', finish);
  process.stdin.on('error', finish).on('end', finish).on('data', read);
  function read(chunk) {
    const end = chunk.indexOf(10);
    const data = end < 0 ? chunk : chunk.subarray(0, end);
    length += data.length;
    if (length >= 256 * 1024) return finish();
    chunks.push(data);
    if (end < 0) return;
    try {
      const request = JSON.parse(new TextDecoder('utf-8', { fatal: true }).decode(Buffer.concat(chunks)));
      const id = request?.id;
      if (request?.jsonrpc !== '2.0' || typeof request.method !== 'string' || !request.method ||
          'result' in request || 'error' in request ||
          (fallback && request.method !== 'initialize') ||
          !(Number.isSafeInteger(id) || (typeof id === 'string' && Array.from(id).length <= 256))) return finish();
      const error = { code: 41001, message, data: { action } };
      process.stdout.write(JSON.stringify({ jsonrpc: '2.0', id, error }) + '\n');
      if (request.method === 'server/discover') {
        // Auto-negotiating clients can follow a failed probe with initialize.
        fallback = true;
        length = 0;
        chunks.length = 0;
        if (end + 1 < chunk.length) read(chunk.subarray(end + 1));
        return;
      }
    } catch { /* No complete MCP request to answer. */ }
    finish();
  }
}

if (!command || !require('node:path').isAbsolute(command)) {
  failed('Set up CAD_For_AI in the desktop app and rebuild this extension.', 'setup');
} else {
  const child = spawn(command, ['serve', 'mcp'], {
    shell: false,
    windowsHide: true,
    stdio: 'inherit',
    env: {
      ...process.env,
      CADFORAI_ALLOW_PLUGINS: '0',
      CADFORAI_ALLOW_SCRIPTS: process.env.CADFORAI_ALLOW_SCRIPTS === 'true' ? '1' : '0'
    }
  });
  for (const signal of ['SIGINT', 'SIGTERM']) process.on(signal, () => child.kill(signal));
  child.once('error', () => {
    if (child.pid === undefined)
      failed('Cannot start CAD_For_AI. Check the engine installation and rebuild this extension.', 'repair');
  });
  child.on('exit', code => { process.exitCode = code ?? 1; });
}
"""


def desktop_bundle(executable: str) -> bytes:
    """A local MCPB extension, with an explicit opt-in script setting owned by the desktop client."""
    manifest = {
        "manifest_version": "0.3",
        "name": SERVER,
        "display_name": "CAD_For_AI",
        "version": "1.1.0",
        "description": "Open local CAD files, measure geometry and review viewer selections.",
        "author": {"name": "CAD_For_AI contributors"},
        "server": {
            "type": "node",
            "entry_point": "server/index.js",
            "mcp_config": {
                "command": "node",
                "args": ["${__dirname}/server/index.js"],
                "env": {
                    "CADFORAI_COMMAND": executable,
                    "CADFORAI_CLIENT": "claude-desktop",
                    "CADFORAI_START_DIR": "-",
                    "CADFORAI_ALLOW_SCRIPTS": "${user_config.allow_scripts}",
                },
            },
        },
        "user_config": {
            "allow_scripts": {
                "type": "boolean",
                "title": "Allow Python scripts",
                "description": "Allow model.script to execute Python code on your computer.",
                "default": False,
                "required": False,
            }
        },
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, indent=2))
        archive.writestr("server/index.js", _NODE)
    return output.getvalue()
