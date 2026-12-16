"""Report missing and broken SDK installations without echoing paths or exceptions."""

from __future__ import annotations

import importlib.util
import re
from importlib.metadata import PackageNotFoundError, version


def installed() -> bool:
    """Check presence only. Loading the SDK belongs to the explicit local test or server."""
    try:
        return importlib.util.find_spec("mcp") is not None
    except (ImportError, OSError, ValueError):
        return False


def sdk_version() -> str | None:
    """Keep local version identifiers and untrusted package metadata out of diagnostics."""
    try:
        sdk = version("mcp")
    except (PackageNotFoundError, OSError, ValueError):
        return None
    return sdk if isinstance(sdk, str) and re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,5}){2}", sdk) else None


def problem() -> tuple[str, str, str]:
    if installed():
        return (
            "import_failed",
            "The MCP package is installed but its dependencies could not load.",
            "Repair this engine or update its MCP extra (mcp>=1.21.1,<3), then retry cadforai connect self-test.",
        )
    return (
        "missing",
        "This engine needs the optional MCP package.",
        "Install CAD_For_AI with the MCP extra or choose a complete offline package.",
    )
