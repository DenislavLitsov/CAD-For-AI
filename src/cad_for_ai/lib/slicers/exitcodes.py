"""Slicer exit codes (section 8.12): decoded from the quirks data file, never guessed from stdout.

Windows reports a negative exit code as its unsigned 32-bit value (OrcaSlicer's -24 arrives as 4294967272), and a
crash as an NTSTATUS value (0xC0000005, an access violation, arrives as 3221225477). `decode` looks a code up in the
table of data/quirks/<slicer>-<version>.json under its signed form, and `failure` turns it, the slicer's own log
lines and what the output folder lacked into one CadError (E_TOOL_FAILED, or E_TOOL_NO_OUTPUT when the slicer
claims success but wrote nothing).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from cad_for_ai.core.errors import CadError

__all__ = ["ExitInfo", "decode", "failure", "log_reason", "signed", "unsigned"]

_NTSTATUS = {
    0xC0000005: "crashed with an access violation",
    0xC00000FD: "crashed with a stack overflow",
    0xC0000409: "crashed (stack buffer overrun)",
    0xC0000374: "crashed (heap corruption)",
    0xC000001D: "crashed (illegal instruction)",
    0xC0000135: "could not start: a DLL is missing",
    0xC0000142: "could not start: DLL initialisation failed",
}
# Lines of a slicer's own log that say why it stopped (OrcaSlicer: "Slic3r::CLI::run 2652: <reason>",
# "got error when validate: <reason>", "Version Check: <reason>"; PrusaSlicer: "error: <reason>").
_REASON_RES = (
    re.compile(r"Slic3r::CLI::run\s+\d+:\s*(?P<msg>.+)"),
    re.compile(r"got error when validate:\s*(?P<msg>.+)"),
    re.compile(r"Version Check:\s*(?P<msg>.+)"),
    re.compile(r"^\s*(?:error|Error|ERROR):\s*(?P<msg>.+)"),
)


@dataclass(frozen=True)
class ExitInfo:
    """One decoded exit code: the signed value, the CadError code, the slicer's meaning and the fix."""

    rc: int
    code: str
    msg: str
    fix: str
    ok: bool = False


def signed(rc: int) -> int:
    """The signed 32-bit form of an exit code (4294967272 -> -24); small and negative codes are unchanged."""
    value = int(rc)
    if 2**31 <= value < 2**32:
        return value - 2**32
    return value


def unsigned(rc: int) -> int:
    """The unsigned 32-bit form Windows reports (-24 -> 4294967272)."""
    value = int(rc)
    return value + 2**32 if value < 0 else value


def decode(rc: int, table: Mapping[str, Any] | None, *, slicer: str = "the slicer") -> ExitInfo:
    """Decode an exit code with the data file's "exit_codes" table (keys are signed codes as text; values
    {"code", "msg", "fix", "ok"} or a message). A code from 128 to 255 that is missing also tries its 8-bit signed
    form (POSIX truncates -24 to 232). Unknown crash codes (NTSTATUS 0xC...) and other unknown codes get a generic
    E_TOOL_FAILED entry."""
    s = signed(rc)
    entries = table or {}
    entry = entries.get(str(s), entries.get(str(unsigned(rc))))
    if entry is None and 128 <= s <= 255:  # POSIX keeps 8 bits: -24 arrives as 232
        truncated = entries.get(str(s - 256))
        if truncated is not None:
            entry, s = truncated, s - 256
    if isinstance(entry, str):
        entry = {"msg": entry}
    if isinstance(entry, Mapping):
        return ExitInfo(
            rc=s,
            code=str(entry.get("code") or ("E_TOOL_FAILED" if s else "")),
            msg=str(entry.get("msg") or ""),
            fix=str(entry.get("fix") or f"read the {slicer} log named in log"),
            ok=bool(entry.get("ok", s == 0)),
        )
    if s == 0:
        return ExitInfo(rc=0, code="", msg="success", fix="", ok=True)
    status = unsigned(rc)
    if status in _NTSTATUS or 0xC0000000 <= status <= 0xCFFFFFFF:
        what = _NTSTATUS.get(status, f"crashed (NTSTATUS 0x{status:08X})")
        return ExitInfo(
            rc=s,
            code="E_TOOL_FAILED",
            msg=what,
            fix=f"read the {slicer} log named in log; a crash on a valid project is a slicer bug: report it with the "
            "project 3MF",
        )
    return ExitInfo(rc=s, code="E_TOOL_FAILED", msg=f"exit code {s}", fix=f"read the {slicer} log named in log")


def log_reason(text: str, limit: int = 200) -> str:
    """The slicer's own reason for stopping, from its log text (the last matching line), else ""."""
    found = ""
    for line in text.splitlines():
        for regex in _REASON_RES:
            match = regex.search(line)
            if match:
                found = " ".join(match.group("msg").split())
                break
    return found[:limit]


def failure(info: ExitInfo, *, slicer: str, lacking: str, reason: str = "", log: str | None = None) -> CadError:
    """The CadError of a failed slice: the decoded meaning, the slicer's own reason and what the output folder
    lacked; E_TOOL_NO_OUTPUT when the exit code says success but no G-code was written."""
    parts = [f"{slicer} exited with code {info.rc}"]
    if info.msg and info.msg != "success":
        parts.append(info.msg)
    if reason and reason not in parts[-1]:
        parts.append(reason)
    if lacking:
        parts.append(lacking)
    code = info.code or "E_TOOL_FAILED"
    if info.ok:
        code = "E_TOOL_NO_OUTPUT"
    return CadError(code, ": ".join(parts), info.fix or f"read the {slicer} log named in log", log=log)
