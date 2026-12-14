"""Per-user directories and on-disk ids (section 4.11); no platformdirs dependency.

- config: Windows %APPDATA%/cadforai; macOS ~/Library/Application Support/cadforai; Linux
  $XDG_CONFIG_HOME/cadforai (default ~/.config).
- cache: Windows %LOCALAPPDATA%/cadforai/cache; macOS ~/Library/Caches/cadforai; Linux $XDG_CACHE_HOME/cadforai
  (default ~/.cache).
- data: Windows %LOCALAPPDATA%/cadforai; macOS ~/Library/Application Support/cadforai; Linux
  $XDG_DATA_HOME/cadforai (default ~/.local/share).
- state: Windows %LOCALAPPDATA%/cadforai/state; macOS ~/Library/Application Support/cadforai/state; Linux
  $XDG_STATE_HOME/cadforai (default ~/.local/state).

Every stored path goes through `fs_id`, so no ":" ever reaches the filesystem (on Windows "r:91ab03c4.json" names
drive R:, and a raw open of a name with ":" creates an NTFS alternate data stream). The directories are computed,
never created here.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

__all__ = ["APP_DIR", "cache_dir", "config_dir", "data_dir", "fs_id", "posix_rel", "state_dir"]

APP_DIR = "cadforai"
_ID_RE = re.compile(r"^([a-z]+)[:-]([0-9a-f]{8,64})$")


def fs_id(id: str) -> str:
    """The on-disk form of an id: "r:91ab03c4" -> "r-91ab03c4", "j:..." -> "j-..."; an id already in disk form is
    returned unchanged. Anything else raises ValueError (a stored path must never carry ':', '/' or '\\')."""
    match = _ID_RE.match(id) if isinstance(id, str) else None
    if match is None:
        raise ValueError(f"not a result or job id: {id!r} (expected <letter>:<8-64 hex digits>)")
    return f"{match.group(1)}-{match.group(2)}"


def _platform() -> str:
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def _env_dir(name: str, default: Path) -> Path:
    """An XDG-style directory variable: used only when set to an absolute path (the XDG rule), else `default`."""
    # A Flatpak host rewrites XDG_* to the app's private sandbox. Local viewer and agent processes share
    # the user's host directories, including on versions that omit HOST_XDG_STATE_HOME.
    if os.environ.get("FLATPAK_ID"):
        name = f"HOST_{name}"
    value = os.environ.get(name, "")
    if value and os.path.isabs(value):
        return Path(value)
    return default


def _windows_base(name: str, fallback: tuple[str, ...]) -> Path:
    value = os.environ.get(name, "")
    if value:
        return Path(value)
    return Path.home().joinpath(*fallback)


def config_dir() -> Path:
    """The per-user config directory (holds config.json and profiles/)."""
    plat = _platform()
    if plat == "windows":
        return _windows_base("APPDATA", ("AppData", "Roaming")) / APP_DIR
    if plat == "macos":
        return Path.home() / "Library" / "Application Support" / APP_DIR
    return _env_dir("XDG_CONFIG_HOME", Path.home() / ".config") / APP_DIR


def cache_dir() -> Path:
    """The per-user cache directory (manifest-<key16>.json, cpu/ lease files)."""
    plat = _platform()
    if plat == "windows":
        return _windows_base("LOCALAPPDATA", ("AppData", "Local")) / APP_DIR / "cache"
    if plat == "macos":
        return Path.home() / "Library" / "Caches" / APP_DIR
    return _env_dir("XDG_CACHE_HOME", Path.home() / ".cache") / APP_DIR


def data_dir() -> Path:
    """The per-user data directory (the default workspace is <data dir>/workspace)."""
    plat = _platform()
    if plat == "windows":
        return _windows_base("LOCALAPPDATA", ("AppData", "Local")) / APP_DIR
    if plat == "macos":
        return Path.home() / "Library" / "Application Support" / APP_DIR
    return _env_dir("XDG_DATA_HOME", Path.home() / ".local" / "share") / APP_DIR


def state_dir() -> Path:
    """The per-user state directory (daemons/<hash16>.json)."""
    plat = _platform()
    if plat == "windows":
        return _windows_base("LOCALAPPDATA", ("AppData", "Local")) / APP_DIR / "state"
    if plat == "macos":
        return Path.home() / "Library" / "Application Support" / APP_DIR / "state"
    return _env_dir("XDG_STATE_HOME", Path.home() / ".local" / "state") / APP_DIR


def posix_rel(path: str | os.PathLike[str], root: str | os.PathLike[str]) -> str:
    """`path` relative to `root` with forward slashes: the form of every stored and printed path. A path on another
    drive (Windows) has no relative form and is returned absolute, with forward slashes."""
    p = os.path.abspath(os.fspath(path))
    r = os.path.abspath(os.fspath(root))
    try:
        rel = os.path.relpath(p, r)
    except ValueError:
        return p.replace("\\", "/")
    return rel.replace("\\", "/")
