"""User-owned backup storage and guarded edits of a single MCP server entry."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import stat
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from cad_for_ai.core import link, paths
from cad_for_ai.core.errors import CadError
from cad_for_ai.serve.keyfile import owner_only, write_private

from .connect_edit import LIMIT, edit, entry, invalid, parse
from .connect_targets import Target

KEEP = 10
ACTIONS = ("add", "remove", "restore", "restore-file")


def digest(raw: bytes | None) -> str:
    return hashlib.sha256(b"\0" if raw is None else b"\1" + raw).hexdigest()


def _location(relative: str) -> Path:
    base = paths.state_dir()
    if base.is_symlink() or base.resolve() != base:
        raise invalid()
    path = base / relative
    if path.resolve() != path or path.is_symlink() or not path.is_relative_to(base):
        raise invalid()
    return path


def _read(path: Path) -> bytes | None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT or info.st_nlink != 1:
        raise invalid()
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise invalid()
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise invalid()
    return data


def _journal() -> dict:
    file = _location("viewer/connections.json")
    data = _read(file)
    if data is None:
        return {}
    if not owner_only(file):
        raise invalid()
    body = parse(data, False)
    for client, events in body.items():
        if not isinstance(events, list) or len(events) > KEEP or not re.fullmatch(r"[a-z-]+", client):
            raise invalid()
        for event in events:
            if not isinstance(event, dict) or not re.fullmatch(
                re.escape(client) + r"-[0-9]{8}T[0-9]{6}-[a-f0-9]{12}\.(?:json|toml)", str(event.get("backup"))
            ):
                raise invalid()
            if (
                event.get("action") not in ACTIONS
                or not isinstance(event.get("path"), str)
                or type(event.get("created_file")) is not bool
                or type(event.get("time")) not in (int, float)
                or any(not re.fullmatch("[0-9a-f]{64}", str(event.get(key))) for key in ("before", "after"))
            ):
                raise invalid()
    return body


def history(client: str) -> list[dict]:
    return _journal().get(client, [])


def backups(client: str) -> list[dict]:
    return [{key: event[key] for key in ("backup", "action", "time", "created_file")} for event in history(client)]


def _backup_file(name: str) -> Path:
    return _location("connect/backups/" + name)


def _recover(event: dict, target: Path) -> bytes | None:
    if event.get("path") != str(target):
        raise CadError("E_VIEW_CONFIRM", "The client settings location changed.", "Review the previous installation.")
    path = _backup_file(event["backup"])
    raw = _read(path)
    if raw is None or not owner_only(path):
        raise invalid()
    if event["created_file"] and raw:
        raise invalid()
    data = None if event["created_file"] else raw
    if event.get("before") != digest(data):
        raise CadError("E_VIEW_INPUT", "The backup no longer matches the original.", "Choose another backup.")
    return data


def _snapshot(client: str, action: str, path: Path, method: str, old: bytes | None, new: bytes | None) -> dict:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    ext = "toml" if method == "toml" else "json"
    name = f"{client}-{stamp}-{secrets.token_hex(6)}.{ext}"
    backup = _backup_file(name)
    write_private(backup, old or b"")
    if not owner_only(backup):
        raise invalid()
    return {
        "backup": name,
        "action": action,
        "path": str(path),
        "method": method,
        "time": time.time(),
        "created_file": old is None,
        "before": digest(old),
        "after": digest(new),
    }


def _journal_update(client: str, event: dict) -> None:
    records = _journal()
    rows = [event, *records.get(client, [])]
    records[client] = rows[:KEEP]
    write_private(
        _location("viewer/connections.json"),
        json.dumps(records, separators=(",", ":"), allow_nan=False).encode(),
        private_parent=False,
    )
    for expired in rows[KEEP:]:
        _backup_file(expired["backup"]).unlink(missing_ok=True)


def owned(client: str, value: dict | None) -> bool:
    env = value.get("env") if value else None
    aliases = ("vscode", "copilot-cli") if client in ("vscode", "copilot-cli") else (client,)
    if not value or not isinstance(env, dict) or env.get("CADFORAI_CLIENT") not in aliases:
        return False
    command = value.get("command")
    if not isinstance(command, str) or not Path(command).is_absolute():
        return False
    args = value.get("args")
    binary = Path(command).name.lower()
    if args == ["serve", "mcp"]:
        return binary in ("cadforai", "cadforai.exe")
    return args == ["-I", "-m", "cad_for_ai", "serve", "mcp"] and binary.startswith("python")


@dataclass
class Edit:
    target: Target
    action: str
    path: Path
    original: bytes | None
    updated: bytes | None
    current: dict | None
    desired: dict | None
    restoring: str | None = None

    @property
    def changed(self) -> bool:
        return self.original != self.updated

    @property
    def revision(self) -> str:
        items = [self.target.client, self.action, str(self.path), digest(self.original), digest(self.updated)]
        if self.restoring:
            items.append(self.restoring)
        return digest(json.dumps(items).encode())

    @property
    def foreign(self) -> bool:
        return self.current is not None and not owned(self.target.client, self.current)

    @property
    def confirm(self) -> bool:
        if not self.changed:
            return False
        return (
            self.foreign
            or self.action == "restore-file"
            or self.path != self.target.path
            or (
                self.desired is not None
                and (
                    not owned(self.target.client, self.desired)
                    or self.desired.get("env", {}).get("CADFORAI_ALLOW_SCRIPTS") != "0"
                )
            )
        )

    def web_allowed(self, generated: dict) -> bool:
        if not self.changed or self.confirm or self.target.method not in ("json", "toml"):
            return False
        if self.action in ("add", "remove"):
            return True
        # A recognizable executable name is not proof of identity. Never bring a
        # different command, environment or script permission back from a backup.
        return (
            self.action == "restore"
            and bool(self.restoring)
            and self.current in (None, generated)
            and self.desired in (None, generated)
        )


def prepare(target: Target, action: str, generated: dict, backup: str | None, *, entry_only: bool = False) -> Edit:
    path = target.destination()
    original = _read(path)
    raw = original or b""
    toml = target.toml
    current = entry(raw, toml)
    desired = generated if action == "add" else None
    restoring = None
    events = history(target.client)
    if action in ("restore", "restore-file"):
        if not backup and action == "restore-file":
            raise CadError("E_VIEW_CONFIRM", "Choose a whole-file backup.", "Pass --backup with an ID from backups.")
        event = next((e for e in events if not backup or e["backup"] == backup), None)
        if event is None:
            raise CadError("E_REF_NOT_FOUND", "No matching backup for this client.", "List backups for the client.")
        restoring = event["backup"]
        prior = _recover(event, path)
        desired = entry(prior or b"", toml)
        if not entry_only and (
            action == "restore-file" or (event["action"] != "restore-file" and event["after"] == digest(original))
        ):
            return Edit(target, action, path, original, prior, current, desired, restoring)
    updated = edit(raw, toml, desired) if current != desired else original
    # Undo an insertion exactly, including the original BOM, empty file or missing file.
    # After an independent change we must keep the new bytes outside our own entry.
    if action == "remove" and current is not None and events:
        event = events[0]
        if event["action"] != "restore-file" and event["after"] == digest(original) and event["path"] == str(path):
            prior = _recover(event, path)
            if entry(prior or b"", toml) is None:
                updated = prior
    return Edit(target, action, path, original, updated, current, desired, restoring)


def _same(plan: Edit) -> bool:
    return plan.target.destination() == plan.path and _read(plan.path) == plan.original


def _commit(plan: Edit) -> bool:
    """Keep the original file untouched until the last byte comparison passes."""
    path = plan.path
    temp = path.with_name(".cad-for-ai-" + secrets.token_hex(8) + ".tmp")
    try:
        mode = path.stat().st_mode if plan.original is not None else 0o600
        if not mode & stat.S_IWUSR:
            raise CadError("E_VIEW_INPUT", "Client settings are read-only.", "Copy the settings manually.")
        if plan.updated is not None:
            write_private(temp, plan.updated, private_parent=False)
            if os.name != "nt":
                os.chmod(temp, stat.S_IMODE(mode))
        for attempt in range(3):
            if not _same(plan):
                return False
            try:
                if plan.updated is None:
                    path.unlink()
                elif plan.original is None:
                    # Exclusive creation closes the absent-file race without overwriting a newly created file.
                    os.link(temp, path)
                else:
                    os.replace(temp, path)
                return True
            except FileExistsError:
                return False
            except PermissionError:
                if os.name != "nt" or attempt == 2:
                    raise
                time.sleep(0.025 * (attempt + 1))
        return False
    finally:
        temp.unlink(missing_ok=True)


def conflict() -> CadError:
    return CadError("E_VIEW_CONFIRM", "Client settings changed since review.", "Preview again before applying.")


def apply_file(
    target: Target,
    action: str,
    generated: dict,
    *,
    backup: str | None,
    yes: bool,
    revision: str | None,
    expected_revision: str | None = None,
) -> dict:
    with link._locked(_location("viewer/connections.lock")):
        for _ in range(3):
            plan = prepare(target, action, generated, backup, entry_only=revision is not None)
            # Native review also covers permissions. Bind it to the whole edit on
            # every retry, without granting the browser any additional authority.
            if expected_revision is not None and plan.revision != expected_revision:
                raise conflict()
            if revision is not None and (plan.revision != revision or not plan.web_allowed(generated)):
                raise conflict()
            if plan.confirm and not yes:
                raise CadError(
                    "E_VIEW_CONFIRM",
                    "Review the proposed client change first.",
                    "Run --dry-run, then --yes to confirm.",
                )
            if not plan.changed:
                return {"changed": False}
            event = _snapshot(target.client, action, plan.path, target.method, plan.original, plan.updated)
            try:
                committed = _commit(plan)
            except Exception:
                _backup_file(event["backup"]).unlink(missing_ok=True)
                raise
            if not committed:
                _backup_file(event["backup"]).unlink(missing_ok=True)
                continue
            _journal_update(target.client, event)
            if _read(plan.path) != plan.updated:
                raise conflict()
            return {"changed": True, "backup": event["backup"]}
    raise conflict()
