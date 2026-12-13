"""Every regression case of tests/regression/cases/ (sections 7.8 and 8.15), one test per case id.

A case file is R-<pkg>-<nnnn>.json, numbered within the owning package and never deleted:
`{"cadforai": 1, "cases": [{"id", "title", "op", "with", "assert": [expr], "near_policy", "source"}]}`. Each case
runs its op in-process with the cache off inside `cad_for_ai.testing.case_context(case)` (the core's fake ops for
x.coretest.* cases), then every assertion over the envelope names of section 4.14. near_policy defaults to "fail":
a value inside the accuracy band on the failing side fails; "warn" turns it into a ContractWarning. A case whose op
is not registered in this tree (its package has not landed) or needs a missing extra or tool is skipped with the
reason, so the file is collected the same way before and after the merge.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.testing.contract import assert_case, case_file_problems, load_cases

CASES_DIR = Path(__file__).resolve().parent / "cases"
CASES = [case for _, case in load_cases(CASES_DIR, strict=False)]


def test_case_files_are_well_formed() -> None:
    """File names R-<pkg>-<nnnn>.json, the format of section 8.15, case ids <file stem>[-<variant>], unique ids."""
    assert case_file_problems(CASES_DIR) == []


@pytest.mark.parametrize("case", CASES, ids=[str(case.get("id")) for case in CASES])
def test_case(case: dict[str, Any], ws: Any) -> None:
    """Run the case's op with its `with` parameters and check every assertion (expected values are in the case
    title and source, with their derivation)."""
    assert_case(case, workspace=Path(ws.root))
