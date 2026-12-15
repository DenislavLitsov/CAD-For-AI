"""Read the latest workspace job reports for the viewer without running a job or opening its inputs."""

from __future__ import annotations

import heapq
import json
import os
import re
import stat
import time
from pathlib import Path

_JOB = re.compile(r"j-([a-f0-9]{8,64})")
_OP = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+(?:@[0-9]+(?:\.[0-9]+){1,2})?")
_RESULT = re.compile(r"r:[a-f0-9]{8,64}")
_CODE = re.compile(r"E_[A-Z0-9_]{1,64}")
_STATES = ("queued", "running", "done", "cancelled", "failed")
_LIMIT = 16
_STALE = 120
_MAX_BYTES = 64 * 1024


def _safe_info(path: Path) -> os.stat_result:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("redirected job record")
    return info


def _summary(folder: Path, cache: dict[Path, tuple[tuple, dict]]) -> dict | None:
    try:
        if not stat.S_ISDIR(_safe_info(folder).st_mode):
            return None
        file = folder / "status.json"
        info = _safe_info(file)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _MAX_BYTES:
            return None
        stamp = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        cached = cache.get(folder)
        if cached is not None and cached[0] == stamp:
            return cached[1]
        if folder.resolve() != folder:
            return None
        with file.open("rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                return None
            raw = stream.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            return None
        data = json.loads(raw)
    except (OSError, ValueError, RecursionError, RuntimeError):
        return None
    if not isinstance(data, dict) or data.get("id") != "j:" + folder.name[2:]:
        return None
    op, state, updated = data.get("op"), data.get("state"), data.get("updated")
    if (
        not isinstance(op, str)
        or len(op) > 160
        or not _OP.fullmatch(op)
        or state not in _STATES
        or type(updated) not in (int, float)
        or not 0 < updated < 253402300800
    ):
        return None
    result = data.get("result")
    error = data.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    progress = data.get("progress")
    # Keep free-form progress messages, arguments, PIDs and exception details out of the viewer.
    item = {
        "id": data["id"],
        "op": op,
        "state": state,
        "updated": updated,
        "result": result if isinstance(result, str) and _RESULT.fullmatch(result) else None,
        "error": code if isinstance(code, str) and _CODE.fullmatch(code) else None,
        "progress": progress if type(progress) in (float, int) and 0 <= progress <= 1 else None,
    }
    if state in ("done", "cancelled", "failed"):
        cache[folder] = stamp, item
    return item


def _latest(directory: Path):
    with os.scandir(directory) as entries:
        for entry in entries:
            if not _JOB.fullmatch(entry.name):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    yield info.st_mtime_ns, entry.name
            except OSError:
                continue


class RecentJobs:
    """Refresh a bounded set of status files. Rescan the directory only when its membership changes."""

    def __init__(self, state: Path):
        self.directory = state / "jobs"
        self._stamp: tuple[int, int] | None = None
        self._folders: list[Path] = []
        self._completed: dict[Path, tuple[tuple, dict]] = {}
        self.rows: list[dict] = []

    def refresh(self) -> bool:
        try:
            directory = self.directory
            info = _safe_info(directory)
            if not stat.S_ISDIR(info.st_mode) or directory.resolve() != directory:
                raise ValueError("not a local jobs folder")
            stamp = (info.st_ino, info.st_mtime_ns)
            if stamp != self._stamp:
                recent = heapq.nlargest(_LIMIT, _latest(directory))
                self._folders = [directory / name for _, name in recent]
                self._completed = {key: value for key, value in self._completed.items() if key in self._folders}
                self._stamp = stamp
            now = time.time()
            rows = []
            for folder in self._folders:
                item = _summary(folder, self._completed)
                if item is not None:
                    stale = item["state"] in ("running", "queued") and not -60 <= now - item["updated"] <= _STALE
                    rows.append({**item, "stale": stale})
            rows.sort(key=lambda row: (row["updated"], row["id"]), reverse=True)
        except (OSError, ValueError, RuntimeError):
            self._stamp = None
            self._folders = []
            self._completed.clear()
            rows = []
        if rows == self.rows:
            return False
        self.rows = rows
        return True
