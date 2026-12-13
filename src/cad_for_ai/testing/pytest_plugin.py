"""pytest plugin for plugin projects and other code that tests ops (section 12.2).

Enable it with `pytest -p cad_for_ai.testing.pytest_plugin` (the `addopts` that `cadforai plugin new --package`
writes into pyproject.toml; `cadforai plugin test` passes -p itself), or with `pytest_plugins =
["cad_for_ai.testing.pytest_plugin"]` in a project's top-level conftest.py. It gives every test what this
repository's tests/conftest.py gives its own tests:

- isolation: a fresh workspace (CADFORAI_WORKSPACE) and fresh per-user config, cache, data and state directories
  per test, CADFORAI_MAX_WORKERS=2 and one BLAS thread, so a test never touches the user's workspace or profiles;
- the `ws` fixture: the test's Workspace (one worker);
- `--update-golden` and the `update_golden` fixture (cad_for_ai.testing.golden writes golden files only then);
- the markers brep, slicer, tool, render, mcp, slow and integration; `brep` tests skip without build123d/OCP.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from cad_for_ai.core.workspace import Workspace

__all__ = ["MARKERS", "cadforai_isolated", "pytest_addoption", "pytest_configure", "update_golden", "ws"]

for _var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_var, "1")

MARKERS = {
    "brep": "needs build123d/OCP (skipped without them)",
    "slicer": "runs a live slicer (local only)",
    "tool": "runs an external program (local only)",
    "render": "needs pyvista",
    "mcp": "needs the mcp extra",
    "slow": "performance budgets and long runs",
    "integration": "needs other packages' real ops (runs after merge)",
}


def pytest_addoption(parser: pytest.Parser) -> None:
    """--update-golden: allow cad_for_ai.testing.golden to write golden files."""
    try:
        parser.addoption(
            "--update-golden",
            action="store_true",
            default=False,
            help="write tests/golden/<op>.json from the current examples (CHANGELOG 'results changed' for changes)",
        )
    except ValueError:  # registered already (a conftest.py of the same run)
        pass


def pytest_configure(config: pytest.Config) -> None:
    """Register the markers of section 12.1."""
    for name, doc in MARKERS.items():
        config.addinivalue_line("markers", f"{name}: {doc}")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip tests marked `brep` when build123d or OCP is not installed."""
    if all(importlib.util.find_spec(m) is not None for m in ("OCP", "build123d")):
        return
    skip = pytest.mark.skip(reason="needs build123d/OCP (the brep extra)")
    for item in items:
        if item.get_closest_marker("brep") is not None:
            item.add_marker(skip)


def pytest_collection_finish(session: pytest.Session) -> None:
    """Load the file plugins the tests exercise before they run: the paths of CADFORAI_PLUGIN_PATH (what
    `cadforai plugin test` sets) and every cadforai_plugins/ directory holding collected test files (the
    workspace layout of `cadforai plugin new`). Installed distributions load through their entry points."""
    paths = [p.strip() for p in os.environ.get("CADFORAI_PLUGIN_PATH", "").split(os.pathsep) if p.strip()]
    dirs = sorted(
        {
            str(Path(str(getattr(item, "path", ""))).parent)
            for item in session.items
            if Path(str(getattr(item, "path", ""))).parent.name == "cadforai_plugins"
        }
    )
    if not (paths or dirs):
        return
    from cad_for_ai.plugins.loader import load_plugins

    load_plugins(extra_paths=[*paths, *dirs])


@pytest.fixture(autouse=True)
def cadforai_isolated(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A fresh workspace and fresh per-user directories per test, at most two workers, the session restored."""
    base = tmp_path_factory.mktemp("cadforai", numbered=True)
    monkeypatch.setenv("CADFORAI_WORKSPACE", (base / "ws").as_posix())
    monkeypatch.setenv("CADFORAI_MAX_WORKERS", "2")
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


@pytest.fixture
def ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Workspace:
    """An isolated workspace under tmp_path: CADFORAI_WORKSPACE set, one worker, a fresh cache."""
    from cad_for_ai.core.workspace import Workspace

    root = tmp_path / "ws"
    root.mkdir()
    monkeypatch.setenv("CADFORAI_WORKSPACE", root.as_posix())
    monkeypatch.setenv("CADFORAI_WORKERS", "1")
    return Workspace.find(explicit=root)


@pytest.fixture
def update_golden(request: Any) -> bool:
    """True when this run may write golden files (--update-golden or CADFORAI_UPDATE_GOLDEN=1)."""
    from cad_for_ai.testing.golden import update_requested

    return update_requested(request.config)
