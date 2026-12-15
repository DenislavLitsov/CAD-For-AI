"""Reproduce the comparison's scoring without timing a CAD engine during the unit suite."""

import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def comparison(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[3] / "tools"))
    return importlib.import_module("bench_compare")


def test_search_has_no_answer_hint_and_counts_partial_workflows(comparison):
    query = "Check a STEP round trip"
    entries = [
        SimpleNamespace(name="io.write", summary="write STEP format", keywords=["export"]),
        SimpleNamespace(name="io.read", summary="read STEP format", keywords=["import"]),
        SimpleNamespace(name="measure.summary", summary="measure model", keywords=[]),
    ]

    def find(text, *, limit):
        assert text == query and limit == 3
        return entries[:2]

    task = {
        "id": "09_step",
        "title": query,
        "steps": [{"id": name, "op": entry.name} for name, entry in zip(["export", "read", "inspect"], entries)],
    }
    search = comparison.discovery(task, SimpleNamespace(find=find), {e.name: e for e in entries})
    assert search["word_overlap"] == ["io.read", "io.write"]
    for arm in ("registry", "word_overlap"):
        assert comparison.retrieval([{"search": search}], arm) == {
            "target_hits": 0,
            "tasks_with_any_step": 1,
            "steps_hit": 2,
            "steps_possible": 3,
        }


def test_python_replay_uses_the_rendered_pose_and_includes_a_failed_verdict(comparison, monkeypatch):
    pose = {"hinge": 4.50001234}

    def call(op, *, fields, **params):
        if op == "asm.sweep":
            assert fields == ["data.at_pose"]
            return json.dumps({"ok": True, "op": op, "id": "r:abc", "data": {"at_pose": pose}})
        assert op == "asm.interference" and params == {"pose": pose}
        return json.dumps({"ok": True, "verdict": "fail"})

    monkeypatch.setattr(comparison.cad_for_ai, "call", call)
    steps = [
        {"id": "s", "op": "asm.sweep", "fields": ["data.at_pose"], "params": {}},
        {"id": "r", "op": "asm.interference", "fields": ["verdict"], "params": {"pose": {"from": "s.data.at_pose"}}},
    ]
    assert comparison.scripted(steps) == [{"data": {"at_pose": pose}}, {"verdict": "fail"}]


@pytest.mark.parametrize("measured, accepted", [(1.00001, True), (1.1, False), (True, False)])
def test_worker_never_receives_the_answer_key(comparison, tmp_path, monkeypatch, measured, accepted):
    step = {
        "id": "m",
        "op": "measure.mass",
        "params": {},
        "fields": ["data.mass_g"],
        "expect": {"data.mass_g": [1, 0.001]},
    }

    def run(command, **kwargs):
        assert command[0] == sys.executable
        assert json.loads(kwargs["input"]) == [{k: v for k, v in step.items() if k != "expect"}]
        return SimpleNamespace(stdout=json.dumps([{"data": {"mass_g": measured}}]), returncode=0)

    monkeypatch.setattr(comparison.subprocess, "run", run)
    result = comparison.python_task({"steps": [step]}, tmp_path / "workspace", {})
    assert result["round_trips"] == 1 and result["output_tokens"] > 0
    assert result["ok"] is accepted
    assert comparison.inputs({"steps": [step]}) != comparison.inputs({"steps": [{**step, "params": {"model": "a"}}]})


def test_frozen_report_rejects_reuse_and_hashes_the_content(comparison, tmp_path, monkeypatch):
    path = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["bench_compare.py", "--output", str(path), "--discovery-only", "05_sliding_fit"])
    entry = SimpleNamespace(
        name="fit.iso286", version="1", available=True, code_digest="123", keywords=[], summary="ISO fit"
    )
    monkeypatch.setattr(comparison, "Registry", lambda **kw: SimpleNamespace(find=lambda *a, **k: [entry]))
    assert comparison.main() == 0
    before = path.read_bytes()
    report = json.loads(before)
    assert report.pop("report_sha256") == comparison.digest(report)
    assert "accepted" not in report
    with pytest.raises(SystemExit) as exc:
        comparison.main()
    assert exc.value.code != 0 and path.read_bytes() == before
