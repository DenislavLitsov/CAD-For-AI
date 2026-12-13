"""Regression R-core-0005 and the on-disk ids of section 4.11: results, runs, jobs, logs and out files are stored and
reloaded through paths.fs_id ("r:91ab03c4" -> "r-91ab03c4"), so no ":" ever reaches a path (on Windows
"r:91ab03c4.json" names drive R:, and a raw open of a name with ":" creates an NTFS alternate data stream). Every
stored path is POSIX and relative to the root. The case file runs against the core's fake op x.coretest.echo
(cad_for_ai.testing.fake_ops) with the expression language of section 4.14."""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai import call
from cad_for_ai.core import execute as execute_mod
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.execute import execute
from cad_for_ai.core.expr import compile_expr, evaluate, explain
from cad_for_ai.core.log import write_log
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.paths import fs_id
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import PosLength
from cad_for_ai.core.workspace import Workspace, atomic_write, read_json
from cad_for_ai.testing import fake_ops, fixture_model

CASE_FILE = Path(__file__).resolve().parents[2] / "regression" / "cases" / "R-core-0005.json"
CASE_KEYS = {"id", "title", "op", "with", "assert", "near_policy", "source"}


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def _cases() -> list[dict[str, Any]]:
    data = json.loads(CASE_FILE.read_text(encoding="utf-8"))
    assert data["cadforai"] == 1
    return list(data["cases"])


def _relpaths(ws: Workspace) -> list[str]:
    return [p.relative_to(ws.root).as_posix() for p in ws.root.rglob("*")]


def _no_colon(ws: Workspace) -> None:
    paths = _relpaths(ws)
    assert paths
    assert [p for p in paths if ":" in p] == []


def test_case_file_has_the_regression_format() -> None:
    cases = _cases()
    assert cases
    for case in cases:
        assert set(case) == CASE_KEYS
        assert case["id"].startswith("R-core-0005")
        assert case["near_policy"] in ("warn", "fail")
        for text in case["assert"]:
            compile_expr(text)


@pytest.mark.parametrize("case", _cases(), ids=lambda c: c["id"])
def test_case_runs_and_its_result_reloads_through_fs_id(case: dict[str, Any], ws: Workspace) -> None:
    with fake_ops() as names:
        assert case["op"] in names
        env = execute(case["op"], case["with"])
        again = execute(case["op"], case["with"])
    rendered = env.to_dict()
    failed = [explain(compile_expr(t), rendered) for t in case["assert"] if not evaluate(compile_expr(t), rendered)]
    assert failed == [], rendered
    assert again.id == env.id and again.meta.get("cached") is True  # the second run reloads the stored result
    path = ws.state / "results" / f"r-{env.id[2:]}.json"
    assert path.is_file()
    assert ws.result(env.id)["data"]["label"] == "r:91ab03c4"
    _no_colon(ws)


def test_results_runs_jobs_logs_and_out_files_round_trip(reg: Registry, ws: Workspace) -> None:
    @op("x.fsid.report", version="1.0.0", returns={"n": Metric("count", "files")}, produces="mesh")
    def report(ctx: Ctx, size_mm: PosLength = 10.0) -> Result:
        """Write an artifact and an out file, produce a model.

        Args:
            size_mm: cube size.
        """
        rel = ctx.artifact("summary", {"rid": ctx.rid, "size_mm": size_mm})
        out = ctx.out_path("plate", "gcode")
        out.write_text("G1 X0\n", encoding="utf-8")
        cube, _ = fixture_model("cube", size_mm=int(size_mm))
        return Result(data={"n": 2}, models={"out": cube}, files={"summary": rel, "gcode": ctx.workspace.rel(out)})

    env = call("x.fsid.report")
    assert env.ok, env.error
    hexid = env.id[2:]
    assert env.files == {
        "summary": f".cadforai/out/r-{hexid}-summary.json",
        "gcode": f".cadforai/out/r-{hexid}-plate.gcode",
    }
    assert json.loads((ws.root / env.files["summary"]).read_text(encoding="utf-8"))["rid"] == env.id
    # results reload from disk (not only from this process's memory)
    execute_mod._RESULTS.clear()
    assert ws.result(env.id)["files"] == env.files
    assert '"changed":{"unchanged":true}' in str(call("x.fsid.report", since=env.id))
    # runs
    run = {"name": "bracket", "steps": {"plate": {"id": env.id}}, "verdict": "pass"}
    stored = ws.store_run("r:0a1b2c3d", run)
    assert ws.rel(stored) == ".cadforai/runs/r-0a1b2c3d/run.json"
    assert ws.load_run("r:0a1b2c3d") == run
    assert ws.last_run("bracket") == "r:0a1b2c3d"
    # jobs
    job = ws.job_dir("j:00ff00ff")
    atomic_write(job / "status.json", json.dumps({"id": "j:00ff00ff", "state": "running"}).encode("ascii"))
    assert ws.rel(job) == ".cadforai/jobs/j-00ff00ff"
    assert read_json(job / "status.json")["state"] == "running"
    assert ws.info()["jobs_running"] == 1
    # logs
    log = write_log(env.id, "Traceback (most recent call last):\n  boom", workspace=ws)
    assert log == f".cadforai/logs/r-{hexid}.txt"
    assert "boom" in (ws.root / log).read_text(encoding="utf-8")
    # scripts
    script = ws.store_script("def build():\n    return None\n")
    assert ws.rel(script).startswith(".cadforai/scripts/") and script.suffix == ".py"
    _no_colon(ws)
    names = json.loads((ws.state / "names.json").read_text(encoding="utf-8"))
    assert names["report1"][0]["result"] == env.id  # ids are stored as ids, paths never


def test_an_internal_error_writes_its_traceback_to_a_log_file(reg: Registry, ws: Workspace) -> None:
    @op("calc.fakeboom", version="1.0.0", returns={"x_mm": Metric("mm", "x")})
    def boom() -> dict:
        """Always fails with an unmapped exception.

        Args:
        """
        raise ZeroDivisionError("division by zero")

    env = call("calc.fakeboom")
    assert env.error.code == "E_INTERNAL"
    log = env.error.log
    assert log is not None and log.startswith(".cadforai/logs/r-") and log.endswith(".txt") and ":" not in log
    assert log == f".cadforai/logs/{fs_id(env.id)}.txt"  # 4.8: the traceback is in logs/<fs id of the id>.txt
    text = (ws.root / log).read_text(encoding="utf-8")
    assert "ZeroDivisionError" in text and "Traceback" in text
    assert "Traceback" not in str(env)  # never inlined


def test_stored_paths_are_posix_and_relative(reg: Registry, ws: Workspace) -> None:
    @op("x.fsid.art", version="1.0.0", returns={"n": Metric("count", "n")})
    def art(ctx: Ctx) -> Result:
        """Write one artifact.

        Args:
        """
        return Result(data={"n": 1}, files={"a": ctx.artifact("a", b"\x00\x01", "bin")})

    env = call("x.fsid.art")
    stored = ws.result(env.id)
    assert stored["files"]["a"] == f".cadforai/out/r-{env.id[2:]}-a.bin"
    assert "\\" not in json.dumps(stored) and os.sep not in stored["files"]["a"].replace("/", "")
