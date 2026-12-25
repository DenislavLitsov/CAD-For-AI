"""Golden files (sections 7.6 and 12.3): every op's example envelopes equal tests/golden/<op>.json (meta, result ids
and volatile metrics excluded). Compared in the one golden lane (Linux, Python 3.14, B-rep installed; or
CADFORAI_GOLDEN=1); written only with --update-golden (or CADFORAI_UPDATE_GOLDEN=1), and a changed file needs a
"results changed" line naming the op in CHANGELOG.md."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from cad_for_ai.testing import golden
from cad_for_ai.testing.contract import op_names

ROOT = Path(__file__).resolve().parents[2]
OPS = op_names()


@pytest.mark.parametrize("name", OPS)
def test_golden(name: str, ws: Any, request: pytest.FixtureRequest) -> None:
    """Compare (golden lane) or write (--update-golden) the golden file of one op."""
    if golden.update_requested(request.config):
        try:
            golden.update(name, ROOT, workspace=Path(ws.root))
        except golden.GoldenSkip as exc:
            pytest.skip(str(exc))
        return
    if not golden.golden_lane():
        pytest.skip("golden files are compared in the golden lane (Linux, Python 3.14, B-rep); CADFORAI_GOLDEN=1")
    try:
        differences = golden.compare(name, ROOT, workspace=Path(ws.root))
    except golden.GoldenSkip as exc:
        pytest.skip(str(exc))
    assert differences == []


def test_a_recorded_pass_comes_with_its_checks() -> None:
    """Every recorded reply that says pass, in tests/golden and in the published examples, lists at least one check
    with a limit: the reader has to see what was judged."""
    replies = {
        f"{path.stem}[{i}]": example["envelope"]
        for path in sorted((ROOT / "tests" / "golden").glob("*.json"))
        for i, example in enumerate(json.loads(path.read_text("utf8"))["examples"])
    }
    published = json.loads((ROOT / "src" / "cad_for_ai" / "data" / "validation.json").read_text("utf8"))
    replies |= {f"{name} (published)": saved["envelope"] for name, saved in published.items() if "envelope" in saved}
    passed = {name: env for name, env in replies.items() if env.get("verdict") == "pass"}
    assert len(passed) > 40
    unproven = []
    for name, env in passed.items():
        table = env.get("checks") or {"cols": [], "rows": []}
        if not any(dict(zip(table["cols"], row)).get("limit") is not None for row in table["rows"]):
            unproven.append(name)
    assert unproven == []
