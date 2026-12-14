"""Fixtures of the slicer unit tests: a workspace whose tools.orca and tools.prusa run tests/data/slicers/fake_slicer.py
(no slicer needed), configured per test with a scenario."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

DATA = Path(__file__).resolve().parents[2] / "data" / "slicers"
FAKE = DATA / "fake_slicer.py"


@pytest.fixture
def fake_slicer(ws: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Path]:
    """Point tools.orca and tools.prusa of the test workspace at the fake slicer; call the returned function with
    scenario keys (see fake_slicer.py) to set the scenario, which returns the scenario file."""
    root = Path(ws.root)
    root.mkdir(parents=True, exist_ok=True)
    conf = {"exe": Path(sys.executable).as_posix(), "args": [FAKE.as_posix()]}
    config = {"cadforai": 1, "tools": {"orca": conf, "prusa": conf}}
    (root / "cadforai.json").write_text(json.dumps(config), encoding="utf-8")

    def configure(**scenario: Any) -> Path:
        path = tmp_path / "scenario.json"
        path.write_text(json.dumps(scenario), encoding="utf-8")
        monkeypatch.setenv("FAKE_SLICER_SCENARIO", str(path))
        return path

    configure()
    return configure
