"""Environment report and the requirement vocabulary (section 2.2) shared by `requires=`, `ctx.require()`,
`cadforai doctor` and meta.doctor.

Static requirements are checked before running (importlib.util.find_spec or ToolAdapter lookup, no import); a missing
one gives E_DEP_MISSING or E_TOOL_MISSING with the install command and, where one exists, a retry patch.
"""

from __future__ import annotations

import contextlib
import importlib.util
import os
import platform
import sys
from collections.abc import Mapping
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from cad_for_ai.core.workspace import Workspace

__all__ = ["INSTALL", "REQUIREMENTS", "collect", "missing"]

# requirement name -> importable top-level modules; "tool:<name>" names a registered ToolAdapter instead.
REQUIREMENTS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "brep": ("OCP", "build123d"),
        "render": ("pyvista",),
        "yaml": ("yaml",),
        "mcp": ("mcp",),
        "affinity": ("psutil",),
        "usd": ("pxr",),
        "ifc": ("ifcopenshell",),
    }
)
# requirement name -> the fix of its E_DEP_MISSING.
INSTALL: Mapping[str, str] = MappingProxyType(
    {
        "brep": "B-rep needs build123d/OCP on Python 3.11-3.14: uv venv -p 3.12 && uv pip install cad-for-ai, or "
        'pip install "cad-for-ai[brep]"',
        "render": 'pip install "cad-for-ai[render]"',
        "yaml": 'pip install "cad-for-ai[yaml]"',
        "mcp": 'pip install "cad-for-ai[mcp]"',
        "affinity": 'pip install "cad-for-ai[affinity]"',
        "usd": 'pip install "cad-for-ai[usd]"',
        "ifc": 'pip install "cad-for-ai[ifc]"',
    }
)
# extras of `cadforai doctor` -> the distributions they need (versions come from metadata, nothing is imported).
_DISTS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "brep": ("build123d", "cadquery-ocp-novtk"),
        "render": ("pyvista",),
        "yaml": ("pyyaml",),
        "mcp": ("mcp",),
        "affinity": ("psutil",),
        "usd": ("usd-core",),
        "ifc": ("ifcopenshell",),
    }
)


def _find_spec(module: str) -> Any:
    try:
        return importlib.util.find_spec(module)
    except (ImportError, ValueError):
        return None


def missing(name: str) -> str | None:
    """None when requirement `name` (REQUIREMENTS key or "tool:<name>") is available, else the reason, without
    importing anything (importlib.util.find_spec / ToolAdapter lookup)."""
    if name.startswith("tool:"):
        tool = name[5:]
        from cad_for_ai.core.registry import active

        adapter = active().extension("tool", tool)
        if adapter is None:
            return f"no tool adapter named '{tool}' is registered"
        try:
            from cad_for_ai.core.config import load_settings

            exe = adapter().find(load_settings())
        except NotImplementedError:
            return None  # an adapter without a lookup: its op checks again through ctx.tool()
        except Exception as exc:  # noqa: BLE001 - a broken adapter reports why instead of crashing the call
            return f"tool '{tool}' lookup failed: {exc}"
        return None if exe is not None else f"the program of tool '{tool}' was not found"
    modules = REQUIREMENTS.get(name)
    if modules is None:
        return f"unknown requirement '{name}'"
    for module in modules:
        if _find_spec(module) is None:
            return f"module '{module}' is not installed"
    return None


def _dist_version(dist: str) -> str | None:
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version(dist)
    except PackageNotFoundError:
        return None


def _tools(settings: Any) -> list[list[Any]]:
    """[name, path, version, status] of every registered tool (core.tools.describe_tools when it works)."""
    try:
        from cad_for_ai.core.tools import describe_tools

        described = describe_tools(settings)
    except Exception:  # noqa: BLE001 - incl. NotImplementedError: the lookup below reports what it can
        described = None
    if described is not None:
        return [
            [
                row.get("name"),
                row.get("path"),
                row.get("version"),
                "ok" if row.get("found") else ("error: " + str(row["error"])) if row.get("error") else "missing",
            ]
            for row in described
        ]
    from cad_for_ai.core.registry import active

    rows: list[list[Any]] = []
    reg = active()
    for name in reg.extension_keys("tool"):
        adapter = reg.extension("tool", name)
        path = version = None
        status = "missing"
        if adapter is not None:
            try:
                exe = adapter().find(settings)
                if exe is not None:
                    path = os.fspath(exe).replace("\\", "/")
                    status = "ok"
                    with contextlib.suppress(Exception):
                        version = adapter().version(exe)
            except NotImplementedError:
                status = "no lookup"
            except Exception as exc:  # noqa: BLE001 - doctor reports a broken adapter, it never crashes
                status = f"error: {type(exc).__name__}"
        rows.append([name, path, version, status])
    return rows


def collect(workspace: Workspace | None = None) -> dict[str, Any]:
    """The environment report of `cadforai doctor` and meta.doctor: python, platform, version, kernels, extras,
    tools (name, path, version from the ToolAdapter registry), cpus, workers, workspace, plugins, cache_mb."""
    from cad_for_ai.core.cache import kernel_versions
    from cad_for_ai.core.config import load_settings
    from cad_for_ai.core.registry import _package_version, active
    from cad_for_ai.core.workspace import Workspace

    ws = workspace if workspace is not None else Workspace.find()
    settings = load_settings(ws.root)
    kernels = kernel_versions()
    extras = []
    for name in REQUIREMENTS:
        reason = missing(name)
        versions = [v for v in (_dist_version(d) for d in _DISTS.get(name, ())) if v]
        note = None if reason is None else f"{reason}; {INSTALL.get(name, '')}".rstrip("; ")
        extras.append([name, reason is None, versions[0] if versions else None, note])
    try:
        from cad_for_ai.runner.cpu import allowed_cpus

        cpus: list[int] = list(allowed_cpus())
    except (NotImplementedError, ImportError, OSError, ValueError, AttributeError):
        cpus = list(range(os.cpu_count() or 1))
    try:
        from cad_for_ai.runner.cpu import plan_workers

        plan = plan_workers(cpus, settings.workers, settings.cpus_per_worker)
        workers: Any = len(plan)
    except (NotImplementedError, ImportError, ValueError, AttributeError):
        workers = settings.workers
    reg = active()
    with contextlib.suppress(Exception):  # doctor reports what it can, also with a broken manifest
        reg.manifest()
    plugins = [
        [r.get("name"), r.get("origin"), r.get("status"), len(r.get("ops") or ()), r.get("error")]
        for r in reg.plugin_records
    ]
    info = ws.info()
    return {
        "python": platform.python_version(),
        "platform": f"{sys.platform} {platform.machine()}".strip(),
        "version": _package_version(),
        "kernels": {"cols": ["name", "version"], "rows": [[k, v] for k, v in kernels.items()]},
        "extras": {"cols": ["name", "available", "version", "note"], "rows": extras},
        "tools": {"cols": ["name", "path", "version", "status"], "rows": _tools(settings)},
        "cpus": len(cpus),
        "workers": workers,
        "workspace": info["root"],
        "workspace_default": info["default"],
        "plugins": {"cols": ["name", "origin", "status", "ops", "error"], "rows": plugins},
        "broken": dict(reg.broken),
        "cache_mb": info["cache_mb"],
    }
