"""Worker and job startup must not import files in the caller's project directory."""

from __future__ import annotations

import sys
import textwrap
from collections.abc import Callable
from pathlib import Path

from cad_for_ai.core.execute import CallOptions, execute, in_process
from cad_for_ai.core.paths import cache_dir
from cad_for_ai.core.registry import Registry
from cad_for_ai.core.result import Envelope
from cad_for_ai.plugins.loader import forget_file, load_file
from cad_for_ai.runner import jobs
from cad_for_ai.runner.pool import Pool, _child_launch
from cad_for_ai.serve.keyfile import owner_only


def test_private_startup_directory(runner_ws: Path) -> None:
    command, directory = _child_launch("cad_for_ai.runner.jobs")
    assert directory == str(cache_dir() / "run")
    assert owner_only(Path(directory))
    assert Path(directory) != runner_ws
    assert command[-2:] == ["-m", "cad_for_ai.runner.jobs"]
    assert ("-P" in command) == (sys.version_info >= (3, 11))


def test_child_imports_and_task_directory(
    reg: Registry, runner_ws: Path, tmp_path: Path, make_pool: Callable[..., Pool]
) -> None:
    marker = runner_ws / "unexpected-import.txt"
    (runner_ws / "cad_for_ai").mkdir()
    for name in ("json.py", "numpy.py", "cad_for_ai/__init__.py"):
        (runner_ws / name).write_text(
            f"from pathlib import Path\nPath({str(marker)!r}).write_text('unexpected import')\n", encoding="utf-8"
        )
    (runner_ws / "design.txt").write_text("37", encoding="ascii")
    plugin = tmp_path / "read_project.py"
    plugin.write_text(
        textwrap.dedent('''
        from pathlib import Path
        from cad_for_ai.plugin import Metric,op

        @op("x.launch.read",version="1.0.0",cost="heavy",cacheable=False,returns={"value":Metric("count","local value")})
        def read() -> dict:
            """Read the input in the caller's project."""
            return {"value":int(Path("design.txt").read_text(encoding="ascii"))}
        '''),
        encoding="utf-8",
    )
    try:
        assert load_file(plugin).status == "ok"
        with in_process():
            here = execute("x.launch.read", {})
        assert here.ok and here.data == {"value": 37}
        pool = make_pool(1)
        worker = pool.submit("x.launch.read", {}, CallOptions()).result(timeout=90)
        assert worker.ok and worker.data == here.data
        jid = jobs.start_job("x.launch.read", {}, CallOptions())
        job = jobs.wait(jid, 90)
        assert isinstance(job, Envelope) and job.ok and job.data == here.data
        assert not marker.exists()
    finally:
        forget_file(plugin)
