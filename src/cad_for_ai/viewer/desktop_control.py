"""Human-approved project trust over the native launcher's private stdin/stdout pipes.

The renderer, project files and HTTP routes cannot issue approvals. Only the exact
project opened by this desktop process can be reviewed. Never take a path from a request.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
from typing import TYPE_CHECKING

from cad_for_ai.core import link
from cad_for_ai.core.workspace import _unsuitable

if TYPE_CHECKING:
    from cad_for_ai.viewer.server import Server


class FolderReview:
    def __init__(self, server: Server):
        self.server = server
        self.pending: tuple[str, float, dict] | None = None

    def _current(self):
        project = self.server.project
        if (
            project.app != "desktop"
            or project.file
            or project.home
            or project.read_only
            or self.server.closed
            or self.server.stopping.is_set()
            or self.server.switching
            or not project.available()
            or _unsuitable(project.root, implicit=True)
        ):
            raise ValueError("This project cannot change trust.")
        root = project.root
        if any(ord(c) < 32 or "\u202a" <= c <= "\u202e" or "\u2066" <= c <= "\u2069" for c in str(root)):
            raise ValueError("Path cannot be displayed safely.")
        exact = any(link.same_folder(path, root) for path, _ in link._trust_entries())
        items = link.restricted_content(root)
        # A new plugin may replace another without changing the displayed count.
        # Recheck the identities of flagged files and the project configuration.
        changes = []
        for name in sorted({"cadforai.json", *(s for s in items if not s.startswith("cadforai.json:"))}):
            try:
                info = (root / name).lstat()
            except FileNotFoundError:
                changes.append((name, None))
            else:
                changes.append((name, info.st_ino, info.st_mtime_ns, info.st_size))
        return {
            "id": project.inst,
            "path": str(root),
            "exact": exact,
            "trusted": link.trusted(root),
            "settings": len(items),
            "files": hashlib.sha256(json.dumps(changes).encode()).hexdigest(),
            "revision": link.trust_mtime(),
        }

    def request(self, line: str) -> dict | None:
        if len(line) > 1024:
            return None
        try:
            data = json.loads(line)
        except (ValueError, RecursionError):
            return None
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("request"), str)
            or not re.fullmatch("[a-f0-9]{32}", data["request"])
        ):
            return None
        result = {"request": data["request"], "ok": False}
        try:
            with self.server.lifecycle:
                previous, self.pending = self.pending, None
                if data.get("action") == "review" and set(data) == {"request", "action"}:
                    state = self._current()
                    token = secrets.token_hex(24)
                    self.pending = token, time.monotonic() + 120, state
                    return {**result, **state, "ok": True, "approval": token}
                if (
                    previous is None
                    or data.get("action") != "apply"
                    or set(data) != {"request", "action", "approval", "trust"}
                    or data["approval"] != previous[0]
                    or type(data["trust"]) is not bool
                    or time.monotonic() > previous[1]
                ):
                    return result
                with link._locked(link._trust_file()):
                    state = self._current()
                    if (
                        state != previous[2]
                        or state["exact"] == data["trust"]
                        or (state["trusted"] and not state["exact"])
                        or self.server.inflight
                        or self.server.project.running
                    ):
                        return result
                    link.set_trusted(self.server.project.root, data["trust"])
                    return {**result, "ok": True, "trusted": link.trusted(self.server.project.root)}
        except (OSError, ValueError, RuntimeError):
            return result
