"""Metadata-only directory listing for the authenticated local browser project picker."""

from __future__ import annotations

import os
import stat
from pathlib import Path

from cad_for_ai.core.workspace import _unsuitable
from cad_for_ai.viewer.worker import FORMATS, MAX_FILE


def _navigable(folder: Path) -> bool:
    return folder == folder.parent or folder == Path.home() or not _unsuitable(folder, implicit=True)


def local_path(value: str, *, file: bool = False) -> Path:
    """Only allow absolute, canonical paths to ordinary local folders and viewable files."""
    path = Path(value)
    if (
        not path.is_absolute()
        or path.drive.startswith("\\\\")
        or ".." in path.parts
        or (os.name == "nt" and any(":" in part for part in path.parts[1:]))
        or path.resolve(strict=True) != path
        or not _navigable(path.parent if file else path)
    ):
        raise ValueError("Choose an existing local folder outside system directories.")
    if file:
        if path.suffix.lower() not in FORMATS or not path.is_file() or path.stat().st_size > MAX_FILE:
            raise ValueError("Choose a supported CAD model up to 512 MiB.")
    elif not path.is_dir():
        raise ValueError("Choose a project folder.")
    return path


def listing(value: str, projects_dir: Path) -> dict:
    """List a single directory without following redirects or exposing non-CAD files."""
    home = Path.home().resolve()
    folder = local_path(value or str(home))
    folders = []
    files = []
    more = False
    with os.scandir(folder) as entries:
        for item in entries:
            if item.name.startswith(".") or item.name in ("node_modules", "__pycache__"):
                continue
            path = Path(item.path)
            try:
                info = item.stat(follow_symlinks=False)
                if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & (
                    stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM
                ):
                    continue
                if stat.S_ISDIR(info.st_mode) and _navigable(path):
                    target = folders
                elif stat.S_ISREG(info.st_mode) and path.suffix.lower() in FORMATS and info.st_size <= MAX_FILE:
                    target = files
                else:
                    continue
                if len(folders) + len(files) >= 1000:
                    more = True
                    break
                row = {"name": item.name, "path": path.as_posix()}
                if target is files:
                    row["bytes"] = info.st_size
                target.append(row)
            except OSError:
                continue
    for group in (folders, files):
        group.sort(key=lambda row: row["name"].casefold())
    return {
        "path": folder.as_posix(),
        "parent": folder.parent.as_posix() if folder != folder.parent and _navigable(folder.parent) else None,
        "home": home.as_posix(),
        "projects": projects_dir.as_posix() if projects_dir.is_dir() else None,
        "canOpen": not _unsuitable(folder, implicit=True),
        "folders": folders,
        "files": files,
        "more": more,
    }
