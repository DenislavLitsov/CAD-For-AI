"""Unit tests of the assertion rule (lib/intent/compile.assess): section 4.14 expressions judged with the near band
of section 4.6."""

from __future__ import annotations

import random

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.expr import compile_expr, evaluate
from cad_for_ai.core.result import Result
from cad_for_ai.lib.intent.compile import Outcome, assess, metric_key, result_env, worst_status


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


@pytest.mark.parametrize(
    ("text", "holds"),
    [
        ("l10_h / 1000h >= 1.5", True),
        ("l10_h / 100d <= 0.5", False),
        ("1.5 <= l10_h / 1000h", True),
        ("time_h / 90min <= 1", False),
        ("time_h / 90min <= 1.4", True),
        ("capacity_ml / 0.05l >= 0.5", True),
        ("radial_margin_um / 0.05mm <= 1", True),
        ("load_n / vars.limit_kn >= 0.5", False),
        ("vars.limit_kn / load_n >= 2", True),
        ("20kN / load_n >= 5", False),
        ("50MPa / max_stress_mpa >= 3", False),
        ("5pct / strain_pct >= 2", True),
        ("mass_g / 1kg <= 50pct", True),
        ("top_degc - low_degc <= 45K", True),
        ("vars.hot_temp_f - vars.cold_temp_f <= 40K", True),
        ("300K >= vars.temp_k", False),
        ("140F <= top_degc", True),
        ("2 * vars.time_h <= vars.limit_s", False),
        ("time_h / 90min == l10_h / 1500h", False),
    ],
)
def test_shares_of_a_limit_and_safety_factors(text: str, holds: bool) -> None:
    """2083.3 h are 2.08 times 1000 h and 0.87 of 100 d, 2 h 1.33 times 90 min, 5000 N a quarter of 20 kN; 140 F = 60
    degC. The verdict of a recipe is that of the formula, and the two numbers it shows say the same."""
    env = _env(l10_h=2083.3, time_h=2.0, capacity_ml=43.09, radial_margin_um=40.0, load_n=5000.0, max_stress_mpa=20.0)
    env["data"] |= {"strain_pct": 2.0, "mass_g": 14.88, "top_degc": 60.0, "low_degc": 20.0}
    env["vars"] = {"limit_kn": 20.0, "hot_temp_f": 120, "cold_temp_f": 60, "temp_k": 330, "time_h": 2, "limit_s": 7300}
    assert evaluate(compile_expr(text), env) is holds
    out = assess(text, env)
    assert (out.status, out.result, out.error) == ("pass" if holds else "fail", holds, None)
    assert _shows(out) is holds, out


def _shows(out: Outcome) -> bool:
    """What the two shown numbers say."""
    a, b = out.value, out.limit
    return {"<=": a <= b, "<": a < b, ">=": a >= b, ">": a > b, "==": a == b, "!=": a != b}[str(out.cmp)]


def test_the_verdict_of_a_recipe_is_that_of_its_formula() -> None:
    """Random formulas over results, variables, literals and factors: `assess` judges as `evaluate` does, shows two
    numbers that say the same, and refuses what cannot be evaluated."""
    data = "mass_g volume_mm3 time_h time_s capacity_ml max_stress_mpa load_n torque_nmm top_degc strain_pct turn_deg travel_m"
    names = "box_h wall_mm limit_kn limit_h max_k limit_k temp_c rise_k mass_kg pounds torque_n_m n margin width_inches"
    names += " length_cm d_m r_in infill_pct p_bar speed_m_min tank_l temp_f"
    words = "mm cm m um in g kg s min h N kN N*mm N*m MPa bar C K F pct deg rad ml l"
    rnd = random.Random(3)

    def atom() -> str:
        way, n = rnd.random(), float(f"{10 ** rnd.uniform(-0.5, 2.7):.3g}")
        if way < 0.4:
            return rnd.choice(data.split())
        if way < 0.75:
            return "vars." + rnd.choice(names.split())
        return f"{n!r}{rnd.choice(words.split())}" if way < 0.92 else repr(n)

    def term(depth: int) -> str:
        way = rnd.random()
        if depth == 0 or way < 0.3:
            return atom()
        if way < 0.6:
            return f"{term(depth - 1)} {rnd.choice('*/')} {rnd.choice([2, 3, 10, 12, 60, 100, 1000, 0.5, 25.4, 1.8])}"
        if way < 0.75:
            return f"({term(depth - 1)} {rnd.choice('+-')} {term(depth - 1)})"
        return f"{term(depth - 1)} / {atom()}" if way < 0.9 else f"max({term(depth - 1)}, {term(depth - 1)})"

    judged = 0
    for _ in range(6000):
        env = _env(**{k: float(f"{10 ** rnd.uniform(-0.5, 2.7):.3g}") for k in data.split()})
        env["vars"] = {k: float(f"{10 ** rnd.uniform(-0.5, 2.7):.3g}") for k in names.split()}
        text = f"{term(2)} {rnd.choice(['<=', '>=', '<', '>', '==', '!='])} {term(1)}"
        out = assess(text, env)
        try:
            result = evaluate(compile_expr(text), env)
        except CadError as err:
            assert (out.status, out.error) == ("fail", err.msg), text
            continue
        assert out.error is None and (out.status, _shows(out)) == ("pass" if result else "fail", result), (text, out)
        judged += 1
    assert judged > 2500


@pytest.mark.parametrize(
    ("text", "unit", "value", "limit"),
    [
        ("outputs.d_m >= 40mm", "mm", 30, 40),
        ("outputs.box_h <= 20mm", "mm", 30, 20),
        ("outputs.box_h <= 20", "", 30, 20),
        ("outputs.box_h <= 2 * outputs.d_m", "", 30, 60),
        ("outputs.wall_mm <= 0.5cm", "mm", 6, 5),
        ("outputs.time_h <= 90min", "h", 2, 1.5),
        ("l10_h <= 2000", "h", 2083.3, 2000),
        ("5000000s >= l10_h", "h", 2083.3, 5000 / 3.6),
        ("outputs.load_kn <= 1500N", "", 2, 1.5),  # there is no key that ends in _kn
        ("outputs.hole_n <= 3", "", 4, 3),
        ("outputs.lid_g * 2 <= 3cm", "", 40, 30),
    ],
)
def test_the_unit_that_was_compared_is_the_one_that_is_shown(text: str, unit: str, value: float, limit: float) -> None:
    """d_m is a mean diameter in mm and box_h a height: neither metres nor hours."""
    env = _env(l10_h=2083.3)
    env["data"]["outputs"] = {"d_m": 30, "box_h": 30, "wall_mm": 6, "time_h": 2, "load_kn": 2, "hole_n": 4, "lid_g": 20}
    out = assess(text, env)
    assert (out.unit, out.value, out.limit) == (unit, pytest.approx(value), pytest.approx(limit))


@pytest.mark.parametrize(
    ("text", "advice"),
    [
        ("l10_h >= 20,000h", "write 20000 instead of 20,000"),
        ("20,000h <= l10_h", "write 20000 instead of 20,000"),
        ("volume_mm3 <= 1,234,567", "write 1234567 instead of 1,234,567"),
        ("volume_mm3 <= 1,234.5", "write 1234 instead of 1,234"),
        ("min_gap_mm >= 0,35mm", "write 0.35 instead of 0,35"),
        ("min_gap_mm >= 0,35", "write 0.35 instead of 0,35"),
        ("ok and l10_h >= 20,000h", "write 20000 instead of 20,000"),
        ("(l10_h >= 20,000h) and ok", "write 20000 instead of 20,000"),
        ("not (l10_h >= 20,000h)", "write 20000 instead of 20,000"),
        ("any([l10_h >= 20,000h, min_gap_mm >= 0.35mm])", "write 20000 instead of 20,000"),
        ("all((min_gap_mm >= 0,1mm, l10_h >= 2000h))", "write 0.1 instead of 0,1"),
        ("l10_h - 5000", "a number, not a verdict"),
        ("-l10_h", "a number, not a verdict"),
        ("abs(l10_h - 2000)", "a number, not a verdict"),
        ("round(l10_h - 5000)", "a number, not a verdict"),
        ("max(l10_h, 5000)", "a number, not a verdict"),
        ("sum([l10_h, 1])", "a number, not a verdict"),
        ("sqrt(l10_h)", "a number, not a verdict"),
        ("len(findings)", "a number, not a verdict"),
        ("ok and l10_h - 5000", "a number, not a verdict"),
        ("min_gap_mm >= 0.1 and abs(l10_h - 2000)", "a number, not a verdict"),
        ("5000h", "a number, not a verdict"),
        ("[False]", "a list, not a verdict"),
        ("[l10_h >= 20000h]", "a list, not a verdict"),
        ("(1, 2)", "a list, not a verdict"),
        ("findings", "a list, not a verdict"),
    ],
)
def test_a_formula_without_a_verdict_never_passes(text: str, advice: str) -> None:
    """A comma makes two values of a limit, and a pair of values is true for Python, whatever it holds."""
    out = assess(text, {**_env(l10_h=2083.3, min_gap_mm=0.2), "findings": [{"code": "F"}]})
    assert (out.status, out.result) == ("fail", False) and advice in (out.error or ""), out


def test_a_variable_on_the_right_is_the_limit_and_not_the_value() -> None:
    """80 - 60 = 20 K of margin, and 30 K are required: the value is 20. A result on the right is still the value."""
    env = {
        **_env(top_degc=60.0, gap_mm=0.2, wall_mm=0.496),
        "vars": {"tg_degc": 80, "min_margin_k": 30, "least_mm": 0.5},
    }
    out = assess("vars.tg_degc - top_degc >= vars.min_margin_k", env)
    assert (out.status, out.value, out.cmp, out.limit, out.margin) == ("fail", 20, ">=", 30, -10)
    out = assess("2 * vars.least_mm <= gap_mm", env)
    assert (out.status, out.value, out.cmp, out.limit) == ("fail", 0.2, ">=", 1)
    # the band of the unit still holds for it
    out = assess("wall_mm * 1 >= vars.least_mm", env, accuracy={"abs_mm": 0.01})
    assert (out.status, out.unit, out.value, out.limit) == ("near", "mm", 0.496, 0.5)


def test_the_last_digit_of_a_converted_number_changes_no_verdict() -> None:
    """Half of 1.59 ft are as long as the part. Counted in feet the limit holds, and in mm it misses by the last
    digit."""
    env = {**_env(size_mm=242.44444444444446), "vars": {"d_ft": 1.5908428113152522}}
    out = assess("0.5 * vars.d_ft >= size_mm", env)
    assert out.value > out.limit and (out.status, out.result) == ("pass", True)
    assert assess("0.5 * vars.d_ft < size_mm", env).status == "fail"


def test_numbers_beyond_all_bounds_are_no_crash() -> None:
    """An assertion is judged or fails with a reason, also with powers that no float can hold."""
    env = {**_env(l10_h=2083.3), "vars": {"t": 1000, "limit_pct": 1000, "a_c": 3.7}}
    for text in ("(1000 * vars.t) ** 64", "((vars.a_c / vars.limit_pct) ** 64) ** 2 >= 0.5", "exp(vars.t) <= 5"):
        out = assess(text, env)
        assert out.status == "fail" and (out.error or out.cmp), text
    assert assess("((vars.limit_pct) ** 64) ** 2 >= 5", env).status == "pass"


def test_lists_are_still_judged_by_functions() -> None:
    env = _env(l10_h=2083.3, min_gap_mm=0.2)
    for text, holds in (
        ("all([l10_h >= 2000h, min_gap_mm >= 0.1])", True),
        ("all((l10_h >= 2000h, min_gap_mm >= 0.35))", False),
        ("any([l10_h >= 3000h, min_gap_mm >= 0.35])", False),
        ("any([l10_h >= 3000h, True])", True),
        ("min_gap_mm in (0.2, 0.3)", True),
        ("not findings and len(findings) == 0", True),
        ("l10_h", True),  # a result by its name: whether it is there and not zero
        ("ok and data.l10_h", True),
    ):
        assert assess(text, env).status == ("pass" if holds else "fail"), text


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
