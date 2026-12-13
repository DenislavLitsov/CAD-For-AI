"""Appendix A of ARCHITECTURE.md maps each lesson of earlier projects to a mechanism and a regression case; every
case id named there must exist as a file under tests/regression/cases/ (R-<pkg>-<nnnn>.json holding that case or a
variant of it). The ids are kept here as well, so the check still runs where docs/design/ is not shipped; where it
is, the list must equal the table (a lesson added there is added here). A case owned by a package that has not
landed yet fails with its owner named: cases are never deleted, so a missing file is always a regression."""

from __future__ import annotations

from pathlib import Path

import pytest

from cad_for_ai.testing.contract import appendix_a_ids, missing_case_ids

ROOT = Path(__file__).resolve().parents[2]
CASES_DIR = ROOT / "tests" / "regression" / "cases"
DESIGN = ROOT / "docs" / "design" / "ARCHITECTURE.md"
OWNERS = {"core": "WP-core", "check": "WP-check", "gcode": "WP-gcode", "pipe": "WP-pipeline", "slice": "WP-slice",
          "io": "WP-io"}  # fmt: skip
APPENDIX_A = (
    "R-check-0001",  # tessellated 45 deg chamfers measured 45.96 deg
    "R-check-0002",  # the model is not the print (hollow necks): FDM_SPARSE_CORE
    "R-core-0001",  # clockwise outline gave an empty solid
    "R-core-0002",  # booleans left slivers and extra bodies
    "R-core-0003",  # trimesh slicing dropped layers
    "R-core-0004",  # a missing optional dependency crashed ray casts
    "R-core-0005",  # Windows paths, encodings, shared CPUs
    "R-gcode-0001",  # seams jumped after small changes
    "R-gcode-0002",  # beads widened after small changes
    "R-gcode-0003",  # the model is not the print: fill per zone measured
    "R-io-0001",  # 3MF import needed an optional XML library
    "R-pipe-0001",  # fit and motion passed while strength failed
    *(f"R-slice-{n:04d}" for n in range(1, 8)),  # OrcaSlicer CLI quirks; R-slice-0003 also: compare with the last slice
)


@pytest.mark.skipif(not DESIGN.is_file(), reason="docs/design/ARCHITECTURE.md is not part of this tree")
def test_the_list_follows_appendix_a() -> None:
    """The ids above are exactly the ones the appendix A table names (ranges expanded)."""
    assert appendix_a_ids(DESIGN.read_text(encoding="utf-8")) == sorted(APPENDIX_A)


@pytest.mark.parametrize("case_id", APPENDIX_A)
def test_case_file_exists(case_id: str) -> None:
    """tests/regression/cases/<case_id>.json exists and holds the case (or a variant <case_id>-<name>)."""
    owner = OWNERS.get(case_id.split("-")[1], "its package")
    assert missing_case_ids([case_id], CASES_DIR) == [], f"{case_id} has no case file yet (owner {owner})"
