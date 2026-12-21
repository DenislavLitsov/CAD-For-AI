"""Read local workspace metadata, publish display blobs and isolate parse jobs from HTTP requests."""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import secrets
import socket
import tempfile
import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from pathlib import Path

from cad_for_ai import __version__
from cad_for_ai.core import link
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.workspace import ModelHandle, Workspace, _unsuitable
from cad_for_ai.viewer.background import RecentJobs
from cad_for_ai.viewer.jobs import ViewerError, Worker, WorkQueue
from cad_for_ai.viewer.toolpath_review import Reviews
from cad_for_ai.viewer.worker import FORMATS, MAX_FILE

_NAME = re.compile(r"[a-z][a-z0-9_-]{0,63}")
_HASH = re.compile(r"[0-9a-f]{64}")
_RESULT = re.compile(r"r:[a-f0-9]{8,64}")
_MAX_EVENTS = 10_000
_MAX_DISPLAYS = 128
_MAX_SOURCE_KEYS = 2048
_MAX_DISPLAY_BYTES = 2 * 1024**3
_MAX_UPLOAD_BYTES = 2 * 1024**3
_FETCH_GRACE = 30


@dataclass
class _Display:
    result: dict
    size: int
    protected_until: float
    readers: int = 0


def _present(path: Path) -> bool:
    return path.is_file() and not path.is_symlink() and path.resolve() == path


def _motion_metrics(data: dict) -> dict:
    """Keep replay buttons tied to well-formed measured poses, including older results."""

    def number(x) -> bool:
        return type(x) in (float, int) and -math.inf < x < math.inf

    def pair(values) -> bool:
        return isinstance(values, list) and len(values) == 2 and all(isinstance(item, str) for item in values)

    def pose(values) -> bool:
        return isinstance(values, dict) and bool(values) and all(number(x) for x in values.values())

    out = {}
    for key in (
        "min_gap_mm",
        "max_overlap_mm3",
        "min_gap_lower_mm",
        "max_step_deg",
        "max_step_mm",
        "max_relative_travel_mm",
        "first_contact_deg",
        "first_contact_mm",
        "first_contact_path_ratio",
    ):
        if number(data.get(key)):
            out[key] = data[key]
    for key in ("poses", "unresolved_intervals"):
        if type(data.get(key)) is int and data[key] >= int(key == "poses"):
            out[key] = data[key]
    if pair(data.get("pair")):
        out["pair"] = data["pair"]
    elif isinstance(data.get("pairs"), dict):
        pairs = [
            row
            for row in data["pairs"].get("rows", [])
            if isinstance(row, list) and len(row) == 4 and pair(row[:2]) and number(row[2]) and number(row[3])
        ]
        if pairs:
            closest = min(pairs, key=lambda row: (row[2], -row[3]))
            out["pair"] = [part + "/all" for part in closest[:2]]
    if pose(data.get("first_contact_pose")) and pair(data.get("first_contact_pair")):
        out.update(first_contact_pose=data["first_contact_pose"], first_contact_pair=data["first_contact_pair"])
    # First touch can be present at rest on a guide. Only offer the
    # penetration replay when all evidence belongs to a valid sampled event.
    overlap = data.get("first_overlap_pose")
    volume = data.get("first_overlap_mm3")
    fraction = data.get("first_overlap_path_ratio")
    if (
        pose(overlap)
        and "first_contact_pose" in out
        and overlap.keys() == out["first_contact_pose"].keys()
        and pair(data.get("first_overlap_pair"))
        and number(volume)
        and 0 < volume <= out.get("max_overlap_mm3", 0)
        and number(fraction)
        and 0 <= fraction <= 1
    ):
        out.update(
            first_overlap_pose=overlap,
            first_overlap_pair=data["first_overlap_pair"],
            first_overlap_path_ratio=fraction,
            first_overlap_mm3=volume,
        )
    window = data.get("review_interval")
    if (
        isinstance(window, dict)
        and pose(window.get("from_pose"))
        and pose(window.get("to_pose"))
        and window["from_pose"].keys() == window["to_pose"].keys()
        and pair(window.get("pair"))
        and number(window.get("travel_mm"))
        and window["travel_mm"] >= 0
    ):
        out["review_interval"] = {key: window[key] for key in ("from_pose", "to_pose", "pair", "travel_mm")}
    return out


def _stamp(path: Path) -> tuple:
    try:
        s = path.stat()
        return s.st_ino, s.st_size, s.st_mtime_ns, s.st_dev, s.st_ctime_ns
    except OSError:
        return ()


def _events(path: Path, offset: int = 0) -> tuple[int, list[dict]]:
    if not _present(path):
        return 0, []
    records = []
    with path.open("rb") as f:
        f.seek(offset)
        while True:
            pos = f.tell()
            line = f.readline()
            if not line.endswith(b"\n"):
                return pos, records
            if len(line) > 4096:
                continue
            try:
                item = json.loads(line)
                # Imported activity logs can contain overflowed JSON numbers or
                # deeply nested documents that cannot be sent back to a browser.
                json.dumps(item, allow_nan=False)
            except (ValueError, RecursionError):
                continue
            if isinstance(item, dict) and item.get("ev") == "receipt":
                from cad_for_ai.lib.viewer.receipts import valid_receipt

                if valid_receipt(path.parent.parent, item):
                    records.append({k: v for k, v in item.items() if k != "sig"})
                continue
            if isinstance(item, dict) and item.get("ev") in (
                "model",
                "result",
                "start",
                "end",
                "gc",
                "trash",
                "notes",
                "selection",
                "focus",
                "views",
            ):
                records.append(item)


def _file_row(root: Path, path: Path) -> dict | None:
    if path.suffix.lower() not in FORMATS or not _present(path):
        return None
    stamp = _stamp(path)
    if not stamp:
        return None
    # Watch for replacements without rehashing every large CAD file on each poll.
    # The worker separately verifies the imported geometry against the displayed hash.
    generation = hashlib.sha256(repr(stamp).encode("ascii")).hexdigest()[:24]
    return {"path": path.relative_to(root).as_posix(), "bytes": stamp[1], "generation": generation}


def file_list(root: Path, only: Path | None = None) -> list[dict]:
    if only is not None:
        row = _file_row(root, only)
        return [row] if row else []
    files = []
    for parent, folders, names in os.walk(root):
        path = Path(parent)
        folders[:] = sorted(
            s
            for s in folders
            if not s.startswith(".")
            and s not in {"node_modules", "__pycache__"}
            and len(path.relative_to(root).parts) < 4
            and (path / s).resolve() == (path / s)
        )
        for name in sorted(names):
            row = _file_row(root, path / name)
            if not row:
                continue
            files.append(row)
            if len(files) >= 1000:
                return files
    return files


class Project:
    problem: str | None = None

    def __init__(self, path: Path | None, *, app: str = "browser"):
        self.home = path is None
        if path is None:
            self.scratch = tempfile.TemporaryDirectory(prefix="cadforai-home-")
            path = Path(self.scratch.name)
        path = path.resolve(strict=True)
        self.file = None if path.is_dir() else path
        root = path if self.file is None else path.parent
        if self.file and (not _present(path) or path.suffix.lower() not in FORMATS):
            raise ValueError("Choose a local CAD project or a supported model file.")
        if (
            not self.home
            and self.file is None
            and (_unsuitable(root, implicit=True) or (root / ".cadforai").resolve() != root / ".cadforai")
        ):
            raise ValueError("Choose a project directory with its own local workspace.")
        if not self.home:
            self.scratch = tempfile.TemporaryDirectory(prefix="cadforai-view-")
        self.temp = Path(self.scratch.name)
        self.ws = Workspace(root if not self.file else self.temp)
        self.root = root
        self.app = app
        self.identity = _stamp(root)[:1]
        self.missing = False
        self.read_only = self.home or bool(self.file) or not os.access(root, os.W_OK)
        self.sse_clients = 0
        self.bulk = Worker(self.temp)
        self.quick = Worker(self.temp)
        self.annotations = Worker(self.temp)
        self.print_worker = Worker(self.temp, timeout=600)
        self.reviews = Reviews(self.temp)
        self._transfers = threading.BoundedSemaphore(2)
        self.inst = secrets.token_hex(8)
        self.last_focus = time.time()
        self.running: dict[str, tuple[float, dict]] = {}
        self.mint = secrets.token_urlsafe(32)
        self.seq = 0
        self.events: deque[tuple[int, dict]] = deque(maxlen=_MAX_EVENTS)
        self.results: deque[dict] = deque(maxlen=150)
        self.background = RecentJobs(self.ws.state)
        if not self.home and not self.file:
            self.background.refresh()
        self.files = [] if self.home else file_list(root, self.file)
        self.uploads: dict[str, Path] = {}
        self._upload_lock = threading.Lock()
        self._upload_bytes = 0
        self._uploading = 0
        self.blobs: dict[str, Path] = {}
        self.cache: OrderedDict[tuple, dict] = OrderedDict()
        self._display_lock = threading.Lock()
        self._displays: OrderedDict[str, _Display] = OrderedDict()
        self.condition = threading.Condition()
        self.export_queue = WorkQueue()
        self.stopped = threading.Event()
        self.log = self.ws.state / "events.jsonl"
        self.stamp = _stamp(self.log)
        self.offset, recent = _events(self.log)
        for ev in recent:
            if ev["ev"] == "result":
                self.results.append(ev)
        self.port = 0

    def available(self) -> bool:
        if self.missing or _stamp(self.root)[:1] != self.identity or self.root.resolve() != self.root:
            if not self.missing:
                self.missing = True
                if not self.file:
                    link.clear_active(os.getpid(), self.inst)
                self.post({"ev": "reset"})
            return False
        return True

    def ai_state(self) -> dict:
        if self.home or self.file or self.missing:
            return {"active": False, "sessions": [], "busy": []}
        holder = link.viewer_active()
        clients = []
        busy = []
        for record in link.sessions():
            path = record.get("workspace")
            if not isinstance(path, str) or not Path(path).is_absolute():
                continue
            same = link.same_folder(self.root, Path(path))
            following = record.get("following") is True
            info = record.get("client_info")
            name = info.get("name") if isinstance(info, dict) else None
            client = str(name or record.get("client") or record.get("transport") or "AI")[:128]
            row = {"name": client, "here": same, "following": following, "folder": Path(path).name}
            row.update(
                scripts=record.get("scripts") is True,
                plugins=record.get("plugins") is True,
                engine=str(record.get("engine") or "")[:64],
            )
            clients.append(row)
            last = record.get("last_call")
            if following and not same and isinstance(last, (int, float)) and 0 <= time.time() - last < 120:
                busy.append(row)
        return {
            "active": bool(holder and holder.pid == os.getpid() and holder.inst == self.inst),
            "sessions": clients,
            "busy": busy,
        }

    def take_folder(self, *, move: bool = False, opening: bool = False):
        if self.read_only or not self.available():
            raise ViewerError(403, "E_VIEW_LOOK_ONLY", "Choose a writable project to work with an AI.")
        status = self.ai_state()
        if status["busy"] and not move:
            if opening:
                return status
            raise ViewerError(
                409, "E_VIEW_AI_BUSY", "A following AI is working in another folder.", "Confirm the move."
            )
        self._active(take=True)
        self.post({"ev": "sessions"})
        return self.ai_state()

    def _active(self, *, take: bool):
        link.write_active(self.root, pid=os.getpid(), inst=self.inst, app=self.app, version=__version__, take=take)

    def close(self):
        self.stopped.set()
        with self.condition:
            self.condition.notify_all()
        self.bulk.close()
        self.quick.close()
        self.annotations.close()
        self.print_worker.close()
        if not self.file and not self.home:
            from cad_for_ai.lib.viewer import presence

            presence.remove(self.inst)
            with contextlib.suppress(OSError):
                link.clear_active(os.getpid(), self.inst)
        for attempt in range(6):
            try:
                self.scratch.cleanup()
                break
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.05 * (attempt + 1))

    def post(self, event: dict):
        with self.condition:
            call = event.get("call")
            if isinstance(call, str):
                if event["ev"] == "start" and len(self.running) < 128:
                    self.running[call] = (time.monotonic(), event)
                elif event["ev"] == "end":
                    self.running.pop(call, None)
            self.seq += 1
            if event["ev"] == "result":
                self.results.append(event)
            self.events.append((self.seq, event))
            self.condition.notify_all()

    def _expire_calls(self, now: float):
        # A terminated agent cannot write its final event. Use the independent
        # per-user session heartbeat. Long jobs from a live process stay active.
        with self.condition:
            candidates = [(call, ev) for call, (t, ev) in self.running.items() if now - t > 3]
        if not candidates:
            return
        alive = {row["pid"] for row in link.sessions() if type(row.get("pid")) is int}
        for call, event in candidates:
            actor = event.get("by")
            if not isinstance(actor, dict) or type(actor.get("pid")) is not int:
                continue
            if actor.get("via") in ("mcp", "jsonl") and actor["pid"] not in alive:
                self.post({**event, "ev": "end", "ok": False, "error": "Client disconnected", "t": time.time()})

    def watch(self):
        from cad_for_ai.lib.viewer import presence

        if self.home:
            return
        # Server initialization already published the first owner record. A simultaneous
        # second write can race a caller immediately requesting a second browser link.
        heartbeat = time.monotonic() + 10
        files_at = 0.0
        previous = None
        while not self.stopped.is_set():
            now = time.monotonic()
            try:
                if now >= files_at:
                    files_at = now + 1
                    self._expire_calls(now)
                    if not self.available():
                        if not self.file:
                            presence.remove(self.inst)
                        return
                    if not self.file:
                        if self.background.refresh():
                            self.post({"ev": "jobs"})
                        status = self.ai_state()
                        if status != previous:
                            previous = status
                            self.post({"ev": "sessions"})
                    files = file_list(self.root, self.file)
                    if files != self.files:
                        self.files = files
                        self.post({"ev": "files"})
                if not self.file and now >= heartbeat:
                    self.publish()
                    heartbeat = now + 10
                    if not self.read_only:
                        self._active(take=False)
                stamp = _stamp(self.log)
                if stamp != self.stamp:
                    reset = not stamp or (self.stamp and (stamp[0] != self.stamp[0] or stamp[1] < self.offset))
                    self.offset, items = _events(self.log, 0 if reset else self.offset)
                    self.stamp = stamp
                    if reset:
                        self.post({"ev": "reset"})
                    for event in items:
                        self.post({"ev": "reset"} if event.get("lost") or event.get("cut") else event)
            except OSError:
                self.stamp = ()
            self.stopped.wait(0.15)

    def publish(self):
        from cad_for_ai.lib.viewer import presence

        if not self.home and not self.file and not self.missing:
            presence.publish(
                self.ws,
                inst=self.inst,
                port=self.port,
                sse_clients=self.sse_clients,
                mint=self.mint,
                last_focus=self.last_focus,
            )

    def history(self, name: str) -> list:
        if not _NAME.fullmatch(name):
            raise ValueError("Invalid model name.")
        versions = self.ws.names().get(name, [])
        parents = {v["hash"]: v["v"] for v in versions}
        return [{**v, "t": v.get("time"), "parent_v": parents.get(v.get("parent"))} for v in versions]

    def snapshot(self) -> dict:
        from cad_for_ai.lib.viewer import focus, store

        with self.condition:
            seq = self.seq
            results = [
                row
                for row in self.results
                if isinstance(row.get("op"), str)
                and isinstance(row.get("id"), str)
                and _RESULT.fullmatch(row["id"])
                and isinstance(row.get("inputs", {}), dict)
                and isinstance(row.get("verdict"), (str, type(None)))
                and type(row.get("findings", 0)) is int
            ]
        models = []
        trash = []
        selection = {"rev": 0, "active": False, "items": []}
        notes = {"rev": 0, "notes": []}
        try:
            # One validated history read keeps Models and Trash consistent across concurrent changes.
            for name, versions in sorted(self.ws.names(include_trashed=True).items()):
                latest = versions[-1]
                if latest.get("trashed"):
                    trash.append({"name": name, "kind": latest["kind"], "v": latest["v"], "hash": latest["hash"]})
                else:
                    models.append({"name": name, "kind": latest["kind"], "versions": versions})
            selected = store.read_selection(self.ws)
            annotations = store.read_notes(self.ws)
            for note in annotations["notes"]:
                if any(not isinstance(note.get(key), str) for key in ("model", "status", "text")) or (
                    type(note.get("v")) is not int
                    or type(note.get("no")) is not int
                    or not isinstance(note.get("reply"), (str, type(None)))
                ):
                    raise ValueError("Invalid note")
            selection, notes = selected, annotations
        except (CadError, ValueError, TypeError, OSError, RecursionError):
            # Keep raw files available and preserve damaged records verbatim. A new
            # window must be able to recover even if no state snapshot ever succeeded.
            if not self.problem:
                self.problem = "Some project records are unreadable. Open another folder or restore the affected records from a backup, then reopen this project."
                self.read_only = True
                with contextlib.suppress(OSError):
                    link.clear_active(os.getpid(), self.inst)
        return {
            "inst": self.inst,
            "home": self.home,
            "problem": self.problem,
            "seq": seq,
            "engine": {"version": __version__, "protocol": 1, "pid": os.getpid(), "app": self.app},
            "folder": {
                "root": "" if self.home else self.root.as_posix(),
                "name": "Home" if self.home else self.root.name,
                "writable": not self.read_only and not self.missing,
                "trusted": False if self.home or self.file else link.trusted(self.root),
                "restricted": [] if self.home or self.file else link.restricted_content(self.root),
                "syncHint": not self.home
                and any(
                    p.lower().startswith(("onedrive", "dropbox", "icloud drive", "google drive"))
                    for p in self.root.parts
                ),
                "file": self.file.name if self.file else None,
            },
            "models": models,
            "trash": trash,
            "focus": focus.current(self.ws) if not self.home and not self.file and not self.problem else None,
            "ai": self.ai_state(),
            "results": results,
            "background": self.background.rows if not self.missing else [],
            "selection": selection,
            "notes": notes,
            "files": self.files,
        }

    def target(self, args: dict) -> tuple[tuple, dict]:
        if "file" in args:
            name = args["file"]
            if not isinstance(name, str):
                raise ValueError("Invalid file.")
            path = self.uploads.get(name)
            if path is None:
                if not any(row["path"] == name for row in self.files):
                    raise ViewerError(404, "E_REF_NOT_FOUND", "No such project file.")
                path = self.root / name
            if not _present(path) or path.suffix.lower() not in FORMATS:
                raise ViewerError(404, "E_REF_NOT_FOUND", "File no longer available.")
            return (name, *_stamp(path)), {"file": str(path)}
        handle = self._saved_handle(args)
        return (handle.hash,), {"hash": handle.hash}

    def _saved_handle(self, args: dict) -> ModelHandle:
        name = args.get("model")
        v = args.get("v")
        if not isinstance(name, str) or not _NAME.fullmatch(name) or type(v) is not int or v < 1 or self.file:
            raise ValueError("Choose a named model and positive version.")
        handle = self.ws.resolve(f"{name}@v{v}")
        if not _HASH.fullmatch(handle.hash):
            raise ValueError("Invalid model identity.")
        return handle

    def _cached(self, key: tuple) -> dict | None:
        with self._display_lock:
            result = self.cache.get(key)
            if result:
                self.cache.move_to_end(key)
                stem = result["hash"] + "-" + result["q"]
                self._displays.move_to_end(stem)
                self._displays[stem].protected_until = time.monotonic() + _FETCH_GRACE
            return result

    @contextlib.contextmanager
    def blob(self, name: str):
        """Pin the pair for the duration of a download, including slow readers on Windows."""
        stem = name.rpartition(".")[0]
        with self._display_lock:
            path = self.blobs.get(name)
            if path is None:
                raise ViewerError(404, "E_REF_NOT_FOUND", "Display unavailable.", "Reopen the model.")
            entry = self._displays[stem]
            self._displays.move_to_end(stem)
            entry.readers += 1
        try:
            yield path
        finally:
            with self._display_lock:
                entry.readers -= 1
                entry.protected_until = time.monotonic() + _FETCH_GRACE

    def _reserve_display(self, size: int):
        """Called under the display lock. The browser requests both files after POST /view returns."""
        if size > _MAX_DISPLAY_BYTES:
            raise ViewerError(413, "E_TOO_LARGE", "Display exceeds the cache size.", "Choose a smaller model.")
        total = size + sum(entry.size for entry in self._displays.values())
        count = len(self._displays) + 1
        if total <= _MAX_DISPLAY_BYTES and count <= _MAX_DISPLAYS:
            return
        target = _MAX_DISPLAY_BYTES * 3 // 4 if total > _MAX_DISPLAY_BYTES else _MAX_DISPLAY_BYTES
        now = time.monotonic()
        victims = []
        for stem, entry in self._displays.items():
            if entry.readers or entry.protected_until > now:
                continue
            victims.append(stem)
            total -= entry.size
            count -= 1
            if total <= max(target, size) and count <= _MAX_DISPLAYS:
                break
        if total > _MAX_DISPLAY_BYTES or count > _MAX_DISPLAYS:
            raise ViewerError(503, "E_VIEW_BUSY", "Displays still in use.", "Retry after the current downloads.")
        for stem in victims:
            entry = self._displays.pop(stem)
            for key in [k for k, result in self.cache.items() if result is entry.result]:
                self.cache.pop(key)
            for ext in (".glb", ".json"):
                self.blobs.pop(stem + ext).unlink(missing_ok=True)

    def view(self, args: dict, *, connection: socket.socket | None = None) -> dict:
        progressive = args.get("progressive", False)
        if type(progressive) is not bool:
            raise ValueError("progressive must be a boolean.")

        def find_display(key: tuple):
            return self._cached(key) or (self._cached((*key, "preview")) if progressive else None)

        key, target = self.target(args)
        if cached := find_display(key):
            return cached
        with self.export_queue.slot(connection):
            # A different request can finish the same export or replace a file while we wait.
            key, target = self.target(args)
            if cached := find_display(key):
                return cached
            quality = hashlib.sha256(f"1/{__version__}/2000000".encode()).hexdigest()[:8]
            output = self.temp / secrets.token_hex(16)
            paths = [output.with_suffix(ext) for ext in (".glb", ".json")]
            try:
                # The child may be stopped in the middle of an atomic write. Reclaim
                # its staging files even if neither final filename was created.
                with tempfile.TemporaryDirectory(dir=self.temp) as staging:
                    pending = Path(staging) / "display"
                    out = self.bulk.submit(
                        "export",
                        connection=connection,
                        root=str(self.ws.root),
                        output=str(pending),
                        q=quality,
                        progressive=progressive,
                        source_key=hashlib.sha256(json.dumps(key).encode()).hexdigest(),
                        **target,
                    )
                    for path in paths:
                        pending.with_suffix(path.suffix).replace(path)
                if not _HASH.fullmatch(out["hash"]) or ("hash" in target and out["hash"] != target["hash"]):
                    raise ValueError("Invalid export identity.")
                quality = out.get("q", quality)
                if not re.fullmatch(r"[a-f0-9]{8}", quality):
                    raise ValueError("Invalid display quality.")
                stem = out["hash"] + "-" + quality
                prefix = "/api/v1/blob/" + stem
                result = {
                    "status": "ready",
                    "q": quality,
                    **out,
                    "glb": prefix + ".glb",
                    "index": prefix + ".json",
                    "preview": out.get("preview", False),
                }
                if result["preview"]:
                    key = (*key, "preview")
                size = sum(path.stat().st_size for path in paths)
                with self._display_lock:
                    if existing := self._displays.get(stem):
                        # Byte-identical copies and repeated saves share a single immutable export.
                        for path in paths:
                            path.unlink()
                        self._displays.move_to_end(stem)
                        existing.protected_until = time.monotonic() + _FETCH_GRACE
                        result = existing.result
                    else:
                        self._reserve_display(size)
                        self._displays[stem] = _Display(result, size, time.monotonic() + _FETCH_GRACE)
                        self.blobs.update({stem + path.suffix: path for path in paths})
                    self.cache[key] = result
                    if len(self.cache) > _MAX_SOURCE_KEYS:
                        self.cache.popitem(last=False)
                return result
            except BaseException:
                for path in paths:
                    with contextlib.suppress(OSError):
                        path.unlink(missing_ok=True)
                raise

    def inspect(self, kind: str, args: dict, *, connection: socket.socket | None = None):
        key, target = self.target(args)
        if "file" in target and kind in ("measure", "section", "props", "surface-map"):
            expected = args.get("expected")
            if not isinstance(expected, str) or not _HASH.fullmatch(expected):
                raise ValueError("A displayed geometry hash is required.")
            if (self._cached(key) or {}).get("hash") != expected:
                raise ViewerError(409, "E_VIEW_STALE_REV", "The file changed. Reload the model before inspecting it.")
        if kind == "compare":
            if "file" in target:
                raise ValueError("Compare two saved revisions of a solid.")
            _, previous = self.target({"model": args["model"], "v": args["against"]})
            # A live save cancels any in-flight difference calculation. It must
            # never kill the warmed geometry worker needed to load that save.
            return self.quick.submit(
                "compare", connection=connection, root=str(self.ws.root), earlier=previous["hash"], **target
            )
        return self.quick.submit(kind, connection=connection, root=str(self.ws.root), args=args, **target)

    @contextlib.contextmanager
    def download(self, kind: str, args: dict, *, connection: socket.socket | None = None):
        """Stream a single locally prepared file. Never accept a destination from the client."""
        source = {"file"} if "file" in args else {"model", "v"}
        option = "slicer" if kind == "slice" else "format"
        required = source | {"expected", option}
        optional = {"part", "pose", "profile"} if kind == "slice" else {"part", "pose"}
        if kind not in {"slice", "export"} or not required <= args.keys() <= required | optional:
            raise ValueError("Choose one displayed model and a supported output.")
        expected = args["expected"]
        if not isinstance(expected, str) or not _HASH.fullmatch(expected):
            raise ValueError("A displayed geometry hash is required.")
        if kind == "slice" and args["slicer"] not in ("orca", "prusa"):
            raise ValueError("Choose OrcaSlicer or PrusaSlicer.")
        machine = None
        if kind == "slice" and "profile" in args:
            from cad_for_ai.viewer.printers import selected
            from cad_for_ai.viewer.slicing import validate_profile

            machine = selected(None if self.home or self.file else self.root, args["profile"])
            validate_profile(args["slicer"], args["profile"], machine=machine)
        suffix = "gcode" if kind == "slice" else args["format"]
        if kind == "export" and suffix not in ("stl", "3mf"):
            raise ValueError("Choose STL or 3MF.")
        key, target = self.target(args)
        identity = target.get("hash") or (self._cached(key) or {}).get("hash")
        if identity != expected:
            raise ViewerError(409, "E_VIEW_STALE_REV", "The model changed. Reload it before continuing.")
        if not self._transfers.acquire(blocking=False):
            raise ViewerError(503, "E_VIEW_BUSY", "Already preparing two files. Try again after a download finishes.")
        try:
            with tempfile.TemporaryDirectory(dir=self.temp) as directory:
                path = Path(directory) / ("output." + suffix)
                options = {k: v for k, v in args.items() if k not in source}
                report = self.print_worker.submit(
                    "slice" if kind == "slice" else "download",
                    connection=connection,
                    root=str(self.ws.root),
                    output=str(path),
                    args=options,
                    machine=machine,
                    **target,
                )
                if not _present(path) or not 0 < path.stat().st_size <= MAX_FILE:
                    raise ViewerError(413, "E_TOO_LARGE", "Output is empty or larger than 512 MiB.")
                if kind == "slice" and (path.parent / "review/index.json").exists():
                    try:
                        token = self.reviews.retain(path, args, report)
                    except (OSError, ValueError):
                        token = None
                    if token:
                        report["review"] = token
                    else:
                        report.setdefault("warnings", []).append("W_VIEW_PREVIEW_UNAVAILABLE")
                yield path, report
        finally:
            self._transfers.release()

    def plate(self, route: str, args: dict, *, connection: socket.socket | None = None):
        if route not in ("plate/check", "plate/open", "plate/save"):
            raise ValueError("Choose a print plate operation.")
        if self.home or self.file or not self.available() or (route == "plate/save" and self.read_only):
            raise ViewerError(403, "E_VIEW_LOOK_ONLY", "Open a writable project with saved models to prepare a plate.")
        return self.print_worker.submit(route, root=str(self.root), args=args, connection=connection)

    def save(self, kind: str, args: dict):
        if self.read_only or not self.available():
            raise ViewerError(403, "E_VIEW_LOOK_ONLY", "Open a writable project first.")
        if kind == "sample":
            return self.bulk.submit("sample", root=str(self.root))
        name = args.get("name")
        if not isinstance(name, str) or not _NAME.fullmatch(name):
            raise ValueError("Choose a lowercase model name beginning with a letter, up to 64 characters.")
        expected = args.get("expected")
        if not isinstance(expected, str) or not _HASH.fullmatch(expected):
            raise ValueError("A displayed geometry hash is required.")
        if kind in {"trash", "untrash", "remove-part"}:
            return self.bulk.submit(kind, root=str(self.root), args=args)
        if kind == "import":
            key, target = self.target({"file": args.get("file")})
            if self.cache.get(key, {}).get("hash") != expected:
                raise ViewerError(409, "E_VIEW_STALE_REV", "The file changed. Reopen it before saving.")
        else:
            _, target = self.target({"model": name, "v": args.get("v")})
            if type(args.get("latest")) is not int:
                raise ValueError("Supply the latest revision you reviewed.")
        return self.bulk.submit(
            kind, root=str(self.root), name=name, expected=expected, latest=args.get("latest"), **target
        )

    def update(self, kind: str, args: dict):
        if self.read_only or not self.available():
            raise ViewerError(
                403,
                "E_VIEW_LOOK_ONLY",
                "This view is read-only.",
                "Open a CAD workspace to share picks and notes.",
            )
        if (
            type(args.get("base_rev")) is not int
            or kind in ("notes", "views")
            and not isinstance(args.get("action"), str)
        ):
            raise ValueError("Supply the current base_rev and a note action.")
        return self.annotations.submit(kind, root=str(self.ws.root), args=args)

    def upload(self, filename: str, stream, length: int):
        ext = Path(filename).suffix.lower()
        if ext not in FORMATS or not 0 < length <= MAX_FILE:
            raise ValueError("Choose a supported CAD model up to 512 MiB.")
        # Reserve before reading. Two parallel drops must not both see the same free space.
        with self._upload_lock:
            if len(self.uploads) + self._uploading >= 25:
                raise ValueError("This window already has 25 temporary files. Reopen the viewer.")
            if self._upload_bytes + length > _MAX_UPLOAD_BYTES:
                raise ViewerError(413, "E_TOO_LARGE", "Temporary uploads exceed 2 GiB.", "Reopen the viewer.")
            self._uploading += 1
            self._upload_bytes += length
        token = secrets.token_hex(12)
        dest = self.temp / (token + ext)
        created = False
        try:
            with dest.open("xb") as f:
                created = True
                remaining = length
                while remaining:
                    data = stream.read(min(remaining, 1024 * 1024))
                    if not data or len(data) > remaining:
                        raise ValueError("Upload interrupted.")
                    f.write(data)
                    remaining -= len(data)
        except BaseException:
            if created:
                with contextlib.suppress(OSError):
                    dest.unlink()
            with self._upload_lock:
                self._uploading -= 1
                self._upload_bytes -= length
            raise
        with self._upload_lock:
            self._uploading -= 1
            self.uploads[token] = dest
        return {"file": token, "name": Path(filename).name}

    def field(self, args: dict) -> dict:
        from cad_for_ai.viewer.field import read_field

        if self.home or self.file or set(args) != {"model", "v", "expected", "result"}:
            raise ValueError("Choose a saved project model, revision and FE result.")
        expected, result = args["expected"], args["result"]
        if not isinstance(result, str) or not _RESULT.fullmatch(result):
            raise ValueError("Choose a valid FE result ID.")
        if not isinstance(expected, str) or not _HASH.fullmatch(expected):
            raise ValueError("A displayed geometry hash is required.")
        handle = self._saved_handle(args)
        if handle.hash != expected:
            raise ViewerError(409, "E_VIEW_STALE_REV", "The model changed. Reload this revision.")
        return read_field(self.ws, result, str(handle), expected, handle.kind)

    def overlay(self, rid: str) -> dict:
        if not _RESULT.fullmatch(rid) or not _present(self.ws.result_path(rid)):
            raise ViewerError(404, "E_REF_NOT_FOUND", "Unknown workspace result.")
        full = self.ws.result(rid)
        inputs = full.get("inputs", {})
        model = inputs.get("model") or inputs.get("asm")
        data = full.get("data") or {}
        pose = data.get("at_pose", inputs.get("pose", {}))
        measurements = {}
        if str(full.get("op", "")).split("@")[0] == "measure.distance":
            from cad_for_ai.lib.viewer.focus import dimension

            measured = dimension(full)
            if measured is not None:
                model, measurements["dimension"] = measured
        if str(full.get("op", "")).split("@")[0] in ("asm.sweep", "asm.interference"):
            measurements.update(_motion_metrics(data))
        pinned = re.fullmatch(r"([a-z][a-z0-9_-]{0,63})@v([0-9]+)", model) if isinstance(model, str) else None
        if pinned and isinstance(pose, dict) and any(isinstance(v, str) for v in pose.values()):
            target = {"model": pinned[1], "v": int(pinned[2]), "pose": pose}
            values = self.inspect("pose", target)["values"]
            pose = {name: values[name] for name in pose}
        return {
            "cadforai_overlay": 1,
            "result": rid,
            "op": full.get("op"),
            "model": model,
            "verdict": full.get("verdict"),
            "summary": full.get("summary"),
            "checks": full.get("checks", []),
            "findings": full.get("findings", []),
            "pose": pose,
            **measurements,
        }
