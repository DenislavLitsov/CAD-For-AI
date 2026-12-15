"""CPU affinity, worker plans and the OS process helpers of the runner (section 5.3, D11).

Workers run on disjoint CPU sets taken from the process affinity, 2 CPUs per worker by default, never all cores of a
shared machine: `os.cpu_count()` and `os.process_cpu_count()` ignore a Windows affinity mask (24 against a 6-CPU
mask), so the affinity is read from psutil, `os.sched_getaffinity` or `GetProcessAffinityMask`. The same module
holds what the pool, the job runner and `core.tools` share: the thread variables BLAS libraries read at start-up,
process pinning, the physical memory size for the pool's memory gate, and the process-tree kill (`taskkill /T /F`
on Windows, `os.killpg` elsewhere). Everything here imports the standard library only; psutil is used when it is
installed (the `affinity` extra) and imported inside the functions.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from typing import Any, Literal

__all__ = [
    "THREAD_VARS",
    "allowed_cpus",
    "kill_tree",
    "max_workers_cap",
    "memory_mb",
    "pid_alive",
    "pin_current_process",
    "pin_process",
    "plan_workers",
    "reap_detached",
    "slots_of",
    "spawn_options",
    "thread_env",
]

# Read by OpenMP, OpenBLAS, MKL and numexpr when their library loads, so they are set in a child's environment at
# creation (before numpy is imported there).
THREAD_VARS: tuple[str, ...] = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS")

_WIN = sys.platform == "win32"
_KERNEL32: Any = None


# ---------------------------------------------------------------------------------------------------------------
# affinity


def _kernel32() -> Any:
    """A private kernel32 handle whose function prototypes (argtypes/restype) are set once and never collide with
    other users of ctypes.windll."""
    global _KERNEL32
    if _KERNEL32 is None:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.argtypes = []
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        k32.GetProcessAffinityMask.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ctypes.c_size_t),
            ctypes.POINTER(ctypes.c_size_t),
        ]
        k32.GetProcessAffinityMask.restype = wintypes.BOOL
        k32.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
        k32.SetProcessAffinityMask.restype = wintypes.BOOL
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.WaitForSingleObject.restype = wintypes.DWORD
        k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
        k32.TerminateProcess.restype = wintypes.BOOL
        _KERNEL32 = k32
    return _KERNEL32


def _mask_bits() -> int:
    import ctypes

    return ctypes.sizeof(ctypes.c_size_t) * 8


def _psutil_affinity() -> list[int] | None:
    try:
        import psutil
    except ImportError:
        return None
    try:
        getter = getattr(psutil.Process(), "cpu_affinity", None)  # absent on macOS
        if getter is None:
            return None
        cpus = getter()
    except (OSError, AttributeError, NotImplementedError, ValueError, psutil.Error):
        return None
    return [int(c) for c in cpus] or None


def _sched_affinity() -> list[int] | None:
    getaffinity = getattr(os, "sched_getaffinity", None)
    if getaffinity is None:
        return None
    try:
        return sorted(int(c) for c in getaffinity(0)) or None
    except OSError:
        return None


def _windows_affinity() -> list[int] | None:
    """The bits of this process's GetProcessAffinityMask (the processor group of the process, at most 64 CPUs)."""
    if not _WIN:
        return None
    import ctypes

    k32 = _kernel32()
    proc_mask = ctypes.c_size_t()
    sys_mask = ctypes.c_size_t()
    if not k32.GetProcessAffinityMask(k32.GetCurrentProcess(), ctypes.byref(proc_mask), ctypes.byref(sys_mask)):
        return None
    return [i for i in range(_mask_bits()) if proc_mask.value >> i & 1] or None


def allowed_cpus() -> list[int]:
    """psutil.Process().cpu_affinity() when psutil imports and the method exists (it does not on macOS); else
    os.sched_getaffinity(0) when it exists (Linux); else on Windows GetProcessAffinityMask via ctypes with
    argtypes/restype set (bits of the process mask); else list(range(os.cpu_count() or 1)) (macOS). Never
    os.process_cpu_count(): on Windows it ignores the affinity mask (measured 24 against a 6-CPU mask)."""
    for probe in (_psutil_affinity, _sched_affinity, _windows_affinity):
        cpus = probe()
        if cpus:
            return sorted(set(cpus))
    return list(range(os.cpu_count() or 1))


def max_workers_cap() -> int | None:
    """CADFORAI_MAX_WORKERS as a positive int (it caps every worker plan), else None."""
    raw = os.environ.get("CADFORAI_MAX_WORKERS", "").strip()
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value >= 1 else None


def slots_of(cpus: Sequence[int], per_slot: int = 2) -> list[list[int]]:
    """The uncapped partition of `cpus` (sorted, unique) into consecutive slots of `per_slot` CPUs; leftover CPUs
    are not used, and fewer CPUs than `per_slot` make one slot of all of them. CPU-slot leases use it."""
    ordered = sorted({int(c) for c in cpus})
    per = max(1, int(per_slot))
    if not ordered:
        return []
    if len(ordered) < per:
        return [ordered]
    return [ordered[i * per : (i + 1) * per] for i in range(len(ordered) // per)]


def plan_workers(
    cpus: Sequence[int], requested: int | Literal["auto"] = "auto", per_worker: int = 2
) -> list[list[int]]:
    """auto: max(1, len(cpus) // per_worker) workers on disjoint CPU sets (6 CPUs -> 3 x 2), capped by
    CADFORAI_MAX_WORKERS; an explicit count splits the CPUs as evenly as possible (also capped)."""
    ordered = sorted({int(c) for c in cpus})
    if not ordered:
        return []
    cap = max_workers_cap()
    if requested == "auto" or requested is None:
        plan = slots_of(ordered, per_worker)
        return plan[:cap] if cap is not None else plan
    if isinstance(requested, bool) or not isinstance(requested, int) or requested < 1:
        raise ValueError(f"plan_workers: requested must be 'auto' or a positive int, got {requested!r}")
    n = min(requested, len(ordered))
    if cap is not None:
        n = min(n, cap)
    base, extra = divmod(len(ordered), n)
    out: list[list[int]] = []
    start = 0
    for i in range(n):
        size = base + (1 if i < extra else 0)
        out.append(ordered[start : start + size])
        start += size
    return out


def _mask_of(cpus: Sequence[int]) -> int | None:
    mask = 0
    for c in cpus:
        if not 0 <= int(c) < _mask_bits():
            return None  # another processor group: one affinity mask cannot express it
        mask |= 1 << int(c)
    return mask or None


def pin_process(pid: int, cpus: Sequence[int]) -> bool:
    """Pin process `pid` to `cpus` (psutil, os.sched_setaffinity or SetProcessAffinityMask); False where pinning is
    unsupported (macOS) or refused."""
    wanted = sorted({int(c) for c in cpus})
    if not wanted:
        return False
    try:
        import psutil
    except ImportError:
        psutil = None  # type: ignore[assignment]
    if psutil is not None:
        try:
            proc = psutil.Process(pid)
            setter = getattr(proc, "cpu_affinity", None)
            if setter is not None:
                setter(wanted)
                return True
        except (OSError, ValueError, NotImplementedError, psutil.Error):
            pass
    setaffinity = getattr(os, "sched_setaffinity", None)
    if setaffinity is not None:
        try:
            setaffinity(pid, wanted)
        except OSError:
            return False
        return True
    if _WIN:
        mask = _mask_of(wanted)
        if mask is None:
            return False
        k32 = _kernel32()
        if pid == os.getpid():
            return bool(k32.SetProcessAffinityMask(k32.GetCurrentProcess(), mask))
        process_set_information, process_query_limited = 0x0200, 0x1000
        handle = k32.OpenProcess(process_set_information | process_query_limited, False, int(pid))
        if not handle:
            return False
        try:
            return bool(k32.SetProcessAffinityMask(handle, mask))
        finally:
            k32.CloseHandle(handle)
    return False


def pin_current_process(cpus: Sequence[int]) -> bool:
    """Pin this process to `cpus` (psutil, os.sched_setaffinity or SetProcessAffinityMask); False where pinning is
    unsupported (macOS)."""
    return pin_process(os.getpid(), cpus)


def thread_env(n: int) -> dict[str, str]:
    """The thread variables (OMP/OPENBLAS/MKL/NUMEXPR_NUM_THREADS) for a child that may use `n` CPUs."""
    value = str(max(1, int(n)))
    return dict.fromkeys(THREAD_VARS, value)


# ---------------------------------------------------------------------------------------------------------------
# memory


def _windows_memory() -> tuple[float, float] | None:
    import ctypes
    from ctypes import wintypes

    class MemoryStatusEx(ctypes.Structure):
        _fields_ = (
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        )

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    func = k32.GlobalMemoryStatusEx
    func.argtypes = [ctypes.POINTER(MemoryStatusEx)]
    func.restype = wintypes.BOOL
    status = MemoryStatusEx()
    status.dwLength = ctypes.sizeof(MemoryStatusEx)
    if not func(ctypes.byref(status)):
        return None
    mb = 1024.0 * 1024.0
    return status.ullTotalPhys / mb, status.ullAvailPhys / mb


def _proc_meminfo() -> tuple[float, float] | None:
    try:
        with open("/proc/meminfo", encoding="utf-8") as fh:
            rows = dict(line.split(":", 1) for line in fh if ":" in line)
        total = float(rows["MemTotal"].split()[0]) / 1024.0
        avail = float(rows.get("MemAvailable", rows["MemTotal"]).split()[0]) / 1024.0
    except (OSError, KeyError, ValueError, IndexError):
        return None
    return total, avail


def _sysconf_memory() -> tuple[float, float] | None:
    try:
        page = os.sysconf("SC_PAGE_SIZE")
        total = os.sysconf("SC_PHYS_PAGES") * page / (1024.0 * 1024.0)
    except (AttributeError, ValueError, OSError):
        return None
    try:
        avail = os.sysconf("SC_AVPHYS_PAGES") * page / (1024.0 * 1024.0)
    except (AttributeError, ValueError, OSError):
        avail = total
    return total, avail


def memory_mb() -> tuple[float, float] | None:
    """(total, available) physical memory in MB from psutil, GlobalMemoryStatusEx, /proc/meminfo or sysconf; None
    when unknown (the pool then has no memory gate)."""
    try:
        import psutil

        vm = psutil.virtual_memory()
        return vm.total / (1024.0 * 1024.0), vm.available / (1024.0 * 1024.0)
    except (ImportError, OSError, AttributeError):
        pass
    if _WIN:
        return _windows_memory()
    return _proc_meminfo() or _sysconf_memory()


# ---------------------------------------------------------------------------------------------------------------
# processes


def _has_console() -> bool:
    if not _WIN:
        return False
    import ctypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetConsoleWindow.argtypes = []
    k32.GetConsoleWindow.restype = ctypes.c_void_p
    return bool(k32.GetConsoleWindow())


def spawn_options(*, new_group: bool = True, no_window: bool | None = None) -> dict[str, Any]:
    """Popen keyword arguments for runner children: on Windows no console window of their own (CREATE_NO_WINDOW,
    by default only when this process has no console, so children of a terminal keep writing to it) and, with
    `new_group`, a new process group (a console Ctrl+C does not reach it); elsewhere a new session, so the
    process-tree kill can use os.killpg."""
    if _WIN:
        flags = 0
        if no_window if no_window is not None else not _has_console():
            flags |= subprocess.CREATE_NO_WINDOW
        if new_group:
            flags |= subprocess.CREATE_NEW_PROCESS_GROUP
        return {"creationflags": flags}
    return {"start_new_session": bool(new_group)}


def reap_detached(proc: subprocess.Popen[Any]) -> None:
    """Wait for this child only, without delaying shutdown of a short-lived CLI parent.

    A long-running MCP server must collect exited jobs even if nobody requests their result.
    Holding the Popen object until wait() completes also releases the Windows process handle.
    """
    import threading

    threading.Thread(target=proc.wait, name=f"cadforai-wait-{proc.pid}", daemon=True).start()


def pid_alive(pid: int | None) -> bool:
    """True while process `pid` exists and has not exited."""
    if not pid or pid <= 0:
        return False
    if _WIN:
        k32 = _kernel32()
        synchronize, query_limited = 0x00100000, 0x1000
        handle = k32.OpenProcess(synchronize | query_limited, False, int(pid))
        if not handle:
            return False
        try:
            return k32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT: still running
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    try:  # a zombie has exited; only its parent's wait() removes it
        with open(f"/proc/{int(pid)}/stat", encoding="utf-8") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


def _children_map() -> Mapping[int, list[int]]:
    """ppid -> child pids from /proc (Linux) or `ps` (other POSIX); empty when unknown."""
    out: dict[int, list[int]] = {}
    if os.path.isdir("/proc"):
        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            try:
                with open(f"/proc/{entry}/stat", encoding="utf-8") as fh:
                    ppid = int(fh.read().rsplit(")", 1)[1].split()[1])
            except (OSError, IndexError, ValueError):
                continue
            out.setdefault(ppid, []).append(int(entry))
        return out
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        text = subprocess.run(
            ["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=10, check=False
        ).stdout
        for line in text.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                out.setdefault(int(parts[1]), []).append(int(parts[0]))
    return out


def _descendants(pid: int) -> list[int]:
    """Every descendant of `pid` (children first), from psutil when installed, else /proc or ps (POSIX)."""
    try:
        import psutil

        return [p.pid for p in psutil.Process(pid).children(recursive=True)]
    except ImportError:
        pass
    except (OSError, psutil.Error):
        return []
    if _WIN:
        return []  # taskkill /T walks the tree itself
    children = _children_map()
    out: list[int] = []
    todo = [pid]
    while todo:
        for child in children.get(todo.pop(), ()):
            if child not in out:
                out.append(child)
                todo.append(child)
    return out


def _terminate_windows(pid: int) -> None:
    k32 = _kernel32()
    process_terminate = 0x0001
    handle = k32.OpenProcess(process_terminate, False, int(pid))
    if handle:
        try:
            k32.TerminateProcess(handle, 1)
        finally:
            k32.CloseHandle(handle)


def kill_tree(pid: int | None, *, timeout_s: float = 5.0, proc: subprocess.Popen[Any] | None = None) -> bool:
    """Kill process `pid` and every descendant (Windows: taskkill /T /F, then TerminateProcess on survivors;
    elsewhere: os.killpg of each process group, then SIGKILL). True when `pid` is gone afterwards. Pass the Popen
    of a child as `proc` so it is reaped (a POSIX zombie otherwise looks alive)."""
    if not pid or pid <= 0:
        return True

    def alive() -> bool:
        if proc is not None:
            return proc.poll() is None
        return pid_alive(pid)

    family = _descendants(pid)
    if _WIN:
        system_root = os.environ.get("SYSTEMROOT") or os.environ.get("WINDIR") or ""
        taskkill = os.path.join(system_root, "System32", "taskkill.exe") if system_root else ""
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(
                [taskkill if os.path.isfile(taskkill) else "taskkill", "/T", "/F", "/PID", str(int(pid))],
                capture_output=True,
                timeout=max(1.0, timeout_s),
                check=False,
                **spawn_options(new_group=False),
            )
        for target in [pid, *family]:
            if pid_alive(target):
                _terminate_windows(target)
    else:
        for target in [pid, *family]:
            with contextlib.suppress(OSError):
                if os.getpgid(target) == target:
                    os.killpg(target, signal.SIGKILL)
            with contextlib.suppress(OSError):
                os.kill(target, signal.SIGKILL)
    deadline = time.monotonic() + max(0.0, timeout_s)
    while alive() and time.monotonic() < deadline:
        time.sleep(0.02)
    return not alive()
