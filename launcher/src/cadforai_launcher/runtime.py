"""Inventory a reviewed Windows CPython tree without starting the interpreter.

The desktop can bootstrap from this copy. The same lock covers the wheels and every
runtime file. Keep the payload separate from developer environments and project data.
"""

from __future__ import annotations

import re
import shutil
import stat
import struct
from pathlib import Path

from . import file_hash

FOLDER = "python-runtime"
ROOTS = {"DLLs", "Lib", "include", "libs", "tcl"}
REJECT = re.compile(r"(?:CON|AUX|PRN|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", re.IGNORECASE)
MAX_FILES = 3500
MAX_BYTES = 192 * 1024**2


def _check_path(name: str, abi: str) -> None:
    parts = name.split("/")
    if len(name) > 160 or any(
        not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.+-]*", part) or part.endswith(".") or REJECT.match(part)
        for part in parts
    ):
        raise ValueError("Invalid runtime filename")
    if len(parts) == 1:
        if name not in {
            "python.exe",
            "pythonw.exe",
            "python3.dll",
            f"python{abi}.dll",
            "vcruntime140.dll",
            "vcruntime140_1.dll",
            "BUILD",
            "LICENSE.txt",
        }:
            raise ValueError("Unexpected file in runtime root")
    elif parts[0] not in ROOTS:
        raise ValueError("Unexpected runtime directory")
    if any(
        part.lower() in {"site-packages", "__pycache__", "sitecustomize.py", "usercustomize.py"} for part in parts
    ) or name.lower().endswith((".pth", ".pyc", ".pyo", ".lnk")):
        raise ValueError("Use a clean Python runtime")


def _files(root: Path, *, assembling: bool):
    from .manager import _local

    if not _local(root).is_dir():
        raise ValueError("Expected a standalone Python directory")

    def walk(directory: Path):
        for item in sorted(directory.iterdir()):
            info = item.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError("Runtime links are not allowed")
            if stat.S_ISDIR(info.st_mode):
                if assembling and (
                    item.name == "__pycache__" or item == root / "Lib/site-packages" or item == root / "Scripts"
                ):
                    continue
                if not assembling and item.parent == root and item.name not in ROOTS:
                    raise ValueError("Unexpected runtime directory")
                yield from walk(item)
            elif stat.S_ISREG(info.st_mode):
                if assembling and item.suffix.lower() in (".pyc", ".pyo"):
                    continue
                yield item
            else:
                raise ValueError("Only ordinary files belong in the runtime")

    yield from walk(root)


def inventory(root: Path, python: str, arch: str, *, destination: Path | None = None) -> dict:
    """Optionally assemble a fresh tree. Never follow links or include installed site packages."""
    abi = python.replace(".", "")
    if not re.fullmatch(r"3\.1[0-4]", python) or arch not in {"x64", "arm64"}:
        raise ValueError("Unsupported runtime platform")
    if destination:
        if root.resolve() in destination.resolve().parents:
            raise ValueError("Store the kit outside the source runtime")
        destination.mkdir(exist_ok=False)
    names = set()
    rows = []
    total = 0
    for item in _files(root, assembling=destination is not None):
        name = item.relative_to(root).as_posix()
        _check_path(name, abi)
        if name.lower() in names or len(rows) >= MAX_FILES:
            raise ValueError("Duplicate or excessive runtime entries")
        names.add(name.lower())
        size = item.stat().st_size
        total += size
        if size > 32 * 1024**2 or total > MAX_BYTES:
            raise ValueError("Oversized runtime")
        if destination:
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with item.open("rb") as source, target.open("xb") as out:
                shutil.copyfileobj(source, out)
            if target.stat().st_size != size or file_hash(target) != file_hash(item):
                raise ValueError("Runtime changed while copying")
            item = target
        rows.append({"file": name, "size": size, "sha256": file_hash(item)})
    required = {
        "python.exe",
        f"python{abi}.dll",
        "LICENSE.txt",
        "include/patchlevel.h",
        "Lib/os.py",
        "Lib/venv/__init__.py",
        "Lib/ensurepip/__init__.py",
        "Lib/encodings/__init__.py",
        "Lib/venv/scripts/nt/venvlauncher.exe",
    }
    filenames = {row["file"] for row in rows}
    if not required <= filenames or not any(
        re.fullmatch(r"Lib/ensurepip/_bundled/pip-.+\.whl", name) for name in filenames
    ):
        raise ValueError("Incomplete standalone Windows Python")
    checked = destination or root
    with (checked / "python.exe").open("rb") as binary:
        header = binary.read(4096)
    if len(header) < 64 or header[:2] != b"MZ":
        raise ValueError("Invalid runtime executable")
    offset = struct.unpack_from("<I", header, 60)[0]
    machine = {"x64": 0x8664, "arm64": 0xAA64}[arch]
    if header[offset : offset + 6] != b"PE\0\0" + struct.pack("<H", machine):
        raise ValueError("Runtime architecture mismatch")
    version = re.search(
        r'^#define\s+PY_VERSION\s+"(\d+\.\d+\.\d+)"', (checked / "include/patchlevel.h").read_text("utf8"), re.MULTILINE
    )
    if not version or not version[1].startswith(python + "."):
        raise ValueError("Runtime version mismatch")
    return {"version": version[1], "files": sorted(rows, key=lambda row: row["file"])}
