"""`cadforai serve jsonl` (section 5.4): one request per stdin line, one response per stdout line.

Requests: {"id": 1, "cmd": "call", "op": "measure.mass", "params": {...}, "detail": "normal"}; cmd is one of call
find describe show run job (and session). Responses: {"id": 1, "out": <envelope object, or text>} on the stdout
protected by core.stdio.protect_stdout(), so prints of ops, OCCT or plugins never reach the stream. The first
response also carries "workspace" (and meta.workspace inside an envelope). Calls run in this process (warm imports,
caches and registry) through the same AgentSession as the MCP server: confined to the workspace; a "wait_s" turns a
long call into a job ({"job": "j:..."}) that {"cmd": "job", "job": ..., "action": "wait"} waits for.

Fields per cmd: call op params detail fields since wait_s; find query namespace planned limit; describe op schema;
show ref path page; run pipeline steps vars only wait_s; job job action timeout_s; session workspace defaults.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Any, TextIO

__all__ = ["COMMANDS", "handle", "serve"]

COMMANDS = ("call", "find", "describe", "show", "run", "job", "session")


def _out(text: str) -> Any:
    """An envelope or JSON answer as an object, anything else as the text."""
    stripped = text.lstrip()
    if stripped.startswith(("{", "[")):
        try:
            return json.loads(text)
        except ValueError:
            return text
    return text


def _timeout(wait_s: Any) -> float | None:
    """The wait_s of a request (None: wait until the call ends); read before the call starts, so a malformed value
    never leaves a call running without a job id."""
    return None if wait_s is None else max(0.0, float(wait_s))


def _wait(session: Any, record: Any, timeout: float | None) -> str:
    if record.wait(timeout):
        return str(session.result_text(record))
    return str(session.job_handle(record))


def handle(session: Any, request: Mapping[str, Any]) -> dict[str, Any]:
    """Answer one request object: {"id", "out"} (plus "workspace" on the session's first response)."""
    from cad_for_ai.core.errors import CadError

    rid = request.get("id")
    cmd = request.get("cmd", "call")
    before = session.announced_root if session.announced else None
    try:
        if cmd == "call":
            timeout = _timeout(request.get("wait_s"))
            record = session.start_call(
                str(request.get("op", "")),
                request.get("params"),
                str(request.get("detail", "normal")),
                request.get("fields"),
                request.get("since"),
            )
            text = _wait(session, record, timeout)
        elif cmd == "run":
            timeout = _timeout(request.get("wait_s"))
            record = session.start_run(
                request.get("pipeline"), request.get("steps"), request.get("vars"), request.get("only")
            )
            text = _wait(session, record, timeout)
        elif cmd == "find":
            text = session.find(
                str(request.get("query", "")),
                str(request.get("namespace", "")),
                bool(request.get("planned", False)),
                int(request.get("limit", 15)),
            )
        elif cmd == "describe":
            text = session.describe(str(request.get("op", "")), bool(request.get("schema", False)))
        elif cmd == "show":
            text = session.show(str(request.get("ref", "")), str(request.get("path", "")), int(request.get("page", 0)))
        elif cmd == "job":
            text = session.job(
                str(request.get("job", "")), str(request.get("action", "status")), float(request.get("timeout_s", 30))
            )
        elif cmd == "session":
            text, _ = session.configure(request.get("workspace"), request.get("defaults"), request.get("expose"))
        else:
            raise CadError(
                "E_PARAM_RANGE", f"unknown cmd {cmd!r}", "pass one of allowed", param="cmd", allowed=list(COMMANDS)
            )
    except CadError as err:
        text = session.error_text(str(request.get("op") or cmd), err)
    except (TypeError, ValueError) as exc:
        text = session.error_text(str(cmd), CadError("E_PARAM_TYPE", f"malformed request: {exc}", "fix the field"))
    answer: dict[str, Any] = {"id": rid, "out": _out(text)}
    if session.announced_root is not None and session.announced_root != before:
        answer["workspace"] = session.announced_root.as_posix()
    return answer


def serve(
    lines: Iterable[str] | None = None, out: TextIO | None = None, *, session: Any = None, workspace: str | None = None
) -> int:
    """Serve requests from `lines` (default stdin) to `out` (default the protected real stdout) until EOF; returns
    the exit code 0. The session's calls run confined to its workspace."""
    import sys

    from cad_for_ai.core.stdio import protect_stdout

    stream = out if out is not None else protect_stdout()
    if session is None:
        from cad_for_ai.serve.session import AgentSession

        session = AgentSession(workspace=workspace, transport="jsonl")
        session.start()
    source = lines if lines is not None else sys.stdin
    try:
        for line in source:
            if not line.strip():
                continue
            try:
                request = json.loads(line)
                if not isinstance(request, Mapping):
                    raise TypeError("a request is a JSON object")
            except (TypeError, ValueError) as exc:
                from cad_for_ai.core.errors import CadError

                text = session.error_text(
                    "jsonl", CadError("E_PARAM_TYPE", f"not a JSON request object: {exc}", 'send {"id": 1, "cmd": ...}')
                )
                answer: dict[str, Any] = {"id": None, "out": _out(text)}
            else:
                answer = handle(session, request)
            stream.write(json.dumps(answer, separators=(",", ":"), ensure_ascii=True) + "\n")
            stream.flush()
    except KeyboardInterrupt:
        pass
    finally:
        session.close()
    return 0
