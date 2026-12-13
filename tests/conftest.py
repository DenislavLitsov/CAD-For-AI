"""Shared pytest configuration (section 12.2): BLAS thread variables, the isolated workspace fixture `ws`, the
worker cap of every test, per-test isolation, and the automatic skip of `brep` tests without build123d/OCP. Markers
are declared in pyproject.toml. This is the only conftest.py in a shared test directory.

Isolation: every test runs with CADFORAI_WORKSPACE pointing at its own fresh directory (created on first write, so a
test never writes into the repository or the user's default workspace), with every per-user directory of
core/paths.py redirected to fresh ones (config: the user's config.json and profiles never change a test; cache:
manifests and CPU-slot lock files written by tests that touch the real REGISTRY stay out of the user's cache; data
and state: the default workspace and daemon files), and with the session layer (cad.session) restored afterwards.
Windows reads APPDATA and LOCALAPPDATA, Linux the XDG_* variables, macOS the home directory. Tests that need
discovery itself unset CADFORAI_WORKSPACE with monkeypatch.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

# Before anything imports numpy: one BLAS thread per test process (CI also sets them in the job environment).
for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_var, "1")

if TYPE_CHECKING:
    from cad_for_ai.core.workspace import Workspace


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Workspace:
    """An isolated workspace under tmp_path: CADFORAI_WORKSPACE set, one worker, a fresh cache."""
    from cad_for_ai.core.workspace import Workspace

    root = tmp_path / "ws"
    root.mkdir()
    monkeypatch.setenv("CADFORAI_WORKSPACE", root.as_posix())
    monkeypatch.setenv("CADFORAI_WORKERS", "1")
    return Workspace.find(explicit=root)


@pytest.fixture(autouse=True)
def _cpu_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test runs with CADFORAI_MAX_WORKERS=2, so no pool uses more than two workers."""
    monkeypatch.setenv("CADFORAI_MAX_WORKERS", "2")


@pytest.fixture(scope="session", autouse=True)
def _library_caches(tmp_path_factory: pytest.TempPathFactory) -> None:
    """One matplotlib cache per test process: the per-test home and XDG directories below would otherwise make
    matplotlib (used by pyvista) rebuild its font cache in every test."""
    os.environ.setdefault("MPLCONFIGDIR", tmp_path_factory.mktemp("mpl").as_posix())


@pytest.fixture(autouse=True)
def _isolated(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh workspace directory and fresh per-user config, cache, data and state directories per test; the
    session layer is restored."""
    base = tmp_path_factory.mktemp("iso", numbered=True)
    monkeypatch.setenv("CADFORAI_WORKSPACE", (base / "ws").as_posix())
    if sys.platform == "win32":
        monkeypatch.setenv("APPDATA", (base / "config").as_posix())
        monkeypatch.setenv("LOCALAPPDATA", (base / "local").as_posix())
    elif sys.platform == "darwin":
        home = base / "home"
        home.mkdir()
        monkeypatch.setenv("HOME", home.as_posix())
    else:
        monkeypatch.setenv("XDG_CONFIG_HOME", (base / "config").as_posix())
        for var, sub in (("XDG_CACHE_HOME", "cache"), ("XDG_DATA_HOME", "data"), ("XDG_STATE_HOME", "state")):
            monkeypatch.setenv(var, (base / sub).as_posix())
    from cad_for_ai.core import execute

    saved = execute.session_state()
    yield
    execute.set_session(*saved)


def _missing(modules: tuple[str, ...]) -> bool:
    return any(importlib.util.find_spec(name) is None for name in modules)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip tests marked `brep` when build123d or OCP is not installed (Python 3.10, platforms without OCP wheels)."""
    if not _missing(("OCP", "build123d")):
        return
    skip = pytest.mark.skip(reason="needs build123d/OCP (the brep extra)")
    for item in items:
        if item.get_closest_marker("brep") is not None:
            item.add_marker(skip)
