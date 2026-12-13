"""The worker pool (section 5.3, acceptance 8.1 Runner): module-launched workers, thread variables at creation,
timeouts with process-tree kill and respawn, cancel, progress, exclusive ops, the memory gate and priorities.

Every pool has at most two normal workers (an exclusive op adds its wide worker while the others are idle); the
fixture kills every worker tree after the test. Times are wall-clock seconds reported by the ops themselves.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from cad_for_ai.core.execute import CallOptions
from cad_for_ai.runner.cpu import allowed_cpus, kill_tree, pid_alive
from cad_for_ai.runner.lease import CpuLease
from cad_for_ai.runner.pool import Pool

MAC = sys.platform == "darwin"


def test_worker_thread_variables_equal_its_cpu_count_before_numpy_loads(make_pool: Callable[..., Pool]) -> None:
    """The worker started with OMP_NUM_THREADS = cpus_per_worker = 2 already in its environment (numpy had not
    loaded), it is a separate process, and the op runs pinned to one 2-CPU slot."""
    pool = make_pool(1, per=2)
    env = pool.submit("x.rtest.info", {}, CallOptions()).result(60)
    assert env.ok, env.error
    data = env.data
    assert data["pid"] != os.getpid()
    assert data["numpy_at_start"] is False
    assert data["omp_start"] == 2 == data["omp"]
    assert data["cpus"] == 2
    if not MAC:  # pinning is unsupported on macOS
        assert data["affinity"] == 2
    info = pool.workers()[0]["info"]
    assert info["env"]["OMP_NUM_THREADS"] == "2" and info["numpy_loaded"] is False


def test_results_progress_and_order(make_pool: Callable[..., Pool]) -> None:
    pool = make_pool(2)
    seen: list[tuple[float, str]] = []
    fut = pool.submit(
        "x.rtest.steps", {"n": 4, "dt": 0.02}, CallOptions(), on_progress=lambda f, n: seen.append((f, n))
    )
    env = fut.result(60)
    assert env.ok and env.data == {"steps": 4}
    assert seen == [(0.25, "step 1"), (0.5, "step 2"), (0.75, "step 3"), (1.0, "step 4")]
    envs = pool.map([("x.rtest.echo", {"value": i}) for i in range(5)], CallOptions())
    assert [e.data["value"] for e in envs] == [0, 1, 2, 3, 4]
    assert env.unwrap().data == {"steps": 4}  # the full-precision Result travels back
    assert str(env).startswith('{"ok":true,"op":"x.rtest.steps@1.0.0"')


def test_a_one_second_timeout_kills_the_tree_and_respawns_within_three_seconds(
    make_pool: Callable[..., Pool], tmp_path: Path
) -> None:
    pool = make_pool(1)
    before = {w["name"] for w in pool.workers()}
    pid_file = tmp_path / "child.pid"
    t0 = time.monotonic()
    env = pool.submit("x.rtest.spawn", {"pid_file": str(pid_file), "seconds": 60}, CallOptions(timeout_s=1)).result(30)
    elapsed = time.monotonic() - t0
    assert not env.ok and env.error.code == "E_TIMEOUT"
    assert env.error.retry == {"timeout_s": 4}
    assert elapsed < 3.0
    grandchild = int(pid_file.read_text(encoding="utf-8"))
    deadline = time.monotonic() + 3
    while pid_alive(grandchild) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not pid_alive(grandchild)
    assert pool.wait_ready(60)
    after = {w["name"] for w in pool.workers()}
    assert after and after.isdisjoint(before)  # a new worker replaced the killed one
    assert pool.submit("x.rtest.echo", {"value": 9}, CallOptions()).result(60).data["value"] == 9


def test_cancel_stops_a_running_task_at_its_next_check(make_pool: Callable[..., Pool]) -> None:
    pool = make_pool(1)
    first = threading.Event()
    fut = pool.submit("x.rtest.steps", {"n": 400, "dt": 0.05}, CallOptions(), on_progress=lambda f, n: first.set())
    assert first.wait(30)
    worker = pool.workers()[0]["name"]
    t0 = time.monotonic()
    assert pool.cancel(fut)
    env = fut.result(30)
    assert not env.ok and env.error.code == "E_CANCELLED"
    assert time.monotonic() - t0 < 2.0  # the op stopped itself, long before the 5 s kill
    assert pool.workers()[0]["name"] == worker  # not killed
    assert pool.cancel(fut) is False


def test_cancel_of_a_queued_task_and_shutdown_answer_with_e_cancelled(make_pool: Callable[..., Pool]) -> None:
    pool = make_pool(1)
    running = pool.submit("x.rtest.steps", {"n": 20, "dt": 0.05}, CallOptions())
    queued = pool.submit("x.rtest.echo", {"value": 1}, CallOptions())
    later = pool.submit("x.rtest.echo", {"value": 2}, CallOptions())
    assert pool.cancel(queued)
    assert queued.result(5).error.code == "E_CANCELLED"
    pool.shutdown(wait=False)
    for fut in (running, later):
        env = fut.result(30)
        assert not env.ok and env.error.code == "E_CANCELLED"
    with pytest.raises(RuntimeError):
        pool.submit("x.rtest.echo", {}, CallOptions())


def test_an_exclusive_op_waits_for_idle_workers_and_runs_alone(make_pool: Callable[..., Pool]) -> None:
    """A normal op (0.8 s) runs; the exclusive op submitted meanwhile starts only after it ends, in a wide worker
    with OMP_NUM_THREADS = every allowed CPU and all slots leased; a normal op behind it waits for it."""
    pool = make_pool(1)
    first = pool.submit("x.rtest.info", {"seconds": 0.8}, CallOptions())
    time.sleep(0.2)
    wide = pool.submit("x.rtest.wide", {"seconds": 0.3}, CallOptions())
    after = pool.submit("x.rtest.info", {"seconds": 0.0}, CallOptions())
    a, x, b = (f.result(90) for f in (first, wide, after))
    assert a.ok and x.ok and b.ok, (a.error, x.error, b.error)
    ra, rx, rb = (e.unwrap().data for e in (a, x, b))  # full precision: data is rounded for display
    assert ra["end_s"] - ra["start_s"] >= 0.75
    assert rx["start_s"] >= ra["end_s"]
    assert rb["start_s"] >= rx["end_s"]
    n = len(pool.cpus)
    assert x.data["omp_start"] == len(allowed_cpus()) == n
    assert x.data["cpus"] == len(CpuLease(pool.cpus, per_slot=2).slots) * 2
    assert x.data["pid"] not in (a.data["pid"], b.data["pid"])


def test_the_memory_gate_keeps_two_large_ops_apart(make_pool: Callable[..., Pool]) -> None:
    """Two 80 MB ops under a 100 MB budget never overlap, although two workers are idle."""
    pool = make_pool(2, mem_budget_mb=100)
    one = pool.submit("x.rtest.big", {"seconds": 0.5}, CallOptions())
    two = pool.submit("x.rtest.big", {"seconds": 0.5}, CallOptions())
    a, b = one.result(60), two.result(60)
    assert a.ok and b.ok
    ra, rb = a.unwrap().data, b.unwrap().data  # full precision: data is rounded for display
    assert ra["end_s"] - ra["start_s"] >= 0.45 and rb["end_s"] - rb["start_s"] >= 0.45
    assert rb["start_s"] >= ra["end_s"] or ra["start_s"] >= rb["end_s"]


def test_higher_priority_runs_first(make_pool: Callable[..., Pool]) -> None:
    pool = make_pool(1)
    blocker = pool.submit("x.rtest.info", {"seconds": 0.5}, CallOptions())
    time.sleep(0.1)
    low = pool.submit("x.rtest.info", {}, CallOptions(), priority=0)
    high = pool.submit("x.rtest.info", {}, CallOptions(), priority=5)
    blocker.result(60)
    assert high.result(60).unwrap().data["start_s"] < low.result(60).unwrap().data["start_s"]


def test_errors_and_models_in_params(make_pool: Callable[..., Pool]) -> None:
    pool = make_pool(1)
    env = pool.submit("x.rtest.fail", {"code": "E_GEOM_EMPTY"}, CallOptions()).result(60)
    assert not env.ok and env.error.code == "E_GEOM_EMPTY" and env.op == "x.rtest.fail@1.0.0"
    unknown = pool.submit("x.rtest.nope", {}, CallOptions()).result(60)
    assert unknown.error.code == "E_OP_UNKNOWN"

    class FakeModel:
        kind = "mesh"

        def version_hash(self) -> str:
            return "0" * 64

    bad = pool.submit("x.rtest.echo", {"value": FakeModel()}, CallOptions()).result(5)
    assert bad.error.code == "E_PARAM_TYPE" and "refs" in bad.error.msg


def test_worker_prints_go_to_stderr(make_pool: Callable[..., Pool], capfd: pytest.CaptureFixture[str]) -> None:
    pool = make_pool(1)
    env = pool.submit("x.rtest.noisy", {}, CallOptions()).result(60)
    assert env.ok
    time.sleep(0.2)
    out, err = capfd.readouterr()
    assert "noise" not in out
    assert "noise from print" in err and "noise from fd 1" in err


SCRIPT = """
import json, os, sys
import cad_for_ai as cad
from cad_for_ai.core.execute import CallOptions
from cad_for_ai.plugins.loader import load_file
from cad_for_ai.runner.pool import get_pool

load_file(sys.argv[1])
env = cad.call("x.rtest.echo", value=4, parallel=True)
pooled = get_pool().submit("x.rtest.echo", {"value": 5}, CallOptions()).result(60)
print(json.dumps({"me": os.getpid(), "ok": env.ok, "value": env.data.get("value"), "pid": env.data.get("pid"),
                  "ok2": pooled.ok, "value2": pooled.data.get("value"), "pid2": pooled.data.get("pid")}))
"""


def test_a_script_without_a_main_guard_calls_parallel(tmp_path: Path, rtest_plugin: Path) -> None:
    """No `if __name__ == "__main__"` guard: workers are module-launched (never a re-import of the script), so the
    script prints exactly one line, and both cad.call(parallel=True) and the pool run in another process."""
    script = tmp_path / "agent_script.py"
    script.write_text(SCRIPT, encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, str(script), str(rtest_plugin)], stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    try:
        out, err = proc.communicate(timeout=180)
    finally:
        kill_tree(proc.pid, proc=proc)
    lines = out.decode("utf-8").splitlines()
    assert proc.returncode == 0, err.decode("utf-8", "replace")[-2000:]
    assert len(lines) == 1, lines
    report = json.loads(lines[0])
    assert report["ok"] and report["value"] == 4
    assert report["ok2"] and report["value2"] == 5
    assert report["pid2"] != report["me"]
    assert report["pid"] != report["me"], "cad.call(parallel=True) ran in-process (execute step 7 not on the pool)"


def test_an_orchestrator_on_a_one_slot_machine_gets_its_submissions_run(
    reg: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A runs_in="main" op with cost="heavy" that waits for two ctx.submit calls, on a partition of one 2-CPU slot
    (CADFORAI_LEASE_CPUS): it holds no slot itself, so each pool task leases the only slot and both finish long
    before the caller's 30 s timeout (holding a slot there made every task wait for it until it timed out)."""
    import cad_for_ai as cad
    from cad_for_ai.runner.pool import shutdown_pool

    monkeypatch.setenv("CADFORAI_LEASE_CPUS", ",".join(str(c) for c in allowed_cpus()[:2]))
    monkeypatch.setenv("CADFORAI_LEASE_PER_SLOT", "2")
    monkeypatch.setenv("CADFORAI_WORKERS", "1")
    shutdown_pool(wait=False)  # the next get_pool() sees the one-slot partition
    try:
        t0 = time.monotonic()
        env = cad.call("x.rtest.fanout", n=2, timeout_s=30)
        assert env.ok, env.error
        assert env.data == {"oks": 2, "held": False}
        assert time.monotonic() - t0 < 25
    finally:
        shutdown_pool(wait=False)
