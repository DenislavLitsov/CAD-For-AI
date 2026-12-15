"""Read local workspace metadata, publish display blobs and isolate parse jobs from HTTP requests."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import tempfile
import threading
import time
from collections import deque
from pathlib import Path

from cad_for_ai import __version__
from cad_for_ai.core import link
from cad_for_ai.core.workspace import Workspace, _unsuitable
from cad_for_ai.viewer.jobs import ViewerError, Worker
from cad_for_ai.viewer.worker import FORMATS, MAX_FILE

_NAME = re.compile(r"[a-z][a-z0-9_-]{0,63}")
_HASH = re.compile(r"[0-9a-f]{64}")
_RESULT = re.compile(r"r:[a-f0-9]{8,64}")
_MAX_EVENTS = 10_000


def _present(path: Path) -> bool:
    return path.is_file() and not path.is_symlink() and path.resolve() == path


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
            except ValueError:
                continue
            if isinstance(item, dict) and item.get("ev") in (
                "model",
                "result",
                "start",
                "end",
                "gc",
                "notes",
                "selection",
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
        self.inst = secrets.token_hex(8)
        self.last_focus = time.time()
        self.running: dict[str, tuple[float, dict]] = {}
        self.mint = secrets.token_urlsafe(32)
        self.seq = 0
        self.events: deque[tuple[int, dict]] = deque(maxlen=_MAX_EVENTS)
        self.results: deque[dict] = deque(maxlen=150)
        self.files = [] if self.home else file_list(root, self.file)
        self.uploads: dict[str, Path] = {}
        self.blobs: dict[str, Path] = {}
        self.cache: dict[tuple, dict] = {}
        self.condition = threading.Condition()
        self.export_lock = threading.Lock()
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
        from cad_for_ai.lib.viewer import store

        with self.condition:
            seq = self.seq
            results = list(self.results)
        models = []
        for name, versions in sorted(self.ws.names().items()):
            if _NAME.fullmatch(name) and versions:
                models.append({"name": name, "kind": versions[-1]["kind"], "versions": versions})
        return {
            "inst": self.inst,
            "home": self.home,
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
            "ai": self.ai_state(),
            "results": results,
            "selection": store.read_selection(self.ws),
            "notes": store.read_notes(self.ws),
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
        name = args.get("model")
        v = args.get("v")
        if not isinstance(name, str) or not _NAME.fullmatch(name) or type(v) is not int or v < 1 or self.file:
            raise ValueError("Choose a named model and positive version.")
        handle = self.ws.resolve(f"{name}@v{v}")
        if not _HASH.fullmatch(handle.hash):
            raise ValueError("Invalid model identity.")
        return (handle.hash,), {"hash": handle.hash}

    def view(self, args: dict) -> dict:
        with self.export_lock:
            key, target = self.target(args)
            if key in self.cache:
                return self.cache[key]
            quality = hashlib.sha256(f"1/{__version__}/2000000".encode()).hexdigest()[:8]
            output = self.temp / secrets.token_hex(16)
            out = self.bulk.submit("export", root=str(self.ws.root), output=str(output), q=quality, **target)
            if not _HASH.fullmatch(out["hash"]):
                raise ValueError("Invalid export identity.")
            key_name = out["hash"] + "-" + quality
            for ext in (".glb", ".json"):
                self.blobs[key_name + ext] = output.with_suffix(ext)
            prefix = "/api/v1/blob/" + key_name
            result = {
                "status": "ready",
                "q": quality,
                **out,
                "glb": prefix + ".glb",
                "index": prefix + ".json",
                "preview": False,
            }
            self.cache[key] = result
            return result

    def inspect(self, kind: str, args: dict):
        key, target = self.target(args)
        if "file" in target and kind in ("measure", "section", "props"):
            expected = args.get("expected")
            if not isinstance(expected, str) or not _HASH.fullmatch(expected):
                raise ValueError("A displayed geometry hash is required.")
            if self.cache.get(key, {}).get("hash") != expected:
                raise ViewerError(409, "E_VIEW_STALE_REV", "The file changed. Reload the model before inspecting it.")
        if kind == "compare":
            if "file" in target:
                raise ValueError("Compare two saved revisions of a solid.")
            _, previous = self.target({"model": args["model"], "v": args["against"]})
            return self.bulk.submit("compare", root=str(self.ws.root), earlier=previous["hash"], **target)
        return self.quick.submit(kind, root=str(self.ws.root), args=args, **target)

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
        if type(args.get("base_rev")) is not int or kind == "notes" and not isinstance(args.get("action"), str):
            raise ValueError("Supply the current base_rev and a note action.")
        return self.quick.submit(kind, root=str(self.ws.root), args=args)

    def upload(self, filename: str, stream, length: int):
        ext = Path(filename).suffix.lower()
        if ext not in FORMATS or not 0 < length <= MAX_FILE:
            raise ValueError("Choose a supported CAD model up to 512 MiB.")
        if len(self.uploads) >= 25:
            raise ValueError("This window already has 25 temporary files. Reopen the viewer.")
        token = secrets.token_hex(12)
        dest = self.temp / (token + ext)
        with dest.open("xb") as f:
            while length:
                data = stream.read(min(length, 1024 * 1024))
                if not data:
                    raise ValueError("Upload interrupted.")
                f.write(data)
                length -= len(data)
        self.uploads[token] = dest
        return {"file": token, "name": Path(filename).name}

    def overlay(self, rid: str) -> dict:
        if not _RESULT.fullmatch(rid) or not _present(self.ws.result_path(rid)):
            raise ViewerError(404, "E_REF_NOT_FOUND", "Unknown workspace result.")
        full = self.ws.result(rid)
        inputs = full.get("inputs", {})
        model = inputs.get("model") or inputs.get("asm")
        data = full.get("data") or {}
        pose = data.get("at_pose", inputs.get("pose", {}))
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
        }
