"""The golden runner (sections 7.6 and 12.3): golden files hold the normal envelopes of an op's examples without
meta, result ids and volatile metrics; they are written only on request; changing one needs a "results changed"
CHANGELOG line naming the op; comparisons report the differing paths; ops needing a missing tool are skipped."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.types import PosLength
from cad_for_ai.testing import golden

STATE = {"factor": 2.0}


@op(
    "x.goldtest.scaled",
    version="0.1.0",
    returns={"length_mm": Metric("mm", "scaled length"), "stamp": Metric("str", "a machine fact", volatile=True)},
    examples=[{"params": {"x_mm": 3}}, {"params": {"x_mm": 0.5}}],
)
def scaled(x_mm: PosLength = 1.0) -> dict:
    """A length times a factor (golden-runner test op).

    Args:
        x_mm: the length.
    """
    return {"length_mm": x_mm * STATE["factor"], "stamp": str(id(STATE))}


@op(
    "x.goldtest.broken",
    version="0.1.0",
    returns={"length_mm": Metric("mm", "a length")},
    examples=[{"params": {"x_mm": 2}}],
)
def broken(x_mm: PosLength = 1.0) -> dict:
    """An op whose example fails (golden-runner test op).

    Args:
        x_mm: the length.
    """
    from cad_for_ai.core.errors import CadError

    raise CadError("E_PARAM_RANGE", "x_mm is never accepted here", "nothing to fix: a test op", param="x_mm")


@op(
    "x.goldtest.tooled",
    version="0.1.0",
    requires=("tool:kit_missing_tool",),
    returns={"length_mm": Metric("mm", "a length")},
    examples=[{"params": {}}],
)
def tooled() -> dict:
    """An op whose external program is missing here.

    Args:
    """
    return {"length_mm": 1.0}


def test_compute_strips_meta_ids_and_volatile_metrics() -> None:
    """Two examples (3 x 2 = 6 mm, 0.5 x 2 = 1 mm); no meta, no id, no volatile `stamp`."""
    content = golden.compute("x.goldtest.scaled")
    assert content is not None and content["op"] == "x.goldtest.scaled" and content["version"] == "0.1.0"
    envs = [ex["envelope"] for ex in content["examples"]]
    assert [e["data"] for e in envs] == [{"length_mm": 6}, {"length_mm": 1}]
    assert all("meta" not in e and "id" not in e for e in envs)
    assert [ex["params"] for ex in content["examples"]] == [{"x_mm": 3}, {"x_mm": 0.5}]


def test_update_only_writes_on_request_and_needs_a_changelog_line(tmp_path: Path) -> None:
    """update creates the file, a second update leaves it unchanged; after a behaviour change compare lists the
    path, update refuses without a CHANGELOG "results changed" line naming the op and accepts it with one."""
    assert golden.compare("x.goldtest.scaled", tmp_path)[0].startswith("no tests/golden/x.goldtest.scaled.json")
    assert golden.update("x.goldtest.scaled", tmp_path) == "created"
    path = golden.golden_path("x.goldtest.scaled", tmp_path)
    assert json.loads(path.read_text(encoding="utf-8"))["examples"][0]["envelope"]["data"] == {"length_mm": 6}
    assert golden.update("x.goldtest.scaled", tmp_path) == "unchanged"
    assert golden.compare("x.goldtest.scaled", tmp_path) == []
    STATE["factor"] = 3.0
    try:
        diffs = golden.compare("x.goldtest.scaled", tmp_path)
        assert diffs and diffs[0].startswith("examples[0].envelope")
        with pytest.raises(golden.GoldenError):
            golden.update("x.goldtest.scaled", tmp_path)
        (tmp_path / "CHANGELOG.md").write_text("- results changed: x.goldtest.scaled (factor 3)\n", encoding="utf-8")
        assert golden.update("x.goldtest.scaled", tmp_path) == "updated"
        assert golden.compare("x.goldtest.scaled", tmp_path) == []
    finally:
        STATE["factor"] = 2.0


def test_changelog_line_must_name_the_op() -> None:
    """A 'results changed' line for another op does not count."""
    assert golden.changelog_allows("measure.mass", "### 0.2.0\n- Results changed: measure.mass (tessellation)\n")
    assert not golden.changelog_allows("measure.mass", "- results changed: measure.massive\n")
    assert not golden.changelog_allows("measure.mass", "- measure.mass got faster\n")


def test_ops_needing_a_missing_tool_are_skipped() -> None:
    """An example that cannot run here (E_TOOL_MISSING) raises GoldenSkip instead of recording an error."""
    with pytest.raises(golden.GoldenSkip):
        golden.compute("x.goldtest.tooled")


def test_update_requested_and_the_golden_lane(monkeypatch: pytest.MonkeyPatch) -> None:
    """CADFORAI_UPDATE_GOLDEN=1 requests updates; CADFORAI_GOLDEN forces comparisons on (1) or off (0)."""
    monkeypatch.delenv(golden.UPDATE_ENV, raising=False)
    assert not golden.update_requested()
    monkeypatch.setenv(golden.UPDATE_ENV, "1")
    assert golden.update_requested()
    monkeypatch.setenv(golden.LANE_ENV, "1")
    assert golden.golden_lane()
    monkeypatch.setenv(golden.LANE_ENV, "0")
    assert not golden.golden_lane()


def test_reserved_contracts_have_no_golden_file() -> None:
    """Planned ops are excluded from golden checks (7.6)."""
    from cad_for_ai.ops.planned import cam  # noqa: F401 - registers cam.face

    assert golden.compute("cam.face") is None


def test_a_failing_example_is_never_recorded(tmp_path: Path) -> None:
    """An example whose envelope is an error stops compute, compare and update with GoldenError naming the code;
    no file is written."""
    for call in (
        lambda: golden.compute("x.goldtest.broken"),
        lambda: golden.compare("x.goldtest.broken", tmp_path),
        lambda: golden.update("x.goldtest.broken", tmp_path),
    ):
        with pytest.raises(golden.GoldenError, match="E_PARAM_RANGE"):
            call()
    assert not golden.golden_path("x.goldtest.broken", tmp_path).exists()
