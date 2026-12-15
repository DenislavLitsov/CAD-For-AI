"""Silence on file descriptor 1 (sections 5.1 and 7.6): no op writes to stdout while its first example runs, and
the CLI's protected stdout keeps one JSON line even when an op prints."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.plugins import contract
from cad_for_ai.testing.contract import op_names

OPS = op_names()


@pytest.mark.parametrize("name", OPS)
def test_first_example_writes_nothing_to_fd1(name: str, ws: Any) -> None:
    """print(), os.write(1, ...) and C-level writes during the run are all captured and must be empty."""
    spec = contract.spec_of(name)
    examples = [ex for ex in spec.examples if not contract._manual(ex)]
    if not examples:
        pytest.skip("no runnable example")
    missing = contract._missing_requirement(spec)
    if missing:
        pytest.skip(f"{name} needs {missing}")
    example = examples[0]
    record = contract.run_example(
        spec, example.params, workspace=Path(ws.root), setup=example.setup, result_from=example.result_from
    )
    assert record.stdout == b""


def test_cli_keeps_one_json_line_when_an_op_prints(tmp_path: Path) -> None:
    """A workspace plugin op that prints and writes to descriptor 1: the CLI's stdout is still exactly one JSON
    envelope (the noise goes to stderr)."""
    plugins = tmp_path / "cadforai_plugins"
    plugins.mkdir()
    (plugins / "noisy.py").write_text(
        textwrap.dedent(
            '''
            from __future__ import annotations

            import os

            from cad_for_ai.plugin import Metric, op


            @op("x.noisy.op", version="0.1.0", returns={"v_mm": Metric("mm", "a length")}, examples=[{"params": {}}])
            def noisy() -> dict:
                """An op that prints."""
                print("noise from print")
                os.write(1, b"noise from fd 1\\n")
                return {"v_mm": 1.0}
            '''
        ),
        encoding="utf-8",
    )
    env = dict(os.environ, CADFORAI_WORKSPACE=str(tmp_path), CADFORAI_DAEMON="off")
    done = subprocess.run(
        [sys.executable, "-m", "cad_for_ai", "x.noisy.op"], capture_output=True, env=env, timeout=300, check=False
    )
    lines = done.stdout.decode("utf-8").strip().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["data"]["v_mm"] == 1
    assert b"noise from print" in done.stderr and b"noise from fd 1" in done.stderr
