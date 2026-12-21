"""Shared file protocol for local viewer selections and note revisions."""

from __future__ import annotations

import json
import math
import re
import secrets
import stat
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from cad_for_ai.core import link
from cad_for_ai.core.errors import CadError, register_error
from cad_for_ai.core.workspace import Workspace, atomic_write, parse_record, read_bytes

register_error(
    "E_VIEW_STALE_REV", exit=3, fix="reload and retry the edit", doc="the viewer document changed concurrently"
)
register_error(
    "E_VIEW_UNVERIFIED", exit=3, fix="ask the user to confirm the note in the viewer", doc="unverified annotation"
)
register_error(
    "W_NOTE_UNVERIFIED",
    exit=0,
    fix="confirm with the user before acting",
    doc="unverified selection or notes from a folder",
    critical=True,
    marker="unverified",
)
register_error(
    "W_VIEWER_ELSEWHERE",
    exit=0,
    fix="check the current folder with the user",
    doc="the viewer shows another workspace",
    critical=True,
    marker="another folder",
)

MAX_ITEMS = 200
MAX_NOTES = 500
MAX_TEXT = 2000
UNDO_SECONDS = 300
_MAX_DOCUMENT = 16 * 1024 * 1024
_NAME = re.compile(r"[a-z][a-z0-9_-]{0,63}")
_NOTE = re.compile(r"n:[a-f0-9]{8}")
_KINDS = ("face", "edge", "vertex", "part", "point", "finding")


def _bad(field: str, reason: str) -> CadError:
    return CadError("E_PARAM_TYPE", f"invalid {field}", reason, param=field)


def _path(ws: Workspace, kind: str) -> Path:
    path = ws.state / "viewer" / f"{kind}.json"
    try:
        path.resolve().relative_to(ws.root.resolve())
    except (OSError, ValueError, RuntimeError) as exc:
        raise CadError(
            "E_PATH_OUTSIDE", "viewer record is outside the workspace", "use a local viewer directory"
        ) from exc
    return path


def _source(ws: Workspace, kind: str, limit: int = _MAX_DOCUMENT) -> bytes:
    """Capture precisely the bytes being edited, including unrecognized fields."""
    path = _path(ws, kind)
    info = path.lstat()
    if path.resolve() != path.absolute() or not stat.S_ISREG(info.st_mode) or info.st_size > limit:
        raise ValueError("invalid file or size")
    data = read_bytes(path)
    if len(data) > limit:
        raise ValueError("invalid file size")
    return data


def _read(ws: Workspace, kind: str) -> tuple[dict[str, Any], bytes | None]:
    try:
        source = _source(ws, kind)
        result = parse_record(source)
        if (
            not isinstance(result, dict)
            or result.get("cadforai") != 1
            or type(result.get("rev")) is not int
            or result["rev"] < 0
        ):
            raise ValueError("invalid version")
        key = "notes" if kind == "notes" else "items"
        entries = result.get(key)
        limit = MAX_NOTES if kind == "notes" else MAX_ITEMS
        if not isinstance(entries, list) or len(entries) > limit or any(not isinstance(item, dict) for item in entries):
            raise ValueError("invalid entries")
        if kind == "notes":
            ids = [item.get("id") for item in entries]
            if any(not isinstance(n, str) or not _NOTE.fullmatch(n) for n in ids) or len(set(ids)) != len(ids):
                raise ValueError("invalid note ids")
            if any(not isinstance(n.get("model"), str) for n in entries):
                raise ValueError("invalid note model")
            if type(result.get("next_no")) is not int or result["next_no"] < 1:
                raise ValueError("invalid note numbering")
        return result, source
    except FileNotFoundError:
        if kind == "notes":
            return {"cadforai": 1, "rev": 0, "notes": [], "next_no": 1}, None
        return {"cadforai": 1, "rev": 0, "items": [], "active": False}, None
    except (ValueError, RecursionError) as exc:
        raise CadError(
            "E_SCHEMA_INVALID",
            f"invalid viewer {kind} file",
            "restore a valid record or remove the damaged file after backing it up",
        ) from exc


def _public(entry: dict) -> dict:
    item = dict(entry)
    item["verified"] = link.verify(item)
    item.pop("sig", None)
    return item


def _messages(note: dict) -> list[dict]:
    """Preserve a legacy signed answer on the first follow-up. Its original time can be unknown."""
    if "thread" in note:
        return list(note["thread"])
    if not note.get("reply"):
        return []
    return [
        {
            "role": "agent",
            "by": note.get("replied_by") or "agent",
            "text": note["reply"],
            "t": None,
            "status": None,
        }
    ]


def _public_notes(ws: Workspace, record: dict) -> dict:
    # Keep signed records and their numbering intact for restoration. Filter
    # only the public view, including the response to an unrelated edit.
    archived = ws.trashed_names()
    notes = []
    for note in record["notes"]:
        if note["model"] in archived:
            continue
        item = _public(note)
        # A copied project may supply arbitrary JSON. Only display verified conversations.
        item["thread"] = _messages(note) if item["verified"] else []
        notes.append(item)
    return {**record, "notes": notes}


def read_selection(ws: Workspace) -> dict:
    """The most recent saved selection, including its active and verification flags."""
    return _public(_read(ws, "selection")[0])


def read_notes(ws: Workspace) -> dict:
    """Every visible note and its verification flag, in display number order."""
    return _public_notes(ws, _read(ws, "notes")[0])


def _write(ws: Workspace, kind: str, record: dict, source: bytes | None) -> None:
    data = json.dumps(record, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode("ascii")
    if len(data) > _MAX_DOCUMENT:
        raise CadError("E_TOO_LARGE", "viewer data exceeds 16 MiB", "reduce the selection or remove old pins")

    def unchanged() -> None:
        # A sync client can replace a document even while we hold workspace.lock.
        # Recheck on every retry, including when a second writer used the same rev.
        ws._check_location()
        try:
            if source == _source(ws, kind):
                return
        except FileNotFoundError:
            if source is None:
                return
        except ValueError:
            pass
        raise CadError(
            "E_VIEW_STALE_REV",
            f"The {kind} document changed during the edit.",
            "Reload and review the current revision before repeating the change.",
            param="base_rev",
        )

    atomic_write(_path(ws, kind), data, before_replace=unchanged)
    ws.append_event({"ev": kind, "rev": record["rev"]})


def _check_revision(kind: str, record: dict, base_rev: int) -> None:
    if type(base_rev) is not int or base_rev < 0:
        raise _bad("base_rev", "pass the revision returned by the viewer")
    if base_rev != record["rev"]:
        raise CadError(
            "E_VIEW_STALE_REV",
            f"{kind} changed since revision {base_rev}",
            "reload before repeating the change",
            param="base_rev",
        )


def _text(value: Any, key: str, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise _bad(key, f"pass text between 1 and {limit} characters")
    return value


def _number(value: Any) -> bool:
    return type(value) in (float, int) and abs(value) < math.inf


def _point(value: Any, key: str) -> list | None:
    if value is not None and (
        not isinstance(value, (tuple, list)) or len(value) != 3 or not all(_number(v) for v in value)
    ):
        raise _bad(key, "pass three finite coordinates")
    return list(value) if value is not None else None


def _camera(value: Any) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise _bad("camera", "pass camera vectors and projection settings")
    result = {k: _point(value[k], k) for k in ("eye_mm", "target_mm", "up") if k in value}
    if "ortho" in value:
        if not isinstance(value["ortho"], bool):
            raise _bad("ortho", "pass a boolean")
        result["ortho"] = value["ortho"]
    if "fov_deg" in value:
        if not _number(value["fov_deg"]) or not 0 < value["fov_deg"] < 180:
            raise _bad("fov_deg", "pass an angle between 0 and 180 degrees")
        result["fov_deg"] = value["fov_deg"]
    return result


def _identity(ws: Workspace, payload: Mapping[str, Any]) -> dict:
    name = payload.get("model")
    v = payload.get("v")
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise _bad("model", "use the name of a saved workspace model")
    if name in ws.trashed_names():
        raise CadError("E_VIEW_STALE_REV", "The model is in Trash.", "Restore it before picking or adding notes.")
    if v is not None and (type(v) is not int or v < 1):
        raise _bad("v", "pass a positive version number")
    handle = ws.resolve(name if v is None else f"{name}@v{v}")
    if payload.get("hash") and payload["hash"] != handle.hash:
        raise CadError(
            "E_REF_STALE",
            "the displayed model hash differs from the saved version",
            "reload this version before picking again",
        )
    return {"model": name, "v": handle.version, "hash": handle.hash, "kind": handle.kind}


def _context(ws: Workspace, payload: Mapping[str, Any]) -> dict:
    identity = _identity(ws, payload)
    pose = payload.get("pose", {})
    if not isinstance(pose, dict) or not all(isinstance(k, str) and _number(v) for k, v in pose.items()):
        raise _bad("pose", "supply finite numeric values for free joints")
    if pose:
        free = set()
        if identity["kind"] == "asm":
            model = ws.load_object(identity["hash"])
            free = {j.name for j in model.coordinate_joints() if j.kind != "fixed"} - {
                c.driven for c in model.couplings
            }
        unknown = sorted(set(pose) - free)
        if unknown:
            raise CadError(
                "E_PARAM_UNKNOWN",
                f"{unknown[0]!r} is not a free joint",
                "pass values only for free joints",
                param="pose",
                allowed=sorted(free),
            )
        model.joint_values(pose)
    return {**identity, "pose": pose, "camera": _camera(payload.get("camera"))}


def _location(item: Mapping[str, Any]) -> dict:
    ref = item.get("ref")
    if ref is not None:
        ref = _text(ref, "ref", 512)
        if "::" in ref or any(ord(c) < 32 for c in ref):
            raise _bad("ref", "give a local feature name without a model qualifier")
    return {"ref": ref, "at_mm": _point(item.get("at_mm"), "at_mm"), "normal": _point(item.get("normal"), "normal")}


def _item(ws: Workspace, context: dict, item: Any) -> dict:
    if not isinstance(item, Mapping) or item.get("kind") not in _KINDS:
        raise _bad("items", "select a face, edge, vertex, part, point or finding")
    name = item.get("model", context["model"])
    version = item.get("v", context["v"] if name == context["model"] else None)
    if name != context["model"] or version != context["v"] or type(version) is not int:
        version = _identity(ws, {"model": name, "v": version})["v"]
    row = {"model": name, "v": version, "kind": item["kind"], **_location(item)}
    if row["kind"] == "finding":
        result = _text(item.get("result"), "result", 66)
        letter = _text(item.get("letter"), "letter", 8)
        if not re.fullmatch(r"r:[a-f0-9]{8,64}", result) or not re.fullmatch(r"[A-Z]+", letter):
            raise _bad("finding", "provide a result id and an uppercase finding letter")
        row.update(result=result, letter=letter, code=_text(item.get("code"), "code", 96))
    elif row["kind"] == "point":
        if row["at_mm"] is None:
            raise _bad("at_mm", "a point requires three coordinates")
    elif not row["ref"]:
        raise _bad("ref", "pick an entity with a named reference")
    return row


def write_selection(ws: Workspace, payload: Mapping[str, Any], *, base_rev: int) -> dict:
    """Publish a signed pick. Clearing keeps the last verified pick for an agent asking about it."""
    ws.ensure()
    with ws.lock():
        current, source = _read(ws, "selection")
        _check_revision("selection", current, base_rev)
        active = payload.get("active", True)
        if not isinstance(active, bool):
            raise _bad("active", "pass a boolean")
        if active:
            items = payload.get("items", [])
            if not isinstance(items, list) or len(items) > MAX_ITEMS:
                raise _bad("items", f"select up to {MAX_ITEMS} entities")
            fields = _context(ws, payload)
            fields["items"] = [_item(ws, fields, item) for item in items]
            if payload.get("via") == "hosted":
                fields["via"] = "hosted"
        else:
            fields = current if link.verify(current) else {"items": []}
        record = {**fields, "cadforai": 1, "rev": base_rev + 1, "active": active, "t": round(time.time(), 3)}
        record["sig"] = link.sign(record)
        _write(ws, "selection", record, source)
    return _public(record)


def age(item: dict) -> int | None:
    stamp = item.get("t")
    return max(0, round(time.time() - stamp)) if _number(stamp) else None


def model_ref(item: dict) -> str | None:
    name = item.get("model")
    v = item.get("v")
    if isinstance(name, str) and _NAME.fullmatch(name) and type(v) is int and v > 0:
        return f"{name}@v{v}"
    return None


def reference(item: dict) -> str | None:
    model = model_ref(item)
    if model is None:
        return None
    ref = item.get("ref")
    if isinstance(ref, str) and ref:
        return f"{model}::{ref}"
    point = item.get("at_mm")
    if isinstance(point, list) and len(point) == 3 and all(_number(v) for v in point):
        return f"{model}::point({','.join(str(v) for v in point)})"
    return model


def find_note(ws: Workspace, record: dict, nid: str) -> dict:
    for note in record["notes"]:
        if note["id"] == nid:
            if note.get("model") in ws.trashed_names():
                raise CadError("E_REF_NOT_FOUND", "This note belongs to a model in Trash.", "Restore the model first.")
            return note
    raise CadError(
        "E_REF_NOT_FOUND",
        f"no note {nid!r} in {ws.root}",
        "list viewer.notes with status=all in this workspace",
        param="ids",
    )


def _check_verified(note: dict) -> None:
    if not link.verify(note):
        raise CadError(
            "E_VIEW_UNVERIFIED",
            f"note {note['id']} was not signed by this user",
            "confirm its content and adopt it in the local viewer first",
        )


def _save_notes(ws: Workspace, record: dict, source: bytes | None) -> dict:
    record["rev"] += 1
    _write(ws, "notes", record, source)
    return _public_notes(ws, record)


class DeletedNotes:
    """Short-lived undo history owned by one viewer worker, never serialized into the project."""

    def __init__(self) -> None:
        self._entries: dict[str, tuple[Path, float, dict]] = {}

    def _expire(self) -> None:
        now = time.monotonic()
        self._entries = {key: entry for key, entry in self._entries.items() if entry[1] > now}

    def remember(self, ws: Workspace, note: dict) -> dict:
        self._expire()
        while len(self._entries) >= 20:
            del self._entries[next(iter(self._entries))]
        token = secrets.token_hex(16)
        self._entries[token] = (ws.root, time.monotonic() + UNDO_SECONDS, dict(note))
        return {"token": token, "no": note["no"], "expires": time.time() + UNDO_SECONDS}

    def restore(self, ws: Workspace, record: dict, payload: Mapping[str, Any], source: bytes | None) -> dict:
        self._expire()
        token = payload.get("token")
        if set(payload) != {"token"} or not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{32}", token):
            raise _bad("token", "Use the undo token returned by the deletion.")
        entry = self._entries.get(token)
        if not entry or entry[0] != ws.root:
            raise CadError(
                "E_REF_NOT_FOUND",
                "This note can no longer be restored.",
                "Undo expires after five minutes or when the viewer closes.",
            )
        note = entry[2]
        _check_verified(note)
        _identity(ws, note)
        if len(record["notes"]) >= MAX_NOTES:
            raise CadError("E_TOO_LARGE", "There is no room to restore the note.", "Free up one note, then retry.")
        if record["next_no"] <= note["no"] or any(
            n.get("no") == note["no"] or n["id"] == note["id"] for n in record["notes"]
        ):
            raise CadError(
                "E_VIEW_STALE_REV",
                "That note number is already in use or history was reset.",
                "Refresh and review the current notes.",
            )
        # Restore the original signed payload, including any agent reply and timestamp.
        index = next(
            (i for i, n in enumerate(record["notes"]) if type(n.get("no")) is int and n["no"] > note["no"]),
            len(record["notes"]),
        )
        record["notes"].insert(index, note)
        result = _save_notes(ws, record, source)
        del self._entries[token]
        return result


def update_notes(
    ws: Workspace, action: str, payload: Mapping[str, Any], *, base_rev: int, undo: DeletedNotes | None = None
) -> dict:
    """Edit a user annotation at one revision. Only explicit adoption may sign unverified text."""
    ws.ensure()
    with ws.lock():
        record, source = _read(ws, "notes")
        _check_revision("notes", record, base_rev)
        notes = record["notes"]
        now = round(time.time(), 3)
        if action == "undo-delete" and undo is not None:
            return undo.restore(ws, record, payload, source)
        if action == "add":
            if len(notes) >= MAX_NOTES:
                archived = ws.trashed_names()
                done = [
                    n for n in notes if n.get("status") == "done" and n.get("model") not in archived and link.verify(n)
                ]
                if not done:
                    raise CadError("E_TOO_LARGE", "500 pins in this workspace", "close or remove a note first")
                notes.remove(min(done, key=lambda n: n["t_done"]))
            existing = {n["id"] for n in notes}
            nid = "n:" + secrets.token_hex(4)
            while nid in existing:
                nid = "n:" + secrets.token_hex(4)
            note = {
                **_context(ws, payload),
                **_location(payload),
                "id": nid,
                "no": record["next_no"],
                "text": _text(payload.get("text"), "text"),
                "status": "open",
                "by": "user",
                "reply": None,
                "replied_by": None,
                "t_done": None,
            }
            notes.append(note)
            record["next_no"] += 1
        else:
            note = find_note(ws, record, _text(payload.get("id"), "id", 10))
            if action == "delete":
                notes.remove(note)
                updated = _save_notes(ws, record, source)
                if undo is not None and link.verify(note):
                    updated["undo"] = undo.remember(ws, note)
                return updated
            if action == "adopt":
                validated = {
                    **_context(ws, note),
                    **_location(note),
                    "text": _text(note.get("text"), "text"),
                    "id": note["id"],
                    "no": note.get("no"),
                    "by": "user",
                    "reply": None,
                    "replied_by": None,
                    "status": "open",
                    "t_done": None,
                }
                if type(validated["no"]) is not int or validated["no"] < 1:
                    raise _bad("no", "use a positive note number")
                note.clear()
                note.update(validated)
            else:
                _check_verified(note)
                if action == "edit":
                    note["thread"] = _messages(note)
                    note.update(
                        text=_text(payload.get("text"), "text"), status="open", reply=None, replied_by=None, t_done=None
                    )
                elif action == "comment":
                    if set(payload) != {"id", "text"}:
                        raise _bad("comment", "supply only id and text for a follow-up")
                    message = _text(payload.get("text"), "text")
                    note["thread"] = [
                        *_messages(note),
                        {"role": "user", "by": "user", "text": message, "t": now, "status": "open"},
                    ]
                    note.update(status="open", t_done=None)
                elif action == "done":
                    note.update(status="done", t_done=now)
                elif action == "reopen":
                    note.update(status="open", t_done=None)
                else:
                    raise _bad("action", "choose add, edit, comment, done, reopen, adopt or delete")
        note["t"] = now
        note["sig"] = link.sign(note)
        return _save_notes(ws, record, source)


def answer_notes(ws: Workspace, ids: Sequence[str], reply: str, done: bool, *, base_rev: int | None = None) -> dict:
    """Answer existing signed notes in one atomic edit, with no side effects on unknown IDs."""
    text = _text(reply, "reply")
    ws.ensure()
    with ws.lock():
        record, source = _read(ws, "notes")
        if base_rev is not None:
            _check_revision("notes", record, base_rev)
        targets = [find_note(ws, record, nid) for nid in dict.fromkeys(ids)]
        for note in targets:
            _check_verified(note)
        now = round(time.time(), 3)
        by = link.actor()
        actor = by["client"] or by["via"]
        status = "done" if done else "answered"
        for note in targets:
            note["thread"] = [
                *_messages(note),
                {"role": "agent", "by": actor, "text": text, "t": now, "status": status},
            ]
            note.update(
                reply=text,
                replied_by=actor,
                status=status,
                t_done=now if done else None,
            )
            note["sig"] = link.sign(note)
        return _save_notes(ws, record, source)
