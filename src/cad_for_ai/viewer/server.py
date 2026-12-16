"""Authenticated loopback service. The browser sees exported geometry and projected metadata only."""

from __future__ import annotations

import contextlib
import html
import json
import math
import mimetypes
import re
import secrets
import shutil
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from cad_for_ai import __version__
from cad_for_ai.core.errors import CadError
from cad_for_ai.viewer import folders, home
from cad_for_ai.viewer.jobs import ViewerError, storage_error
from cad_for_ai.viewer.project import Project
from cad_for_ai.viewer.samples import new_project
from cad_for_ai.viewer.worker import MAX_FILE

STATIC = Path(__file__).parent / "static"
PREFIX = "/api/v1/"
SCHEMA_FILES = frozenset({"viewer-api-1.json", "viewer-index-1.json", "viewer-overlay-1.json"})
CSP = (
    "default-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data: blob:; "
    "worker-src 'self' blob:; style-src 'self' 'unsafe-inline'; font-src 'self'; "
    "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def _schema(name: str) -> dict:
    if name not in SCHEMA_FILES:
        raise ViewerError(404, "E_REF_NOT_FOUND", "Unknown viewer schema.")
    root = Path(__file__).resolve().parents[1]
    path = root / "data" / "viewer" / name
    if not path.is_file() and root.parent.name == "src":
        path = root.parents[1] / "viewer" / "schemas" / name
    if not path.is_file() or path.resolve() != path:
        raise ViewerError(404, "E_REF_NOT_FOUND", "Viewer schema unavailable.")
    return json.loads(path.read_text(encoding="utf-8"))


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict:
    data = dict(pairs)
    if len(pairs) != len(data):
        raise ValueError("Supply each field once.")
    return data


def _finite(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Use finite numbers in viewer requests.")
    return number


def _json_object(text: str | bytes) -> dict:
    def check_depth(item: object, level: int) -> None:
        if isinstance(item, (list, dict)):
            if level > 64:
                raise ValueError("Viewer settings are nested too deeply.")
            for value in item.values() if isinstance(item, dict) else item:
                check_depth(value, level + 1)

    try:
        data = json.loads(
            text.decode("utf-8") if isinstance(text, bytes) else text,
            object_pairs_hook=_unique_pairs,
            parse_constant=_finite,
            parse_float=_finite,
        )
    except (UnicodeError, RecursionError, json.JSONDecodeError):
        raise ValueError("Supply a valid UTF-8 JSON object.") from None
    if not isinstance(data, dict):
        raise TypeError("Expected a JSON object.")
    check_depth(data, 1)
    return data


class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    request_queue_size = 64

    def __init__(
        self, path: Path | None, *, port=0, static: Path = STATIC, app="browser", projects_dir: Path | None = None
    ):
        self.project = Project(path, app=app)
        if not self.project.home and not self.project.file:
            self.project.snapshot()
        self.projects_dir = (projects_dir or Path.home() / "CAD_For_AI").expanduser().absolute()
        # A standalone file never grants access to other workspaces. Desktop windows
        # are pinned to their native launch path and use the application File menu.
        self.projects_enabled = app == "browser" and self.project.file is None
        self.lifecycle = threading.Condition()
        self.switching = False
        self.inflight = 0
        self.closed = False
        self.stopping = threading.Event()
        self.controller = None
        self.static = static.resolve()
        self.app = app
        self.auth_lock = threading.Lock()
        self.codes: dict[str, float] = {}
        self.sessions: dict[str, float] = {}
        self.streams: dict[str, int] = {}
        self.slots = threading.BoundedSemaphore(64)
        self.last_seen = time.monotonic()
        try:
            super().__init__(("127.0.0.1", port), Handler)
        except OSError:
            self.project.close()
            raise
        self._start_project()

    def _start_project(self):
        self.project.port = self.server_port
        if not self.project.read_only:
            with contextlib.suppress(OSError, ViewerError):
                self.project.take_folder(opening=True)
        if not self.project.home and not self.project.file and not self.project.problem:
            with contextlib.suppress(OSError, ValueError):
                home.remember(self.project.root)
        self.project.publish()
        self.watcher = threading.Thread(target=self.project.watch, daemon=True)
        self.watcher.start()

    @contextlib.contextmanager
    def request_project(self, secret: str | None, *, stream: bool):
        # Bind auth and the project in one critical section. Streaming requests keep
        # the old event queue until it stops, but never block switching projects.
        with self.lifecycle:
            if self.closed or self.stopping.is_set():
                raise ViewerError(503, "E_VIEW_CLOSED", "The viewer has closed.")
            if self.switching:
                raise ViewerError(409, "E_VIEW_BUSY", "A different project is opening.")
            if secret is not None:
                self.authenticate(secret)
            current = self.project
            if stream:
                current.sse_clients += 1
                self.streams[secret] = self.streams.get(secret, 0) + 1
            else:
                self.inflight += 1
        try:
            yield current
        finally:
            with self.lifecycle:
                if stream:
                    current.sse_clients -= 1
                    self.streams[secret] -= 1
                    if not self.streams[secret]:
                        del self.streams[secret]
                else:
                    self.inflight -= 1
                    self.lifecycle.notify_all()

    def _stop_project(self):
        self.project.stopped.set()
        with self.project.condition:
            self.project.condition.notify_all()
        self.watcher.join(timeout=3)
        self.project.close()

    def open_project(self, data: dict):
        copying = set(data) == {"copy", "new", "expected"} and all(isinstance(v, str) for v in data.values())
        if not self.projects_enabled and not (self.app == "browser" and self.project.file and copying):
            raise ViewerError(403, "E_VIEW_LOOK_ONLY", "Open a folder in a new viewer window.")
        with self.lifecycle:
            # A completed model load schedules a thumbnail write. Give it a chance
            # to finish before rotating the session, while excluding new requests.
            if self.switching:
                raise ViewerError(409, "E_VIEW_BUSY", "A different project is opening.")
            self.switching = True
            try:
                if not self.lifecycle.wait_for(lambda: self.inflight == 1, timeout=1) or self.closed:
                    raise ViewerError(409, "E_VIEW_BUSY", "Wait for the current request to finish and try again.")
            finally:
                self.switching = False
            # Prepare first, leaving the current workspace and its links intact on error.
            preview = None
            if set(data) == {"recent"} and isinstance(data["recent"], str):
                path = home.resolve_recent(data["recent"])
            elif copying:
                key, preview = self.project.target({"file": data["copy"]})
                if self.project.cache.get(key, {}).get("hash") != data["expected"]:
                    raise ViewerError(409, "E_VIEW_STALE_REV", "The preview changed. Reopen it before copying.")
                path = new_project(self.projects_dir, data["new"])
            elif set(data) == {"new"} and isinstance(data["new"], str):
                path = new_project(self.projects_dir, data["new"])
            elif set(data) == {"newSample"} and data["newSample"] is True:
                path = new_project(self.projects_dir)
            elif set(data) == {"path"} and isinstance(data["path"], str):
                path = folders.local_path(data["path"])
            elif set(data) == {"file"} and isinstance(data["file"], str):
                path = folders.local_path(data["file"], file=True)
            else:
                raise ValueError("Choose one project to open or create.")
            candidate = Project(path, app=self.app)
            try:
                if bool(candidate.file) != ("file" in data):
                    raise ValueError("Choose a project folder.")
                if data.get("newSample"):
                    candidate.save("sample", {})
                if preview:
                    candidate.bulk.submit(
                        "import", root=str(candidate.root), name="part", expected=data["expected"], **preview
                    )
                if candidate.snapshot().get("problem"):
                    raise ViewerError(422, "E_SCHEMA_INVALID", candidate.problem)
                self._stop_project()
            except BaseException:
                candidate.close()
                raise
            self.project = candidate
            if copying:
                self.projects_enabled = True
            with self.auth_lock:
                self.codes.clear()
                self.sessions.clear()
                secret = secrets.token_urlsafe(32)
                self.sessions[secret] = self.last_seen = time.monotonic()
            self._start_project()
            return {"secret": secret}

    def recent(self):
        return {"items": home.recent(), "projectsDir": self.projects_dir.as_posix(), "prefs": home.prefs()}

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            with contextlib.suppress(OSError):
                request.sendall(b"HTTP/1.1 503 Busy\r\nConnection: close\r\nContent-Length: 0\r\n\r\n")
            self.shutdown_request(request)
            return
        request.settimeout(30)
        super().process_request(request, address)

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()

    def server_close(self):
        with self.lifecycle:
            self.closed = True
            if self.controller:
                self.controller.close()
            super().server_close()
            if hasattr(self, "watcher"):
                self._stop_project()

    def redirect(self, url):
        # A local redirect avoids putting credentials in a browser process command line.
        path = self.project.temp / f"open-{secrets.token_hex(8)}.html"
        path.write_text(
            '<meta name="referrer" content="no-referrer"><meta http-equiv="refresh" content="0;url='
            + html.escape(url, quote=True)
            + '">',
            encoding="utf-8",
        )
        return path.as_uri()

    def issue_url(self):
        code = secrets.token_urlsafe(32)
        now = time.monotonic()
        with self.auth_lock:
            self.codes = {k: v for k, v in self.codes.items() if v > now}
            self.codes[code] = now + 600
        return f"http://127.0.0.1:{self.server_port}/?t={code}"

    def exchange(self, code):
        now = time.monotonic()
        with self.auth_lock:
            if not isinstance(code, str) or self.codes.pop(code, 0) <= now:
                raise ViewerError(
                    401,
                    "E_VIEW_SESSION",
                    "The link has expired or was already used.",
                    "Get a fresh link from the terminal.",
                )
            secret = secrets.token_urlsafe(32)
            self.sessions[secret] = now
            self.last_seen = now
        return {"secret": secret, "protocol": 1, "engine": __version__}

    def authenticate(self, secret):
        now = time.monotonic()
        with self.auth_lock:
            if secret not in self.sessions or now - self.sessions[secret] > 1800:
                raise ViewerError(401, "E_VIEW_SESSION", "Open a fresh viewer link.")
            self.sessions[secret] = now
            self.last_seen = now


class Handler(BaseHTTPRequestHandler):
    server: Server
    protocol_version = "HTTP/1.1"
    server_version = "CAD_For_AI"
    sys_version = ""

    def log_message(self, *_args):
        # The bootstrap URL contains a single-use code.
        pass

    def handle(self):
        # A cancelled fetch may close a keep-alive socket between requests,
        # while the base handler is still waiting for the next request line.
        with contextlib.suppress(ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            super().handle()

    def _headers(self, status: int, mime: str, length: int | None = None, *, report: str | None = None):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", CSP)
        if report is not None:
            self.send_header("X-CadForAI-Report", report)
            self.send_header("Content-Disposition", "attachment")
        if length is not None:
            self.send_header("Content-Length", str(length))
        if self.close_connection:
            self.send_header("Connection", "close")
        self.end_headers()

    def _json(self, data, status=200):
        encoded = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode()
        self._headers(status, "application/json; charset=utf-8", len(encoded))
        self.wfile.write(encoded)

    def _file(self, path: Path):
        mime = {
            ".mjs": "text/javascript",
            ".js": "text/javascript",
            ".css": "text/css",
            ".woff2": "font/woff2",
            ".glb": "model/gltf-binary",
        }.get(path.suffix)
        with path.open("rb") as stream:
            self._headers(
                200, mime or mimetypes.guess_type(path.name)[0] or "application/octet-stream", path.stat().st_size
            )
            shutil.copyfileobj(stream, self.wfile)

    def _events(self, project, query):
        last = self.headers.get("Last-Event-ID") or query.get("after", "")
        inst, _, num = last.partition(":")
        cursor = int(num) if num.isdigit() and len(num) < 18 else -1
        self.close_connection = True
        self._headers(200, "text/event-stream; charset=utf-8")
        # A client already at the current cursor has no event to replay. Send
        # a comment immediately so buffered fetch streams can report readiness
        # without waiting for a model edit or the first 15-second heartbeat.
        if inst == project.inst and cursor == project.seq:
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
        while not project.stopped.is_set():
            with project.condition:
                if inst != project.inst or cursor > project.seq or cursor < project.seq - len(project.events):
                    pending = [(project.seq, {"ev": "reset"})]
                else:
                    pending = [(n, item) for n, item in project.events if n > cursor]
                if not pending:
                    project.condition.wait(15)
            if not pending:
                self.wfile.write(b": alive\n\n")
            for cursor, event in pending:
                inst = project.inst
                self.wfile.write(f"id: {inst}:{cursor}\nevent: {event['ev']}\ndata: {json.dumps(event)}\n\n".encode())
            self.wfile.flush()

    def _route(self):
        host = self.headers.get("Host")
        if host not in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}:
            raise ViewerError(421, "E_VIEW_HOST", "Use the loopback address in the viewer link.")
        if self.headers.get("Sec-Fetch-Site") == "cross-site" and self.command != "GET":
            raise ViewerError(403, "E_VIEW_ORIGIN", "Cross-site request refused.")
        url = urlsplit(self.path)
        path = url.path
        method = self.command
        if method == "OPTIONS":
            raise ViewerError(405, "E_VIEW_METHOD", "Only local requests are supported.")
        if method == "GET" and (path == "/" or re.fullmatch(r"/assets/[a-zA-Z0-9._-]+", path)):
            root = self.server.static
            file = root / ("index.html" if path == "/" else path[1:])
            if file.is_file() and file.resolve() == file:
                return self._file(file)
            if path == "/":
                raise ViewerError(
                    503, "E_VIEW_UI", "Build the viewer first.", "Run npm ci and npm run build in viewer/web."
                )
        if not path.startswith(PREFIX):
            raise ViewerError(404, "E_REF_NOT_FOUND", "No such viewer resource.")
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            raise ViewerError(403, "E_VIEW_ORIGIN", "Cross-site request refused.")
        route = path[len(PREFIX) :]
        parameters = parse_qs(url.query, max_num_fields=16)
        if any(len(values) != 1 for values in parameters.values()):
            raise ValueError("Supply each query parameter once.")
        query = {k: v[0] for k, v in parameters.items()}
        if method != "GET" and self.headers.get("Origin") != "http://" + host:
            raise ViewerError(403, "E_VIEW_ORIGIN", "Only the local viewer can make this change.")
        if route == "control" and method == "POST" and self.server.controller:
            # Private launcher channel. No session secret, cookies or viewer page may authorize it.
            lengths = self.headers.get_all("Content-Length", [])
            if self.headers.get("Transfer-Encoding") or len(lengths) != 1 or not 1 <= int(lengths[0]) <= 1024:
                raise ViewerError(400, "E_VIEW_INPUT", "Invalid viewer control request.")
            payload = _json_object(self.rfile.read(int(lengths[0])))
            with self.server.lifecycle:
                return self._json(self.server.controller.handle(payload))
        bootstrap = route in ("session", "code") and method == "POST"
        secret = None if bootstrap else self.headers.get("X-CadForAI-Session", "")
        with self.server.request_project(secret, stream=route == "events" and method == "GET") as project:
            return self._api(project, method, route, query)

    def _api(self, project, method, route, query):
        # Native windows have their own folder picker. A writable project in
        # either client may review a supported user-level connection change.
        can_manage = self.server.app in ("browser", "desktop") and not project.read_only and project.available()
        if (
            route not in ("session", "alive", "bye", "recent", "prefs", "project", "fs", "instances")
            and not project.available()
        ):
            raise ViewerError(410, "E_WS_GONE", "Project moved or removed. Reopen it at the new location.")
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) > 1:
            raise ViewerError(400, "E_VIEW_INPUT", "Supply one content length.")
        size = int(self.headers.get("Content-Length", "0"))
        upload = method == "POST" and route == "upload"
        if size < 0 or size > (MAX_FILE if upload else 1024 * 1024):
            raise ViewerError(413, "E_TOO_LARGE", "Request exceeds the viewer size limit.")
        self._reading_body = True
        if upload:
            return self._json(project.upload(query.get("name", ""), self.rfile, size))
        data = _json_object(self.rfile.read(size)) if size else {}
        if route == "instances" and method in ("GET", "POST"):
            controller = self.server.controller
            if not controller or project.file or not (project.home or can_manage):
                raise ViewerError(403, "E_VIEW_LOOK_ONLY", "Use Projects or a writable project.")
            if method == "GET":
                return self._json(controller.list_for_tab())
            if data.get("ids") == [project.inst]:
                with self.server.lifecycle:
                    return self._json(controller.stop_here(data, self.headers["X-CadForAI-Session"]))
            return self._json(controller.stop_others(data))
        if method == "POST":
            if route == "code":
                mint = data.get("mint")
                if not isinstance(mint, str) or not secrets.compare_digest(mint.encode(), project.mint.encode()):
                    raise ViewerError(401, "E_VIEW_SESSION", "Request a new link from the viewer terminal.")
                return self._json({"url": self.server.issue_url(), "inst": project.inst, "engine": __version__})
            if route == "session":
                return self._json(self.server.exchange(data.get("code")))
            if route == "view":
                return self._json(project.view(data, connection=self.connection))
            if route in ("plate/check", "plate/open", "plate/save"):
                return self._json(project.plate(route, data, connection=self.connection))
            if route == "printers":
                if project.file or project.home or project.read_only:
                    raise ViewerError(403, "E_VIEW_LOOK_ONLY", "Save printer profiles in a writable project.")
                from cad_for_ai.viewer import printers

                return self._json(printers.save(project.ws, data))
            if route == "slice-review/save" and set(data) == {"id"}:
                return self._json(project.reviews.save(project, data["id"]))
            if route in ("export", "slice"):
                with project.download(route, data, connection=self.connection) as (path, report):
                    mime = {".stl": "model/stl", ".3mf": "model/3mf", ".gcode": "application/octet-stream"}[path.suffix]
                    metadata = json.dumps(report, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
                    if len(metadata) > 8192:
                        raise ValueError("Output metadata exceeds the download limit.")
                    with path.open("rb") as stream:
                        self._headers(200, mime, path.stat().st_size, report=metadata)
                        return shutil.copyfileobj(stream, self.wfile)
            if route in ("import", "restore", "trash", "untrash", "remove-part"):
                return self._json(project.save(route, data))
            if route == "project":
                if "sample" in data and (data["sample"] is not True or len(data) != 1):
                    raise ViewerError(404, "E_REF_NOT_FOUND", "Unknown viewer route.")
                if data.get("sample") is True:
                    return self._json(project.save("sample", data))
                return self._json(self.server.open_project(data))
            if route in ("pose", "motion", "props", "compare", "measure", "section", "surface-map"):
                return self._json(project.inspect(route, data, connection=self.connection))
            if route == "field":
                return self._json(project.field(data))
            if route.startswith("connect/"):
                from cad_for_ai.viewer import connect

                name = route.split("/", 1)[1]
                if name not in connect.CLIENTS:
                    raise ValueError("Unknown AI client.")
                if data == {"action": "preview"}:
                    return self._json({"client": name, "settings": connect.setup(name)})
                if can_manage and data == {"action": "backups"}:
                    return self._json({"client": name, "backups": connect.backups(name)})
                if can_manage and set(data) == {"action", "change", "backup"} and data["action"] == "plan":
                    if data["change"] != "restore":
                        raise ValueError("Choose restore for an entry backup.")
                    return self._json(connect.preview(name, "restore", backup=data["backup"], entry_only=True))
                if can_manage and set(data) == {"action", "revision", "backup"} and data["action"] == "restore":
                    return self._json(connect.reviewed(name, "restore", data["revision"], data["backup"]))
                if can_manage and set(data) == {"action", "change"} and data["action"] == "plan":
                    if data["change"] not in ("add", "remove"):
                        raise ValueError("Choose add or remove.")
                    return self._json(connect.preview(name, data["change"]))
                if can_manage and set(data) == {"action", "revision"} and data["action"] in ("add", "remove"):
                    return self._json(connect.reviewed(name, data["action"], data["revision"]))
            if route == "notes":
                return self._json(project.update("notes", data))
            if route == "views":
                return self._json(project.update("views", data))
            if route == "ai-folder":
                return self._json(project.take_folder(move=data.get("move") is True))
            if route == "focus/dismiss" and set(data) == {"id"}:
                from cad_for_ai.lib.viewer import focus

                if project.read_only:
                    raise ViewerError(403, "E_VIEW_LOOK_ONLY", "Open a writable project first.")
                return self._json(focus.dismiss(project.ws, data["id"]))
            if route == "focus" and not data:
                project.last_focus = time.time()
                project.publish()
                return self._json({"ok": True})
            if route in ("alive", "bye"):
                return self._json({"ok": True})
        if method == "PUT" and route == "selection":
            return self._json(project.update("selection", data))
        if (
            method == "PUT"
            and route == "prefs"
            and self.server.app == "desktop"
            and not project.file
            and set(data) == {"mouse"}
        ):
            return self._json(home.preferences(data))
        if self.server.projects_enabled:
            if method == "DELETE" and re.fullmatch("recent/[a-f0-9]{32}", route):
                home.forget(route.split("/")[1])
                return self._json(self.server.recent())
            if route == "fs" and method == "GET":
                return self._json(folders.listing(query.get("path", ""), self.server.projects_dir))
            if route == "recent":
                if method == "GET":
                    return self._json(self.server.recent())
                if method == "POST":
                    if set(data) == {"remove"} and isinstance(data["remove"], str):
                        home.forget(data["remove"])
                    elif set(data) == {"id", "pinned"} and isinstance(data["id"], str) and type(data["pinned"]) is bool:
                        home.pin(data["id"], data["pinned"])
                    else:
                        raise ValueError("Choose a recent project to pin or remove.")
                    return self._json(self.server.recent())
            if (
                route == "thumbnail"
                and method == "PUT"
                and not project.file
                and not project.home
                and set(data) == {"image"}
                and isinstance(data["image"], str)
            ):
                home.thumbnail(project.root, data["image"])
                return self._json({"ok": True})
            if route == "prefs" and method == "PUT":
                return self._json(home.preferences(data))
        if method == "GET":
            if route.startswith("schemas/"):
                return self._json(_schema(route.removeprefix("schemas/")))
            if route == "views" and not project.file and not project.home:
                from cad_for_ai.lib.viewer import views

                if set(query) == {"id"}:
                    return self._json(views.lookup(project.ws, query["id"]))
                if not query:
                    return self._json(views.read(project.ws))
                raise ValueError("List saved views or select one by ID.")
            if match := re.fullmatch(r"slice-review/([0-9a-f]{32})(?:/([0-9]{1,5}))?", route):
                token, number = match.groups()
                if number is None:
                    return self._json(project.reviews.summary(token))
                layer = project.reviews.layer(token, int(number))
                self._headers(200, "application/octet-stream", len(layer))
                return self.wfile.write(layer)
            if route == "slice-profiles":
                from cad_for_ai.viewer import printers

                return self._json(printers.catalog(None if project.file or project.home else project.root))
            if route == "slicers":
                from cad_for_ai.viewer.slicing import available_slicers

                return self._json({"slicers": available_slicers()})
            if route == "explain":
                from cad_for_ai.mcp.resources import read_doc, read_error

                if set(query) == {"code"} and re.fullmatch("[A-Z0-9_]{2,100}", query["code"]):
                    info = json.loads(read_error(query["code"]))
                    if "doc" in info:
                        return self._json(info)
                if set(query) == {"op"} and re.fullmatch(r"[a-z0-9_]+\.[a-z0-9_]+", query["op"]):
                    doc = read_doc(query["op"])
                    if doc.startswith("# "):
                        return self._json({"op": query["op"], "doc": doc.split("\n\n")[1]})
                raise ViewerError(404, "E_REF_NOT_FOUND", "No description found for that operation or finding.")
            if route == "prefs":
                return self._json(home.prefs())
            if route == "hello":
                return self._json(
                    {
                        "cadforai_view": 1,
                        "protocol": 1,
                        "engine": __version__,
                        "app": self.server.app,
                        "test": False,
                        "ui": (self.server.static / "index.html").is_file(),
                    }
                )
            if route == "state":
                return self._json(
                    {
                        **project.snapshot(),
                        "projectsEnabled": self.server.projects_enabled,
                        "canCopy": self.server.app == "browser",
                    }
                )
            if route == "connect":
                from cad_for_ai.viewer import connect

                return self._json(
                    {
                        "targets": connect.clients(),
                        **connect.status(),
                        "canManage": can_manage,
                        "apps": connect.detect() if can_manage else [],
                    }
                )
            if route == "diagnostics":
                import platform
                import sys

                fields = {
                    "engine": __version__,
                    "protocol": 1,
                    "app": self.server.app,
                    "python": sys.version.split()[0],
                    "platform": platform.system(),
                    "ui": (self.server.static / "index.html").is_file(),
                    "read_only": project.read_only,
                    "clients": project.sse_clients,
                    "cached_displays": len(project.cache),
                    "temporary_uploads": len(project.uploads),
                }
                body = "".join(f"{key}={value}\n" for key, value in fields.items()).encode()
                self._headers(200, "text/plain; charset=utf-8", len(body))
                return self.wfile.write(body)
            if route == "history":
                return self._json(project.history(query.get("model", "")))
            if route == "overlay":
                return self._json(project.overlay(query.get("result", "")))
            if route == "events":
                return self._events(project, query)
            if route in ("props", "pose", "motion"):
                name, _, version = query["model"].partition("@v")
                payload = {
                    "model": name,
                    "v": int(version),
                    "pose": _json_object(query.get("pose", "{}")),
                }
                if route == "props":
                    payload["refs"] = query["refs"].split(",")
                if route == "motion":
                    payload.update({key: query[key] for key in ("joint", "from", "to")}, n=int(query["n"]))
                return self._json(project.inspect(route, payload, connection=self.connection))
            if route.startswith("blob/"):
                with project.blob(route[5:]) as path:
                    return self._file(path)
        raise ViewerError(404, "E_REF_NOT_FOUND", "Unknown viewer route.")

    def _handle(self):
        self._reading_body = False
        try:
            self._route()
        except (BrokenPipeError, ConnectionError, TimeoutError):
            self.close_connection = True
        except ViewerError as exc:
            self.close_connection = True
            self._json({"error": exc.error}, exc.status)
            # Windows may reset the connection and discard a 401 if the tab's
            # POST body follows its headers in a separate packet. Send the error
            # first, then discard at most one small read, without parsing it.
            if not self._reading_body and exc.status == 401 and not self.headers.get("Transfer-Encoding"):
                with contextlib.suppress(ValueError, OSError):
                    size = int(self.headers.get("Content-Length", "0"))
                    if 0 < size <= 65536:
                        self.connection.settimeout(0.1)
                        self.rfile.read1(size)
        except CadError as exc:
            self.close_connection = True
            self._json({"error": {"code": exc.code, "msg": exc.msg, "fix": exc.fix}}, 422)
        except OSError as exc:
            self.close_connection = True
            problem = storage_error(exc)
            self._json({"error": problem.error}, problem.status)
        except (ValueError, TypeError, KeyError) as exc:
            self.close_connection = True
            self._json(
                {"error": {"code": "E_VIEW_INPUT", "msg": str(exc)[:240], "fix": "Check your input and try again."}},
                400,
            )

    do_GET = _handle
    do_POST = _handle
    do_PUT = _handle
    do_DELETE = _handle
    do_OPTIONS = _handle
