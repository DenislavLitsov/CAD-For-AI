"""Unit tests of the assertion rule (lib/intent/compile.assess): section 4.14 expressions judged with the near band
of section 4.6."""

from __future__ import annotations

import pytest

from cad_for_ai.core.result import Result
from cad_for_ai.lib.intent.compile import assess, metric_key, result_env, worst_status


def _env(**data: float) -> dict:
    return result_env({"ok": True, "data": data})


def test_near_band_and_policy() -> None:
    """0.344 >= 0.35 with abs_mm 0.01: margin -0.006 inside the band -> near (warn policy) or fail (fail policy);
    0.30 is outside the band -> fail either way; 0.36 passes."""
    acc = {"abs_mm": 0.01}
    out = assess("min_gap_mm >= 0.35", _env(min_gap_mm=0.344), accuracy=acc)
    assert (out.status, out.unit, out.value, out.limit, out.cmp) == ("near", "mm", 0.344, 0.35, ">=")
    assert out.margin == pytest.approx(-0.006) and out.result is False
    assert assess("min_gap_mm >= 0.35", _env(min_gap_mm=0.344), accuracy=acc, near_policy="fail").status == "fail"
    assert assess("min_gap_mm >= 0.35", _env(min_gap_mm=0.30), accuracy=acc).status == "fail"
    assert assess("min_gap_mm >= 0.35", _env(min_gap_mm=0.36), accuracy=acc).status == "pass"


def test_mirror_unit_literals_and_metric_accuracy() -> None:
    """A literal on the left is mirrored (0.35mm <= gap); unit literals convert (350um = 0.35 mm); a metric's own
    accuracy entry wins over abs_<unit> (0.02 makes 0.335 near)."""
    out = assess("0.35mm <= data.min_gap_mm", _env(min_gap_mm=0.344), accuracy={"abs_mm": 0.01})
    assert (out.status, out.cmp, out.value, out.limit) == ("near", ">=", 0.344, pytest.approx(0.35))
    assert assess("min_gap_mm >= 350um", _env(min_gap_mm=0.36)).status == "pass"
    acc = {"abs_mm": 0.001, "min_gap_mm": 0.02}
    assert assess("min_gap_mm >= 0.35", _env(min_gap_mm=0.335), accuracy=acc).status == "near"


def test_strict_and_boolean_assertions() -> None:
    """Metrics without a unit suffix have no band (2 >= 3 fails); other expressions pass when truthy and take sev
    otherwise; a missing metric or a broken expression fails with its message."""
    assert assess("islands >= 3", _env(islands=2), accuracy={"abs_mm": 1}).status == "fail"
    assert assess("within(v_mm, 1.0, 0.1)", _env(v_mm=1.05)).status == "pass"
    assert assess("within(v_mm, 1.0, 0.1)", _env(v_mm=1.5), sev="warn").status == "warn"
    missing = assess("nothing_mm > 1", _env(v_mm=1.0))
    assert missing.status == "fail" and "nothing_mm" in (missing.error or "")
    broken = assess("v_mm >", _env(v_mm=1.0))
    assert broken.status == "fail" and broken.error
    assert assess("ok", {"ok": True, "data": {}}).status == "pass"


def test_helpers() -> None:
    """metric_key reads the last key of a path; result_env reads Result objects; worst_status ranks statuses."""
    import ast

    assert metric_key(ast.parse("data.min_gap_mm", mode="eval").body) == "min_gap_mm"
    assert metric_key(ast.parse("checks['fdm.islands']", mode="eval").body) == "fdm.islands"
    assert metric_key(ast.parse("3", mode="eval").body) is None
    env = result_env(Result(data={"a_mm": 1.0}, verdict="pass"))
    assert env["data"] == {"a_mm": 1.0} and env["verdict"] == "pass" and env["ok"] is True
    assert worst_status(["pass", "near", "fail", "unchecked"]) == "fail"
    assert worst_status(["pass", "near"]) == "near"
    assert worst_status([]) == "pass"
