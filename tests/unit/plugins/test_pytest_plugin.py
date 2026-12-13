"""cad_for_ai.testing.pytest_plugin, run by pytest in a fresh interpreter on a small plugin project: the `ws`
fixture, per-test isolation, --update-golden, the markers, and the loading of cadforai_plugins/ next to the
tests."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

from cad_for_ai.plugins import scaffold

TESTS = """
from __future__ import annotations

import os

import pytest

from cad_for_ai.testing import call


def test_ws_fixture_is_isolated(ws, tmp_path) -> None:
    assert os.environ["CADFORAI_WORKSPACE"] == ws.root.as_posix()
    assert os.environ["CADFORAI_MAX_WORKERS"] == "2"


def test_the_plugin_is_loaded() -> None:
    assert call("x.belt.length", a_mm=3, b_mm=4).data["hypotenuse_mm"] == pytest.approx(5.0)


def test_update_golden_option(update_golden, request) -> None:
    assert update_golden is request.config.getoption("update_golden")


@pytest.mark.brep
@pytest.mark.slow
def test_markers_are_registered() -> None:
    pass
"""


def _pytest(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"}
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "cad_for_ai.testing.pytest_plugin",
        "-p",
        "no:cacheprovider",
        "--strict-markers",
        f"--rootdir={root}",
        *args,
    ]
    return subprocess.run(cmd, cwd=root, env=env, capture_output=True, timeout=600, check=False)


def test_plugin_project_runs_with_the_pytest_plugin(tmp_path: Path) -> None:
    """Four tests pass with the plugin and --strict-markers; with --update-golden the option reads True."""
    scaffold.new_plugin("x.belt.length", kind="calc", dest=tmp_path)
    tests = tmp_path / "cadforai_plugins" / "test_project.py"
    tests.write_text(textwrap.dedent(TESTS), encoding="utf-8")
    done = _pytest(tmp_path, str(tests))
    assert done.returncode == 0, done.stdout.decode("utf-8", "replace")[-800:]
    assert b"4 passed" in done.stdout
    again = _pytest(tmp_path, str(tests), "--update-golden", "-k", "update_golden")
    assert again.returncode == 0, again.stdout.decode("utf-8", "replace")[-800:]
