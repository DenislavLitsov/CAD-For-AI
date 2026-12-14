"""Acceptance tests of slice.detect (section 8.12) without a slicer: tools.orca runs tests/data/slicers/
fake_slicer.py, which writes the recorded OrcaSlicer 2.4.2 G-code for the probe; tools.prusa names no program."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.testing import call, envelope

DATA = Path(__file__).resolve().parents[2] / "data" / "slicers"
FAKE = DATA / "fake_slicer.py"


@pytest.fixture
def fake(ws: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """tools.orca runs the fake slicer, tools.prusa is a program that does not exist; returns a scenario setter."""
    root = Path(ws.root)
    root.mkdir(parents=True, exist_ok=True)
    orca = {"exe": Path(sys.executable).as_posix(), "args": [FAKE.as_posix()]}
    tools = {"orca": orca, "prusa": {"exe": "cadforai-no-such-slicer"}}
    (root / "cadforai.json").write_text(json.dumps({"cadforai": 1, "tools": tools}), encoding="utf-8")

    def configure(**scenario: Any) -> Path:
        path = tmp_path / "scenario.json"
        path.write_text(json.dumps(scenario), encoding="utf-8")
        monkeypatch.setenv("FAKE_SLICER_SCENARIO", str(path))
        return path

    configure(probe_gcode=str(DATA / "orca242_cube10.gcode"))
    return configure


def test_found_slicer_version_from_probe_header(fake: Any, tmp_path: Path) -> None:
    """R-slice-0001 (gui_silent): the version 2.4.2 is read from the probe slice's G-code header (the recorded
    OrcaSlicer header), never from --help; the path is the configured program in POSIX form."""
    fake(probe_gcode=str(DATA / "orca242_cube10.gcode"), record=str(tmp_path / "rec"))
    res = call("slice.detect", slicer="orca")
    (row,) = res.data["slicers"]["rows"]
    assert row[0] == "orca" and row[1] == Path(sys.executable).as_posix() and row[2] == "2.4.2"
    assert "project_3mf" in row[3] and "version_tag" in row[3]
    argv = json.loads((tmp_path / "rec" / "argv0.json").read_text(encoding="utf-8"))
    assert "--help" not in argv and argv[-1] == "probe.stl"


def test_missing_slicer_row(fake: Any) -> None:
    """A slicer whose program is not found has a row with a null path and version and no capabilities; auto lists
    both slicers and the summary names the missing one."""
    env = envelope("slice.detect")
    rows = {row[0]: row for row in env["data"]["slicers"]["rows"]}
    assert rows["prusa"] == ["prusa", None, None, []]
    assert rows["orca"][2] == "2.4.2"
    assert env["summary"] == "orca 2.4.2; not found: prusa"


def test_probe_is_cached(fake: Any, tmp_path: Path) -> None:
    """The probe runs once per executable: a second detect reads the cached version (no second run)."""
    fake(probe_gcode=str(DATA / "orca242_cube10.gcode"), record=str(tmp_path / "rec"))
    call("slice.detect", slicer="orca")
    call("slice.detect", slicer="orca")
    assert len(list((tmp_path / "rec").glob("argv*.json"))) == 1


def test_untested_version_warns(fake: Any) -> None:
    """A version outside data/quirks/orca-2.4.json's tested list (2.4.2) warns W_SLICER_UNTESTED."""
    fake(version="2.5.0")
    env = envelope("slice.detect", slicer="orca")
    assert env["data"]["slicers"]["rows"][0][2] == "2.5.0"
    assert "W_SLICER_UNTESTED" in [w["code"] for w in env.get("warn") or []]


def test_failed_probe_warns(fake: Any) -> None:
    """A probe slice that fails (exit -2, no G-code) warns W_SLICER_PROBE and reports the version as unknown."""
    fake(exit=-2, no_output=True)
    env = envelope("slice.detect", slicer="orca", detail="full")
    assert env["data"]["slicers"]["rows"][0][2] == "unknown"
    assert "W_SLICER_PROBE" in [w["code"] for w in env.get("warn") or []]
