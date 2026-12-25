"""The normative check-status rule of section 4.6 (acceptance 8.1 "Check status") and the verdict rule.

margin = limit - value for "<=" "<", value - limit for ">=" ">", -|value - limit| for "==" on numbers, null for "!=",
booleans and strings; status "near" when tol > 0 and |margin| <= tol ("fail" with near_policy fail on the failing
side), else sev when violated, else pass. Values are the examples of section 4.6.
"""

from __future__ import annotations

import pytest

from cad_for_ai.core.result import (
    Check,
    Finding,
    apply_status,
    check_status,
    check_tol,
    derive_verdict,
    sort_findings,
)


def test_count_zero_le_zero_passes() -> None:
    assert check_status(Check("fdm.islands", 0, 0, "<=")) == ("pass", 0.0)


def test_two_ge_two_passes() -> None:
    assert check_status(Check("fdm.z_gap_min_layers", 2, 2, ">=")) == ("pass", 0.0)


def test_inside_band_on_failing_side_is_near() -> None:
    status, margin = check_status(Check("asm.min_gap_mm", 0.344, 0.35, ">=", unit="mm", tol=0.01))
    assert status == "near"
    assert margin == pytest.approx(-0.006, abs=1e-12)  # 0.344 - 0.35


def test_near_policy_fail_fails_on_the_failing_side() -> None:
    check = Check("asm.min_gap_mm", 0.344, 0.35, ">=", unit="mm", tol=0.01, near_policy="fail")
    status, margin = check_status(check)
    assert status == "fail"
    assert margin == pytest.approx(-0.006, abs=1e-12)


def test_near_policy_fail_keeps_near_on_the_passing_side() -> None:
    check = Check("asm.min_gap_mm", 0.356, 0.35, ">=", unit="mm", tol=0.01, near_policy="fail")
    assert check_status(check)[0] == "near"


def test_near_policy_pass_meets_the_limit_inside_the_band() -> None:
    for value, cmp, margin in (
        (0.344, ">=", -0.006),
        (0.356, ">=", 0.006),
        (0.356, "<=", -0.006),
        (0.344, "==", -0.006),
    ):
        check = Check("fdm.xy_gap_mm", value, 0.35, cmp, "mm", tol=0.01, near_policy="pass")  # type: ignore[arg-type]
        assert check_status(check) == ("pass", pytest.approx(margin))
    for value, cmp in ((0.339, ">="), (0.361, "<="), (0.339, "==")):
        check = Check("fdm.xy_gap_mm", value, 0.35, cmp, "mm", tol=0.01, near_policy="pass")  # type: ignore[arg-type]
        assert check_status(check)[0] == "fail"


def test_outside_band_fails() -> None:
    status, margin = check_status(Check("asm.min_gap_mm", 0.30, 0.35, ">=", unit="mm", tol=0.01))
    assert status == "fail"
    assert margin == pytest.approx(-0.05, abs=1e-12)


def test_strict_less_at_equality_with_tol_zero_fails() -> None:
    assert check_status(Check("x.n", 5, 5, "<")) == ("fail", 0.0)


def test_tol_none_takes_abs_mm_for_a_mm_check_and_zero_for_a_count() -> None:
    accuracy = {"abs_mm": 0.01, "abs_deg": 0.3}
    mm_check = Check("asm.min_gap_mm", 0.344, 0.35, ">=", unit="mm")
    count_check = Check("fdm.islands", 1, 0, "<=")
    assert check_tol(mm_check, accuracy) == 0.01
    assert check_tol(count_check, accuracy) == 0.0
    assert check_status(mm_check, accuracy)[0] == "near"
    assert check_status(count_check, accuracy) == ("fail", -1.0)
    assert check_tol(Check("draft.min_deg", 1.0, 1.0, ">=", unit="deg"), accuracy) == 0.3
    assert check_tol(Check("x.thing_mm", 1.0, 1.0, unit="mm"), {"thing_mm": 0.05, "abs_mm": 0.01}) == 0.05


def test_sev_warn_and_equality_and_non_numeric() -> None:
    assert check_status(Check("x.bridge_mm", 7.4, 6, "<=", unit="mm", sev="warn")) == (
        "warn",
        pytest.approx(-1.4),
    )
    assert check_status(Check("x.n", 3, 3, "==")) == ("pass", 0.0)
    assert check_status(Check("x.n", 3, 4, "==")) == ("fail", -1.0)
    assert check_status(Check("x.mode", "fdm", "sla", "!=")) == ("pass", None)
    assert check_status(Check("x.ok", True, True, "==")) == ("pass", None)
    assert check_status(Check("x.ok", False, True, "==")) == ("fail", None)


def test_tol_zero_never_gives_near() -> None:
    assert check_status(Check("x.gap_mm", 0.35, 0.35, ">=", unit="mm", tol=0)) == ("pass", 0.0)


def test_apply_status_sets_fields() -> None:
    check = apply_status(Check("asm.min_gap_mm", 0.344, 0.35, ">=", unit="mm"), {"abs_mm": 0.01})
    assert check.status == "near"
    assert check.margin == pytest.approx(-0.006)


def test_verdict_rule() -> None:
    ok = apply_status(Check("a.n", 0, 0))
    near = apply_status(Check("a.gap_mm", 0.344, 0.35, ">=", unit="mm", tol=0.01))
    bad = apply_status(Check("a.n", 2, 0))
    assert derive_verdict([], []) is None
    assert derive_verdict([ok], []) == "pass"
    assert derive_verdict([ok, near], []) == "warn"
    assert derive_verdict([ok], [Finding("FDM_ISLAND", "warn")]) == "warn"
    assert derive_verdict([ok, near], [], "incomplete") == "incomplete"
    assert derive_verdict([bad, near], [], "incomplete") == "fail"
    assert derive_verdict([ok], [Finding("FDM_ISLAND", "fail")]) == "fail"
    assert derive_verdict([], [Finding("FDM_ISLAND", "info")]) is None


def test_a_pass_comes_only_from_an_evaluated_check() -> None:
    """An op can lower its verdict on its own word. A pass needs a check that compared a value with a limit: without
    one there is no verdict, whatever the op says."""
    held = apply_status(Check("a.n", 0, 0))
    measured = apply_status(Check("a.gap_mm", 0.3, None, unit="mm"))
    assert derive_verdict([], [], "pass") is None
    assert derive_verdict([], [Finding("FDM_ISLAND", "info")], "pass") is None
    assert derive_verdict([measured], [], "pass") is None
    assert derive_verdict([measured, held], []) == "pass"
    for own in ("warn", "incomplete", "fail"):
        assert derive_verdict([], [], own) == derive_verdict([held], [], own) == own


def test_findings_sort_fail_warn_info_then_size() -> None:
    findings = [
        Finding("A_X", "info", size=9.0),
        Finding("A_X", "warn", size=1.0),
        Finding("A_X", "fail", size=0.3),
        Finding("A_X", "fail"),
        Finding("A_X", "fail", size=1.9),
    ]
    ordered = sort_findings(findings)
    assert [(f.sev, f.size) for f in ordered] == [
        ("fail", 1.9),
        ("fail", 0.3),
        ("fail", None),
        ("warn", 1.0),
        ("info", 9.0),
    ]
