"""Step 7 of the execution path (section 4.4) with a local stand-in for the process pool of section 5.3: calls go to
cad_for_ai.runner.pool.get_pool().submit(op, params, opts, on_progress=...) when opts.parallel or cost "heavy" ask
for it, and run in-process for runs_in="main" ops, nested ctx.call, runner tasks, in-memory model params and
everything a worker cannot reproduce (ops defined in a test function or script, stubs, testing overlays); a pool run
comes back with the worker's stored envelope; ctx.submit queues runs_in="main" ops' calls; cancelling the caller
cancels the pool task. The stand-in runs execute() in a thread inside runner.task_hooks, as a worker does; the fake
ops live in a plugin file (origin file:), which a worker can load again. One test uses the runner's real pool.
Also: execute.in_process() keeps every call in-process (testing.call); a runner task's hooks reach the top-level Ctx;
runs_in="main" orchestrators hold no CPU slot and their pending submissions are cancelled when they return."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import sys
import textwrap
import threading
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import Future
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai import call
from cad_for_ai.core import execute as execute_mod
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.execute import CallOptions, execute, in_process
from cad_for_ai.core.op import Metric, loading_origin, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.result import Envelope
from cad_for_ai.core.types import Length
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.runner import task_hooks
from cad_for_ai.testing import fixture_model, profile, stub_op


class StandInPool:
    """Pool.submit's contract: a Future[Envelope] that never raises; the call runs with the given options."""

    def __init__(self) -> None:
        self.submitted: list[tuple[str, dict[str, Any], CallOptions]] = []
        self.cancelled: list[Future[Envelope]] = []
        self.progress: list[Callable[[float, str], None] | None] = []

    def submit(
        self,
        op: str,
        params: Mapping[str, Any],
        opts: CallOptions,
        *,
        on_progress: Callable[[float, str], None] | None = None,
    ) -> Future[Envelope]:
        self.submitted.append((op, dict(params), opts))
        self.progress.append(on_progress)
        fut: Future[Envelope] = Future()

        def work() -> None:
            with task_hooks(on_progress=on_progress, cancel=threading.Event()):
                fut.set_result(execute(op, params, opts))

        threading.Thread(target=work, daemon=True).start()
        return fut

    def cancel(self, fut: Future[Envelope]) -> bool:
        self.cancelled.append(fut)
        return True


@pytest.fixture
def pool(monkeypatch: pytest.MonkeyPatch) -> StandInPool:
    stand_in = StandInPool()
    monkeypatch.setattr("cad_for_ai.runner.pool.get_pool", lambda: stand_in)
    return stand_in


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry
    sys.modules.pop("cadforai_ws_plugins.fakepool", None)


FAKE_OPS = '''
from __future__ import annotations

from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.types import Length, ModelRef, PosLength


@op("x.fakepool.parallel", version="1.0.0", returns={"y_mm": Metric("mm", "2 x")})
def parallel(ctx, x_mm: Length = 1.0) -> dict:
    """Double a length.

    Args:
        x_mm: the length.
    """
    ctx.progress(0.5, "half way")
    return {"y_mm": 2 * x_mm}


@op("x.fakepool.heavy", version="1.0.0", returns={"y_mm": Metric("mm", "3 x")}, cost="heavy")
def heavy(x_mm: Length = 1.0) -> dict:
    """Triple a length.

    Args:
        x_mm: the length.
    """
    return {"y_mm": 3 * x_mm}


@op("x.fakepool.run", version="1.0.0", returns={"y_mm": Metric("mm", "sum")}, cost="heavy", runs_in="main")
def run(ctx, x_mm: Length = 1.0) -> dict:
    """Submit two calls to the pool and add their results.

    Args:
        x_mm: the length.
    """
    futures = [ctx.submit("x.fakepool.parallel", x_mm=x_mm), ctx.submit("x.fakepool.heavy", x_mm=x_mm)]
    return {"y_mm": sum(f.result().data["y_mm"] for f in futures)}


@op("x.fakepool.size", version="1.0.0", returns={"x_mm": Metric("mm", "size")}, cost="heavy")
def size(ctx, model: ModelRef = "fixture:cube", by_mm: PosLength = 1.0) -> dict:
    """Measure a model.

    Args:
        model: a model ref, or an in-memory model through the Python API.
        by_mm: unused.
    """
    lo, hi = ctx.load(model).bbox()
    return {"x_mm": hi[0] - lo[0]}
'''


def _ops(ws: Workspace) -> None:
    """Load the fake ops from a plugin file the way the plugin loader does (origin file:<path>#<sha8>)."""
    path = ws.root / "cadforai_plugins" / "fakepool.py"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(FAKE_OPS), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("cadforai_ws_plugins.fakepool", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    with loading_origin(f"file:{path.as_posix()}#{hashlib.sha256(path.read_bytes()).hexdigest()[:8]}"):
        spec.loader.exec_module(module)


def test_parallel_and_heavy_calls_go_to_the_pool(reg: Registry, ws: Workspace, pool: StandInPool) -> None:
    _ops(ws)
    local = call("x.fakepool.parallel", x_mm="1 cm", cache=False)
    assert pool.submitted == []  # in-process by default
    env = call("x.fakepool.parallel", x_mm="1 cm", parallel=True)
    assert env.ok, env.error
    assert len(pool.submitted) == 1
    name, params, opts = pool.submitted[0]
    assert name == "x.fakepool.parallel@1" and params == {"x_mm": "1 cm"}  # raw params: the worker coerces again
    assert opts.parallel is False and opts.workspace == ws.root and opts.since is None
    assert env.data == local.data == {"y_mm": 20}
    assert env.meta["converted"] == ["x_mm: 1 cm -> 10"]
    assert ws.result(env.id)["data"] == {"y_mm": 20.0}  # stored by the "worker"
    assert call("x.fakepool.parallel", x_mm=10).meta["cached"] is True  # and cached there
    heavy = call("x.fakepool.heavy", x_mm=2)
    assert heavy.data == {"y_mm": 6} and pool.submitted[-1][0] == "x.fakepool.heavy@1"


def test_pool_errors_come_back_as_error_envelopes(reg: Registry, ws: Workspace, pool: StandInPool) -> None:
    _ops(ws)
    env = call("x.fakepool.parallel", x_mm="3 kg", parallel=True)
    assert env.error is not None and env.error.code == "E_UNIT_DIMENSION"
    assert pool.submitted == []  # coercion fails in the caller before dispatch
    env = call("x.fakepool.size", model="ghost")  # the worker reports the missing model
    assert env.error.code == "E_REF_NOT_FOUND" and len(pool.submitted) == 1


def test_what_stays_in_process(reg: Registry, ws: Workspace, pool: StandInPool) -> None:
    _ops(ws)
    total = call("x.fakepool.run", x_mm=1)  # runs_in="main": the orchestrator itself stays; its submits go out
    assert total.data == {"y_mm": 5}
    assert [s[0] for s in pool.submitted] == ["x.fakepool.parallel", "x.fakepool.heavy"]
    assert all(s[2].workspace == ws.root for s in pool.submitted)
    pool.submitted.clear()
    cube, _ = fixture_model("cube", size_mm=12)
    env = call("x.fakepool.size", model=cube)  # an in-memory model cannot cross processes
    assert env.data == {"x_mm": 12} and pool.submitted == []
    env = call("x.fakepool.size", model="fixture:cube")
    assert env.data == {"x_mm": 10} and [s[0] for s in pool.submitted] == ["x.fakepool.size@1"]
    pool.submitted.clear()
    with task_hooks():  # inside a worker's task every call runs in-process
        assert execute("x.fakepool.heavy", {"x_mm": 1}).data == {"y_mm": 3}
    with profile("material", "fakepool", {"density_g_cm3": 1.0}):  # overlays exist in this process only
        assert call("x.fakepool.heavy", x_mm=4).data == {"y_mm": 12}
    with stub_op("x.fakepool.parallel", returns={"y_mm": 1.0}):  # so do stubs
        assert call("x.fakepool.heavy", x_mm=5).data == {"y_mm": 15}
    assert pool.submitted == []

    @op("calc.fakelocalheavy", version="1.0.0", returns={"y_mm": Metric("mm", "y")}, cost="heavy")
    def local(x_mm: Length = 1.0) -> dict:
        """An op a worker cannot import (defined in a test function).

        Args:
            x_mm: the length.
        """
        return {"y_mm": x_mm}

    assert call("calc.fakelocalheavy", x_mm=2, parallel=True).data == {"y_mm": 2}
    assert pool.submitted == []


def test_cancelling_the_caller_cancels_the_task(reg: Registry, pool: StandInPool) -> None:
    fut: Future[Envelope] = Future()
    ctx = Ctx(op="calc.x")
    ctx.cancel_event.set()
    done = Envelope(ok=True, op="calc.x@1.0.0", id="r:00000000")
    threading.Timer(0.3, fut.set_result, args=(done,)).start()
    assert execute_mod._wait(pool, fut, ctx) is done
    assert pool.cancelled == [fut]


def test_without_a_pool_calls_run_in_process(reg: Registry, ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    def unavailable() -> None:
        raise NotImplementedError("cad_for_ai.runner.pool.get_pool (WP-core M3)")

    monkeypatch.setattr("cad_for_ai.runner.pool.get_pool", unavailable)
    _ops(ws)
    assert call("x.fakepool.heavy", x_mm=1, parallel=True).data == {"y_mm": 3}


def test_ctx_submit_is_for_runs_in_main_ops(reg: Registry, ws: Workspace, pool: StandInPool) -> None:
    @op("calc.fakesubmit", version="1.0.0", returns={"y_mm": Metric("mm", "y")})
    def bad(ctx: Ctx) -> dict:
        """Submits although it runs in a worker.

        Args:
        """
        return {"y_mm": ctx.submit("x.fakepool.heavy").result().data["y_mm"]}

    _ops(ws)
    env = call("calc.fakesubmit")
    assert env.error.code == "E_INTERNAL" and "runs_in='main'" in env.error.msg
    assert pool.submitted == []
    detached = Ctx(op="calc.x")
    with pytest.raises(NotImplementedError, match="process pool"):
        detached.submit("x.fakepool.heavy")


def test_submissions_carry_the_callers_progress_callback(reg: Registry, ws: Workspace, pool: StandInPool) -> None:
    """ctx.submit hands the caller's on_progress to Pool.submit (the pool forwards the worker's ctx.progress)."""
    _ops(ws)
    seen: list[tuple[float, str]] = []

    def collect(frac: float, note: str) -> None:
        seen.append((frac, note))

    ctx = Ctx(op="x.fakepool.run", spec=reg.get("x.fakepool.run"), workspace=ws, on_progress=collect)
    assert ctx.submit("x.fakepool.parallel", x_mm=2).result().data == {"y_mm": 4}
    assert pool.progress == [collect]
    assert pool.submitted[0][2] == CallOptions(cache=True, timeout_s=None, workspace=ws.root)


REAL_PLUGIN = '''
from __future__ import annotations

import os

from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.types import Length


@op(
    "x.realpool.double",
    version="1.0.0",
    returns={"y_mm": Metric("mm", "2 x"), "pid": Metric("count", "process id", volatile=True)},
    cost="heavy",
)
def double(ctx, x_mm: Length = 1.0) -> dict:
    """Double a length in a pool worker.

    Args:
        x_mm: the length.
    """
    return {"y_mm": 2 * x_mm, "pid": os.getpid()}
'''


def test_a_real_pool_worker_runs_the_call_and_fills_the_cache(
    reg: Registry, ws: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the runner's real pool (one worker): the worker re-loads the workspace plugin file, runs the heavy op
    in the call's workspace, stores the result and writes the cache entry, so the next in-process call is a hit."""
    from cad_for_ai.plugins.loader import forget_file, load_file
    from cad_for_ai.runner.pool import shutdown_pool

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))  # private CPU lease files for the worker
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "local"))
    plugin = ws.root / "cadforai_plugins" / "realpool.py"
    plugin.parent.mkdir()
    plugin.write_text(REAL_PLUGIN, encoding="utf-8")
    assert load_file(plugin).status == "ok"
    try:
        env = call("x.realpool.double", x_mm="0.5 cm")
        assert env.ok, env.error
        assert env.data["y_mm"] == 10 and env.meta["converted"] == ["x_mm: 0.5 cm -> 5"]
        assert env.data["pid"] != os.getpid()  # it ran in a worker process
        assert ws.result(env.id)["data"]["y_mm"] == 10.0  # stored by the worker
        hit = execute("x.realpool.double", {"x_mm": 5}, CallOptions())
        assert hit.id == env.id and hit.meta["cached"] is True  # the worker wrote the cache entry
    finally:
        shutdown_pool(wait=False)
        forget_file(plugin)


def test_in_process_keeps_heavy_and_parallel_calls_off_the_pool(
    reg: Registry, ws: Workspace, pool: StandInPool
) -> None:
    """execute.in_process() (section 12.2: testing.call is in-process): cost="heavy" and parallel=True calls made
    inside the block run in this process; outside it the same heavy op goes to the pool."""
    _ops(ws)
    with in_process():
        assert call("x.fakepool.heavy", x_mm=2).data == {"y_mm": 6}
        assert call("x.fakepool.parallel", x_mm=1, parallel=True).data == {"y_mm": 2}
    assert pool.submitted == []
    assert call("x.fakepool.heavy", x_mm=3).data == {"y_mm": 9}
    assert [s[0] for s in pool.submitted] == ["x.fakepool.heavy@1"]


def test_runner_task_hooks_reach_the_top_level_ctx(reg: Registry, ws: Workspace) -> None:
    """execute gives the top-level Ctx of a runner task its progress callback and cancel event directly (no
    wrapper of Ctx.__init__): x.fakepool.parallel reports ctx.progress(0.5, "half way"), a cancellation point."""
    _ops(ws)
    seen: list[tuple[float, str]] = []
    with task_hooks(on_progress=lambda frac, note: seen.append((frac, note)), cancel=threading.Event()):
        env = execute("x.fakepool.parallel", {"x_mm": 1}, CallOptions(cache=False))
    assert env.ok and seen == [(0.5, "half way")]
    stop = threading.Event()
    stop.set()
    with task_hooks(cancel=stop):
        env = execute("x.fakepool.parallel", {"x_mm": 2}, CallOptions(cache=False))
    assert env.error is not None and env.error.code == "E_CANCELLED"


class NeverDone:
    """A pool whose futures never finish on their own; cancel resolves them."""

    def __init__(self) -> None:
        self.cancelled: list[Future[Envelope]] = []

    def submit(
        self, op: str, params: Mapping[str, Any], opts: CallOptions, *, on_progress: Any = None
    ) -> Future[Envelope]:
        return Future()

    def cancel(self, fut: Future[Envelope]) -> bool:
        self.cancelled.append(fut)
        fut.set_result(Envelope(ok=False, op="x", id="r:00000000"))
        return True


def test_orchestrators_hold_no_cpu_slot_and_their_pending_submissions_are_cancelled(
    reg: Registry, ws: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A runs_in="main" op of cost "heavy" holds no CPU slot (its pool tasks lease their own), a heavy op it calls
    in-process holds one, and the submissions still pending when it returns are cancelled."""
    from cad_for_ai.runner import lease

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))  # private lease files
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "local"))
    never = NeverDone()
    monkeypatch.setattr("cad_for_ai.runner.pool.get_pool", lambda: never)
    held: dict[str, Any] = {}

    @op("calc.fakenestedheavy", version="1.0.0", returns={"n": Metric("count", "n")}, cost="heavy")
    def nested() -> dict:
        """A heavy op called in-process.

        Args:
        """
        held["nested"] = lease.held_cpus()
        return {"n": 1}

    @op(
        "design.fakeorchestrate",
        version="1.0.0",
        returns={"n": Metric("count", "submissions")},
        cost="heavy",
        runs_in="main",
        cacheable=False,
    )
    def orchestrate(ctx: Ctx, n: int = 2) -> dict:
        """Submit n calls, call a heavy op in-process, and return without waiting.

        Args:
            n: submissions.
        """
        held["orchestrator"] = lease.held_cpus()
        for i in range(n):
            ctx.submit("calc.fakenestedheavy", i=i)
        ctx.call("calc.fakenestedheavy")
        return {"n": n}

    env = call("design.fakeorchestrate", n=2)
    assert env.ok, env.error
    assert held["orchestrator"] is None and held["nested"] is not None
    assert len(never.cancelled) == 2 and all(f.done() for f in never.cancelled)
    assert lease.held_cpus() is None
