"""Owner-only secret files (serve/keyfile.py, section 5.4): POSIX mode 0600 in a 0700 directory, Windows a protected
DACL with one ACE for the current user; a plain file fails the same check (negative control)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from cad_for_ai.serve import keyfile


def test_write_private_is_owner_only(tmp_path: Path) -> None:
    """The bytes round-trip, an older file is replaced, no temporary file is left, and owner_only holds."""
    path = tmp_path / "state" / "daemons" / "k.json"
    keyfile.write_private(path, b'{"authkey": "00"}')
    keyfile.write_private(path, b'{"authkey": "ff"}')
    assert path.read_bytes() == b'{"authkey": "ff"}'
    assert [p.name for p in path.parent.iterdir()] == ["k.json"]
    assert keyfile.owner_only(path)
    if sys.platform != "win32":
        assert (os.stat(path).st_mode & 0o777) == 0o600
        assert (os.stat(path.parent).st_mode & 0o777) == 0o700


def test_plain_file_is_not_owner_only(tmp_path: Path) -> None:
    """A file written without write_private keeps the inherited ACL (Windows) or mode 0644 (POSIX): not owner-only."""
    path = tmp_path / "plain.json"
    path.write_bytes(b"{}")
    if sys.platform != "win32":
        os.chmod(path, 0o644)
    assert not keyfile.owner_only(path)
