"""Performance budgets of section 5.4 owned by the core (marker `slow`, CI lane "budgets"): `cadforai ops` with a
warm manifest < 0.3 s and a cached call < 0.2 s (4.12 "CLI under 0.2 s"). As for the import budget of test_cli.py,
each run is a fresh interpreter timed from the first import of the CLI to the end of main(), so process start-up
(about 20 ms on the ubuntu runner, several times that on Windows, plus the console-script launcher there) is
excluded; best of 3 after a warm-up run that writes the manifest, the bytecode (into a private prefix) and the cache
entry. The workspace holds no file plugins: they are executed by every CLI process (never kept in the manifest), so
their own import cost is the plugin's. The cached call uses a `--plugin` file op that imports only the core, the
cacheable stand-in for a built-in op whose module costs nothing to import.

5.4 sets these budgets for the ubuntu CI runner. The cached-call budget is checked on Linux only: on Windows the
same path measured about 0.25 s, the imports of the CLI and the runtime alone taking about 0.17 s there."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytestmark = pytest.mark.slow

TIMED = textwrap.dedent(
    """
    import sys, time
    t = time.perf_counter()
    from cad_for_ai.cli.main import main
    code = main(sys.argv[1:])
    dt = time.perf_counter() - t
    heavy = [m for m in ("numpy", "scipy", "manifold3d", "trimesh", "OCP", "build123d", "psutil") if m in sys.modules]
    ops = [m for m in sys.modules if m.startswith("cad_for_ai.ops.")]
    print("BUDGET", dt, code, ",".join(heavy) or "-", ",".join(ops) or "-", file=sys.stderr)
    """
)

PLUGIN = textwrap.dedent(
    '''
    """A cacheable op whose module imports only the core."""

    from __future__ import annotations

    from cad_for_ai.core.op import Metric, op
    from cad_for_ai.core.types import PosLength


    @op("x.budget.square", version="1.0.0", returns={"area_mm2": Metric("mm2", "size_mm squared")})
    def square(size_mm: PosLength = 1.0) -> dict:
        """The area of a square.

        Args:
            size_mm: the edge.
        """
        return {"area_mm2": size_mm * size_mm}
    '''
)


def _env(tmp_path: Path) -> dict[str, str]:
    env = dict(os.environ)
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    env["PYTHONPYCACHEPREFIX"] = str(tmp_path / "pycache")  # compiled once, never into the source tree
    env["CADFORAI_DAEMON"] = "off"
    env.pop("CADFORAI_PLUGIN_PATH", None)
    return env


def _timed(args: list[str], tmp_path: Path, runs: int = 3) -> tuple[list[float], list[str]]:
    times: list[float] = []
    lines: list[str] = []
    env = _env(tmp_path)
    for i in range(runs + 1):  # the first run warms the manifest, the bytecode and the cache
        proc = subprocess.run(
            [sys.executable, "-c", TIMED, *args],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        line = [x for x in proc.stderr.splitlines() if x.startswith("BUDGET ")]
        assert proc.returncode == 0 and line, proc.stderr[-3000:]
        _, dt, code, heavy, ops = line[-1].split()
        assert code == "0", proc.stdout
        if i:  # warm runs: nothing heavy, and no op module (the cold build imports them all)
            assert (heavy, ops) == ("-", "-"), (heavy, ops)
            times.append(float(dt))
            lines.append(proc.stdout)
    return times, lines


def test_cadforai_ops_with_a_warm_manifest_takes_less_than_0_3_s(tmp_path: Path) -> None:
    times, lines = _timed(["ops"], tmp_path)
    assert all(text.startswith("io ") for text in lines), lines[0][:200]
    assert min(times) < 0.3, times


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="5.4 sets this budget for the ubuntu CI runner")
def test_a_cached_call_takes_less_than_0_2_s(tmp_path: Path) -> None:
    plugin = tmp_path / "budget.py"
    plugin.write_text(PLUGIN, encoding="utf-8")
    times, lines = _timed(["x.budget.square", "size_mm=3", "--plugin", str(plugin)], tmp_path)
    for text in lines:
        assert '"cached":true' in text and '"area_mm2":9' in text, text
    assert min(times) < 0.2, times
