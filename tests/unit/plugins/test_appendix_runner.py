"""The appendix-A finder behind tests/regression/test_appendix_a.py: case ids (and id ranges) are read from the
table of "## Appendix A" only, and an id counts as present when R-<pkg>-<nnnn>.json holds that case or a variant."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cad_for_ai.testing.contract import appendix_a_ids, existing_case_ids, missing_case_ids

DOC = """# Design

| Lesson | Mechanism | Case |
|---|---|---|
| outside the appendix | x | `R-zzz-0009` |

## Appendix A. Lessons

| Lesson | Mechanism in v0.1 | Regression case (owner) |
|---|---|---|
| one | a | `R-core-0001` (WP-core) |
| two | b | `R-check-0002` (WP-check), `R-gcode-0003` (WP-gcode) |
| quirks | c | `R-slice-0001` ... `R-slice-0004` (WP-slice) |
| none | d | - |

Prose after the table names R-prose-0001, which is not a table row.

## Appendix B. Facts

| x | `R-later-0001` |
"""


def _case_file(directory: Path, stem: str, *ids: str) -> None:
    cases = [{"id": cid, "title": "t", "op": "x.coretest.echo", "with": {}, "assert": ["ok"]} for cid in ids]
    (directory / f"{stem}.json").write_text(json.dumps({"cadforai": 1, "cases": cases}), encoding="utf-8")


def test_ids_come_from_the_appendix_table_with_ranges_expanded() -> None:
    """Only table rows of appendix A count; `R-slice-0001` ... `R-slice-0004` is four ids."""
    assert appendix_a_ids(DOC) == [
        "R-check-0002",
        "R-core-0001",
        "R-gcode-0003",
        "R-slice-0001",
        "R-slice-0002",
        "R-slice-0003",
        "R-slice-0004",
    ]
    with pytest.raises(ValueError):
        appendix_a_ids("# no appendix here\n")


def test_missing_ids_are_reported(tmp_path: Path) -> None:
    """R-core-0001 is present as a variant case, R-check-0002 as itself; a file whose cases belong to another id
    and an absent file leave their ids missing."""
    _case_file(tmp_path, "R-core-0001", "R-core-0001-cw")
    _case_file(tmp_path, "R-check-0002", "R-check-0002")
    _case_file(tmp_path, "R-gcode-0003", "R-gcode-0004")  # malformed: the id does not match the file
    assert {"R-core-0001", "R-core-0001-cw", "R-check-0002"} <= existing_case_ids(tmp_path)
    ids = appendix_a_ids(DOC)
    assert missing_case_ids(ids, tmp_path) == [
        "R-gcode-0003",
        "R-slice-0001",
        "R-slice-0002",
        "R-slice-0003",
        "R-slice-0004",
    ]
    for n in range(1, 5):
        _case_file(tmp_path, f"R-slice-{n:04d}", f"R-slice-{n:04d}")
    _case_file(tmp_path, "R-gcode-0003", "R-gcode-0003-seams")
    assert missing_case_ids(ids, tmp_path) == []
