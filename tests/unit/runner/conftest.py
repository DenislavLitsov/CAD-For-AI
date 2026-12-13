"""Fixtures of the runner tests: an isolated per-user cache (CPU-slot lock files, manifests) and workspace for every
test, the test plugin x.rtest.* written once per session and loaded into a temporary registry, and pools of at most
two workers that are always shut down (their process trees killed)."""

from __future__ import annotations

import sys
import textwrap
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.plugins.loader import load_file
from cad_for_ai.runner.pool import Pool

PLUGIN_SOURCE = textwrap.dedent(
    '''
    """Test ops for the runner tests (pool, jobs): echo, sleeping, progress, introspection, exclusive and noisy."""

    from __future__ import annotations

    import os
    import subprocess
    import sys
    import time

    from cad_for_ai.plugin import CadError, Ctx, Metric, PosLength, Result, op


    @op("x.rtest.echo", version="1.0.0", returns={"value": Metric("count", "the value"), "pid": Metric("count", "pid")})
    def echo(value: int = 1) -> dict:
        """Echo a value and the process id.

        Args:
            value: any integer.
        """
        return {"value": value, "pid": os.getpid()}


    @op("x.rtest.sleep", version="1.0.0", returns={"slept_s": Metric("s", "seconds slept")}, cacheable=False)
    def sleep(seconds: float = 1.0) -> dict:
        """Sleep without ever checking for cancellation.

        Args:
            seconds: how long.
        """
        time.sleep(seconds)
        return {"slept_s": seconds}


    @op("x.rtest.steps", version="1.0.0", returns={"steps": Metric("count", "steps done")}, cacheable=False)
    def steps(ctx: Ctx, n: int = 4, dt: float = 0.05) -> dict:
        """Report progress n times (each report is a cancellation point).

        Args:
            n: steps.
            dt: seconds per step.
        """
        for i in range(n):
            time.sleep(dt)
            ctx.progress((i + 1) / n, f"step {i + 1}")
        return {"steps": n}


    INFO = {
        "pid": Metric("count", "worker pid"),
        "omp": Metric("count", "OMP_NUM_THREADS now"),
        "omp_start": Metric("count", "OMP_NUM_THREADS when the worker started"),
        "numpy_at_start": Metric("bool", "numpy had loaded when the worker started"),
        "cpus": Metric("count", "len(ctx.cpus)"),
        "affinity": Metric("count", "CPUs of the process affinity"),
        "start_s": Metric("s", "wall-clock start"),
        "end_s": Metric("s", "wall-clock end"),
    }


    def _info(ctx: Ctx, seconds: float) -> dict:
        from cad_for_ai.runner.cpu import allowed_cpus
        from cad_for_ai.runner.worker import startup_info

        start = time.time()
        time.sleep(seconds)
        info = startup_info()
        return {
            "pid": os.getpid(),
            "omp": int(os.environ.get("OMP_NUM_THREADS", "0")),
            "omp_start": int(info["env"].get("OMP_NUM_THREADS") or 0),
            "numpy_at_start": bool(info["numpy_loaded"]),
            "cpus": len(ctx.cpus),
            "affinity": len(allowed_cpus()),
            "start_s": start,
            "end_s": time.time(),
        }


    @op("x.rtest.info", version="1.0.0", returns=INFO, cacheable=False)
    def info(ctx: Ctx, seconds: float = 0.0) -> dict:
        """Report the worker's thread variables, CPUs and timing.

        Args:
            seconds: sleep this long first.
        """
        return _info(ctx, seconds)


    @op("x.rtest.wide", version="1.0.0", returns=INFO, threads="all", cacheable=False)
    def wide(ctx: Ctx, seconds: float = 0.0) -> dict:
        """An exclusive op (threads="all") reporting its worker.

        Args:
            seconds: sleep this long first.
        """
        return _info(ctx, seconds)


    @op("x.rtest.heavymain", version="1.0.0", returns=INFO, cost="heavy", runs_in="main", cacheable=False)
    def heavymain(ctx: Ctx, seconds: float = 0.0) -> dict:
        """A heavy orchestrating op: it runs in the calling process and holds no CPU slot there.

        Args:
            seconds: sleep this long first.
        """
        return _info(ctx, seconds)


    @op("x.rtest.heavy", version="1.0.0", returns=INFO, cost="heavy", cacheable=False)
    def heavy(ctx: Ctx, seconds: float = 0.0) -> dict:
        """A heavy op: run by a pool worker, or in-process holding a CPU slot.

        Args:
            seconds: sleep this long first.
        """
        return _info(ctx, seconds)


    @op(
        "x.rtest.fanout",
        version="1.0.0",
        returns={"oks": Metric("count", "ok results"), "held": Metric("bool", "a CPU slot was held meanwhile")},
        cost="heavy",
        runs_in="main",
        cacheable=False,
    )
    def fanout(ctx: Ctx, n: int = 2) -> dict:
        """Submit n echo calls to the pool and wait for them (an orchestrator, as design.run is).

        Args:
            n: how many.
        """
        from cad_for_ai.runner.lease import held_cpus

        futures = [ctx.submit("x.rtest.echo", value=i) for i in range(n)]
        envs = [f.result() for f in futures]
        return {"oks": sum(1 for e in envs if e.ok), "held": held_cpus() is not None}


    @op("x.rtest.big", version="1.0.0", returns=INFO, mem_mb=80, cacheable=False)
    def big(ctx: Ctx, seconds: float = 0.0) -> dict:
        """An op declaring 80 MB of memory.

        Args:
            seconds: sleep this long first.
        """
        return _info(ctx, seconds)


    @op("x.rtest.spawn", version="1.0.0", returns={"child": Metric("count", "child pid")}, cacheable=False)
    def spawn(pid_file: str, seconds: float = 60.0) -> dict:
        """Start a sleeping child process, write its pid to pid_file, then sleep.

        Args:
            pid_file: where the child's pid is written.
            seconds: how long both sleep.
        """
        code = "import os, sys, time; open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(float(sys.argv[2]))"
        child = subprocess.Popen([sys.executable, "-c", code, pid_file, str(seconds)])
        time.sleep(seconds)
        return {"child": child.pid}


    @op("x.rtest.noisy", version="1.0.0", returns={"value": Metric("count", "1")}, cacheable=False)
    def noisy() -> dict:
        """Print to stdout through Python and through file descriptor 1."""
        print("noise from print")
        os.write(1, b"noise from fd 1\\n")
        return {"value": 1}


    @op("x.rtest.cube", version="1.0.0", returns={"size_mm": Metric("mm", "the edge")}, produces="mesh")
    def cube(size_mm: PosLength = 10.0) -> Result:
        """Make a cube with edge size_mm (fixture:cube).

        Args:
            size_mm: the edge in mm.
        """
        from cad_for_ai.kernel.fixtures import get_fixture

        model, _ = get_fixture("cube", size_mm=size_mm)
        return Result(data={"size_mm": size_mm}, models={"out": model})


    @op("x.rtest.fail", version="1.0.0", returns={"value": Metric("count", "never")}, cacheable=False)
    def fail(code: str = "E_GEOM_EMPTY") -> dict:
        """Raise a CadError with the given code.

        Args:
            code: the error code.
        """
        raise CadError(code, "asked to fail", "do not ask")
    '''
)


@pytest.fixture(autouse=True)
def runner_ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A private cache dir (lock files, manifests) and workspace on top of tests/conftest.py's isolation; the test
    runs inside the workspace (pool workers and job runners inherit both)."""
    cache = tmp_path / "user"
    cache.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(cache))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    if sys.platform == "darwin":
        monkeypatch.setenv("HOME", str(cache))
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("CADFORAI_WORKSPACE", ws.as_posix())
    monkeypatch.setenv("CADFORAI_MAX_WORKERS", "2")
    monkeypatch.delenv("CADFORAI_PLUGIN_PATH", raising=False)
    monkeypatch.chdir(ws)
    return ws


@pytest.fixture(scope="session")
def rtest_plugin(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The x.rtest.* plugin file (one path per test session)."""
    path = tmp_path_factory.mktemp("rtest_plugin") / "rtest.py"
    path.write_text(PLUGIN_SOURCE, encoding="utf-8")
    return path


@pytest.fixture
def reg(tmp_path: Path, rtest_plugin: Path) -> Iterator[Registry]:
    """A temporary registry holding the x.rtest.* ops (pool workers load the same plugin file)."""
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "manifests")
    with use_registry(registry):
        record = load_file(rtest_plugin)
        assert record.status == "ok", record
        yield registry


@pytest.fixture
def make_pool(reg: Registry) -> Iterator[Callable[..., Pool]]:
    """Pool(n <= 2, ...) that waits for its workers; every pool is shut down (trees killed) after the test."""
    pools: list[Pool] = []

    def make(n: int = 1, per: int = 2, **kwargs: object) -> Pool:
        assert n <= 2, "tests keep worker counts at 2 or fewer"
        pool = Pool(n, cpus_per_worker=per, **kwargs)  # type: ignore[arg-type]
        pools.append(pool)
        assert pool.wait_ready(90), pool.workers()
        return pool

    yield make
    for pool in pools:
        pool.shutdown(wait=False)
