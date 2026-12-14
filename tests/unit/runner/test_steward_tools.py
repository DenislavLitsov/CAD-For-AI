"""Tool adapters (section 7.2), core issues fixed by the core steward: an output that only some runs write can be
left out of the determinism comparison (fix-slice/FS-1), doctor reads `cached_version` (impl-slice/CS-3) and
config-1 types `tools.<name>.args` (impl-slice/CS-2)."""

from __future__ import annotations

import json
import os
import sys
import textwrap
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.config import Settings, load_settings
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import forget_extension
from cad_for_ai.core.tools import ToolAdapter, ToolRun, describe_tools, register_tool, run_tool
from cad_for_ai.runner.cpu import allowed_cpus

TOOL = textwrap.dedent(
    """
    import sys
    from pathlib import Path
    counter = Path(sys.argv[1])
    n = int(counter.read_text()) + 1 if counter.exists() else 1
    counter.write_text(str(n))
    Path("result.txt").write_text("same result")
    if n == 1:
        Path("extra.log").write_text("only the first run logs")
    """
)


class _LogOnce(ToolAdapter):
    name = "stewardlog"
    script = ""

    def find(self, settings: Settings) -> Path | None:
        return Path(sys.executable)

    def argv(self, job: Mapping[str, Any], workdir: Path) -> list[str]:
        return [self.script, job["counter"]]

    def collect(self, run: ToolRun, job: Mapping[str, Any]) -> Mapping[str, Any]:
        return {"text": run.outputs["result.txt"].read_text(encoding="utf-8")}


@pytest.fixture
def ctx() -> Iterator[Ctx]:
    context = Ctx(op="x.tooltest.run", settings=Settings(), cpus=tuple(allowed_cpus()[:2]))
    yield context
    context.cleanup()


def test_an_output_normalized_to_none_is_left_out(tmp_path: Path, ctx: Ctx) -> None:
    """Run 1 writes extra.log, run 2 does not: with normalize -> None for .log names the runs agree (FS-1); without
    it, the log that one run wrote makes them differ."""
    script = tmp_path / "logonce.py"
    script.write_text(TOOL, encoding="utf-8")

    class Plain(_LogOnce):
        pass

    class Skipping(_LogOnce):
        def normalize(self, name: str, content: bytes) -> bytes | None:
            return None if name.endswith(".log") else content

    Plain.script = Skipping.script = str(script)
    _, plain = run_tool(Plain(), {"counter": str(tmp_path / "a.count")}, ctx=ctx, timeout_s=60, repeat=2)
    assert plain.deterministic is False
    _, skipping = run_tool(Skipping(), {"counter": str(tmp_path / "b.count")}, ctx=ctx, timeout_s=60, repeat=2)
    assert skipping.deterministic is True and set(skipping.digests) == {"result.txt"}


def test_doctor_reads_the_cached_version() -> None:
    """describe_tools (cadforai doctor, meta.doctor) asks cached_version, so a tool whose version needs a probe run
    is never started by doctor (CS-3)."""

    @register_tool
    class Probed(ToolAdapter):
        name = "stewardprobe"

        def find(self, settings: Settings) -> Path | None:
            return Path(sys.executable)

        def version(self, exe: Path) -> str:
            raise AssertionError("doctor must not run the probe")

        def cached_version(self, exe: Path) -> str:
            return "2.4.2"

    try:
        rows = {row["name"]: row for row in describe_tools(Settings())}
        assert rows["stewardprobe"]["version"] == "2.4.2"
    finally:
        forget_extension("tool", "stewardprobe")


def test_tool_args_must_be_a_list_of_strings(tmp_path: Path) -> None:
    """config-1 types tools.<name>.args (CS-2): a string is E_SCHEMA_INVALID when the file loads."""
    (tmp_path / "cadforai.json").write_text(json.dumps({"cadforai": 1, "tools": {"orca": {"args": "run"}}}), "utf-8")
    with pytest.raises(CadError) as info:
        load_settings(tmp_path)
    assert info.value.code == "E_SCHEMA_INVALID"
    (tmp_path / "cadforai.json").write_text(json.dumps({"cadforai": 1, "tools": {"orca": {"args": ["run"]}}}), "utf-8")
    assert load_settings(tmp_path).tools["orca"]["args"] == ["run"]


def test_a_regression_case_points_a_tool_at_a_stand_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """testing.case_context (impl-slice/CS-1): a case's "tools" become a config overlay for the call ("<python>" is
    this interpreter, an existing relative path becomes absolute) and its "env" is set for the call only."""
    from cad_for_ai.testing import case_context

    monkeypatch.chdir(tmp_path)
    (tmp_path / "stand_in.py").write_text("print('slicing')\n", encoding="utf-8")
    case = {
        "id": "R-x-0001",
        "op": "x.none.op",
        "tools": {"orca": {"exe": "<python>", "args": ["stand_in.py", "--fast"]}},
        "env": {"CADFORAI_STEWARD_CASE": "on"},
    }
    with case_context(case):
        tools = load_settings(tmp_path).tools
        assert tools["orca"]["exe"] == sys.executable
        assert tools["orca"]["args"] == [(tmp_path / "stand_in.py").resolve().as_posix(), "--fast"]
        assert os.environ["CADFORAI_STEWARD_CASE"] == "on"
    assert "args" not in load_settings(tmp_path).tools.get("orca", {})  # back to the package's tools layer
    assert "CADFORAI_STEWARD_CASE" not in os.environ
