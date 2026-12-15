"""Local coordination of viewer processes, independent of CAD workspaces and AI sessions.

A private file holds one loopback port and a random key per launcher. It contains no project
path. Authenticate both directions so an old record or recycled port cannot authorize a command.
The engine validates the current project instance again when applying a reviewed action.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import stat
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from cad_for_ai import __version__
from cad_for_ai.core import link
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.paths import state_dir
from cad_for_ai.serve.keyfile import owner_only, write_private
from cad_for_ai.viewer.jobs import ViewerError

if TYPE_CHECKING:
    from cad_for_ai.viewer.server import Server

DEFAULT_IDLE = 1800
_ID = re.compile("[0-9a-f]{16}")
_FILE = re.compile("[0-9a-f]{32}\\.json")


def _directory() -> Path:
    return state_dir() / "viewer" / "instances"


def launch_guard(reusing: bool):
    """Keep simultaneous --reuse launches from both creating a server."""
    return link._locked(_directory().parent / "launch.lock") if reusing else contextlib.nullcontext()


def _encode(data: dict) -> bytes:
    return json.dumps(data, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False).encode()


def _mac(key: bytes, data: dict) -> str:
    return hmac.new(key, _encode(data), hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class Endpoint:
    port: int
    key: bytes = field(repr=False)

    def request(self, action="status", *, expected="", idle=0) -> dict:
        nonce = secrets.token_hex(16)
        data = {"action": action, "expected": expected, "idle": idle, "nonce": nonce, "time": int(time.time())}
        body = _encode({**data, "mac": _mac(self.key, data)})
        headers = {"Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"}
        with contextlib.closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=1.5)) as conn:
            conn.request("POST", "/api/v1/control", body, headers)
            reply = conn.getresponse()
            if reply.status != 200:
                raise ValueError("Viewer no longer reachable")
            result = json.loads(reply.read(65537))
        if not isinstance(result, dict):
            raise TypeError("Invalid response")
        signature = result.pop("mac", "")
        if (
            not isinstance(signature, str)
            or not hmac.compare_digest(signature.encode(), _mac(self.key, result).encode())
            or result.get("reply") != nonce
            or not isinstance(result.get("data"), dict)
        ):
            raise ValueError("Unverified viewer")
        return result["data"]


def _probe(path: Path) -> tuple[Endpoint, dict] | None:
    try:
        info = path.lstat()
        if (
            not _FILE.fullmatch(path.name)
            or not stat.S_ISREG(info.st_mode)
            or info.st_size > 512
            or not -5 <= time.time() - info.st_mtime <= link.ENGINE_STALE_S
            or not owner_only(path)
        ):
            return None
        record = json.loads(path.read_bytes())
        port, key = record["port"], record["key"]
        if type(port) is not int or not 1 <= port <= 65535 or not re.fullmatch("[0-9a-f]{64}", key):
            return None
        peer = Endpoint(port, bytes.fromhex(key))
        row = peer.request()
        if row.get("port") == port and _ID.fullmatch(row.get("id", "")):
            return peer, row
    except (OSError, KeyError, TypeError, ValueError, RecursionError, http.client.HTTPException):
        pass
    return None


def discover() -> list[tuple[Endpoint, dict]]:
    """Only live instances under this user's state directory. No process enumeration."""
    try:
        files = list(_directory().glob("*.json"))
    except OSError:
        return []
    if not files:
        return []
    with ThreadPoolExecutor(max_workers=8) as pool:
        return sorted((pair for pair in pool.map(_probe, files) if pair), key=lambda pair: pair[1]["port"])


def _act(peer: Endpoint, row: dict, action: str, idle=0) -> dict:
    try:
        result = peer.request(action, expected=row["id"], idle=idle)
        if result.get("id") != row["id"]:
            raise ValueError("Instance changed")
        return result
    except (OSError, TypeError, ValueError, RecursionError, http.client.HTTPException):
        return {"id": row["id"], "status": "changed"}


def reuse(target: Path | None, port: int, *, open_browser=False) -> dict | None:
    """Match the current path, including file previews and the Projects page. Do not guess."""
    path = target.expanduser().resolve(strict=True) if target is not None else None
    kind = "home" if path is None else "project" if path.is_dir() else "file"
    matches = [
        (peer, row)
        for peer, row in discover()
        if (not port or peer.port == port)
        and row["app"] == "browser"
        and row["kind"] == kind
        and (path is None or Path(row["path"]) == path)
    ]
    if not matches:
        return None
    if len(matches) > 1:
        raise CadError("E_PARAM_CONFLICT", "several viewers match", "use view --list and select a --port")
    peer, row = matches[0]
    result = _act(peer, row, "open" if open_browser else "reuse")
    if open_browser and result.get("status") == "attached":
        return result
    url = result.get("url", "")
    if result.get("status") != "ready" or not re.fullmatch(rf"http://127\.0\.0\.1:{peer.port}/\?t=[\w-]{{43}}", url):
        raise CadError("E_REF_NOT_FOUND", "viewer changed or its project moved", "run view --list and check the path")
    if open_browser:
        import webbrowser

        webbrowser.open(result.pop("redirect"))
    return result


def protection(row: dict, idle: int) -> str | None:
    if row["app"] == "desktop":
        return "desktop"
    if row["clients"]:
        return "connected"
    if row["busy"]:
        return "busy"
    if row["idle_s"] < idle:
        return "recent"
    return None


def stop(peers: list[tuple[Endpoint, dict]], ids: set[str], *, apply: bool, idle=0) -> list[dict]:
    """The reviewed set is explicit. Never expand a group by re-querying after approval."""
    results = []
    for peer, row in peers:
        if row["id"] not in ids:
            continue
        status = protection(row, idle)
        if status is None and apply:
            status = _act(peer, row, "stop", idle)["status"]
        results.append({**row, "status": status or "would_stop"})
    results.extend({"id": key, "status": "changed"} for key in sorted(ids - {r["id"] for r in results}))
    return results


class Controller:
    """One per CLI process. The project ID changes on every project switch."""

    def __init__(self, server: Server, timeout: int | None):
        self.server = server
        self.timeout = timeout
        self.key = secrets.token_bytes(32)
        self.file = _directory() / (secrets.token_hex(16) + ".json")
        self.renew_at = 0.0
        self.used: dict[str, int] = {}
        self.renew()

    def renew(self):
        now = time.monotonic()
        if now < self.renew_at:
            return
        self.renew_at = now + 10
        try:
            write_private(self.file, _encode({"port": self.server.server_port, "key": self.key.hex()}))
        except (OSError, NotImplementedError) as err:
            link.report_once("viewer session inventory", err)

    def close(self):
        with contextlib.suppress(OSError):
            self.file.unlink(missing_ok=True)

    def _row(self, *, own_request=False) -> dict:
        server, project = self.server, self.server.project
        active = link.viewer_active()
        path = None if project.home else project.file or project.root
        return {
            "id": project.inst,
            "app": server.app,
            "engine": __version__,
            "pid": os.getpid(),
            "port": server.server_port,
            "kind": "home" if project.home else "file" if project.file else "project",
            "path": path.as_posix() if path else None,
            "name": path.name if path else "Projects",
            "clients": project.sse_clients,
            "busy": bool(server.inflight > int(own_request) or server.switching or project.running),
            "ai_folder": bool(active and active.inst == project.inst and active.pid == os.getpid()),
            "idle_s": max(0, int(time.monotonic() - server.last_seen)),
            "idle_limit_s": self.timeout,
        }

    def list_for_tab(self) -> dict:
        # A browser can see a label and opaque identifier, never another project's path,
        # loopback address, process ID, or capability.
        with self.server.lifecycle:
            current = self._row(own_request=True)
        rows = [current, *(row for _, row in discover() if row["id"] != current["id"])]
        return {
            "viewers": [
                {key: value for key, value in row.items() if key not in {"path", "pid", "port"}} for row in rows
            ],
            "current": current["id"],
            "idle_s": DEFAULT_IDLE,
        }

    def stop_here(self, data: dict, secret: str) -> dict:
        """Only the sole connected browser tab may close its own service."""
        server = self.server
        if set(data) != {"ids", "idleOnly"} or data["idleOnly"] is not False or data["ids"] != [server.project.inst]:
            raise ValueError("Check the selected viewer.")
        if server.app != "browser":
            raise ViewerError(403, "E_VIEW_LOOK_ONLY", "Close the desktop window instead.")
        if (
            server.stopping.is_set()
            or self._row(own_request=True)["busy"]
            or server.project.sse_clients > 1
            or server.project.sse_clients != server.streams.get(secret, 0)
        ):
            raise ViewerError(409, "E_VIEW_BUSY", "Another tab or operation is using this viewer.")
        server.stopping.set()
        return {"results": [{"id": server.project.inst, "status": "stopping"}]}

    def stop_others(self, data: dict) -> dict:
        ids = data.get("ids")
        if (
            set(data) != {"ids", "idleOnly"}
            or type(data["idleOnly"]) is not bool
            or not isinstance(ids, list)
            or not 1 <= len(ids) <= 64
            or not all(isinstance(item, str) and _ID.fullmatch(item) for item in ids)
            or len(set(ids)) != len(ids)
            or self.server.project.inst in ids
        ):
            raise ValueError("Review the selected viewers again.")
        rows = stop(discover(), set(ids), apply=True, idle=DEFAULT_IDLE if data["idleOnly"] else 0)
        return {"results": [{"id": row["id"], "status": row["status"]} for row in rows]}

    def expire(self) -> bool:
        self.renew()
        if self.timeout is None or time.monotonic() - self.server.last_seen < self.timeout:
            return False
        with self.server.lifecycle:
            if protection(self._row(), self.timeout):
                return False
            self.server.stopping.set()
            return True

    def handle(self, payload: dict) -> dict:
        """Local launcher requests never refresh the viewer's inactivity clock."""
        data = dict(payload)
        signature = data.pop("mac", "")
        now = int(time.time())
        nonce = data.get("nonce")
        if (
            set(data) != {"action", "expected", "nonce", "time", "idle"}
            or not isinstance(nonce, str)
            or not re.fullmatch("[0-9a-f]{32}", nonce)
            or type(data["time"]) is not int
            or abs(now - data["time"]) > 10
            or type(data["idle"]) is not int
            or data["idle"] < 0
            or not isinstance(signature, str)
            or not hmac.compare_digest(signature.encode(), _mac(self.key, data).encode())
        ):
            raise ViewerError(401, "E_VIEW_SESSION", "Use the local viewer command.")
        with self.server.lifecycle:
            self.used = {k: v for k, v in self.used.items() if v >= now - 10}
            if nonce in self.used or self.server.closed or self.server.stopping.is_set():
                raise ViewerError(409, "E_VIEW_BUSY", "Refresh the list of viewers.")
            self.used[nonce] = data["time"]
            row = self._row()
            if data["action"] == "status":
                result = row
            elif data["expected"] != row["id"]:
                result = {"id": row["id"], "status": "changed"}
            elif data["action"] == "stop":
                reason = protection(row, data["idle"])
                if reason is None:
                    self.server.stopping.set()
                result = {"id": row["id"], "status": reason or "stopping"}
            elif data["action"] in ("reuse", "open") and row["app"] == "browser" and self.server.project.available():
                if data["action"] == "open" and row["clients"]:
                    result = {**row, "status": "attached", "reused": True}
                else:
                    self.server.last_seen = time.monotonic()
                    result = {**row, "status": "ready", "url": self.server.issue_url(), "protocol": 1, "reused": True}
                    if data["action"] == "open":
                        result["redirect"] = self.server.redirect(result["url"])
            else:
                raise ViewerError(409, "E_VIEW_BUSY", "Check the selected viewer.")
            result = {"reply": nonce, "data": result}
            return {**result, "mac": _mac(self.key, result)}
