"""End-to-end checks for the agent benchmark and the numerical acceptance rules."""

import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "tools/bench.py"


def replay(folder: Path, *args: str) -> dict:
    result = subprocess.run(
        [sys.executable, str(BENCH), *args],
        cwd=folder,
        encoding="utf-8",
        capture_output=True,
        timeout=1200,
        check=False,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    report = json.loads(result.stdout)
    assert report["ok"] and report["passed"] == len(report["tasks"])
    assert report["round_trips"] == sum(len(task["calls"]) for task in report["tasks"])
    assert report["output_tokens"] == sum(task["output_tokens"] for task in report["tasks"])
    for task in report["tasks"]:
        assert task["ok"] and task["round_trips"] == len(task["calls"])
        assert task["output_tokens"] == sum(c["tokens"] for c in task["calls"])
        assert all(c["tokens"] > 0 and c["passed"] and c["values"] for c in task["calls"])
    return report


@pytest.mark.slow
@pytest.mark.brep
def test_all_workflows(tmp_path):
    report = replay(tmp_path)
    assert report["passed"] == 12 and report["round_trips"] == 19
    tasks = {t["id"]: t for t in report["tasks"]}
    hinge = tasks["02_hinge_motion"]["calls"]
    # 0.348470 mm: a sweep declares a coarser accuracy than the check of one pose, so its reply has a digit less
    sweep, pose = (call["values"]["data.min_gap_mm"] for call in hinge[2:4])
    assert sweep == pytest.approx(0.34847, abs=5e-4) and pose == pytest.approx(0.34847, abs=5e-5)
    for task in ("08_molding", "11_travel", "12_card"):
        assert tasks[task]["calls"][-1]["exit"] == 1


def test_select_workflow(tmp_path):
    result = replay(tmp_path, "05_sliding_fit")
    assert result["round_trips"] == 1
    answer = result["tasks"][0]["calls"][0]
    assert answer["values"]["data.clearance_min_mm"] == 0.007
    assert answer["values"]["data.clearance_max_mm"] == 0.041
    baseline = tmp_path / "prior.json"
    baseline.write_text(json.dumps(result), encoding="utf-8")
    assert replay(tmp_path, "05_sliding_fit", "--baseline", str(baseline))["over_budget"] == []


def test_metric_validation_and_links():
    bench = runpy.run_path(str(BENCH))
    assert bench["matches"](0.8, [0.8, 0.001])
    assert not bench["matches"](0.802, [0.8, 0.001])
    assert not bench["matches"](True, [1, 0])
    assert not bench["matches"](None, [0, 1])
    assert bench["resolve"]({"pose": {"from": "s.data.pose"}}, {"s": {"data": {"pose": {"hinge": 3.0001}}}}) == {
        "pose": {"hinge": 3.0001}
    }
    with pytest.raises(KeyError):
        bench["resolve"]({"from": "missing.key"}, {})


def test_comparison_gate():
    gate = runpy.run_path(str(BENCH))["check_budget"]

    def report(tokens, op="measure.mass"):
        return {"ok": True, "tasks": [{"id": "mass", "calls": [{"op": op}], "output_tokens": tokens}]}

    within = report(110)
    gate(within, report(100))
    assert within["ok"]
    regression = report(111)
    gate(regression, report(100))
    assert not regression["ok"] and regression["over_budget"] == ["mass"]
    with pytest.raises(ValueError):
        gate(report(100, "measure.summary"), report(100))
