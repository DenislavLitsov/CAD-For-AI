"""Guarded user configuration changes. Every target, state file and CLI lives in a test sandbox."""

from __future__ import annotations

import base64
import codecs
import json
import os
import shutil
import stat
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.serve.keyfile import owner_only
from cad_for_ai.viewer import connect
from cad_for_ai.viewer import connect_store as store
from cad_for_ai.viewer import connect_targets as targets

NODE = shutil.which("node")


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path.resolve() / "Test user"
    root.mkdir()
    for folder in ("project", ".codex", ".gemini", ".cursor", ".copilot", ".local/bin"):
        (root / folder).mkdir(parents=True)
    monkeypatch.chdir(root / "project")
    for key, path in {
        "USERPROFILE": root,
        "HOME": root if os.name != "nt" else root / "wrong-home",
        "APPDATA": root / "roaming",
        "LOCALAPPDATA": root / "local",
        "XDG_STATE_HOME": root / "state",
        "XDG_CONFIG_HOME": root / "config",
        "COPILOT_HOME": root / ".copilot",
        "CODEX_HOME": root / ".codex",
        "PATH": root / ".local/bin",
    }.items():
        monkeypatch.setenv(key, str(path))
    monkeypatch.delenv("FLATPAK_ID", raising=False)
    monkeypatch.setattr(connect, "_desktop_stopped", lambda: None)
    desktop = targets.target("claude-desktop").path
    desktop.parent.mkdir(parents=True, exist_ok=True)
    assert desktop.is_relative_to(root)
    return root


JSON_FILES = [
    b"{}",
    b"",
    b" \n",
    b'{"theme": "light"}\n',
    codecs.BOM_UTF8 + b'{"mcpServers":{}}\r\n',
    b'{\r\n\t"mcpServers": {\r\n\t\t"old": {"args":["}","a\\\\b"]}\r\n\t}\r\n}\r\n',
    b'{\n    "mcpServers" : {  }, "profile": "other"\n}',
    b'{"mcpServers":{"other":{"token":"secret-do-not-log"}}}',
    b'{"mcpServers":{"nested":{"env":{"items":[{},["{\\"a\\"}"]]}}},"v":1}',
    b'{"\\u006dcpServers":{ "a":1, "b" : [1,2]}}',
    b'{"prefs":{"colour":"\\u00ff","sort":false},"n":null}',
    b'{"mcpServers": {},"n":1.2300000,"other":2e-6}\r\n',
]


@pytest.mark.parametrize("client", ["claude-desktop", "cursor", "vscode", "copilot-cli", "gemini"])
@pytest.mark.parametrize("before", JSON_FILES)
def test_preserve_json(home, client, before):
    path = targets.target(client).path
    assert path.is_relative_to(home)
    path.write_bytes(before)
    plan = connect.preview(client)
    assert plan["change"] == "add" and plan["web_allowed"] and path.read_bytes() == before
    assert "secret-do-not-log" not in json.dumps(plan)
    answer = connect.reviewed(client, "add", plan["revision"])
    assert answer["changed"] and (path.read_bytes().startswith(codecs.BOM_UTF8) == before.startswith(codecs.BOM_UTF8))
    inserted = json.loads(path.read_bytes())["mcpServers"]["cad-for-ai"]
    assert inserted["env"]["CADFORAI_CLIENT"] == client
    assert inserted["env"]["CADFORAI_ALLOW_PLUGINS"] == inserted["env"]["CADFORAI_ALLOW_SCRIPTS"] == "0"
    if client == "vscode":
        assert inserted["tools"] == ["*"] and "CADFORAI_START_DIR" not in inserted["env"]
    backup = store._backup_file(answer["backup"])
    assert owner_only(backup) and backup.read_bytes() == before
    stamp = path.stat().st_mtime_ns
    assert not connect.apply(client, "add")["changed"]
    assert path.stat().st_mtime_ns == stamp and len(connect.backups(client)) == 1
    remove = connect.preview(client, "remove")
    connect.reviewed(client, "remove", remove["revision"])
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "before",
    [
        b"",
        b"# top\nmodel = 'first'\n",
        codecs.BOM_UTF8 + b"theme = 'dark'\r\n",
        b"[mcp_servers.other]\ncommand = 'tool'  # annotation\n",
        b"[mcp_servers]\n# shared settings\n",
        b"answer = [1,\n2,3]\n",
        b"[profiles.test]\nkey='keep me'",
        b"notes = '''example\n[mcp_servers.cad-for-ai]\ncommand='example'\n'''\n",
    ],
)
def test_preserve_toml(home, before, monkeypatch):
    tomllib = pytest.importorskip("tomli" if sys.version_info < (3, 11) else "tomllib")

    path = home / ".codex/config.toml"
    path.write_bytes(before)
    executable = str(home / "Dev's tools" / "cadforai.exe")
    monkeypatch.setattr(connect, "_launcher", lambda: (executable, ["serve", "mcp"]))
    connect.apply("codex", "add")
    after = path.read_bytes()
    assert after.startswith(before)
    assert tomllib.loads(after.decode("utf-8-sig"))["mcp_servers"]["cad-for-ai"]["command"] == executable
    connect.apply("codex", "remove")
    assert path.read_bytes() == before


def test_missing_parser_never_writes_or_replaces_codex_settings(home, monkeypatch):
    from cad_for_ai.viewer import connect_edit

    path = home / ".codex/config.toml"
    original = b"# keep me\n[custom]\nname = 'private'\n"
    path.write_bytes(original)
    monkeypatch.setitem(sys.modules, "tomllib", None)
    monkeypatch.setitem(sys.modules, "tomli", None)
    with pytest.raises(CadError) as failure:
        connect.apply("codex", "add")
    assert failure.value.code == "E_DEP_MISSING" and "setup codex" in failure.value.fix
    assert path.read_bytes() == original and not connect.backups("codex")
    assert "private" not in str(failure.value)
    assert connect_edit.parse(b'{"mcpServers":{}}', False) == {"mcpServers": {}}
    assert "mcp_servers.cad-for-ai" in connect.setup("codex")


@pytest.mark.parametrize(
    "before",
    [b"", b"# comment\n", b"a=1\r\n", b"a=1", b"# settings\n\n", codecs.BOM_UTF8 + b"title = 'there'\r\n"],
)
def test_generated_toml_replacement_does_not_accumulate_separator_lines(before):
    from cad_for_ai.viewer import connect_edit

    original = {"command": "tool", "args": ["serve", "mcp"], "env": {"test": "off"}}
    changed = {**original, "env": {"test": "on"}}
    inserted = connect_edit.edit(before, True, original)
    toggled = inserted
    for _ in range(4):
        toggled = connect_edit.edit(toggled, True, changed)
        toggled = connect_edit.edit(toggled, True, original)
        assert toggled == inserted
    assert connect_edit.edit(toggled, True, None) == before


@pytest.mark.parametrize("nl", [b"\n", b"\r\n"])
def test_codex_removal_after_an_independent_edit_preserves_the_new_bytes(home, nl):
    path = home / ".codex/config.toml"
    original = b"# before" + nl + b"colour = 'blue'" + nl
    path.write_bytes(original)
    connect.apply("codex", "add")
    suffix = nl + b"# later change" + nl + b"[mcp_servers.other]" + nl + b"command = 'tool'" + nl
    path.write_bytes(path.read_bytes() + suffix)
    connect.apply("codex", "remove")
    assert path.read_bytes() == original + suffix


@pytest.mark.parametrize(
    "bad",
    [
        b'{"mcpServers":{},"mcpServers":{}}',
        b'{"server":{"key":"1","key":"2"}}',
        b'{"mcpServers":3}',
        b'{"mcpServers":{"cad-for-ai":null}}',
        b'{"number":Infinity}',
        b'{// note\n"n":2}',
        b"[1]",
        b"\xf0\x00",
        b" " * (1024 * 1024 + 1),
    ],
)
def test_invalid_files_are_never_written(home, bad):
    path = home / ".cursor/mcp.json"
    path.write_bytes(bad)
    with pytest.raises(CadError):
        connect.apply("cursor", "add")
    assert path.read_bytes() == bad and not connect.backups("cursor")


def test_native_review_binds_permissions_and_client_state_to_the_same_revision(home):
    path = home / ".codex/config.toml"
    original = b'[unrelated]\nmessage = "do not disclose"\n'
    path.write_bytes(original)
    proposed = connect.preview("codex", "add", allow_scripts=True)
    assert not proposed["web_allowed"] and not proposed["matches_launcher"]
    assert "do not disclose" not in json.dumps(proposed)
    with pytest.raises(CadError):
        connect.apply("codex", "add", allow_scripts=True, expected_revision=proposed["revision"])
    with pytest.raises(CadError):
        connect.apply("codex", "add", yes=True, expected_revision=proposed["revision"])
    newer = original + b"count = 3\n"
    path.write_bytes(newer)
    with pytest.raises(CadError):
        connect.apply("codex", "add", yes=True, allow_scripts=True, expected_revision=proposed["revision"])
    assert path.read_bytes() == newer and not connect.backups("codex")
    current = connect.preview("codex", "add", allow_scripts=True)
    connect.apply("codex", "add", yes=True, allow_scripts=True, expected_revision=current["revision"])
    assert path.read_bytes().startswith(newer)
    (entry,) = connect.detect("codex")
    assert entry["scripts_enabled"] and entry["matches_launcher"]
    safe = connect.preview("codex", "add")
    assert safe["scripts_enabled"] and safe["matches_launcher"]
    with pytest.raises(CadError):
        connect.reviewed("codex", "add", current["revision"])
    connect.apply("codex", "add", yes=True, expected_revision=safe["revision"])
    (entry,) = connect.detect("codex")
    assert not entry["scripts_enabled"] and entry["matches_launcher"]
    assert path.read_bytes().startswith(newer)


def test_native_review_rechecks_after_concurrent_write(home, monkeypatch):
    path = home / ".cursor/mcp.json"
    initial = connect.preview("cursor")

    def race(_plan):
        path.write_bytes(b'{"mcpServers":{"extra":{"command":"keep"}}}')
        return False

    monkeypatch.setattr(store, "_commit", race)
    with pytest.raises(CadError, match="changed since review"):
        connect.apply("cursor", "add", yes=True, expected_revision=initial["revision"])
    assert not connect.backups("cursor")
    assert list(json.loads(path.read_bytes())["mcpServers"]) == ["extra"]


def test_foreign_replace_and_undo(home):
    path = home / ".cursor/mcp.json"
    original = b'{"mcpServers":{"cad-for-ai":{"command":"other","token":"hidden-value"}}}'
    path.write_bytes(original)
    plan = connect.preview("cursor")
    assert plan["requires_confirmation"] and not plan["web_allowed"]
    assert "hidden-value" not in json.dumps(plan)
    with pytest.raises(CadError):
        connect.reviewed("cursor", "add", plan["revision"])
    with pytest.raises(CadError):
        connect.apply("cursor", "add")
    assert path.read_bytes() == original
    first = connect.apply("cursor", "add", yes=True)
    data = json.loads(path.read_bytes())
    data["mcpServers"]["added-later"] = {"cmd": "do not delete"}
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(CadError):
        connect.apply("cursor", "restore")
    connect.apply("cursor", "restore", yes=True)
    restored = json.loads(path.read_bytes())["mcpServers"]
    assert restored["cad-for-ai"]["command"] == "other" and "added-later" in restored
    args = {"backup": first["backup"]}
    preview = connect.preview("cursor", "restore-file", **args)
    assert preview["affected_sections"] == 1
    assert "hidden-value" not in json.dumps(preview)
    with pytest.raises(CadError):
        connect.apply("cursor", "restore-file", **args)
    connect.apply("cursor", "restore-file", yes=True, **args)
    assert path.read_bytes() == original


def test_script_permission_and_guarded_backups(home):
    path = home / ".cursor/mcp.json"
    with pytest.raises(CadError):
        connect.apply("cursor", "add", allow_scripts=True)
    assert not path.exists()
    for i in range(13):
        connect.apply("cursor", "add", allow_scripts=i % 2 == 0, yes=True)
    assert len(connect.backups("cursor")) == 10
    assert len(list(store._location("connect/backups").iterdir())) == 10
    latest = connect.backups("cursor")[0]["backup"]
    store._backup_file(latest).write_bytes(b"{}")
    with pytest.raises(CadError):
        connect.apply("cursor", "restore")
    with pytest.raises(CadError):
        connect.apply("cursor", "restore", backup="../config.toml")


@pytest.mark.parametrize("client", ["cursor", "codex", "claude-desktop", "vscode", "copilot-cli", "gemini"])
def test_reviewed_entry_recovery_keeps_other_settings_and_can_be_undone(home, client):
    dest = targets.target(client)
    assert dest.path.is_relative_to(home)
    other = b'# unchanged party\nkey = "hidden-value"\n' if dest.toml else b'{"external":"hidden-value"}'
    dest.path.write_bytes(other)
    connect.apply(client, "add")
    saved = connect.apply(client, "remove")["backup"]
    # Make a legitimate, unrelated change *after* the backup.
    before = other.replace(b"hidden-value", b"private-revision")
    dest.path.write_bytes(before)
    plan = connect.preview(client, "restore", backup=saved, entry_only=True)
    assert plan["web_allowed"] and plan["change"] == "add" and plan["backup"] == saved
    assert "private-revision" not in json.dumps(plan) and "hidden-value" not in json.dumps(plan)
    assert "CADFORAI_ALLOW_SCRIPTS" in plan["settings"]
    assert dest.path.read_bytes() == before
    answer = connect.reviewed(client, "restore", plan["revision"], saved)
    assert answer["changed"] and answer["backup"] != saved
    assert store._backup_file(answer["backup"]).read_bytes() == before
    assert b"private-revision" in dest.path.read_bytes()
    assert connect.preview(client)["entry_state"] == "managed"
    undo = connect.preview(client, "restore", backup=answer["backup"], entry_only=True)
    assert undo["change"] == "remove" and undo["web_allowed"] and "settings" not in undo
    connect.reviewed(client, "restore", undo["revision"], answer["backup"])
    assert b"private-revision" in dest.path.read_bytes()
    assert connect.preview(client)["entry_state"] == "missing"


@pytest.mark.parametrize("mode", ["script", "plugin", "elsewhere", "arguments", "env", "other"])
def test_entry_recovery_never_offers_custom_commands_or_environment(home, mode):
    path = home / ".cursor/mcp.json"
    value = connect._generated("cursor")
    if mode == "script":
        value["env"]["CADFORAI_ALLOW_SCRIPTS"] = "1"
    elif mode == "plugin":
        value["env"]["CADFORAI_ALLOW_PLUGINS"] = "1"
    elif mode == "elsewhere":
        value["command"] = str(home / "untrusted" / "cadforai.exe")
    elif mode == "arguments":
        value["args"].append("--allow-scripts")
    elif mode == "env":
        value["env"]["OTHER_SECRET"] = "hidden-value"
    else:
        value = {"command": "custom-command", "token": "hidden-value"}
    path.write_text(json.dumps({"mcpServers": {"cad-for-ai": value}}), encoding="utf-8")
    saved = connect.apply("cursor", "remove", yes=True)["backup"]
    before = path.read_bytes()
    plan = connect.preview("cursor", "restore", backup=saved, entry_only=True)
    assert not plan["web_allowed"] and "settings" not in plan
    assert "hidden-value" not in json.dumps(plan) and "custom-command" not in json.dumps(plan)
    with pytest.raises(CadError):
        connect.reviewed("cursor", "restore", plan["revision"], saved)
    with pytest.raises(CadError):
        connect.apply("cursor", "restore", backup=saved, revision=plan["revision"])
    assert path.read_bytes() == before


def test_reviewed_recovery_binds_backup_id_and_rechecks_settings(home):
    path = home / ".cursor/mcp.json"
    path.write_bytes(b"{}")
    copies = []
    for _ in range(2):
        connect.apply("cursor", "add")
        copies.append(connect.apply("cursor", "remove")["backup"])
    plan = connect.preview("cursor", "restore", backup=copies[0], entry_only=True)
    assert plan["web_allowed"]
    for other in (None, "", copies[1], "../private.json"):
        with pytest.raises(CadError):
            connect.reviewed("cursor", "restore", plan["revision"], other)
    with pytest.raises(CadError):
        connect.reviewed("cursor", "restore-file", plan["revision"], copies[0])
    path.write_bytes(b'{"later":true}')
    with pytest.raises(CadError):
        connect.reviewed("cursor", "restore", plan["revision"], copies[0])
    assert path.read_bytes() == b'{"later":true}'
    changed = connect.preview("cursor", "restore", backup=copies[0], entry_only=True)
    store._backup_file(copies[0]).write_bytes(b"{}")
    with pytest.raises(CadError):
        connect.reviewed("cursor", "restore", changed["revision"], copies[0])
    assert path.read_bytes() == b'{"later":true}'


def test_competing_changes_and_stale_reviews(home, monkeypatch):
    path = home / ".cursor/mcp.json"
    plan = connect.preview("cursor")
    path.write_text('{"new":42}', encoding="utf-8")
    with pytest.raises(CadError):
        connect.reviewed("cursor", "add", plan["revision"])
    assert path.read_bytes() == b'{"new":42}'
    actual = store._commit
    calls = []

    def competing(edit):
        calls.append(1)
        if len(calls) < 3:
            path.write_text(json.dumps({"new": len(calls)}), encoding="utf-8")
        return actual(edit)

    monkeypatch.setattr(store, "_commit", competing)
    connect.apply("cursor", "add")
    assert len(calls) == 3 and json.loads(path.read_bytes())["new"] == 2


def test_missing_folder_and_read_only(home):
    file = home / ".cursor/mcp.json"
    file.parent.rmdir()
    with pytest.raises(CadError):
        connect.apply("cursor", "add")
    assert not file.parent.exists()
    file.parent.mkdir()
    file.write_bytes(b"{}")
    file.chmod(stat.S_IREAD)
    try:
        with pytest.raises(CadError):
            connect.apply("cursor", "add")
        assert file.read_bytes() == b"{}"
    finally:
        file.chmod(stat.S_IREAD | stat.S_IWRITE)


def test_missing_file_created_then_removed(home):
    path = home / ".cursor/mcp.json"
    connect.apply("cursor", "add")
    assert path.exists()
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    connect.apply("cursor", "remove")
    assert not path.exists()
    connect.apply("cursor", "restore")
    assert path.is_file()


def test_stale_session_is_not_confirmation_of_a_new_install(home, monkeypatch):
    profile = {
        "via": "mcp",
        "transport": "stdio",
        "client": "cursor",
        "started": time.time() - 3,
        "heartbeat": time.time(),
        "last_call": time.time(),
    }
    monkeypatch.setattr(connect.link, "sessions", lambda: [profile])
    assert connect.status("cursor")["clients"][0]["state"] == "connected"
    connect.apply("cursor", "add")
    assert connect.status("cursor")["clients"][0]["state"] == "restart"
    profile["started"] = time.time() + 1
    assert connect.status("cursor")["clients"][0]["state"] == "connected"


def test_spoofed_identity_cannot_bypass_browser_review(home):
    path = home / ".cursor/mcp.json"
    suspicious = {"command": "other", "args": ["serve", "mcp"], "env": {"CADFORAI_CLIENT": "cursor"}}
    path.write_text(json.dumps({"mcpServers": {"cad-for-ai": suspicious}}), encoding="utf-8")
    for action in ("add", "remove"):
        proposal = connect.preview("cursor", action)
        assert proposal["entry_state"] == "foreign" and not proposal["web_allowed"]
        with pytest.raises(CadError):
            connect.reviewed("cursor", action, proposal["revision"])


def test_wrong_entry_cannot_overwrite_unrelated_changes_after_whole_restore(home):
    path = home / ".cursor/mcp.json"
    path.write_bytes(b'{"theme":"blue"}')
    first = connect.apply("cursor", "add")["backup"]
    current = json.loads(path.read_bytes())
    current["theme"] = "red"
    path.write_text(json.dumps(current), encoding="utf-8")
    connect.apply("cursor", "restore-file", backup=first, yes=True)
    connect.apply("cursor", "restore")
    after = json.loads(path.read_bytes())
    assert after["theme"] == "blue" and "cad-for-ai" in after["mcpServers"]


def test_links_are_preserved_or_refused(home):
    path = home / ".cursor/mcp.json"
    settings = path.with_name("settings.json")
    settings.write_bytes(b"{}")
    try:
        path.symlink_to(settings)
    except OSError:
        pytest.skip("This OS user cannot create symbolic links")
    assert not connect.preview("cursor")["web_allowed"]
    connect.apply("cursor", "add", yes=True)
    assert path.is_symlink() and "cad-for-ai" in json.loads(settings.read_bytes())["mcpServers"]
    path.unlink()
    outside = home / "other.json"
    outside.write_bytes(b"{}")
    path.symlink_to(outside)
    with pytest.raises(CadError):
        connect.apply("cursor", "add", yes=True)
    assert outside.read_bytes() == b"{}"


def test_links_and_detection(home):
    assert targets.profile() == home
    assert not any((home / "project").iterdir())
    apps = connect.detect()
    assert "cursor" in {r["id"] for r in apps if r["installed"]}
    for key in ("cursor", "vscode"):
        plan = connect.preview(key)
        link = urlsplit(plan["install_url"])
        assert link.scheme == key
        if key == "cursor":
            entry = json.loads(base64.b64decode(parse_qs(link.query)["config"][0]))
        else:
            entry = json.loads(unquote(link.query))
            assert entry.pop("name") == "cad-for-ai"
        assert entry["command"] == connect._launcher()[0]
    assert not any((home / "project").iterdir())


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop layouts")
def test_desktop_candidates(home):
    active = home / "local/Claude-Data/Claude_123"
    log = active / "logs/mcp-server-cad-for-ai.log"
    log.parent.mkdir(parents=True)
    log.write_bytes(b"")
    old = home / "roaming/Claude/claude_desktop_config.json"
    old.write_bytes(b"{}")
    now = time.time()
    os.utime(old, (now + 100, now + 100))
    assert targets.target("claude-desktop").path == active / old.name


def test_extension_is_private_and_contains_a_local_launcher(home):
    result = connect.bundle("claude-desktop", dry_run=True)
    path = Path(result["path"])
    assert path.is_relative_to(home) and not path.exists()
    connect.bundle("claude-desktop")
    assert owner_only(path)
    with zipfile.ZipFile(path) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["manifest_version"] == "0.3"
        config = manifest["server"]["mcp_config"]
        assert config["env"]["CADFORAI_CLIENT"] == "claude-desktop"
        assert config["env"]["CADFORAI_ALLOW_SCRIPTS"] == "${user_config.allow_scripts}"
        assert not manifest["user_config"]["allow_scripts"]["default"]
        if NODE:
            script = home / "test.js"
            script.write_bytes(archive.read("server/index.js"))
            run = subprocess.run(
                [NODE, str(script)],
                cwd=home,
                env={**os.environ, "CADFORAI_COMMAND": ""},
                capture_output=True,
                check=False,
                timeout=12,
            )
            assert run.returncode == 3 and not run.stdout
            (home / "serve").write_text(
                "import sys, os\n"
                "assert sys.argv[1:] == ['mcp']\n"
                "assert os.environ['CADFORAI_ALLOW_SCRIPTS'] == '0'\n"
                "sys.stdout.buffer.write(sys.stdin.buffer.read())\n"
                "raise SystemExit(37)\n",
                encoding="utf-8",
            )
            blob = bytes(range(256)) * 40960
            echo = subprocess.run(
                [NODE, str(script)],
                cwd=home,
                env={**os.environ, "CADFORAI_COMMAND": sys.executable},
                input=blob,
                capture_output=True,
                check=False,
                timeout=30,
            )
            assert echo.returncode == 37 and echo.stdout == blob


def _claude_entry():
    command, args = connect._launcher()
    return f"""cad-for-ai:
  Scope: User config (available in all your projects)
  Status: ✓ Connected
  Type: stdio
  Command: {command}
  Args: {" ".join(args)}
  Environment:
    CADFORAI_CLIENT=claude-code
    CADFORAI_ALLOW_SCRIPTS=0
    CADFORAI_ALLOW_PLUGINS=0
    CADFORAI_START_DIR=env:CLAUDE_PROJECT_DIR

To remove this server, run: claude mcp remove "cad-for-ai" -s user
"""


def _claude_response(found):
    return subprocess.CompletedProcess(
        [],
        0 if found else 1,
        _claude_entry() if found else "",
        "" if found else "No MCP server found with name: cad-for-ai\n",
    )


def test_claude_code_uses_argv_and_verifies_changes(home, monkeypatch):
    executable = home / ".local/bin" / ("claude.exe" if os.name == "nt" else "claude")
    executable.touch(mode=0o700)
    if os.name != "nt":
        executable.chmod(0o700)
    commands = []
    added = False

    def fake(argv, **kwargs):
        nonlocal added
        assert argv[:2] == [str(executable), "mcp"]
        assert kwargs["cwd"] == home and not kwargs.get("shell")
        commands.append(argv[2:])
        if argv[2] == "get":
            return _claude_response(added)
        added = argv[2] == "add"
        return subprocess.CompletedProcess(argv, 0, "private-value", "")

    monkeypatch.setattr(subprocess, "run", fake)
    assert connect.preview("claude-code")["method"] == "cli"
    assert not commands
    result = connect.apply("claude-code", "add")
    assert "private-value" not in json.dumps(result) and result["changed"]
    assert commands[0] == commands[2] == ["get", "cad-for-ai"]
    assert commands[1][-9:] == [
        "--transport",
        "stdio",
        "--scope",
        "user",
        "cad-for-ai",
        "--",
        connect._launcher()[0],
        "serve",
        "mcp",
    ]
    assert "CADFORAI_CLIENT=claude-code" in commands[1]
    assert "CADFORAI_START_DIR=env:CLAUDE_PROJECT_DIR" in commands[1]
    assert not connect.apply("claude-code", "add")["changed"]
    assert connect.apply("claude-code", "remove")["changed"]
    assert commands[-2] == ["remove", "cad-for-ai", "--scope", "user"]
    assert not (home / ".claude.json").exists()


@pytest.mark.parametrize(
    ("original", "replacement"),
    [
        ("Scope: User config", "Scope: Project config"),
        ("Type: stdio", "Type: http"),
        ("Command: ", "Command: different "),
        ("serve mcp", "serve mcp --extra"),
        ("CADFORAI_ALLOW_PLUGINS=0", "CADFORAI_ALLOW_PLUGINS=1"),
        ("CADFORAI_CLIENT=claude-code", "CADFORAI_CLIENT=claude-code-other"),
        ("CADFORAI_ALLOW_SCRIPTS=0", "CADFORAI_ALLOW_SCRIPTS=0\n    CADFORAI_ALLOW_SCRIPTS=1"),
        ("Environment:", "Environment:\n    EXTRA=private-value"),
    ],
)
def test_claude_code_preserves_other_configurations(home, monkeypatch, original, replacement):
    reply = _claude_response(True)
    reply.stdout = reply.stdout.replace(original, replacement)
    dest = targets.Target("claude-code", "cli", home / "claude")
    commands = []

    def fake(argv, **kwargs):
        commands.append(argv[2])
        return reply

    monkeypatch.setattr(subprocess, "run", fake)
    for action in ("add", "remove"):
        with pytest.raises(CadError) as fault:
            connect._claude(dest, action, False)
        assert fault.value.code == "E_VIEW_CONFIRM" and "private-value" not in str(fault.value)
    assert commands == ["get", "get"]


def test_claude_code_failed_lookup_is_not_absence_and_changed_readback_is_not_success(home, monkeypatch):
    dest = targets.Target("claude-code", "cli", home / "claude")
    failure = subprocess.CompletedProcess([], 1, "", "private-value")
    commands = []
    current = _claude_response(True)
    different = _claude_response(True)
    different.stdout = different.stdout.replace("CADFORAI_ALLOW_SCRIPTS=0", "CADFORAI_ALLOW_SCRIPTS=1")
    responses = iter([failure, failure, _claude_response(False), current, different, current, current, failure])

    def fake(argv, **kwargs):
        commands.append(argv[2])
        return next(responses)

    monkeypatch.setattr(subprocess, "run", fake)
    for action in ("add", "remove", "add", "remove"):
        with pytest.raises(CadError) as fault:
            connect._claude(dest, action, False)
        assert fault.value.code == "E_VIEW_INPUT" and "private-value" not in str(fault.value)
    assert commands == ["get", "get", "get", "add", "get", "get", "remove", "get"]
