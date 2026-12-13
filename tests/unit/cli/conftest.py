"""Fixtures of the CLI tests: an isolated per-user cache and workspace for every test, the x.clitest.* plugin written
once per session, a temporary registry for in-process calls, and `cli(...)`, which runs `python -m cad_for_ai` in a
subprocess and returns (exit code, stdout bytes, stderr text)."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.plugins.loader import load_file

PLUGIN_SOURCE = textwrap.dedent(
    '''
    """Test ops for the CLI tests: echo, verdicts, error codes, a printing op and a slow op."""

    from __future__ import annotations

    import os
    import time

    from cad_for_ai.plugin import CadError, Check, Length, Metric, Result, op


    @op(
        "x.clitest.echo",
        version="1.0.0",
        returns={"length_mm": Metric("mm", "the value_mm given"), "label": Metric("str", "the label given")},
    )
    def echo(value_mm: Length = 1.0, label: str = "") -> dict:
        """Return its inputs as metrics.

        Args:
            value_mm: a length, echoed as length_mm.
            label: a string, echoed as label.
        """
        return {"length_mm": value_mm, "label": label}


    @op("x.clitest.verdict", version="1.0.0", returns={"value": Metric("count", "the value checked")})
    def verdict(value: int = 0, limit: int = 0) -> Result:
        """Check value <= limit.

        Args:
            value: the value.
            limit: the limit.
        """
        return Result(data={"value": value}, checks=[Check("clitest.value", value, limit)])


    @op("x.clitest.fail", version="1.0.0", returns={"value": Metric("count", "never")}, cacheable=False)
    def fail(code: str = "E_INTERNAL") -> dict:
        """Raise a CadError with the given code.

        Args:
            code: the error code.
        """
        raise CadError(code, "asked to fail", "do not ask")


    @op("x.clitest.noisy", version="1.0.0", returns={"value": Metric("count", "1")}, cacheable=False)
    def noisy() -> dict:
        """Print to stdout through Python and through file descriptor 1."""
        print("noise from print")
        os.write(1, b"noise from fd 1\\n")
        return {"value": 1}


    @op("x.clitest.slow", version="1.0.0", returns={"slept_s": Metric("s", "seconds slept")}, cacheable=False)
    def slow(seconds: float = 0.5) -> dict:
        """Sleep.

        Args:
            seconds: how long.
        """
        time.sleep(seconds)
        return {"slept_s": seconds}
    '''
)


@pytest.fixture(autouse=True)
def cli_ws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A private cache dir and workspace on top of tests/conftest.py's isolation; the test runs inside it."""
    cache = tmp_path / "user"
    cache.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(cache))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    if sys.platform == "darwin":
        monkeypatch.setenv("HOME", str(cache))
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("CADFORAI_WORKSPACE", ws.as_posix())
    monkeypatch.setenv("CADFORAI_DAEMON", "off")
    monkeypatch.delenv("CADFORAI_PLUGIN_PATH", raising=False)
    monkeypatch.chdir(ws)
    return ws


@pytest.fixture(scope="session")
def cli_plugin(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The x.clitest.* plugin file (one path per test session)."""
    path = tmp_path_factory.mktemp("clitest_plugin") / "clitest.py"
    path.write_text(PLUGIN_SOURCE, encoding="utf-8")
    return path


@pytest.fixture
def reg(tmp_path: Path, cli_plugin: Path) -> Iterator[Registry]:
    """A temporary registry holding the x.clitest.* ops for in-process calls."""
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "manifests")
    with use_registry(registry):
        record = load_file(cli_plugin)
        assert record.status == "ok", record
        yield registry


@pytest.fixture
def cli() -> Callable[..., tuple[int, bytes, str]]:
    """Run `python -m cad_for_ai *args` (stdin from `input`) with the test's environment."""

    def run(*args: str, input: bytes | None = None, timeout: float = 180) -> tuple[int, bytes, str]:
        proc = subprocess.run(
            [sys.executable, "-m", "cad_for_ai", *args],
            input=input,
            capture_output=True,
            timeout=timeout,
            env=dict(os.environ),
            check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr.decode("utf-8", "replace")

    return run
