"""Per-user viewer history and display preferences. No files are written to a project."""

from __future__ import annotations

import base64
import hashlib
import io
import re
import secrets
import stat
import struct
import time
import zlib
from pathlib import Path

from cad_for_ai.core import link, paths
from cad_for_ai.core.workspace import _unsuitable
from cad_for_ai.serve.keyfile import write_private

_MAX_RECENT = 20
_MAX_PNG = 256 * 1024
_PREFIX = "data:image/png;base64,"
_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", 320, 200)
_END = b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
_ID = re.compile(r"[a-f0-9]{32}")
_DEFAULTS = {"theme": "system", "shortcuts": True}


def _local(base: Path, folder: str) -> Path:
    path = base.resolve() / folder
    # A simultaneous first writer can create intermediate directories during a
    # non-strict resolve on Windows. Inspect the final entry directly and use
    # strict resolution only for an existing directory.
    try:
        info = path.lstat()
    except FileNotFoundError:
        return path
    if not stat.S_ISDIR(info.st_mode) or path.resolve(strict=True) != path:
        raise ValueError("The viewer data directory must not redirect to another folder.")
    return path


def _history() -> Path:
    return _local(paths.state_dir(), "viewer") / "recent.json"


def _settings() -> Path:
    return _local(paths.config_dir(), "viewer") / "prefs.json"


def _directory(path: Path) -> tuple[Path, list[int]]:
    if not path.is_absolute() or path.drive.startswith("\\\\"):
        raise ValueError("Choose a local project directory.")
    root = path.resolve(strict=True)
    info = root.stat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or _unsuitable(root, implicit=True)
        or (root / ".cadforai").resolve() != root / ".cadforai"
    ):
        raise ValueError("Choose a project folder outside home and system roots.")
    # Directory mtime/ctime change as project files are added. Birth time, when
    # supported, also distinguishes directory IDs reused by the filesystem.
    return root, [info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", 0)]


def _checked(row: dict) -> Path | None:
    try:
        path = Path(row["path"])
        root, identity = _directory(path)
        if path == root and identity == row["identity"]:
            return root
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def _load(file: Path) -> list[dict]:
    # Only IDs issued locally are valid. A copied or edited history cannot grant
    # a request permission to open a different path.
    record = link._read(file, limit=1024 * 1024)
    rows = record.get("projects")
    if record.get("cadforai") != 1 or not isinstance(rows, list) or len(rows) > _MAX_RECENT or not link.verify(record):
        return []
    return [dict(row) for row in rows]


def _save(file: Path, rows: list[dict]) -> None:
    folder = _local(file.parent, "thumbs")
    record = {"cadforai": 1, "projects": rows}
    link._store(file, {**record, "sig": link.sign(record)})
    # A forgotten project must not leave a cached preview behind. Only remove
    # files with our generated thumbnail names, including orphans after a crash.
    keep = {r["id"] for r in rows if r.get("digest")}
    for thumb in folder.glob("*.png"):
        if _ID.fullmatch(thumb.stem) and thumb.stem not in keep:
            thumb.unlink(missing_ok=True)


def _find(rows: list[dict], key: str) -> dict:
    if not isinstance(key, str) or not _ID.fullmatch(key):
        raise ValueError("Choose a recent project ID.")
    for row in rows:
        if row["id"] == key:
            return row
    raise FileNotFoundError("This project is no longer in recent projects.")


def remember(path: Path) -> str:
    """Promote a project, following its identity through renames and preserving its pin."""
    file = _history()
    with link._locked(file):
        root, identity = _directory(path)
        rows = _load(file)
        row = next((r for r in rows if r["identity"] == identity), None)
        if row is None:
            row = {"id": secrets.token_hex(16), "identity": identity, "pinned": False}
        rows = [r for r in rows if r is not row and Path(r["path"]) != root]
        if len(rows) >= _MAX_RECENT:
            # Prefer the oldest unpinned project. The current project always gets a slot.
            victim = next((r for r in reversed(rows) if not r["pinned"]), rows[-1])
            rows.remove(victim)
        row.update(path=root.as_posix(), time=time.time())
        _save(file, [row, *rows])
        return row["id"]


def _preview(folder: Path, row: dict) -> str | None:
    if not row.get("digest"):
        return None
    thumb = folder / (row["id"] + ".png")
    try:
        if not stat.S_ISREG(thumb.lstat().st_mode):
            return None
        with thumb.open("rb") as stream:
            raw = stream.read(_MAX_PNG + 1)
        if len(raw) <= _MAX_PNG and hashlib.sha256(raw).hexdigest() == row["digest"]:
            return _PREFIX + base64.b64encode(raw).decode("ascii")
    except OSError:
        pass
    return None


def recent(*, thumbnails: bool = True) -> list[dict]:
    """Get pinned projects first, newest first within each group. Missing paths remain removable."""
    file = _history()
    if not file.exists():
        return []
    with link._locked(file):
        folder = _local(file.parent, "thumbs")
        return [
            {
                "id": row["id"],
                "name": Path(row["path"]).name,
                "path": row["path"],
                "available": _checked(row) is not None,
                "pinned": row["pinned"],
                "time": row["time"],
                **({"thumbnail": _preview(folder, row)} if thumbnails else {}),
            }
            for row in sorted(_load(file), key=lambda r: not r["pinned"])
        ]


def resolve_recent(id: str) -> Path:
    """Check that the previously opened directory still occupies this path."""
    file = _history()
    with link._locked(file):
        path = _checked(_find(_load(file), id))
        if path is None:
            raise FileNotFoundError("This project moved or was replaced. Open its directory again.")
        return path


def pin(id: str, pinned: bool) -> None:
    if type(pinned) is not bool:
        raise ValueError("The pin setting must be a boolean.")
    file = _history()
    with link._locked(file):
        rows = _load(file)
        _find(rows, id)["pinned"] = pinned
        _save(file, rows)


def forget(id: str) -> None:
    """Remove a project or clear all history, including pinned projects and thumbnails."""
    file = _history()
    with link._locked(file):
        rows = _load(file)
        if id == "all":
            rows.clear()
        else:
            rows.remove(_find(rows, id))
        _save(file, rows)


def _rendering_chunks(raw: bytes) -> bytes:
    """Keep pixel and color chunks, omitting text, timestamps and EXIF before storage."""
    if len(raw) > _MAX_PNG or not raw.startswith(_HEADER) or not raw.endswith(_END):
        raise ValueError
    result = bytearray(raw[:8])
    start = 8
    while start < len(raw):
        size, kind = struct.unpack_from(">I4s", raw, start)
        end = start + 12 + size
        if end > len(raw) or zlib.crc32(raw[start + 4 : end - 4]) != struct.unpack_from(">I", raw, end - 4)[0]:
            raise ValueError
        if (kind == b"IEND" and (size or end != len(raw))) or (kind == b"IHDR" and start != 8):
            raise ValueError
        if kind in (b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"cHRM", b"gAMA", b"sRGB", b"iCCP", b"pHYs"):
            result.extend(raw[start:end])
        elif not kind[:1].islower() or kind in (b"acTL", b"fcTL", b"fdAT"):
            raise ValueError
        start = end
    return bytes(result)


def _decode(data: str) -> bytes:
    if (
        not isinstance(data, str)
        or not data.startswith(_PREFIX)
        or len(data) > len(_PREFIX) + 4 * ((_MAX_PNG + 2) // 3)
    ):
        raise ValueError("Choose a PNG data URL up to 256 KiB.")
    from PIL import Image

    try:
        raw = _rendering_chunks(base64.b64decode(data[len(_PREFIX) :], validate=True))
        with Image.open(io.BytesIO(raw), formats=["PNG"]) as image:
            if image.size != (320, 200):
                raise ValueError
            # Decoding also catches invalid pixel streams with correct checksums.
            image.load()
        return raw
    except (OSError, TypeError, SyntaxError, ValueError, struct.error, zlib.error, OverflowError) as exc:
        raise ValueError("Choose one valid 320 × 200 PNG up to 256 KiB.") from exc


def thumbnail(path: Path, data: str) -> None:
    """Attach an image only to an existing matching entry. Delayed writes cannot undo Clear recent."""
    file = _history()
    if not file.exists():
        return
    with link._locked(file):
        rows = _load(file)
        row = next((r for r in rows if Path(r["path"]) == path), None)
        if row is None or _checked(row) is None:
            return
        raw = _decode(data)
        target = _local(file.parent, "thumbs") / (row["id"] + ".png")
        write_private(target, raw, private_parent=False)
        row["digest"] = hashlib.sha256(raw).hexdigest()
        _save(file, rows)


def _valid(data: dict) -> bool:
    return (
        isinstance(data, dict)
        and data.keys() <= _DEFAULTS.keys() | {"mouse"}
        and data.get("theme", "system") in ("system", "light", "dark")
        and type(data.get("shortcuts", True)) is bool
        and data.get("mouse", "orbit") in ("orbit", "pan", "middle")
    )


def prefs() -> dict:
    """Return display settings only, defaulting to system appearance and enabled shortcuts."""
    file = _settings()
    if not file.exists():
        return _DEFAULTS.copy()
    with link._locked(file):
        data = link._read(file)
        return {**_DEFAULTS, **data} if _valid(data) else _DEFAULTS.copy()


def preferences(data: dict) -> dict:
    """Atomically update only supplied preferences."""
    if not _valid(data):
        raise ValueError("Use theme system, light or dark, boolean shortcuts and mouse orbit, pan or middle.")
    file = _settings()
    with link._locked(file):
        settings = {**prefs(), **data}
        link._store(file, settings)
        return settings
