"""CAD_For_AI: a headless CAD toolkit whose users are AI agents (section 4.1).

Every capability is an op that returns one compact JSON envelope of numbers:

    import cad_for_ai as cad
    env = cad.call("measure.mass", model="fixture:cube", material="material:pla")
    env = cad.ops.measure.mass(model="fixture:cube", material="material:pla")

Importing this package costs < 0.3 s: every public name is resolved lazily by the module __getattr__, and only the
standard library is imported up front. `ops` is bound at import time (after the op package `cad_for_ai.ops`, whose
module stays reachable through importlib), so the attribute is always the OpsProxy.
"""

from __future__ import annotations

import importlib as _importlib
from typing import TYPE_CHECKING, Any

_importlib.import_module("cad_for_ai.ops")  # the op package first: importing it binds the name `ops` below once

# The OpsProxy of section 4.1 (api.py imports only the standard library at module level).
from cad_for_ai.api import ops

if TYPE_CHECKING:
    from cad_for_ai.api import OpsProxy, Session, call, load, save, session, show
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.core.result import Envelope, Result
    from cad_for_ai.kernel.model import Model

API_VERSION = "1"

_LAZY: dict[str, str] = {
    "call": "cad_for_ai.api",
    "session": "cad_for_ai.api",
    "load": "cad_for_ai.api",
    "save": "cad_for_ai.api",
    "show": "cad_for_ai.api",
    "Session": "cad_for_ai.api",
    "OpsProxy": "cad_for_ai.api",
    "Envelope": "cad_for_ai.core.result",
    "Result": "cad_for_ai.core.result",
    "CadError": "cad_for_ai.core.errors",
    "Model": "cad_for_ai.kernel.model",
}

__all__ = [
    "API_VERSION",
    "CadError",
    "Envelope",
    "Model",
    "OpsProxy",
    "Result",
    "Session",
    "__version__",
    "call",
    "load",
    "ops",
    "save",
    "session",
    "show",
]


def __getattr__(name: str) -> Any:
    if name == "__version__":
        value: Any = _read_version()
    elif name in _LAZY:
        value = getattr(_importlib.import_module(_LAZY[name]), name)
    else:
        raise AttributeError(f"module 'cad_for_ai' has no attribute {name!r}")
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))


def _read_version() -> str:
    """__version__ from _version.py (written by hatch-vcs at build time), else the installed metadata, else 0.0.0."""
    try:
        from cad_for_ai._version import __version__ as version

        return str(version)
    except ImportError:
        pass
    from importlib.metadata import PackageNotFoundError
    from importlib.metadata import version as dist_version

    try:
        return dist_version("cad-for-ai")
    except PackageNotFoundError:
        return "0.0.0"
