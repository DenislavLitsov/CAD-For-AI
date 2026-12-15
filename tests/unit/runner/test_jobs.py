"""Detached jobs (section 5.3, acceptance 8.1 Runner): the runner process, status, wait, cancel, list, the Windows
creation flags with the breakaway fallback (W_JOB_NOT_DETACHED), and a job that outlives the process that
started it."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.execute import CallOptions
from cad_for_ai.core.registry import Registry
from cad_for_ai.core.result import Envelope
from cad_for_ai.runner import jobs
from cad_for_ai.runner.cpu import kill_tree, pid_alive

WIN = sys.platform == "win32"


def _wait_state(jid: str, states: tuple[str, ...], timeout_s: float = 60) -> jobs.JobStatus:
    deadline = time.monotonic() + timeout_s
    while True:
        st = jobs.status(jid)
        if st.state in states or time.monotonic() > deadline:
            return st
        time.sleep(0.05)


def test_parent_reaps_unattended_job_without_consuming_the_result(
    reg: Registry, runner_ws: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = jobs._spawn_runner
    children = []

    def observe(*args, **kwargs):
        proc, detached = original(*args, **kwargs)
        children.append(proc)
        return proc, detached

    monkeypatch.setattr(jobs, "_spawn_runner", observe)
    jid = jobs.start_job("x.rtest.echo", {"value": 7}, CallOptions())
    deadline = time.monotonic() + 60
    (child,) = children
    # Inspect the stored return code only. Calling poll() would reap it from the test.
    while child.returncode is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert child.returncode == 0
    result = jobs.wait(jid, 1, workspace=runner_ws)
    assert isinstance(result, Envelope) and result.ok and result.data["value"] == 7


def test_a_job_runs_and_wait_returns_its_envelope(reg: Registry, runner_ws: Path) -> None:
    jid = jobs.start_job("x.rtest.steps", {"n": 3, "dt": 0.05}, CallOptions())
    assert jid.startswith("j:") and len(jid) == 10
    env = jobs.wait(jid, 90)
    assert isinstance(env, Envelope), env
    assert env.ok and env.data == {"steps": 3}
    st = jobs.status(jid)
    assert st.state == "done" and st.result == env.id and st.progress == 1.0 and st.done == st.of
    assert st.pid is not None and st.detached is (True if not WIN else st.detached)
    assert jid in [s.id for s in jobs.list_jobs()]
    d = runner_ws / ".cadforai" / "jobs" / f"j-{jid[2:]}"
    assert {"spec.json", "status.json", "result.json", "launch.json", "runner.log"} <= {p.name for p in d.iterdir()}
    assert ":" not in str(d.relative_to(runner_ws))


def test_wait_times_out_with_a_status_and_cancel_stops_the_job(reg: Registry) -> None:
    jid = jobs.start_job("x.rtest.steps", {"n": 400, "dt": 0.05}, CallOptions())
    running = _wait_state(jid, ("running",))
    assert running.state == "running"
    deadline = time.monotonic() + 30
    while jobs.status(jid).current is None and time.monotonic() < deadline:
        time.sleep(0.05)
    st = jobs.status(jid)
    assert st.current and st.current.startswith("step")
    answer = jobs.wait(jid, 0.2)
    assert isinstance(answer, jobs.JobStatus) and answer.state == "running"
    t0 = time.monotonic()
    final = jobs.cancel(jid)
    assert final.state == "cancelled"
    assert time.monotonic() - t0 < 5  # it stopped at its next ctx.progress
    env = jobs.wait(jid, 10)
    assert isinstance(env, Envelope) and env.error is not None and env.error.code == "E_CANCELLED"


def test_a_failed_op_and_a_dead_runner_are_reported_as_failed(reg: Registry) -> None:
    jid = jobs.start_job("x.rtest.fail", {"code": "E_GEOM_EMPTY"}, CallOptions())
    env = jobs.wait(jid, 90)
    assert isinstance(env, Envelope) and env.error.code == "E_GEOM_EMPTY"
    assert jobs.status(jid).state == "failed"
    jid2 = jobs.start_job("x.rtest.sleep", {"seconds": 60}, CallOptions())
    st = _wait_state(jid2, ("running",))
    assert st.pid is not None and pid_alive(st.pid)
    kill_tree(st.pid)
    dead = jobs.status(jid2)
    assert dead.state == "failed" and dead.error["code"] == "E_INTERNAL"
    env2 = jobs.wait(jid2, 5)
    assert isinstance(env2, Envelope) and env2.error.code == "E_INTERNAL"


def test_the_job_option_of_execute_starts_a_job(reg: Registry, runner_ws: Path, tmp_path: Path) -> None:
    """CallOptions.job (and cad.call(job=True)) start the call as a detached job after checking it: the envelope's
    id and meta.job are the job id. The job runs in the call's workspace (here another one than discovery finds),
    and the final envelope's model loads from that workspace: a 10 mm cube, not the discovered workspace's 99 mm
    "box"."""
    import cad_for_ai as cad
    from cad_for_ai.core.execute import execute
    from cad_for_ai.core.workspace import Workspace
    from cad_for_ai.testing import fixture_model

    big, _ = fixture_model("cube", size_mm=99)
    Workspace.find().save(big, "box", op="test", result=None)  # the discovered workspace (runner_ws)
    other = tmp_path / "other"
    env = execute("x.rtest.cube", {"size_mm": 10, "save_as": "box"}, CallOptions(job=True, workspace=other))
    assert env.ok, env.error
    jid = env.id
    assert jid.startswith("j:") and env.meta["job"] == jid and jid in env.summary
    assert json.loads(str(env))["meta"]["job"] == jid
    final = jobs.wait(jid, 90, workspace=other)
    assert isinstance(final, Envelope) and final.ok, final
    assert final.models == {"out": "box@v1"}
    lo, hi = final.model().bbox()
    assert hi[0] - lo[0] == 10.0
    assert jobs.status(jid, workspace=other).state == "done"
    bad = cad.call("x.rtest.cube", size_mm="wide", job=True)  # checked before any job starts
    assert bad.error is not None and bad.error.code == "E_PARAM_TYPE" and bad.error.param == "size_mm"
    assert not (runner_ws / ".cadforai" / "jobs").is_dir()


def test_unknown_and_malformed_job_ids(reg: Registry) -> None:
    with pytest.raises(CadError) as info:
        jobs.status("j:0123abcd")
    assert info.value.code == "E_REF_NOT_FOUND"
    with pytest.raises(CadError) as info:
        jobs.status("r:0123abcd")
    assert info.value.code == "E_REF_SYNTAX"
    with pytest.raises(CadError):
        jobs.start_job("x.rtest.echo", {"value": object()}, CallOptions())


@pytest.mark.skipif(not WIN, reason="job-object breakaway is a Windows mechanism")
def test_breakaway_refused_gives_detached_false_and_w_job_not_detached(
    reg: Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When CreateProcess refuses CREATE_BREAKAWAY_FROM_JOB (ERROR_ACCESS_DENIED), the runner starts without it."""
    real = jobs._popen

    def refuse(argv: list[str], **kwargs: object) -> subprocess.Popen[bytes]:
        if int(kwargs.get("creationflags", 0)) & jobs._BREAKAWAY:  # type: ignore[call-overload]
            raise PermissionError(13, "Access is denied")
        return real(argv, **kwargs)

    monkeypatch.setattr(jobs, "_popen", refuse)
    jid = jobs.start_job("x.rtest.echo", {"value": 2}, CallOptions())
    st = jobs.status(jid)
    assert st.detached is False
    assert [w["code"] for w in st.warn] == ["W_JOB_NOT_DETACHED"]
    env = jobs.wait(jid, 90)
    assert isinstance(env, Envelope) and env.ok
    assert "W_JOB_NOT_DETACHED" in [w["code"] for w in env.warn]
    assert jobs.status(jid).detached is False


PARENT = """
import json, sys
from cad_for_ai.core.execute import CallOptions
from cad_for_ai.plugins.loader import load_file
from cad_for_ai.runner.jobs import start_job, status
load_file(sys.argv[1])
jid = start_job("x.rtest.steps", {"n": 10, "dt": 0.2}, CallOptions())
st = status(jid)
print(json.dumps({"jid": jid, "detached": st.detached, "warn": st.warn}), flush=True)
"""


def test_a_detached_job_survives_its_parent(reg: Registry, rtest_plugin: Path) -> None:
    """A parent process starts a 2 s job and exits at once. Where breakaway is allowed the job finishes on its own
    and wait returns its envelope; otherwise its status says detached=false with W_JOB_NOT_DETACHED."""
    out = subprocess.run(
        [sys.executable, "-c", PARENT, str(rtest_plugin)], capture_output=True, text=True, timeout=120, check=True
    )
    report = json.loads(out.stdout.strip().splitlines()[-1])
    jid = report["jid"]
    if report["detached"]:
        st = jobs.status(jid)
        assert st.state in ("queued", "running"), st  # still at work after its parent exited
        env = jobs.wait(jid, 120)
        assert isinstance(env, Envelope) and env.ok and env.data == {"steps": 10}
    else:
        assert [w["code"] for w in report["warn"]] == ["W_JOB_NOT_DETACHED"]
        assert jobs.status(jid).detached is False
