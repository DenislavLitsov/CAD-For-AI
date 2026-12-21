"""The requirement vocabulary and environment report (section 2.2, core.doctor) and stderr logging (core.log):
missing() checks modules with importlib.util.find_spec and tools through their registered ToolAdapter without
importing anything; collect() reports python, platform, version, kernels, extras, tools, cpus, workers, workspace,
plugins and cache size; logs go to stderr, never stdout."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core import doctor
from cad_for_ai.core.config import Settings
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import forget_extension, record_extension
from cad_for_ai.core.log import configure, get_logger
from cad_for_ai.core.tools import ToolAdapter
from cad_for_ai.core.workspace import Workspace


class _FoundTool(ToolAdapter):
    name = "fakefound"

    def find(self, settings: Settings) -> Path | None:
        return Path(sys.executable)

    def version(self, exe: Path) -> str:
        return "9.9"


class _LostTool(ToolAdapter):
    name = "fakelost"

    def find(self, settings: Settings) -> Path | None:
        return None


@pytest.fixture
def tools() -> Any:
    record_extension("tool", "fakefound", _FoundTool, module=__name__)
    record_extension("tool", "fakelost", _LostTool, module=__name__)
    yield
    forget_extension("tool", "fakefound")
    forget_extension("tool", "fakelost")


def test_missing_without_imports(tools: Any) -> None:
    before = set(sys.modules)
    assert doctor.missing("yaml") is None  # pyyaml is installed in the dev environment
    assert doctor.missing("nonsense") == "unknown requirement 'nonsense'"
    assert doctor.missing("tool:none") == "no tool adapter named 'none' is registered"
    assert doctor.missing("tool:fakefound") is None
    assert doctor.missing("tool:fakelost") == "the program of tool 'fakelost' was not found"
    assert "yaml" in before or "yaml" not in sys.modules  # find_spec, never import
    assert set(doctor.REQUIREMENTS) == {"brep", "render", "yaml", "mcp", "affinity", "usd", "ifc"}


def test_collect(ws: Workspace, tools: Any) -> None:
    report = doctor.collect(ws)
    assert {
        "python",
        "platform",
        "version",
        "kernels",
        "extras",
        "tools",
        "cpus",
        "workers",
        "workspace",
        "plugins",
        "cache_mb",
    } <= set(report)
    assert report["workspace"] == ws.root.as_posix() and report["cpus"] >= 1
    kernels = dict(report["kernels"]["rows"])
    assert kernels["manifold3d"]
    tools_rows = {row[0]: row for row in report["tools"]["rows"]}
    assert tools_rows["fakefound"][2] == "9.9" and tools_rows["fakefound"][3] == "ok"
    assert tools_rows["fakelost"][3] == "missing"
    extras = {row[0]: row for row in report["extras"]["rows"]}
    assert set(extras) == set(doctor.REQUIREMENTS)


def test_a_missing_tool_requirement_is_e_tool_missing(tools: Any) -> None:
    from cad_for_ai.core.ctx import Ctx

    ctx = Ctx(op="slice.fake")
    ctx.require("tool:fakefound")
    with pytest.raises(CadError) as info:
        ctx.require("tool:fakelost")
    assert info.value.code == "E_TOOL_MISSING" and "fakelost" in info.value.msg
    assert isinstance(ctx.tool("fakefound"), _FoundTool)


def test_logs_go_to_stderr(capsys: pytest.CaptureFixture[str]) -> None:
    configure(1)
    try:
        get_logger("core.test").info("hello from the logger")
        get_logger("cad_for_ai.core.test").warning("a warning")
    finally:
        configure(0)
    out = capsys.readouterr()
    assert out.out == ""
    assert "hello from the logger" in out.err and "WARNING cad_for_ai.core.test: a warning" in out.err
    get_logger("core.test").info("hidden at verbosity 0")
    assert "hidden" not in capsys.readouterr().err
