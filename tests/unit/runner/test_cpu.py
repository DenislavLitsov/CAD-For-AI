"""CPU affinity, worker plans, pinning and the process-tree kill (section 5.3, acceptance 8.1 Runner).

Expected values are the definitions of section 5.3: auto plans give max(1, len(cpus) // per_worker) workers of
per_worker consecutive CPUs, capped by CADFORAI_MAX_WORKERS; explicit counts split the CPUs as evenly as possible.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import types

import pytest

from cad_for_ai.runner import cpu
from cad_for_ai.runner.cpu import allowed_cpus, kill_tree, pid_alive, plan_workers, slots_of, thread_env

WIN = sys.platform == "win32"


def test_plan_workers_18_to_23_gives_three_pairs(monkeypatch: pytest.MonkeyPatch) -> None:
    """6 CPUs 18..23, 2 per worker, no cap: 6 // 2 = 3 workers on disjoint consecutive pairs."""
    monkeypatch.delenv("CADFORAI_MAX_WORKERS", raising=False)
    assert plan_workers([18, 19, 20, 21, 22, 23]) == [[18, 19], [20, 21], [22, 23]]
    assert plan_workers(range(18, 24)) == [[18, 19], [20, 21], [22, 23]]


def test_plan_workers_cap_explicit_counts_and_small_sets(monkeypatch: pytest.MonkeyPatch) -> None:
    """The cap limits auto and explicit plans; explicit counts split 6 CPUs evenly (sizes 6//n, +1 for the first
    6 % n); fewer CPUs than per_worker give one worker on all of them; 7 CPUs leave one unused (7 // 2 = 3)."""
    monkeypatch.setenv("CADFORAI_MAX_WORKERS", "2")
    assert plan_workers(range(18, 24)) == [[18, 19], [20, 21]]
    assert plan_workers(range(18, 24), 2) == [[18, 19, 20], [21, 22, 23]]
    assert plan_workers(range(18, 24), 6) == [[18, 19, 20], [21, 22, 23]]
    monkeypatch.delenv("CADFORAI_MAX_WORKERS")
    assert plan_workers(range(6), 4) == [[0, 1], [2, 3], [4], [5]]
    assert plan_workers(range(6), per_worker=4) == [[0, 1, 2, 3]]
    assert plan_workers([5]) == [[5]]
    assert plan_workers(range(7)) == [[0, 1], [2, 3], [4, 5]]
    assert plan_workers([3, 1, 2, 2, 0]) == [[0, 1], [2, 3]]
    assert plan_workers([]) == []
    with pytest.raises(ValueError):
        plan_workers(range(6), 0)
    assert slots_of(range(18, 24), 2) == [[18, 19], [20, 21], [22, 23]]


def test_thread_env_sets_every_blas_variable() -> None:
    assert thread_env(2) == {
        "OMP_NUM_THREADS": "2",
        "OPENBLAS_NUM_THREADS": "2",
        "MKL_NUM_THREADS": "2",
        "NUMEXPR_NUM_THREADS": "2",
    }


def test_allowed_cpus_is_a_sorted_subset_of_the_machine() -> None:
    cpus = allowed_cpus()
    assert cpus == sorted(set(cpus))
    assert cpus
    assert all(0 <= c for c in cpus)


def _raw_mask_cpus() -> list[int]:
    """This process's affinity read with ctypes directly (independent of the code under test)."""
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_current = k32.GetCurrentProcess
    get_current.restype = wintypes.HANDLE
    get_mask = k32.GetProcessAffinityMask
    get_mask.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t)]
    get_mask.restype = wintypes.BOOL
    proc, system = ctypes.c_size_t(), ctypes.c_size_t()
    assert get_mask(get_current(), ctypes.byref(proc), ctypes.byref(system))
    return [i for i in range(64) if proc.value >> i & 1]


def _set_mask(pid: int, cpus: list[int]) -> None:
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    k32.SetProcessAffinityMask.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = k32.OpenProcess(0x0200 | 0x1000, False, pid)  # PROCESS_SET_INFORMATION | QUERY_LIMITED
    assert handle, ctypes.get_last_error()
    try:
        mask = sum(1 << c for c in cpus)
        assert k32.SetProcessAffinityMask(handle, mask), ctypes.get_last_error()
    finally:
        k32.CloseHandle(handle)


CHILD = """
import json, os, sys
print(os.getpid(), flush=True)
sys.stdin.readline()
from cad_for_ai.runner import cpu
import ctypes
from ctypes import wintypes
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.GetCurrentProcess.restype = wintypes.HANDLE
f = k32.GetProcessAffinityMask
f.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t)]
f.restype = wintypes.BOOL
p, s = ctypes.c_size_t(), ctypes.c_size_t()
f(k32.GetCurrentProcess(), ctypes.byref(p), ctypes.byref(s))
raw = [i for i in range(64) if p.value >> i & 1]
print(json.dumps({"allowed": cpu.allowed_cpus(), "ctypes": cpu._windows_affinity(), "raw": raw}), flush=True)
"""


@pytest.mark.skipif(not WIN, reason="the Windows affinity mask")
def test_allowed_cpus_equals_a_two_cpu_mask_set_on_a_child_process() -> None:
    """The child reports its own pid (a venv launcher may sit between), the test sets a 2-CPU mask on it, and the
    child's allowed_cpus() (psutil when installed) and the ctypes path both return exactly those two CPUs."""
    two = _raw_mask_cpus()[:2]
    assert len(two) == 2
    with subprocess.Popen(
        [sys.executable, "-c", CHILD], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8"
    ) as proc:
        try:
            assert proc.stdout is not None and proc.stdin is not None
            child_pid = int(proc.stdout.readline())
            _set_mask(child_pid, two)
            proc.stdin.write("go\n")
            proc.stdin.flush()
            report = json.loads(proc.stdout.readline())
            proc.wait(timeout=60)
        finally:
            kill_tree(proc.pid, proc=proc)
    assert report == {"allowed": two, "ctypes": two, "raw": two}


def test_allowed_cpus_without_any_affinity_api_falls_back_to_the_cpu_count(monkeypatch: pytest.MonkeyPatch) -> None:
    """macOS: psutil.Process has no cpu_affinity and os has no sched_getaffinity; no AttributeError escapes."""
    fake_psutil = types.ModuleType("psutil")

    class _Process:  # no cpu_affinity attribute, as on macOS
        pass

    fake_psutil.Process = _Process  # type: ignore[attr-defined]
    fake_psutil.Error = Exception  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "psutil", fake_psutil)
    monkeypatch.delattr(os, "sched_getaffinity", raising=False)
    monkeypatch.delattr(os, "sched_setaffinity", raising=False)
    monkeypatch.setattr(cpu, "_WIN", False)
    assert allowed_cpus() == list(range(os.cpu_count() or 1))
    monkeypatch.setitem(sys.modules, "psutil", None)  # psutil not installed at all
    assert allowed_cpus() == list(range(os.cpu_count() or 1))
    assert cpu.pin_current_process([0]) is False


PIN_CHILD = """
import json, sys
from cad_for_ai.runner.cpu import allowed_cpus, pin_current_process
target = int(sys.argv[1])
ok = pin_current_process([target])
print(json.dumps({"ok": ok, "now": allowed_cpus()}))
"""


def test_pin_current_process_in_a_child() -> None:
    """A child pins itself to one CPU of its affinity; its affinity is then exactly that CPU (macOS: False)."""
    target = allowed_cpus()[-1]
    out = subprocess.run(
        [sys.executable, "-c", PIN_CHILD, str(target)], capture_output=True, text=True, timeout=60, check=True
    )
    report = json.loads(out.stdout)
    if sys.platform == "darwin":
        assert report["ok"] is False
    else:
        assert report == {"ok": True, "now": [target]}


TREE = """
import os, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
print(os.getpid(), child.pid, flush=True)
time.sleep(60)
"""


def test_kill_tree_kills_a_process_and_its_grandchild() -> None:
    with subprocess.Popen([sys.executable, "-c", TREE], stdout=subprocess.PIPE, text=True) as proc:
        try:
            assert proc.stdout is not None
            own, grandchild = (int(x) for x in proc.stdout.readline().split())
            assert pid_alive(own) and pid_alive(grandchild)
            t0 = time.monotonic()
            assert kill_tree(proc.pid, proc=proc)
            deadline = time.monotonic() + 5
            while (pid_alive(own) or pid_alive(grandchild)) and time.monotonic() < deadline:
                time.sleep(0.05)
            assert not pid_alive(own) and not pid_alive(grandchild)
            assert time.monotonic() - t0 < 5
        finally:
            kill_tree(proc.pid, proc=proc)
    assert not pid_alive(None) and not pid_alive(-1)


def test_memory_is_known_on_the_ci_platforms() -> None:
    found = cpu.memory_mb()
    assert found is not None
    total, available = found
    assert total > 0 and 0 < available <= total
