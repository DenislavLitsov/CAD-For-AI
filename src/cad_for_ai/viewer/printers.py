"""Named, project-local FDM printer profiles shared by the viewer and the CAD engine.

Only a small set of explicit dimensions is editable. Imported machine programs,
native options and overrides are never copied into a slicer by the viewer.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from cad_for_ai.core.workspace import PROFILES_DIR
from cad_for_ai.viewer.jobs import ViewerError
from cad_for_ai.viewer.print_profiles import _bundled, slice_profiles

if TYPE_CHECKING:
    from cad_for_ai.core.workspace import Workspace

_ID = re.compile(r"bed_[a-z][a-z0-9_]{0,40}")
_SOURCE = "Local rectangular FDM printer. User-defined build volume and nozzle, generic process settings."


def _machine(data: dict) -> dict:
    if not isinstance(data, dict) or set(data) != {"id", "bed_mm", "nozzle_mm"}:
        raise ValueError("Supply the printer ID, build dimensions and nozzle only.")
    name = data["id"]
    if not isinstance(name, str) or not _ID.fullmatch(name):
        raise ValueError("Use bed_ followed by a lowercase letter, then lowercase letters, digits or underscores.")
    bed = data["bed_mm"]
    if (
        not isinstance(bed, list)
        or len(bed) != 3
        or not all(type(v) in (float, int) and 1 <= v <= 10000 and math.isfinite(v) for v in bed)
    ):
        raise ValueError("Use three dimensions in millimeters, each between 1 and 10,000.")
    nozzle = data["nozzle_mm"]
    if type(nozzle) not in (int, float) or nozzle not in (0.4, 0.6):
        raise ValueError("Choose a 0.4 mm or 0.6 mm nozzle.")
    parent = _bundled("printer", "fdm_generic_0.4")
    base = _bundled("printer", f"fdm_generic_{nozzle}")
    # Expand inheritance here. An unrelated local profile with the same parent ID
    # must not silently change a machine that the person reviewed in this dialog.
    return {**parent, **base, "id": name, "inherits": None, "bed_mm": [float(v) for v in bed], "source": _SOURCE}


def _encode(profile: dict) -> bytes:
    return (json.dumps(profile, sort_keys=True, allow_nan=False, indent=2) + "\n").encode("utf-8")


def _choice(profile: dict) -> dict:
    base = next(p for p in slice_profiles()["printers"] if p["nozzle_mm"] == profile["nozzle_mm"])
    return {
        **base,
        "id": profile["id"],
        "bed_mm": profile["bed_mm"],
        "base": base["id"],
        "printer_hash": hashlib.sha256(_encode(profile)).hexdigest(),
    }


def verified(machine: dict, options: dict) -> dict:
    """Rebuild the allowed parameters instead of trusting arbitrary machine fields."""
    if not isinstance(machine, dict) or not isinstance(options, dict):
        raise TypeError("Choose a reviewed project printer.")
    candidate = _machine({k: machine.get(k) for k in ("id", "bed_mm", "nozzle_mm")})
    choice = _choice(candidate)
    if (
        options.get("printer") != choice["id"]
        or options.get("printer_hash") != choice["printer_hash"]
        or _encode(candidate) != _encode(machine)
    ):
        raise ValueError("Printer settings no longer match the reviewed profile.")
    return choice


def _folder(root: Path) -> Path:
    folder = root / PROFILES_DIR / "printer"
    if (
        root.resolve(strict=True) != root
        or folder.resolve() != folder
        or any(p.is_symlink() or (hasattr(p, "is_junction") and p.is_junction()) for p in (folder, folder.parent))
    ):
        raise ValueError("The project's printer directory must not redirect to another folder.")
    return folder


def _load(path: Path) -> dict | None:
    if not _ID.fullmatch(path.stem):
        return None
    try:
        info = path.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_size > 16384
            or path.resolve(strict=True) != path
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            return None
        raw = json.loads(path.read_bytes())
        if not isinstance(raw, dict):
            return None
        expected = _machine({"id": path.stem, "bed_mm": raw.get("bed_mm"), "nozzle_mm": raw.get("nozzle_mm")})
        # Compare the structure and every value, including any unexpected fields.
        if _encode(raw) == _encode(expected):
            return expected
    except (ValueError, OSError, RecursionError, RuntimeError, TypeError):
        return None
    return None


def catalog(root: Path | None) -> dict:
    bundled = slice_profiles()
    if root is None:
        return bundled
    try:
        choices = []
        for path in _folder(root).glob("bed_*.json"):
            candidate = _load(path)
            if candidate is not None:
                choices.append(_choice(candidate))
        choices.sort(key=lambda row: row["id"])
    except (OSError, ValueError, RuntimeError):
        return bundled
    return {**bundled, "printers": [*bundled["printers"], *choices]}


def selected(root: Path | None, options: dict) -> dict | None:
    """Resolve the reviewed ID inside this project before the worker gets a copy."""
    if not isinstance(options, dict):
        return None
    name = options.get("printer", "")
    if not isinstance(name, str) or not _ID.fullmatch(name):
        if "printer_hash" in options:
            raise ValueError("A printer hash belongs to a named project printer.")
        return None
    if root is None:
        raise ValueError("Choose a printer from this project.")
    profile = _load(_folder(root) / (name + ".json"))
    if profile is None or options.get("printer_hash") != _choice(profile)["printer_hash"]:
        raise ViewerError(
            409,
            "E_VIEW_STALE_REV",
            "The printer profile changed or is unavailable.",
            "Reopen Slice and review the current build dimensions.",
        )
    return profile


def save(ws: Workspace, data: dict) -> dict:
    record = _machine(data)
    filename = record["id"] + ".json"
    with ws.lock():
        folder = _folder(ws.root)
        folder.mkdir(parents=True, exist_ok=True)
        if _folder(ws.root) != folder or not folder.is_dir():
            raise ValueError("Use a local printer directory.")
        try:
            # Write privately, then publish the complete file without replacing an
            # existing preset, even if a different application created it meanwhile.
            with tempfile.TemporaryDirectory(dir=folder, prefix=".printer-") as stage:
                source = Path(stage) / "profile"
                source.write_bytes(_encode(record))
                if os.name == "nt":
                    source.rename(folder / filename)
                else:
                    os.link(source, folder / filename)
        except FileExistsError as exc:
            raise ViewerError(
                409,
                "E_VIEW_STALE_REV",
                "A printer already uses this name.",
                "Choose another name. Existing profiles are preserved.",
            ) from exc
    return _choice(record)
