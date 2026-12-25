"""The expression language of section 4.14: allowed operators, literals, paths and calls; unit literals converted to
internal units by the pre-tokenizer; the name resolution order; forbidden constructs and limits with columns;
explain() for failed assertions and names() for pipeline DAG edges. Unit literal values are exact unit definitions
(1 kN = 1000 N, 1 in = 25.4 mm, T[degC] = T[K] - 273.15)."""

from __future__ import annotations

import math
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.expr import MAX_DEPTH, MAX_NODES, compile_expr, evaluate, explain, names, reads

ENV: dict[str, Any] = {
    "data": {"min_gap_mm": 0.344, "mass_g": 50.069, "thin": {"top": [{"size": 2.5}, {"size": 1.0}]}},
    "checks": {"cols": ["id", "status", "value", "limit", "margin"], "rows": [["fdm.islands", "fail", 2, 0, -2]]},
    "verdict": "fail",
    "findings": {"n": 1, "top": [{"code": "FDM_ISLAND"}]},
    "steps": {"mass": {"data": {"mass_g": 3.0}}},
    "baseline": {"mass": {"data": {"mass_g": 2.5}}},
    "vars": {"r_mm": 2},
    "item": {"i": 4},
}


def _eval(text: str, env: dict[str, Any] | None = None) -> Any:
    return evaluate(compile_expr(text), ENV if env is None else env)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("min_gap_mm >= 0.35mm", False),  # a bare metric reads data.<name>
        ("min_gap_mm >= 0.34mm", True),
        ("data.thin.top[0].size", 2.5),
        ('checks["fdm.islands"].status', "fail"),
        ("verdict == 'fail'", True),
        ("findings.top[0].code", "FDM_ISLAND"),
        ("steps.mass.data.mass_g * 2", 6.0),
        ("baseline.mass.data.mass_g", 2.5),
        ("vars.r_mm + item.i", 6),
        ("0 < min_gap_mm < 1", True),
        ("1 < 2 < 1", False),
        ("'a' in ['a', 'b'] and 'c' not in ('a', 'b')", True),
        ("not (1 > 2) or False", True),
        ("-2 ** 2 + 7 // 2 + 7 % 4", -4 + 3 + 3),
        ("abs(-1) + min(1, 2) + max([3, 4]) + len([1, 2]) + round(2.6) + sum([1, 2])", 1 + 1 + 4 + 2 + 3 + 3),
        ("all([True, 1]) and any([0, 1])", True),
        ("within(mass_g, 50.05, 0.1)", True),
        ("round(sqrt(16) + sin(0) + cos(0) + tan(0) + exp(0) + log(1), 9)", 6.0),
        ("degrees(pi) == 180 and radians(180) == pi", True),
        ("data.thin.top[0:1][0].size", 2.5),
        ("None is None" if False else "None == None", True),
    ],
)
def test_allowed_expressions(text: str, expected: Any) -> None:
    assert _eval(text) == expected


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("0.35mm", 0.35),
        ("2deg", 2.0),
        ("1.5kN", 1500.0),
        ("20MPa", 20.0),
        ("1in", 25.4),
        (".5mm", 0.5),
        ("1e3mm", 1000.0),
        ("10mm/2", 5.0),
        ("1.24g/cm3", 1.24),
        ("300K", 26.85),
        ("1kg", 1000.0),
        ("2min", 120.0),
    ],
)
def test_unit_literals_convert_to_internal_units(text: str, value: float) -> None:
    assert _eval(text, {}) == pytest.approx(value, rel=1e-12)


def test_unit_literals_are_not_read_inside_names_or_strings() -> None:
    assert _eval("r2_mm", {"data": {"r2_mm": 7}}) == 7
    assert _eval("'5mm'", {}) == "5mm"
    assert _eval("steps.mass.data.mass_g", ENV) == 3.0


@pytest.mark.parametrize(
    ("text", "fragment", "column"),
    [
        ('__import__("os")', "call of '__import__'", 1),
        ("x.__class__", "attribute '__class__'", 1),
        ("lambda: 1", "Lambda", 1),
        ("[x for x in y]", "ListComp", 1),
        ("open('f')", "call of 'open'", 1),
        ("1 + 2 ** 100", "exponent 100", 5),
        ("a if b else c", "IfExp", 1),
        ("{1: 2}", "Dict", 1),
        ("f'{1}'", "JoinedStr", 1),
        ("3foo", "unknown unit 'foo'", 2),
        ("1 +", "syntax error", None),
        ("max(x=1)", "keyword", 1),
        ("_private", "name '_private'", 1),
    ],
)
def test_forbidden_constructs(text: str, fragment: str, column: int | None) -> None:
    with pytest.raises(CadError) as info:
        compile_expr(text)
    assert info.value.code == "E_EXPR_INVALID"
    assert fragment in info.value.msg
    if column is not None:
        assert info.value.column == column  # type: ignore[attr-defined]


def test_node_and_depth_limits() -> None:
    text = " + ".join(["1"] * (MAX_NODES // 2 + 10))
    with pytest.raises(CadError) as info:
        compile_expr(text)
    assert f"more than {MAX_NODES} nodes" in info.value.msg
    with pytest.raises(CadError) as info:
        compile_expr(" + ".join(["1"] * (MAX_DEPTH + 5)))
    assert f"nested deeper than {MAX_DEPTH} levels" in info.value.msg
    assert _eval(" + ".join(["1"] * (MAX_DEPTH - 5)), {}) == MAX_DEPTH - 5


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("1 / 0", "division by zero"),
        ("unknown_name", "unknown name 'unknown_name'"),
        ("data.nokey", "no key 'nokey'"),
        ("[1] * 100000", "repetition"),
        ("'a' * 100000", "'a' is text"),
        ("2 ** x", "exponent"),
        ("data.thin.top[5]", "out of range"),
        ("None < 1", "cannot compare"),
        ("'a' < 1", "'a' is text"),
    ],
)
def test_evaluation_errors(text: str, fragment: str) -> None:
    with pytest.raises(CadError) as info:
        _eval(text, {**ENV, "x": 100})
    assert info.value.code == "E_EXPR_INVALID"
    assert fragment in info.value.msg


@pytest.mark.parametrize(
    ("text", "fragment"),
    [
        ("((((9**60)**60)**60)**60)", "exceed 4096 bits"),  # 14 nodes: 9**60 has 191 bits, **60 11460
        ("(2**64)**64", "exceed 4096 bits"),
        ("(2**60 * 2**60) ** 40", "exceed 4096 bits"),
        ("((3**64)**30) * ((3**64)**30)", "exceed 4096 bits"),  # two 3044-bit factors
        ("len('%99999999d' % 1)", "string formatting"),  # 8 nodes would build a 100 MB string
        ("'%s' % 'x'", "string formatting"),
        ("[[1] * 10000] * 2", "repetition"),  # 20,000 nested items
        ("round(1, -1000000000)", "ndigits"),  # 10 ** (10 ** 9) inside int.__round__
        ("(-8) ** 0.5", "not a real number"),
    ],
)
def test_results_are_bounded_so_evaluation_stays_cheap(text: str, fragment: str) -> None:
    """Regression (review F11): 4.14 promises O(nodes) evaluation; tiny expressions must not build huge integers or
    strings. Each case is rejected quickly with E_EXPR_INVALID."""
    import time

    t0 = time.perf_counter()
    with pytest.raises(CadError) as info:
        _eval(text, {})
    assert time.perf_counter() - t0 < 0.5
    assert info.value.code == "E_EXPR_INVALID"
    assert fragment in info.value.msg


def test_bounded_results_still_allow_ordinary_arithmetic() -> None:
    assert _eval("2 ** 64", {}) == 18446744073709551616
    assert _eval("(2 ** 62) * 4", {}) == 2**64
    assert _eval("7 % 3", {}) == 1
    assert _eval("len([0] * 10000)", {}) == 10000
    assert _eval("round(1234.5678, 2)", {}) == 1234.57
    assert _eval("round(1234, -2)", {}) == 1200
    assert _eval("2.0 ** 0.5", {}) == pytest.approx(math.sqrt(2.0), rel=1e-15)


def test_error_envelope_roots_for_regression_cases() -> None:
    env = {"ok": False, "error": {"code": "E_DEP_MISSING", "msg": "needs module 'rtree'"}}
    assert _eval("ok == False and error.code == 'E_DEP_MISSING' and 'rtree' in error.msg", env)


def test_explain_and_names() -> None:
    assert explain(compile_expr("min_gap_mm >= 0.35mm"), ENV) == {
        "expr": "min_gap_mm >= 0.35mm",
        "lhs": 0.344,
        "rhs": 0.35,
        "result": False,
    }
    assert explain(compile_expr("0 < min_gap_mm < 1"), ENV)["rhs"] == [0.344, 1]
    assert explain(compile_expr("within(mass_g, 1, 2)"), ENV)["lhs"] is None
    expr = compile_expr("steps.mass.data.mass_g > baseline.mass.data.mass_g and steps['cnc'].ok and vars.x")
    assert names(expr) == {"steps.mass", "baseline.mass", "steps.cnc"}


def test_reads() -> None:
    """Every path an expression reads with its value, also behind an `or` that is not reached; functions, numbers and
    what is not there are left out."""
    env = {"data": {"outputs": {"wall": None, "size": [3, 4]}}, "ok": True, "findings": []}
    text = "ok or abs(outputs.size[1]) > 2 and data.outputs.wall != 1mm or len(findings) == 0 or not nothing"
    assert reads(compile_expr(text), env) == {
        "ok": True, "outputs.size[1]": 4, "data.outputs.wall": None, "findings": [],
    }  # fmt: skip


def test_no_eval_anywhere() -> None:
    """The interpreter walks the tree: the module never calls eval, exec or compile on expression text."""
    import ast
    from pathlib import Path

    import cad_for_ai.core.expr as module

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    called = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert not called & {"eval", "exec", "compile"}
    assert math.isclose(_eval("pi", {}), math.pi)
