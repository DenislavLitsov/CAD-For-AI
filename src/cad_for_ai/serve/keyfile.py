"""Owner-only files for secrets (the daemon's authkey, section 5.4).

POSIX: the file is created with mode 0600 (os.open with O_EXCL under a temporary name, then os.replace), in a
directory of mode 0700. Windows: the temporary file gets an explicit, protected DACL with one ACE granting the
current user full control (SetNamedSecurityInfoW through ctypes, argtypes and restype set) before the secret is
written, so no inherited ACE of %LOCALAPPDATA% applies. `owner_only(path)` checks either form (the tests use it).
"""

from __future__ import annotations

import contextlib
import os
import secrets
import sys
from pathlib import Path
from typing import Any

__all__ = ["owner_only", "private_dir", "write_private"]

_FILE_ALL_ACCESS = 0x001F01FF
_TOKEN_QUERY = 0x0008
_TOKEN_USER = 1
_SE_FILE_OBJECT = 1
_DACL_SECURITY_INFORMATION = 0x00000004
_PROTECTED_DACL_SECURITY_INFORMATION = 0x80000000
_SE_DACL_PROTECTED = 0x1000
_ACL_REVISION = 2
_ACCESS_ALLOWED_ACE_TYPE = 0
_ACL_SIZE_INFORMATION = 2


def private_dir(path: Path) -> Path:
    """Create `path` (and parents) for owner-only files: mode 0700 on POSIX, an owner-only DACL on Windows."""
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        with contextlib.suppress(OSError):
            _win_restrict(path)
    else:
        os.chmod(path, 0o700)
    return path


def write_private(path: Path, data: bytes, *, private_parent: bool = True) -> Path:
    """Write an owner-only file. Keep a shared config directory's ACL intact when requested.

    On Windows, replacing the ACL of an existing parent can revoke inherited access to adjacent
    settings and locks. Use a private parent only for a dedicated secrets directory.
    """
    if private_parent:
        private_dir(path.parent)
    else:
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        if sys.platform == "win32":
            os.close(fd)
            fd = -1
            _win_restrict(tmp)
            with open(tmp, "wb") as fh:
                fh.write(data)
        else:
            with os.fdopen(fd, "wb") as fh:
                fd = -1
                fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise
    return path


def owner_only(path: Path) -> bool:
    """True when only the current user may access `path`: POSIX mode without group or other bits and owned by
    this user; Windows a protected DACL whose single ACE allows the current user."""
    if sys.platform == "win32":
        return _win_owner_only(path)
    st = os.stat(path)
    return (st.st_mode & 0o077) == 0 and st.st_uid == os.geteuid()


# ---------------------------------------------------------------------------------------------------------------
# Windows security descriptors (ctypes)


def _api() -> Any:
    import ctypes
    from ctypes import wintypes

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    p = ctypes.c_void_p
    advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi.OpenProcessToken.restype = wintypes.BOOL
    advapi.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi.GetTokenInformation.restype = wintypes.BOOL
    advapi.GetLengthSid.argtypes = [p]
    advapi.GetLengthSid.restype = wintypes.DWORD
    advapi.InitializeAcl.argtypes = [p, wintypes.DWORD, wintypes.DWORD]
    advapi.InitializeAcl.restype = wintypes.BOOL
    advapi.AddAccessAllowedAce.argtypes = [p, wintypes.DWORD, wintypes.DWORD, p]
    advapi.AddAccessAllowedAce.restype = wintypes.BOOL
    advapi.SetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, p, p, p, p]
    advapi.SetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.DWORD,
        p,
        p,
        ctypes.POINTER(p),
        p,
        ctypes.POINTER(p),
    ]
    advapi.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi.GetSecurityDescriptorControl.argtypes = [p, ctypes.POINTER(wintypes.WORD), ctypes.POINTER(wintypes.DWORD)]
    advapi.GetSecurityDescriptorControl.restype = wintypes.BOOL
    advapi.GetAclInformation.argtypes = [p, p, wintypes.DWORD, ctypes.c_int]
    advapi.GetAclInformation.restype = wintypes.BOOL
    advapi.GetAce.argtypes = [p, wintypes.DWORD, ctypes.POINTER(p)]
    advapi.GetAce.restype = wintypes.BOOL
    advapi.EqualSid.argtypes = [p, p]
    advapi.EqualSid.restype = wintypes.BOOL
    kernel.GetCurrentProcess.argtypes = []
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [p]
    kernel.LocalFree.restype = p
    return ctypes, wintypes, advapi, kernel


def _win_user_sid() -> Any:
    """A buffer holding the current user's SID (from the process token)."""
    ctypes, wintypes, advapi, kernel = _api()
    token = wintypes.HANDLE()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), _TOKEN_QUERY, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size = wintypes.DWORD(0)
        advapi.GetTokenInformation(token, _TOKEN_USER, None, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, _TOKEN_USER, buf, size, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(token)
    psid = ctypes.cast(buf, ctypes.POINTER(ctypes.c_void_p))[0]
    length = advapi.GetLengthSid(psid)
    return ctypes.create_string_buffer(ctypes.string_at(psid, length), length)


def _win_restrict(path: Path) -> None:
    """Replace the DACL of `path` by one protected ACE: the current user, full control."""
    ctypes, _wintypes, advapi, _kernel = _api()
    sid = _win_user_sid()
    size = 8 + 8 + len(sid.raw) + 8  # ACL header + ACCESS_ALLOWED_ACE without its SidStart + SID + slack
    acl = ctypes.create_string_buffer(size)
    if not advapi.InitializeAcl(acl, size, _ACL_REVISION):
        raise ctypes.WinError(ctypes.get_last_error())
    if not advapi.AddAccessAllowedAce(acl, _ACL_REVISION, _FILE_ALL_ACCESS, sid):
        raise ctypes.WinError(ctypes.get_last_error())
    info = _DACL_SECURITY_INFORMATION | _PROTECTED_DACL_SECURITY_INFORMATION
    err = advapi.SetNamedSecurityInfoW(str(path), _SE_FILE_OBJECT, info, None, None, acl, None)
    if err != 0:
        raise ctypes.WinError(err)


def _win_owner_only(path: Path) -> bool:
    ctypes, wintypes, advapi, kernel = _api()
    dacl = ctypes.c_void_p()
    sd = ctypes.c_void_p()
    err = advapi.GetNamedSecurityInfoW(
        str(path), _SE_FILE_OBJECT, _DACL_SECURITY_INFORMATION, None, None, ctypes.byref(dacl), None, ctypes.byref(sd)
    )
    if err != 0:
        raise ctypes.WinError(err)
    try:
        if not dacl.value:
            return False  # a NULL DACL grants everyone everything
        control = wintypes.WORD()
        revision = wintypes.DWORD()
        if not advapi.GetSecurityDescriptorControl(sd, ctypes.byref(control), ctypes.byref(revision)):
            raise ctypes.WinError(ctypes.get_last_error())
        counts = (wintypes.DWORD * 3)()  # AceCount, AclBytesInUse, AclBytesFree
        if not advapi.GetAclInformation(dacl, counts, ctypes.sizeof(counts), _ACL_SIZE_INFORMATION):
            raise ctypes.WinError(ctypes.get_last_error())
        if not (control.value & _SE_DACL_PROTECTED) or counts[0] != 1:
            return False
        ace = ctypes.c_void_p()
        if not advapi.GetAce(dacl, 0, ctypes.byref(ace)):
            raise ctypes.WinError(ctypes.get_last_error())
        if ctypes.string_at(ace.value, 1)[0] != _ACCESS_ALLOWED_ACE_TYPE:
            return False
        ace_sid = ctypes.c_void_p(ace.value + 8)  # ACE_HEADER (4 bytes) + ACCESS_MASK (4 bytes), then the SID
        return bool(advapi.EqualSid(ace_sid, _win_user_sid()))
    finally:
        kernel.LocalFree(sd)
