"""Acceptance tests of meta.doctor (section 8.16): the report describes this very process (Python version, CPU
affinity, kernel versions from the installed distributions, the workspace) and lists every registered tool adapter.
"""

from __future__ import annotations

import platform
import sys
from importlib.metadata import version
from pathlib import Path
from typing import Any

from cad_for_ai.core.tools import ToolAdapter, register_tool
from cad_for_ai.runner.cpu import allowed_cpus
from cad_for_ai.testing import call, envelope


@register_tool
class _DoctorProbe(ToolAdapter):
    """A tool adapter whose program is this Python interpreter (test adapter)."""

    name = "doctorprobe"

    def find(self, settings: Any) -> Path:
        return Path(sys.executable)

    def version(self, exe: Path) -> str:
        return "probe-1"


def test_doctor_reports_this_process(ws: Any) -> None:
    """python = platform.python_version(); cpus = the CPUs of this process's affinity; manifold3d's version is the
    installed distribution's; the workspace is the test workspace; every metric is listed."""
    data = call("meta.doctor").data
    assert data["python"] == platform.python_version()
    assert data["cpus"] == len(allowed_cpus())
    kernels = dict(data["kernels"]["rows"])
    assert kernels["manifold3d"] == version("manifold3d")
    assert data["workspace"] == Path(ws.root).as_posix()
    assert data["workspace_default"] is False
    assert data["workers"] >= 1
    extras = {row[0]: row[1] for row in data["extras"]["rows"]}
    assert set(extras) >= {"brep", "render", "yaml", "mcp", "affinity"}
    assert set(data) == {
        "python",
        "platform",
        "version",
        "kernels",
        "extras",
        "tools",
        "cpus",
        "workers",
        "workspace",
        "workspace_default",
        "plugins",
        "cache_mb",
    }


def test_doctor_lists_registered_tools() -> None:
    """A registered adapter appears as a row name, path, version, status with its program and probed version."""
    rows = {row[0]: row for row in call("meta.doctor").data["tools"]["rows"]}
    assert rows["doctorprobe"][1] == Path(sys.executable).as_posix()
    assert rows["doctorprobe"][2] == "probe-1"
    assert rows["doctorprobe"][3] == "ok"


def test_doctor_envelope_is_never_cached() -> None:
    """Machine facts change: two calls give two result ids (cacheable=False). The summary states what is installed
    (Python major.minor, extras present of all, tools ok of all, the others named) and the same for both calls."""
    a, b = envelope("meta.doctor"), envelope("meta.doctor")
    assert a["id"] != b["id"]
    assert a["summary"] == b["summary"]
    data = call("meta.doctor").data
    extras, tools = data["extras"]["rows"], data["tools"]["rows"]
    present = sum(1 for row in extras if row[1])
    ok = sum(1 for row in tools if row[3] == "ok")
    python = ".".join(platform.python_version().split(".")[:2])
    assert a["summary"].startswith(f"python {python}; extras {present}/{len(extras)}")
    assert f"tools {ok}/{len(tools)} ok" in a["summary"]
    assert all(f"{row[0]} {row[3]}" in a["summary"] for row in tools[:3] if row[3] != "ok")
