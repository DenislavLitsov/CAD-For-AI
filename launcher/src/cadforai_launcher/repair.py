"""Rebuild one managed version in place while preserving both the damaged copy and rollback."""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path

from . import MAX_RECORD_BYTES, REPAIR_MARKER, file_hash, manager
from .cleanup import RECEIPT, _checked, _encoded, _snapshot, record_install


def _identity(folder: Path) -> list[int]:
    info = _checked(manager._local(folder))
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError("Expected a managed installation directory")
    return [info.st_dev, info.st_ino]


def _plan(root: Path, version: str, digest: str, with_mcp: bool) -> tuple[dict, dict]:
    engine = manager._local(manager._local(root) / "engine")
    if os.path.lexists(engine / REPAIR_MARKER):
        raise ValueError("An interrupted repair needs recovery")
    pointer = manager._local(engine / "current.json")
    selection = file_hash(pointer)
    state = manager._read(engine)
    if state.get("version") != version or not re.fullmatch(r"[a-f0-9]{64}", str(state.get("sha256"))):
        raise ValueError("Repair requires the selected managed engine version")
    folder = engine / version
    identity = _identity(folder)
    if {entry.name for entry in folder.iterdir()} - {"venv", RECEIPT}:
        raise ValueError("Unrelated data in the managed engine folder")
    receipt = folder / RECEIPT
    info = _checked(receipt)
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_RECORD_BYTES:
        raise ValueError("Missing or invalid installation receipt")
    raw = receipt.read_bytes()
    ownership = json.loads(raw)
    if (
        not isinstance(ownership, dict)
        or ownership.get("cadforai") != 1
        or ownership.get("version") != version
        or ownership.get("directory") != identity
        or not re.fullmatch(r"[a-f0-9]{64}", str(ownership.get("sha256")))
    ):
        raise ValueError("The engine directory does not match its installation receipt")
    # Changed and missing files are expected. Refuse links, shared files and embedded projects
    # even in damaged installations. Never invoke or delete the existing environment.
    snapshot = {}
    if os.path.lexists(folder / "venv"):
        _identity(folder / "venv")
        snapshot = _snapshot(folder)
    review = {
        "folder": str(folder),
        "snapshot": snapshot,
        "receipt": hashlib.sha256(raw).hexdigest(),
        "selection": selection,
        "launcher": manager._launcher_receipt(root),
        "lock": digest.lower(),
        "with_mcp": with_mcp,
    }
    if file_hash(pointer) != selection or identity != _identity(folder):
        raise ValueError("The installation changed during review")
    return {
        "ok": True,
        "action": "repair",
        "dry_run": True,
        "version": version,
        "previous": state.get("previous"),
        "files": snapshot.get("files", 0),
        "bytes": snapshot.get("bytes", 0),
        "changed": snapshot != ownership,
        "approve_sha256": hashlib.sha256(_encoded(review)).hexdigest(),
    }, state


def repair(
    root: Path,
    *,
    version: str,
    wheelhouse: Path,
    lock_sha256: str,
    with_mcp: bool = False,
    dry_run: bool = False,
    approve: str | None = None,
) -> dict:
    """Require the kit digest and a fresh review of this particular managed installation."""
    manager._version(version)
    engine = manager._local(manager._local(root) / "engine")
    target = manager._local(engine / version)
    manager._local(wheelhouse)
    if dry_run and approve is None:
        manager._verify_lock(wheelhouse, wheelhouse, version, lock_sha256)
        return _plan(root, version, lock_sha256, with_mcp)[0]
    if dry_run or not approve or not re.fullmatch(r"[a-f0-9]{64}", approve):
        raise ValueError("Use --dry-run, then --approve with the reviewed repair digest")
    if not engine.is_dir():
        raise ValueError("No managed engine directory")
    with (
        manager._exclusive(engine),
        tempfile.TemporaryDirectory(prefix="cad-repair-", ignore_cleanup_errors=True) as temp,
    ):
        work = Path(temp)
        wheel = manager._wheelhouse(wheelhouse, version, work / "wheels")
        manager._verify_lock(wheelhouse, wheel.parent, version, lock_sha256)
        plan, original = _plan(root, version, lock_sha256, with_mcp)
        if plan["approve_sha256"] != approve:
            raise ValueError("Installation or kit changed. Review the repair again")
        # venv scripts embed absolute paths. Block launches while the original is moved aside
        # and the replacement is built and tested at that same path.
        source = _identity(target)
        backup = Path(tempfile.mkdtemp(prefix=".repair-backup-", dir=engine))
        marker = engine / REPAIR_MARKER
        stream = marker.open("xb")
        try:
            with stream:
                stream.write(_encoded({"version": version, "backup": backup.name, "selection": original}))
                stream.flush()
                os.fsync(stream.fileno())
        except BaseException:
            marker.unlink(missing_ok=True)
            raise
        moved = False
        created = None
        try:
            if _identity(target) != source or manager._read(engine) != original:
                raise ValueError("Installation changed before repair")
            target.rename(backup / "original")
            moved = True
            target.mkdir(mode=0o700)
            created = _identity(target)
            manager._prepare(work, target / "venv", wheel, with_mcp)
            verified = manager._probe(work, manager._command(engine, version), version, with_mcp=with_mcp)
            record_install(target)
            if _identity(target) != created or not (target / RECEIPT).is_file():
                raise ValueError("The replacement could not be verified")
            manager._activate(engine, version, original)
        except BaseException:
            if moved:
                if manager._read(engine) != original or _identity(backup / "original") != source:
                    raise ValueError("Selection or backup changed. Follow the repair recovery guide") from None
                if os.path.lexists(target):
                    if created is None or _identity(target) != created:
                        raise ValueError("The replacement changed. Follow the repair recovery guide") from None
                    target.rename(backup / "failed")
                (backup / "original").rename(target)
            marker.unlink()
            raise
        marker.unlink()
        return {**plan, "dry_run": False, "backup": backup.name, "mcp_verified": verified is True}
