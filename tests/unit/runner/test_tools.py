"""The ToolAdapter contract (section 7.2, D22; acceptance 8.1 Tools and Dependencies): a fake adapter (a Python
script) runs with an argument list in an isolated workdir, its timeout kills the process tree, an exit code decodes
from its data file, repeat=2 reports determinism; lookup, version probe, registration and ctx.require("tool:...").
"""

from __future__ import annotations

import json
import os
import platform
import sys
import textwrap
import time
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.core.config import Settings
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.extensions import forget_extension
from cad_for_ai.core.tools import ToolAdapter, ToolRun, describe_tools, register_tool, registered_tools, run_tool
from cad_for_ai.runner.cpu import allowed_cpus, pid_alive

MAC = sys.platform == "darwin"

TOOL = textwrap.dedent(
    """
    import json, os, subprocess, sys, time
    mode = sys.argv[1]
    text = open("input.txt", encoding="utf-8").read()
    if mode == "ok":
        json.dump({"argv": sys.argv[1:], "cwd": os.getcwd()}, open("argv.json", "w"))
        open("result.txt", "w", encoding="utf-8").write(text.upper())
    elif mode == "pure":
        open("result.txt", "w", encoding="utf-8").write(text.upper())
    elif mode == "exit3":
        sys.exit(3)
    elif mode == "stamp":
        open("result.txt", "w", encoding="utf-8").write(text + "\\n; generated at " + str(time.time_ns()) + "\\n")
    elif mode == "env":
        from cad_for_ai.runner.cpu import allowed_cpus
        out = {"omp": os.environ.get("OMP_NUM_THREADS"), "cpus": allowed_cpus(),
               "private": [k for k in os.environ if k.startswith("CADFORAI_WORKER") or k.startswith("CADFORAI_LEASE")]}
        open("result.txt", "w", encoding="utf-8").write(json.dumps(out))
    elif mode == "tree":
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        open("child.pid", "w").write(str(child.pid))
        time.sleep(60)
    """
)


@pytest.fixture
def tool_files(tmp_path: Path) -> tuple[Path, Path]:
    script = tmp_path / "faketool.py"
    script.write_text(TOOL, encoding="utf-8")
    data = tmp_path / "faketool.json"
    data.write_text(
        json.dumps(
            {
                "tool": "faketool",
                "exit_codes": {
                    "0": {"ok": True},
                    "3": {"code": "E_TOOL_FAILED", "msg": "input file not found", "fix": "check the input file"},
                    "-24": "the file version is not supported",
                },
            }
        ),
        encoding="utf-8",
    )
    return script, data


@pytest.fixture
def adapter(tool_files: tuple[Path, Path]) -> ToolAdapter:
    script, data = tool_files

    class FakeTool(ToolAdapter):
        name = "faketool"
        data_file = str(data)

        def find(self, settings: Settings) -> Path | None:
            return Path(sys.executable)

        def argv(self, job: Mapping[str, Any], workdir: Path) -> list[str]:
            (workdir / "input.txt").write_text(job["text"], encoding="utf-8")
            return [str(script), job["mode"]]

        def collect(self, run: ToolRun, job: Mapping[str, Any]) -> Mapping[str, Any]:
            if "result.txt" not in run.outputs:
                self.fail(run, "it wrote no result.txt", code="E_TOOL_NO_OUTPUT")
            return {"text": run.outputs["result.txt"].read_text(encoding="utf-8")}

    return FakeTool()


@pytest.fixture
def ctx() -> Iterator[Ctx]:
    context = Ctx(op="x.tooltest.run", settings=Settings(), cpus=tuple(allowed_cpus()[:2]))
    yield context
    context.cleanup()


def test_runs_with_an_argument_list_in_an_isolated_workdir(adapter: ToolAdapter, ctx: Ctx) -> None:
    out, run = run_tool(adapter, {"text": "abc", "mode": "ok"}, ctx=ctx, timeout_s=60)
    assert out == {"text": "ABC"}
    assert run.returncode == 0 and run.seconds > 0
    record = json.loads(run.outputs["argv.json"].read_text(encoding="utf-8"))
    assert record["argv"] == ["ok"]  # an argument list: no shell ever parsed it
    assert Path(record["cwd"]).resolve() == run.workdir.resolve()
    assert sorted(run.outputs) == ["argv.json", "result.txt"]  # the input written by argv() is not an output
    assert run.log.is_file()
    assert run.deterministic is None and dict(run.digests) == {}
    workdir = run.workdir
    ctx.cleanup()
    assert not workdir.exists()  # the workdir was the call's tmpdir


def test_the_child_inherits_the_call_cpus_and_no_private_variables(adapter: ToolAdapter, ctx: Ctx) -> None:
    out, _ = run_tool(adapter, {"text": "", "mode": "env"}, ctx=ctx, timeout_s=60)
    report = json.loads(out["text"])
    assert report["omp"] == str(len(ctx.cpus))
    assert report["private"] == []
    if not MAC and len(allowed_cpus()) > 2:
        assert report["cpus"] == list(ctx.cpus)


def test_a_timeout_kills_the_process_tree(adapter: ToolAdapter, ctx: Ctx) -> None:
    t0 = time.monotonic()
    with pytest.raises(CadError) as info:
        run_tool(adapter, {"text": "", "mode": "tree"}, ctx=ctx, timeout_s=1)
    assert info.value.code == "E_TIMEOUT"
    assert time.monotonic() - t0 < 3
    child = int(next(ctx._tmpdirs[0].glob("run1/child.pid")).read_text(encoding="utf-8"))
    deadline = time.monotonic() + 3
    while pid_alive(child) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not pid_alive(child)


def test_an_exit_code_decodes_from_the_data_file(adapter: ToolAdapter, ctx: Ctx) -> None:
    with pytest.raises(CadError) as info:
        run_tool(adapter, {"text": "", "mode": "exit3"}, ctx=ctx, timeout_s=60)
    err = info.value
    assert err.code == "E_TOOL_FAILED"
    assert "exited with code 3" in err.msg and "input file not found" in err.msg and "no result.txt" in err.msg
    assert err.fix == "check the input file"
    assert err.log and err.log.endswith(".log")
    assert ctx.deps.get("tool_data:faketool")  # the data file is a cache dependency
    assert adapter.decode_exit(4294967272) == {"msg": "the file version is not supported", "exit": 4294967272}
    assert adapter.decode_exit(-24) == {"msg": "the file version is not supported", "exit": -24}
    assert adapter.decode_exit(5) is None


def test_repeat_two_reports_determinism(adapter: ToolAdapter, ctx: Ctx) -> None:
    _, run = run_tool(adapter, {"text": "same", "mode": "pure"}, ctx=ctx, timeout_s=60, repeat=2)
    assert run.deterministic is True
    assert set(run.digests) == {"result.txt"}
    assert not [w for w in ctx.warnings if w["code"] == "W_NONDETERMINISTIC"]
    _, stamped = run_tool(adapter, {"text": "same", "mode": "stamp"}, ctx=ctx, timeout_s=60, repeat=2)
    assert stamped.deterministic is False
    warn = [w for w in ctx.warnings if w["code"] == "W_NONDETERMINISTIC"]
    assert warn and warn[0]["outputs"] == ["result.txt"]

    class Normalized(type(adapter)):  # type: ignore[misc]
        def normalize(self, name: str, content: bytes) -> bytes:
            lines = content.splitlines(keepends=True)
            return b"".join(line for line in lines if not line.startswith(b"; generated at"))

    _, normalized = run_tool(Normalized(), {"text": "same", "mode": "stamp"}, ctx=ctx, timeout_s=60, repeat=2)
    assert normalized.deterministic is True


def test_lookup_by_config_path_and_install_dir_and_the_version_probe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Probe(ToolAdapter):
        name = "probe"
        executables = ("cadforai-probe-tool",)
        install_paths = ("$CADFORAI_TEST_TOOLDIR/cadforai-probe-install",)

    probe = Probe()
    configured = Settings(tools={"probe": {"exe": sys.executable}})
    assert probe.find(configured) == Path(sys.executable)
    assert probe.find(Settings(tools={"probe": {"exe": str(tmp_path / "missing.exe")}})) is None
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.delenv("CADFORAI_TEST_TOOLDIR", raising=False)
    assert probe.find(Settings()) is None
    bindir = tmp_path / "bin"
    bindir.mkdir()
    name = "cadforai-probe-tool" + (".exe" if sys.platform == "win32" else "")
    (bindir / name).write_bytes(b"")
    (bindir / name).chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir))
    assert probe.find(Settings()) == bindir / name
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    (bindir / "cadforai-probe-install").write_bytes(b"")
    monkeypatch.setenv("CADFORAI_TEST_TOOLDIR", str(bindir))
    found = probe.find(Settings())
    assert found is not None and found.name == "cadforai-probe-install"
    assert probe.version(Path(sys.executable)) == platform.python_version()


def test_registration_and_requirements(adapter: ToolAdapter) -> None:
    class MissingTool(ToolAdapter):
        name = "cadforai_missing_tool"
        executables = ("cadforai-no-such-program",)

    try:
        assert register_tool(MissingTool) is MissingTool
        assert register_tool(MissingTool) is MissingTool  # the same module may register again
        assert registered_tools()["cadforai_missing_tool"] is MissingTool
        row = next(r for r in describe_tools() if r["name"] == "cadforai_missing_tool")
        assert row == {"name": "cadforai_missing_tool", "found": False, "path": None, "version": None}
        ctx = Ctx(op="x.tooltest.req")
        for name in ("tool:none", "tool:cadforai_missing_tool"):
            with pytest.raises(CadError) as info:
                ctx.require(name)
            assert info.value.code == "E_TOOL_MISSING"
            assert "tools." in (info.value.fix or "")
        with pytest.raises(CadError) as info:
            ctx.tool("cadforai_missing_tool")
        assert info.value.code == "E_TOOL_MISSING"
        with pytest.raises(CadError) as info:
            run_tool(MissingTool(), {}, ctx=ctx, timeout_s=5)
        assert info.value.code == "E_TOOL_MISSING"
    finally:
        forget_extension("tool", "cadforai_missing_tool")
    with pytest.raises(TypeError):
        register_tool(dict)  # type: ignore[arg-type]

    class BadName(ToolAdapter):
        name = "Bad-Name"

    with pytest.raises(ValueError):
        register_tool(BadName)
    assert os.environ.get("CADFORAI_WORKER_AUTHKEY") is None


def test_logs_of_failed_runs_stay_in_the_workspace(adapter: ToolAdapter, tmp_path: Path) -> None:
    """Through the execution path (a call with a workspace): every run's output is copied to
    .cadforai/logs/<fs id of the call's result id>.txt, and errors name it workspace-relative. A timed-out run (its
    tree killed) keeps its log too, although the call's tmpdir with the run's own log is deleted afterwards."""
    from cad_for_ai.core.execute import execute
    from cad_for_ai.core.op import Metric, op
    from cad_for_ai.core.registry import Registry, use_registry
    from cad_for_ai.core.workspace import Workspace

    ws = Workspace.find()  # tests/conftest.py gives every test its own CADFORAI_WORKSPACE
    with use_registry(Registry(packages=(), plugins=False, cache_dir=tmp_path / "manifests")):

        @op("x.tooltest.run", version="1.0.0", returns={"n": Metric("count", "runs")}, cacheable=False)
        def run(ctx: Ctx, mode: str = "exit3", limit: float = 60.0) -> dict:
            """Run the fake tool.

            Args:
                mode: what the tool does.
                limit: its timeout in seconds.
            """
            run_tool(adapter, {"text": "abc", "mode": mode}, ctx=ctx, timeout_s=limit)
            return {"n": 1}

        ok = execute("x.tooltest.run", {"mode": "ok"})
        failed = execute("x.tooltest.run", {"mode": "exit3"})
        timed_out = execute("x.tooltest.run", {"mode": "tree", "limit": 1.0})
    assert ok.ok, ok.error
    kept = ws.state / "logs" / f"r-{ok.id[2:]}.txt"  # named after the call's result id
    assert "== tool faketool run 1 exit 0" in kept.read_text(encoding="utf-8")
    assert failed.error is not None and failed.error.code == "E_TOOL_FAILED"
    assert timed_out.error is not None and timed_out.error.code == "E_TIMEOUT"
    for err, head in ((failed.error, "exit 3"), (timed_out.error, "killed")):
        assert err.log is not None and err.log.startswith(".cadforai/logs/r-") and not os.path.isabs(err.log)
        text = (ws.root / err.log).read_text(encoding="utf-8")
        assert f"== tool faketool run 1 {head}" in text
