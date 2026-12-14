"""Run one native Windows engine in a private job while preserving the launcher's pipes."""

from __future__ import annotations

import _winapi
import ctypes as c
import os
import subprocess
import sys
from contextlib import ExitStack
from ctypes import wintypes as w
from pathlib import Path

_kernel = c.WinDLL("kernel32", use_last_error=True)

CREATE_SUSPENDED = 0x4
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class _BasicLimits(c.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", c.c_longlong),
        ("PerJobUserTimeLimit", c.c_longlong),
        ("LimitFlags", w.DWORD),
        ("MinimumWorkingSetSize", c.c_size_t),
        ("MaximumWorkingSetSize", c.c_size_t),
        ("ActiveProcessLimit", w.DWORD),
        ("Affinity", c.c_size_t),
        ("PriorityClass", w.DWORD),
        ("SchedulingClass", w.DWORD),
    ]


class _ExtendedLimits(c.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", c.c_ulonglong * 6),
        ("ProcessMemoryLimit", c.c_size_t),
        ("JobMemoryLimit", c.c_size_t),
        ("PeakProcessMemoryUsed", c.c_size_t),
        ("PeakJobMemoryUsed", c.c_size_t),
    ]


def _function(name, result, *params):
    fn = getattr(_kernel, name)
    fn.restype = result
    fn.argtypes = params
    return fn


_create_job = _function("CreateJobObjectW", w.HANDLE, c.c_void_p, w.LPCWSTR)
_set_limits = _function("SetInformationJobObject", w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD)
_assign = _function("AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)
_resume = _function("ResumeThread", w.DWORD, w.HANDLE)
_query_path = _function("QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))


def _wrapper(stack: ExitStack) -> int | None:
    """A pip console entry point may itself be an exe waiting on this interpreter.
    If the client kills that wrapper, return immediately to close our job.
    """
    entry = Path(sys.prefix) / "Scripts" / "cadforai.exe"
    if not entry.is_file():
        return None
    try:
        handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, os.getppid())
        stack.callback(_winapi.CloseHandle, handle)
        size = w.DWORD(32768)
        path = c.create_unicode_buffer(size.value)
        if _query_path(handle, 0, path, c.byref(size)) and os.path.samefile(path.value, entry):
            return handle
    except OSError:
        pass
    return None


def _startup(stack: ExitStack) -> subprocess.STARTUPINFO:
    """Only duplicate the three protocol streams. The job handle must stay private."""
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESTDHANDLES
    process = _winapi.GetCurrentProcess()
    handles = []
    for field, number in (
        ("hStdInput", _winapi.STD_INPUT_HANDLE),
        ("hStdOutput", _winapi.STD_OUTPUT_HANDLE),
        ("hStdError", _winapi.STD_ERROR_HANDLE),
    ):
        handle = _winapi.GetStdHandle(number)
        if handle is None:
            setattr(si, field, 0)
            continue
        copy = _winapi.DuplicateHandle(process, handle, process, 0, True, _winapi.DUPLICATE_SAME_ACCESS)
        stack.callback(_winapi.CloseHandle, copy)
        setattr(si, field, copy)
        handles.append(copy)
    si.lpAttributeList = {"handle_list": handles}
    return si


def run(argv: list[str]) -> int:
    """Assign the suspended process before it can create workers. Closing the job terminates all descendants."""
    with ExitStack() as stack:
        wrapper = _wrapper(stack)
        job = _create_job(None, None)
        if not job:
            raise c.WinError(c.get_last_error())
        stack.callback(_winapi.CloseHandle, job)
        limits = _ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not _set_limits(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, c.byref(limits), c.sizeof(limits)):
            raise c.WinError(c.get_last_error())
        with ExitStack() as pipes:
            process, thread, _, _ = _winapi.CreateProcess(
                argv[0], subprocess.list2cmdline(argv), None, None, True, CREATE_SUSPENDED, None, None, _startup(pipes)
            )
        stack.callback(_winapi.CloseHandle, process)
        stack.callback(_winapi.CloseHandle, thread)
        if not _assign(job, process):
            error = c.WinError(c.get_last_error())
            _winapi.TerminateProcess(process, 3)
            raise error
        if _resume(thread) == 0xFFFFFFFF:
            raise c.WinError(c.get_last_error())
        handles = [process] if wrapper is None else [process, wrapper]
        if _winapi.WaitForMultipleObjects(handles, False) != _winapi.WAIT_OBJECT_0:
            return 3
        return _winapi.GetExitCodeProcess(process)
