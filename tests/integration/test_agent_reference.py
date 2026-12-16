"""Independent arithmetic, geometric files and strict correctness gates for the local benchmark."""

from __future__ import annotations

import ast
import hashlib
import json
import runpy
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.integration
ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / "tools/bench_reference.py"
SOLVER = ROOT / "bench/independent/solve.py"
CASES = ROOT / "bench/independent/cases.json"


def _standalone(folder, params, *, success=True):
    script = folder / "solve.py"
    if not script.exists():
        script.write_bytes(SOLVER.read_bytes())
    finished = subprocess.run(
        [sys.executable, "-I", "-S", str(script)],
        cwd=folder,
        input=json.dumps(params),
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=30,
        check=False,
    )
    if not success:
        assert finished.returncode != 0
        return None
    assert finished.returncode == 0, finished.stderr
    return json.loads(finished.stdout)


def test_reference_uses_only_standard_library_and_has_no_answer_key(tmp_path):
    syntax = ast.parse(SOLVER.read_text(encoding="utf-8"))
    imports = {node.module for node in ast.walk(syntax) if isinstance(node, ast.ImportFrom)}
    imports.update(alias.name for node in ast.walk(syntax) if isinstance(node, ast.Import) for alias in node.names)
    assert imports == {"__future__", "json", "math", "struct", "sys", "pathlib"}
    cases = json.loads(CASES.read_text("utf8"))
    for name in (
        "gears",
        "ring",
        "supports",
        "bend",
        "stack",
        "offset_fit",
        "spring",
        "slide",
        "perforated_plate",
        "blank",
    ):
        inputs = cases[name]["inputs"]
        result = _standalone(tmp_path, {"case": name, "inputs": inputs})
        assert set(result) == set(cases[name]["expect"])
    assert not (tmp_path / "cases.json").exists()
    inputs = cases["gears"]["inputs"]
    changed = _standalone(tmp_path, {"case": "gears", "inputs": {**inputs, "teeth": [18, 36]}})
    assert changed["coupling_ratio"] == -0.5
    assert changed["spacing_mm"] == pytest.approx((18 + 36) * inputs["module_mm"] / 2)
    _standalone(tmp_path, {"case": "gears", "inputs": inputs, "expect": cases["gears"]["expect"]}, success=False)
    _standalone(tmp_path, {"case": "unrecognised", "inputs": {}}, success=False)


def test_truncated_or_unsupported_files_do_not_return_numbers(tmp_path):
    (tmp_path / "input.stl").write_bytes(b"not a solid")
    _standalone(tmp_path, {"case": "offset_stl", "inputs": {"density_g_cm3": 1.0}}, success=False)
    (tmp_path / "travel.gcode").write_text("G91\n", "ascii")
    _standalone(tmp_path, {"case": "travel", "inputs": {}}, success=False)


def test_direct_comparison_catches_opposite_tolerance_edges_and_missing_fields(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    funcs = runpy.run_path(str(RUNNER))
    compare = funcs["compare"]
    ok = {"gap": [5, 0.1]}
    assert compare(ok, {"gap": 5.002}, {"gap": 5.01})["gap"]["ok"]
    assert not compare(ok, {"gap": 4.91}, {"gap": 5.09})["gap"]["ok"]
    assert not compare({"moves": [1, 0]}, {"moves": True}, {"moves": 1})["moves"]["ok"]
    assert not compare({"pass": False}, {"pass": False}, {"pass": 0})["pass"]["ok"]
    for a, b in [({}, {"gap": 1}), ({"gap": 4}, {"gap": 4, "extra": True})]:
        with pytest.raises(ValueError):
            compare(ok, a, b)
    for names in (["bad-id"], ["stack", "stack"]):
        with pytest.raises(ValueError):
            funcs["run_cases"](names)


def test_missing_answers_suppress_totals_and_preserve_exit_evidence(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    runner = runpy.run_path(str(RUNNER))
    captured = []

    def broken(command, **kwargs):
        captured.append((command, kwargs))
        return SimpleNamespace(returncode=6, stdout="diagnostic instead of JSON", stderr="private path")

    monkeypatch.setattr(subprocess, "run", broken)
    result = runner["run_cases"](["offset_stl"])
    assert not result["ok"] and not result["passed"] and not result["measurements"]
    assert not ({"cli", "independent", "search_at_3"} & result.keys())
    task = result["tasks"][0]
    assert "private path" not in str(task)
    for lane in ["independent", "cli"]:
        assert "exit 6" in task[lane + "_error"]
        assert task[lane]["calls"][0]["exit"] == 6
    (cmd, first), (script, second) = captured
    assert first["cwd"] != second["cwd"] and str(first["cwd"]) == first["env"]["CADFORAI_WORKSPACE"]
    assert cmd[1] == "io.read" and script[1:] == ["-I", "-S", "solve.py"]
    assert json.loads(second["input"]) == {"case": "offset_stl", "inputs": {"density_g_cm3": 2.3}}


def test_source_fingerprint_is_portable_between_checkouts(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    source = runpy.run_path(str(RUNNER))["source"]
    file = tmp_path / "source.txt"
    file.write_bytes(b"one\r\ntwo\r\n")
    assert source(file) == b"one\ntwo\n"
    file.write_bytes(b"one\ntwo\n")
    assert source(file) == b"one\ntwo\n"


def test_reference_report_is_reproducible_and_never_replaces_a_file(tmp_path):
    target = tmp_path / "report.json"
    cmd = [sys.executable, str(RUNNER), "offset_stl", "travel", "--output", str(target)]
    result = subprocess.run(cmd, cwd=tmp_path, text=True, capture_output=True, timeout=140, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    raw = target.read_bytes()
    report = json.loads(raw)
    assert report == json.loads(result.stdout)
    assert report["ok"] and report["passed"] == 2
    assert report["independent"]["round_trips"] == 2 and report["cli"]["round_trips"] == 4
    assert report["tasks"][1]["fields"]["travel_m"]["cli"] == pytest.approx(0.018)
    expected = report.pop("report_sha256")
    assert hashlib.sha256(json.dumps(report, sort_keys=True, separators=(",", ":")).encode()).hexdigest() == expected
    repeat = subprocess.run(cmd, cwd=tmp_path, text=True, capture_output=True, timeout=30, check=False)
    assert repeat.returncode != 0 and target.read_bytes() == raw


@pytest.mark.slow
@pytest.mark.brep
def test_all_independent_tasks(tmp_path):
    result = subprocess.run(
        [sys.executable, str(RUNNER)], cwd=tmp_path, text=True, capture_output=True, timeout=600, check=False
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(result.stdout)
    cases = json.loads(CASES.read_text("utf8"))
    assert report["ok"] and report["passed"] == len(cases) == 12
    assert [r["id"] for r in report["tasks"]] == list(cases)
    assert report["measurements"] == sum(len(c["expect"]) for c in cases.values())
    assert len({r["input_sha256"] for r in report["tasks"]}) == len(cases)
    assert report["cli"]["round_trips"] == 17
    assert report["independent"]["round_trips"] == 12
    assert report["independent"]["selector_bytes"] == 0
    assert report["cli"]["selector_bytes"] == sum(
        len((call["operation"] + ",".join(call["fields"])).encode())
        for task in report["tasks"]
        for call in task["cli"]["calls"]
    )
    for task in report["tasks"]:
        search = task["search"]
        assert search["query"] == cases[task["id"]]["request"]
        assert search["target"] == task["cli"]["calls"][-1]["operation"]
        assert search["workflow"] == [call["operation"] for call in task["cli"]["calls"]]
        assert search["target"] in search["registry"], search
    for method in ["registry", "word_overlap"]:
        rankings = [item["search"] for item in report["tasks"]]
        stats = report["search_at_3"][method]
        assert stats["target_hits"] == sum(r["target"] in r[method] for r in rankings)
        assert stats["steps_possible"] == 17
    for lane in ["cli", "independent"]:
        assert report[lane]["output_tokens"] == sum(
            c["output_tokens"] for r in report["tasks"] for c in r[lane]["calls"]
        )
        assert report[lane]["retries"] == 0
    assert all(field["ok"] for r in report["tasks"] for field in r["fields"].values())
    fit = next(t for t in report["tasks"] if t["id"] == "offset_fit")
    assert fit["fields"]["meets_gap"]["cli"] is False
    assert fit["cli"]["calls"][0]["exit"] == 1
