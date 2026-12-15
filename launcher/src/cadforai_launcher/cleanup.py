"""Reviewed, reversible retirement of manager-created engine environments."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path

from . import MAX_RECORD_BYTES, file_hash, manager

RECEIPT = ".cadforai-managed.json"
QUARANTINE = ".quarantine"


def _encoded(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _checked(path: Path) -> os.stat_result:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Linked or redirected installation")
    if not stat.S_ISDIR(info.st_mode) and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
        raise ValueError("Unexpected or shared installation file")
    return info


def _snapshot(folder: Path) -> dict:
    """Bind the receipt to this directory and the complete venv, including empty directories."""
    folder = manager._filesystem_path(folder)
    root = _checked(folder)
    digest = hashlib.sha256()
    size = files = 0

    def visit(path: Path) -> None:
        nonlocal size, files
        info = _checked(path)
        if info.st_dev != root.st_dev:
            raise ValueError("Mounted directory inside installation")
        name = path.relative_to(folder).as_posix()
        if stat.S_ISDIR(info.st_mode):
            if path.name in (".cadforai", ".git"):
                raise ValueError("Project inside installation")
            digest.update(_encoded([name, "directory"]))
            for entry in sorted(path.iterdir(), key=lambda p: p.name):
                visit(entry)
        else:
            digest.update(_encoded([name, info.st_mode, info.st_size, file_hash(path)]))
            files += 1
            size += info.st_size

    visit(folder / "venv")
    return {
        "cadforai": 1,
        "version": folder.name,
        "directory": [root.st_dev, root.st_ino],
        "sha256": digest.hexdigest(),
        "files": files,
        "bytes": size,
    }


def record_install(folder: Path) -> None:
    """Called only for a newly created, tested environment. Never adopt an existing installation."""
    try:
        snapshot = _snapshot(folder)
    except (OSError, ValueError, RecursionError):
        # Some platforms create a linked lib64 even with venv --copies. Leave these protected.
        return
    with (folder / RECEIPT).open("xb") as stream:
        stream.write(_encoded(snapshot))


def _review(engine: Path, version: str, restore: bool, selection: str) -> dict:
    quarantine = manager._local(engine / QUARANTINE)
    if os.path.lexists(quarantine):
        _checked(quarantine)
    active, retired = engine / version, quarantine / version
    source, destination = (retired, active) if restore else (active, retired)
    _checked(manager._local(source))
    if os.path.lexists(destination):
        raise ValueError("Destination already exists")
    if {p.name for p in source.iterdir()} != {"venv", RECEIPT}:
        raise ValueError("Missing ownership receipt or unrelated files")
    receipt = source / RECEIPT
    info = _checked(receipt)
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_RECORD_BYTES:
        raise ValueError("Invalid ownership receipt")
    snapshot = _snapshot(source)
    if receipt.read_bytes() != _encoded(snapshot):
        raise ValueError("Installation changed since setup")
    review = {
        "source": str(source),
        "destination": str(destination),
        "selection_sha256": selection,
        **snapshot,
    }
    return {
        "version": version,
        "source": str(source.relative_to(engine)),
        "destination": str(destination.relative_to(engine)),
        "files": snapshot["files"],
        "bytes": snapshot["bytes"],
        "approve_sha256": hashlib.sha256(_encoded(review)).hexdigest(),
    }


def _plan(root: Path, version: str | None, restore: bool) -> dict:
    engine = manager._local(manager._local(root) / "engine")
    pointer = engine / "current.json"
    pointer_sha256 = file_hash(manager._local(pointer))
    selection = hashlib.sha256(_encoded([pointer_sha256, manager._launcher_receipt(root)])).hexdigest()
    state = manager._read(engine)
    protected = [state.get("version"), state.get("previous")]
    for value, key in zip(protected, ("sha256", "previous_sha256")):
        if not value or not state.get(key) or file_hash(manager._command(engine, value)) != state[key]:
            raise ValueError("A verified current and rollback engine are required")
    if version is not None and manager._version(version) in protected:
        raise ValueError("The current and rollback engines are protected")
    parent = manager._local(engine / QUARANTINE) if restore else engine
    if os.path.lexists(parent):
        _checked(parent)
    versions = []
    if version:
        versions = [version]
    elif parent.is_dir():
        versions = sorted(p.name for p in parent.iterdir() if len(p.name) <= 96 and manager._VERSION.fullmatch(p.name))
    candidates, skipped = [], []
    for item in versions:
        if item in protected:
            continue
        try:
            candidates.append(_review(engine, item, restore, selection))
        except (ValueError, OSError, RecursionError) as exc:
            if version:
                raise
            skipped.append({"version": item, "reason": str(exc) if isinstance(exc, ValueError) else type(exc).__name__})
    if file_hash(pointer) != pointer_sha256:
        raise ValueError("Engine selection changed during review")
    return {
        "ok": True,
        "action": "cleanup",
        "dry_run": True,
        "operation": "restore" if restore else "quarantine",
        "current": protected[0],
        "previous": protected[1],
        "candidates": candidates,
        "skipped": skipped,
    }


def cleanup(
    root: Path, *, version: str | None = None, restore: bool = False, dry_run: bool = False, approve: str | None = None
) -> dict:
    """Review eligible versions or move one explicitly approved version on the same filesystem."""
    if dry_run and approve is None:
        return _plan(root, version, restore)
    if dry_run or not version or not approve or not re.fullmatch(r"[a-f0-9]{64}", approve):
        raise ValueError("Review with --dry-run, then supply one --version and its --approve digest")
    engine = manager._local(manager._local(root) / "engine")
    if not engine.is_dir():
        raise ValueError("No managed engine directory")
    with manager._exclusive(engine):
        plan = _plan(root, version, restore)
        item = plan["candidates"][0]
        if item["approve_sha256"] != approve:
            raise ValueError("Review changed. Run --dry-run again")
        with tempfile.TemporaryDirectory(prefix="cad-test-") as work:
            for name in (plan["current"], plan["previous"]):
                manager._probe(Path(work), manager._command(engine, name), name)
        if _plan(root, version, restore) != plan:
            raise ValueError("Installation changed during checks. Run --dry-run again")
        source = engine / item["source"]
        destination = engine / item["destination"]
        if not restore:
            destination.parent.mkdir(mode=0o700, exist_ok=True)
        _checked(manager._local(destination.parent))
        if os.path.lexists(destination):
            raise ValueError("Destination already exists")
        manager._local(source).rename(destination)
        return {**plan, "dry_run": False, "moved": version}
