"""Exit-code decoding of lib/slicers/exitcodes.py against the shipped quirks tables and the recorded OrcaSlicer runs
(tests/data/slicers/orca242_minus24.json and orca242_noproj.json, live runs of the repository's cube)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cad_for_ai.core.resources import load_json
from cad_for_ai.lib.slicers import exitcodes

DATA = Path(__file__).resolve().parents[2] / "data" / "slicers"


@pytest.fixture
def orca_table() -> dict:
    return dict(load_json("quirks", "orca-2.4")["exit_codes"])


def test_signed_and_unsigned() -> None:
    """Windows reports -24 as 2^32 - 24 = 4294967272 and an access violation 0xC0000005 as 3221225477, whose signed
    form is 3221225477 - 2^32 = -1073741819."""
    assert exitcodes.signed(4294967272) == -24
    assert exitcodes.unsigned(-24) == 4294967272
    assert exitcodes.signed(3221225477) == -1073741819
    assert exitcodes.signed(0) == 0 and exitcodes.signed(1) == 1


def test_minus_24_decodes_to_tool_failed_with_fix(orca_table: dict) -> None:
    """R-slice-0002: exit -24 / 4294967272 (the recorded run) decodes to E_TOOL_FAILED with fix
    'let slice.run write the 3MF'."""
    record = json.loads((DATA / "orca242_minus24.json").read_text(encoding="utf-8"))
    assert record["returncode"] == 4294967272
    for rc in (record["returncode"], -24):
        info = exitcodes.decode(rc, orca_table, slicer="OrcaSlicer")
        assert info.rc == -24 and info.code == "E_TOOL_FAILED" and not info.ok
        assert info.fix == "let slice.run write the 3MF"
        assert "file version not supported" in info.msg
    assert exitcodes.log_reason(record["log"]).startswith("File Version 2.5.0.0 not supported")


def test_crash_without_project_settings(orca_table: dict) -> None:
    """The recorded crash (no Metadata/project_settings.config) is an access violation: E_TOOL_FAILED naming it;
    an unknown NTSTATUS crash still decodes generically."""
    record = json.loads((DATA / "orca242_noproj.json").read_text(encoding="utf-8"))
    info = exitcodes.decode(record["returncode"], orca_table)
    assert info.code == "E_TOOL_FAILED" and "access violation" in info.msg
    other = exitcodes.decode(0xC00000FD, orca_table)
    assert other.code == "E_TOOL_FAILED" and "stack overflow" in other.msg
    unknown = exitcodes.decode(0xC0001234, {})
    assert "NTSTATUS 0xC0001234" in unknown.msg


def test_success_and_unknown_codes(orca_table: dict) -> None:
    """0 is ok; a code missing from the table is a generic E_TOOL_FAILED naming the code; POSIX truncates -24 to
    232, which decodes like -24."""
    assert exitcodes.decode(0, orca_table).ok
    info = exitcodes.decode(-99, orca_table)
    assert info.code == "E_TOOL_FAILED" and "exit code -99" in info.msg
    assert exitcodes.decode(232, orca_table).fix == "let slice.run write the 3MF"


def test_every_documented_code_has_a_fix(orca_table: dict) -> None:
    """Every failing entry of both shipped tables carries code E_TOOL_*, a message and a fix."""
    prusa = load_json("quirks", "prusa-2")["exit_codes"]
    for table in (orca_table, prusa):
        for key, entry in table.items():
            if entry.get("ok"):
                continue
            assert entry["code"].startswith("E_TOOL_"), key
            assert entry["msg"] and entry["fix"], key


def test_log_reason_lines() -> None:
    """The slicer's own reason: the last matching line of its log."""
    text = "starting\nSlic3r::CLI::run 2652: process not compatible with printer.\n"
    assert exitcodes.log_reason(text) == "process not compatible with printer."
    assert exitcodes.log_reason("got error when validate: Relative extruder addressing requires").startswith(
        "Relative extruder"
    )
    assert exitcodes.log_reason("nothing to see") == ""


def test_failure_error() -> None:
    """failure() joins the decoded meaning, the slicer's reason and what was missing; a run that exits 0 without
    G-code is E_TOOL_NO_OUTPUT."""
    info = exitcodes.decode(-50, {"-50": {"code": "E_TOOL_FAILED", "msg": "nothing to be sliced", "fix": "move it"}})
    err = exitcodes.failure(info, slicer="OrcaSlicer", lacking="no G-code", reason="plate 1: Nothing to be sliced")
    assert err.code == "E_TOOL_FAILED" and err.fix == "move it"
    assert "exited with code -50" in err.msg and "no G-code" in err.msg
    ok = exitcodes.decode(0, {})
    assert exitcodes.failure(ok, slicer="OrcaSlicer", lacking="no G-code").code == "E_TOOL_NO_OUTPUT"
