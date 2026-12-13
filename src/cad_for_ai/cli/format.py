"""CLI output (section 5.1): one compact JSON line (ensure_ascii) or the text format on the protected stdout,
forward-slash paths, and the exit code of an envelope.

Exit codes: 0 ok with verdict pass, warn or none; 1 verdict fail or incomplete (or a failed assertion); else the
exit registered for the error code: 2 usage, 3 model or reference, 4 missing dependency, tool or plugin, 5 external
tool failed, 6 timeout, cancel or size limit, 7 planned op, 10 internal (and unknown codes).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal

from cad_for_ai.core.types import Detail

if TYPE_CHECKING:
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.result import Envelope

__all__ = ["dumps_line", "error_envelope", "exit_code", "format_envelope", "write_line"]


def exit_code(env: Envelope) -> int:
    """0 ok with verdict pass, warn or none; 1 verdict fail or incomplete; else the exit code registered for
    env.error.code (2-7, 10; unknown codes 10)."""
    if env.ok:
        return 1 if env.verdict in ("fail", "incomplete") else 0
    from cad_for_ai.core.errors import exit_for

    code = env.error.code if env.error is not None else "E_INTERNAL"
    return exit_for(code)


def format_envelope(
    env: Envelope,
    *,
    fmt: Literal["json", "text"] = "json",
    detail: Detail = "normal",
    fields: Sequence[str] = (),
    budget_tokens: int | None = None,
) -> str:
    """The envelope as one compact JSON line or as the text format of section 4.7 (both rendered by core.render)."""
    from cad_for_ai.core.render import render, render_text

    full: Mapping[str, Any] = env.full or json.loads(env.to_json("full"))
    if fmt == "text":
        return render_text(full, detail=detail)
    since = (env.render_options or {}).get("since")
    return render(
        full,
        detail=detail,
        budget_tokens=budget_tokens,
        fields=tuple(fields),
        since=since if isinstance(since, Mapping) else None,
    )


def write_line(text: str) -> None:
    """Write one line to the protected stdout (core.stdio) and flush. Output is ASCII: other characters (a plugin's
    docstring in describe) are written as backslash escapes; JSON lines are ASCII already."""
    from cad_for_ai.core.stdio import protect_stdout

    out = protect_stdout()
    line = text if text.endswith("\n") else text + "\n"
    out.write(line.encode("ascii", "backslashreplace").decode("ascii"))
    out.flush()


def dumps_line(obj: Any) -> str:
    """Compact ASCII JSON of a non-envelope answer (show, doctor, config): sorted as given, paths as strings."""
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=True, default=_default)


def _default(value: Any) -> Any:
    from pathlib import PurePath

    if isinstance(value, PurePath):
        return value.as_posix()
    if isinstance(value, (set, frozenset, tuple)):
        return list(value)
    if isinstance(value, Mapping):
        return dict(value)
    return str(value)


def error_envelope(op: str, err: CadError, params: Mapping[str, Any] | None = None) -> Envelope:
    """An ok=false envelope for an error the CLI itself reports (usage, unknown command, unreadable --json)."""
    from cad_for_ai.core.errors import ErrorInfo
    from cad_for_ai.core.render import ENVELOPE_VERSION
    from cad_for_ai.core.result import Envelope

    text = f"{op}|{json.dumps(params or {}, sort_keys=True, default=str)}|{err.code}"
    rid = "r:" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
    full = {"ok": False, "op": op, "id": rid, "error": err.to_dict(), "meta": {"v": ENVELOPE_VERSION}}
    return Envelope(
        ok=False,
        op=op,
        id=rid,
        error=ErrorInfo.from_error(err),
        meta={"v": ENVELOPE_VERSION},
        full=full,
    )
