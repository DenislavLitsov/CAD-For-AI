"""Stable command line for a side-by-side installation of the CAD engine."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

MISSING = "The CAD engine is not set up: open the CAD_For_AI app."
BLOCKED = "Smart App Control is on. It blocks parts of the CAD engine, so the engine cannot start on this PC."
INVALID = "The CAD engine configuration is invalid. Open the CAD_For_AI app and repair the installation."
MAX_RECORD_BYTES = 64 * 1024
VIEWER_PROTOCOL = 1
REPAIR_MARKER = ".repair.json"


def compatible(record: dict) -> bool:
    """Earlier selection records predate the protocol field. Explicit mismatches always fail."""
    protocol = record.get("viewer_protocol", VIEWER_PROTOCOL)
    return type(protocol) is int and protocol == VIEWER_PROTOCOL


def file_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def engine_argv(prefix: Path) -> list[str]:
    """Resolve the installation from the launcher's own venv, independent of the client's environment."""
    record = prefix.parent.parent / "engine" / "current.json"
    if os.path.lexists(record.parent / REPAIR_MARKER):
        raise ValueError(INVALID)
    if record.is_symlink():
        raise ValueError(INVALID)
    with record.open("rb") as stream:
        raw = stream.read(MAX_RECORD_BYTES + 1)
    if len(raw) > MAX_RECORD_BYTES:
        raise ValueError(INVALID)
    config = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(config, dict) or type(config.get("cadforai")) is not int or config["cadforai"] != 1:
        raise ValueError(INVALID)
    if not compatible(config):
        raise ValueError(INVALID)
    argv = config.get("argv")
    if not isinstance(argv, list) or not argv or not all(isinstance(s, str) and "\0" not in s for s in argv):
        raise ValueError(INVALID)
    command = Path(argv[0])
    if not command.is_absolute() or command.suffix.lower() in (".bat", ".cmd"):
        raise ValueError(INVALID)
    if not command.is_file():
        raise FileNotFoundError(MISSING)
    if "sha256" in config:
        version = config.get("version")
        if not isinstance(version, str) or not version or Path(version).name != version or version == "..":
            raise ValueError(INVALID)
        expected = record.parent / version / "venv" / ("Scripts/cadforai.exe" if os.name == "nt" else "bin/cadforai")
        if (
            len(argv) != 1
            or expected != command
            or command.resolve() != command
            or file_hash(command) != config["sha256"]
        ):
            raise ValueError(INVALID)
    # Console wrappers may strip ".exe" from sys.argv[0]. Compare the actual
    # entry point path, which also catches a link back to this launcher.
    own = prefix / ("Scripts/cadforai.exe" if os.name == "nt" else "bin/cadforai")
    if own.is_file() and command.samefile(own):
        raise ValueError(INVALID)
    return argv


def _run(argv: list[str]) -> int:
    if os.name == "nt":
        from .windows import run

        return run(argv)
    os.execv(argv[0], argv)


def main() -> int:
    """Forward arguments, stdin, stdout, stderr, environment, cwd and exit status unchanged."""
    try:
        return _run([*engine_argv(Path(sys.prefix)), *sys.argv[1:]])
    except FileNotFoundError:
        message = MISSING
    except (ValueError, RecursionError):
        message = INVALID
    except OSError as exc:
        # Windows ERROR_INVALID_IMAGE_HASH and application control policy blocking the executable.
        message = (
            BLOCKED
            if getattr(exc, "winerror", None) in (577, 4551)
            else ("The CAD engine could not start. Check the installation and application permissions.")
        )
    print(message, file=sys.stderr)
    if sys.argv[1:3] == ["serve", "mcp"]:
        from . import response

        if response.stdio(sys.argv[1:]):
            action = "setup" if message == MISSING else "repair" if message == INVALID else "permissions"
            response.report(message, action)
    return 3
