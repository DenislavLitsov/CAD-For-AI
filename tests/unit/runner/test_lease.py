"""Cross-process CPU-slot leases (section 5.3, acceptance 8.1 Runner).

With 6 CPUs and 2 per slot there are 6 // 2 = 3 slots; no more than 3 holders can hold a slot at any moment,
whatever the number of processes, and a holder that dies releases its slot through the OS.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.runner.cpu import allowed_cpus, kill_tree
from cad_for_ai.runner.lease import CpuLease, held_cpus, hold


def _six() -> list[int]:
    """This machine's affinity when it has 6 CPUs or more (the first 6), else CPUs 0..5 (leases are bookkeeping)."""
    cpus = allowed_cpus()
    return cpus[:6] if len(cpus) >= 6 else list(range(6))


def test_three_slots_then_a_timeout_then_a_release(tmp_path: Path) -> None:
    cpus = _six()
    leases = [CpuLease(cpus, per_slot=2, root=tmp_path) for _ in range(4)]
    got = [sorted(leases[i].acquire(1, timeout_s=5)) for i in range(3)]
    assert sorted(got) == [cpus[0:2], cpus[2:4], cpus[4:6]]
    assert sorted(leases[0].busy()) == [0, 1, 2]
    t0 = time.monotonic()
    with pytest.raises(CadError) as info:
        leases[3].acquire(1, timeout_s=0.3)
    assert info.value.code == "E_TIMEOUT"
    assert 0.25 <= time.monotonic() - t0 < 3
    leases[1].release()
    assert sorted(leases[3].acquire(1, timeout_s=5)) == got[1]
    for lease in leases:
        lease.release()
    assert CpuLease(cpus, per_slot=2, root=tmp_path).busy() == []


def test_all_slots_wait_for_every_holder_and_cancel_stops_a_wait(tmp_path: Path) -> None:
    cpus = _six()
    single = CpuLease(cpus, per_slot=2, root=tmp_path)
    single.acquire(1, timeout_s=5)
    wide = CpuLease(cpus, per_slot=2, root=tmp_path)
    released = threading.Timer(0.4, single.release)
    released.start()
    t0 = time.monotonic()
    assert wide.acquire(3, timeout_s=10) == sorted(cpus)
    assert time.monotonic() - t0 >= 0.3
    released.join()
    stop = threading.Event()
    other = CpuLease(cpus, per_slot=2, root=tmp_path)
    threading.Timer(0.2, stop.set).start()
    with pytest.raises(CadError) as info:
        other.acquire(1, timeout_s=30, cancel=stop)
    assert info.value.code == "E_CANCELLED"
    wide.release()


def test_hold_is_reentrant_within_a_context(tmp_path: Path) -> None:
    cpus = _six()
    assert held_cpus() is None
    with hold(1, 5, cpus=cpus, per_slot=2, root=tmp_path) as outer:
        assert len(outer) == 2
        assert held_cpus() == outer
        with hold(3, 0.1, cpus=cpus, per_slot=2, root=tmp_path) as inner:  # would time out if it leased again
            assert inner == outer
    assert held_cpus() is None
    assert CpuLease(cpus, per_slot=2, root=tmp_path).busy() == []


def test_a_dead_holder_releases_its_slot(tmp_path: Path) -> None:
    code = (
        "import sys, time; from cad_for_ai.runner.lease import CpuLease; "
        "l = CpuLease(list(range(6)), per_slot=2, root=sys.argv[1]); l.acquire(3, 10); "
        "print('held', flush=True); time.sleep(60)"
    )
    proc = subprocess.Popen([sys.executable, "-c", code, str(tmp_path)], stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout is not None
        assert proc.stdout.readline().strip() == "held"
        probe = CpuLease(list(range(6)), per_slot=2, root=tmp_path)
        assert sorted(probe.busy()) == [0, 1, 2]
        kill_tree(proc.pid, proc=proc)
        assert probe.acquire(3, timeout_s=10) == list(range(6))
        probe.release()
    finally:
        kill_tree(proc.pid, proc=proc)


HOLDER = """
import json, os, sys, time
from cad_for_ai.runner.lease import CpuLease
cpus = json.loads(sys.argv[2])
out = []
for call in range(3):  # three heavy calls, each holding one slot while it runs
    lease = CpuLease(cpus, per_slot=2, root=sys.argv[1])
    got = lease.acquire(1, timeout_s=60)
    start = time.time()
    time.sleep(0.4)
    end = time.time()
    lease.release()
    out.append({"pid": os.getpid(), "call": call, "cpus": got, "start": start, "end": end})
print(json.dumps(out))
"""


def test_three_processes_with_three_heavy_calls_never_hold_more_than_three_slots(tmp_path: Path) -> None:
    """9 calls of 0.4 s on 3 slots: at every moment at most 3 calls run, and no two at once share a slot."""
    cpus = _six()
    procs = [
        subprocess.Popen([sys.executable, "-c", HOLDER, str(tmp_path), json.dumps(cpus)], stdout=subprocess.PIPE)
        for _ in range(3)
    ]
    rows: list[dict] = []
    try:
        for proc in procs:
            out, _ = proc.communicate(timeout=120)
            assert proc.returncode == 0
            rows += json.loads(out)
    finally:
        for proc in procs:
            kill_tree(proc.pid, proc=proc)
    assert len(rows) == 9
    events = sorted([(r["start"], 1) for r in rows] + [(r["end"], -1) for r in rows])
    running = peak = 0
    for _, step in events:
        running += step
        peak = max(peak, running)
    assert 2 <= peak <= 3
    for a in rows:
        for b in rows:
            if a is not b and a["start"] < b["end"] and b["start"] < a["end"]:
                assert set(a["cpus"]).isdisjoint(b["cpus"]), (a, b)


HEAVY = """
import json, sys
import cad_for_ai as cad
from cad_for_ai.core.execute import in_process
from cad_for_ai.plugins.loader import load_file
load_file(sys.argv[1])
rows = []
for call in range(3):
    with in_process():  # a heavy call that stays in this process (no pool)
        env = cad.call("x.rtest.heavy", seconds=0.4)
    assert env.ok, env.error
    data = env.unwrap().data  # full precision (env.data is rounded for display)
    rows.append({"start": data["start_s"], "end": data["end_s"], "cpus": data["cpus"], "pid": data["pid"]})
print(json.dumps(rows))
"""


def test_heavy_in_process_calls_of_three_processes_share_three_slots(rtest_plugin: Path) -> None:
    """The same bound through core.execute: heavy in-process calls hold a slot of the 6-CPU partition
    (CADFORAI_LEASE_CPUS) while they run, so the 9 calls of 3 processes never overlap more than 3 at a time."""
    env = {**os.environ, "CADFORAI_LEASE_CPUS": "0,1,2,3,4,5", "CADFORAI_LEASE_PER_SLOT": "2"}
    procs = [
        subprocess.Popen([sys.executable, "-c", HEAVY, str(rtest_plugin)], stdout=subprocess.PIPE, env=env)
        for _ in range(3)
    ]
    rows: list[dict] = []
    try:
        for proc in procs:
            out, _ = proc.communicate(timeout=180)
            assert proc.returncode == 0
            rows += json.loads(out)
    finally:
        for proc in procs:
            kill_tree(proc.pid, proc=proc)
    assert len(rows) == 9 and all(r["cpus"] == 2 for r in rows)
    assert len({r["pid"] for r in rows}) == 3  # each call ran in its own calling process
    events = sorted([(r["start"], 1) for r in rows] + [(r["end"], -1) for r in rows])
    running = peak = 0
    for _, step in events:
        running += step
        peak = max(peak, running)
    assert 2 <= peak <= 3
