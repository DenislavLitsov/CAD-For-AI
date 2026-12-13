"""Unit tests of lib/sketch/solver.py: exact Jacobians, every constraint type on a satisfiable configuration, and
the parsing errors."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.sketch.entities import normalise_entities
from cad_for_ai.lib.sketch.solver import CONSTRAINT_TYPES, _layout, _system, normalise_constraints, solve
from cad_for_ai.testing import approx


def _ents() -> list[dict]:
    return normalise_entities(
        [
            {"type": "line", "p0": [0, 0], "p1": [10, 0.5]},
            {"type": "line", "p0": [10.5, 0], "p1": [11, 9]},
            {"type": "arc", "c": [20, 5], "r": 3, "a0_deg": 10, "a1_deg": 100},
            {"type": "circle", "c": [30, 4], "r": 2},
            {"type": "point", "p": [5, 7]},
            {"type": "polyline", "pts": [[0, 20], [5, 21], [10, 19]]},
        ]
    )


def test_jacobian_is_exact() -> None:
    """The dual-number Jacobian of every constraint type agrees with central differences (h = 1e-6, error O(h^2))."""
    ents = _ents()
    cons = [
        {"type": "coincident", "refs": ["e0.p1", "e1.p0"]},
        {"type": "horizontal", "refs": ["e0"]},
        {"type": "vertical", "refs": ["e4", "e0.p0"]},
        {"type": "parallel", "refs": ["e0", "e1"]},
        {"type": "perpendicular", "refs": ["e0", "e1"]},
        {"type": "tangent", "refs": ["e1", "e2"]},
        {"type": "tangent", "refs": ["e2", "e3"]},
        {"type": "equal", "refs": ["e2", "e3"]},
        {"type": "concentric", "refs": ["e3", "e4"]},
        {"type": "symmetric", "refs": ["e2.p0", "e2.p1", "e1"]},
        {"type": "midpoint", "refs": ["e4", "e0"]},
        {"type": "fix", "refs": ["e2"]},
        {"type": "distance", "refs": ["e4", "e0"], "value_mm": 3},
        {"type": "angle", "refs": ["e0", "e1"], "value_deg": 80},
        {"type": "angle", "refs": ["e1"], "value_deg": 85},
        {"type": "radius", "refs": ["e3"], "value_mm": 2},
        {"type": "diameter", "refs": ["e2"], "value_mm": 6},
        {"type": "length", "refs": ["e5"], "value_mm": 11},
        {"type": "on", "refs": ["e4", "e3"]},
    ]
    assert {c["type"] for c in cons} == set(CONSTRAINT_TYPES)
    _records, parsed = normalise_constraints(cons, ents, {})
    lay = _layout(ents)
    from cad_for_ai.lib.sketch.solver import _initial_modes

    evaluate = _system(lay, parsed, _initial_modes(parsed, lay))
    x = lay.x0 + 0.01 * np.arange(lay.n)
    f, jac, _owners = evaluate(x)
    h = 1e-6
    num = np.zeros_like(jac)
    for i in range(lay.n):
        dx = np.zeros(lay.n)
        dx[i] = h
        num[:, i] = (evaluate(x + dx)[0] - evaluate(x - dx)[0]) / (2 * h)
    assert np.allclose(jac, num, atol=1e-6, rtol=1e-6)
    assert len(f) == len(jac)


@pytest.mark.parametrize(
    ("ctype", "refs", "extra", "check"),
    [
        ("parallel", ["e0", "e1"], {}, "parallel"),
        ("perpendicular", ["e0", "e1"], {}, "perpendicular"),
        ("angle", ["e0", "e1"], {"value_deg": 60}, "angle60"),
        ("equal", ["e0", "e1"], {}, "equal"),
    ],
)
def test_line_pair_constraints(ctype: str, refs: list[str], extra: dict, check: str) -> None:
    """Two free lines with a fixed first line: parallel gives cross = 0, perpendicular dot = 0, angle 60 the
    unsigned angle 60 deg, equal the same length (10)."""
    ents = normalise_entities(
        [{"type": "line", "p0": [0, 0], "p1": [10, 0]}, {"type": "line", "p0": [0, 5], "p1": [8, 9]}]
    )
    sol = solve(ents, [{"type": "fix", "refs": ["e0"]}, {"type": ctype, "refs": refs, **extra}], {})
    a, b = sol.entities
    d1 = np.subtract(a["p1"], a["p0"])
    d2 = np.subtract(b["p1"], b["p0"])
    ang = math.degrees(math.atan2(abs(d1[0] * d2[1] - d1[1] * d2[0]), float(d1 @ d2)))
    expect = {"parallel": 0.0, "perpendicular": 90.0, "angle60": 60.0}
    if check in expect:
        assert min(ang, 180 - ang if check == "parallel" else ang) == approx(expect[check], abs=1e-7)
    else:
        assert np.linalg.norm(d2) == approx(10.0, abs=1e-9)


def test_point_constraints() -> None:
    """A point on a circle r 5 (|p - c| = 5), the midpoint of a line, symmetric points about the y axis and a
    signed axis distance."""
    ents = normalise_entities(
        [
            {"type": "circle", "c": [0, 0], "r": 5},
            {"type": "point", "p": [3, 3]},
            {"type": "line", "p0": [0, -10], "p1": [0, 10]},
            {"type": "point", "p": [1, 2]},
            {"type": "point", "p": [-2, 2.5]},
            {"type": "point", "p": [0, 1]},
        ]
    )
    cons = [
        {"type": "fix", "refs": ["e0"]},
        {"type": "fix", "refs": ["e2"]},
        {"type": "on", "refs": ["e1", "e0"]},
        {"type": "symmetric", "refs": ["e3", "e4", "e2"]},
        {"type": "midpoint", "refs": ["e5", "e2"]},
        {"type": "distance", "refs": ["e5", "e3"], "value_mm": 4, "axis": "x"},
    ]
    sol = solve(ents, cons, {})
    e = {x["id"]: x for x in sol.entities}
    assert math.hypot(*e["e1"]["p"]) == approx(5.0, abs=1e-9)
    assert e["e3"]["p"][0] == approx(-e["e4"]["p"][0], abs=1e-9) and e["e3"]["p"][1] == approx(e["e4"]["p"][1])
    assert e["e5"]["p"] == approx([0.0, 0.0], abs=1e-9)
    assert e["e3"]["p"][0] - e["e5"]["p"][0] == approx(4.0, abs=1e-9)


def test_circles_and_arcs() -> None:
    """Two circles tangent externally (centre distance r1 + r2 = 3 + 2), a diameter of 4 and an arc of length
    pi (radius 2, sweep 90 deg -> r 2 needs the sweep pi / 2: length pi)."""
    ents = normalise_entities(
        [
            {"type": "circle", "c": [0, 0], "r": 3},
            {"type": "circle", "c": [6, 0], "r": 1.5},
            {"type": "arc", "c": [0, 10], "r": 2.2, "a0_deg": 0, "a1_deg": 80},
        ]
    )
    cons = [
        {"type": "fix", "refs": ["e0"]},
        {"type": "tangent", "refs": ["e0", "e1"]},
        {"type": "diameter", "refs": ["e1"], "value_mm": 4},
        {"type": "radius", "refs": ["e2"], "value_mm": 2},
        {"type": "length", "refs": ["e2"], "value_mm": math.pi},
    ]
    sol = solve(ents, cons, {})
    e = {x["id"]: x for x in sol.entities}
    assert math.dist(e["e0"]["c"], e["e1"]["c"]) == approx(5.0, abs=1e-9)
    assert e["e1"]["r"] == approx(2.0, abs=1e-12)
    assert (e["e2"]["a1_deg"] - e["e2"]["a0_deg"]) == approx(90.0, abs=1e-7)


def test_parse_errors() -> None:
    """Wrong ref kinds, a missing value, a negative radius and an axis between non-points are listed together."""
    ents = normalise_entities([{"type": "line", "p0": [0, 0], "p1": [1, 0]}, {"type": "circle", "c": [0, 0], "r": 1}])
    cons = [
        {"type": "parallel", "refs": ["e0", "e1"]},
        {"type": "radius", "refs": ["e1"]},
        {"type": "radius", "refs": ["e1"], "value_mm": -2},
        {"type": "distance", "refs": ["e0", "e1.c"], "value_mm": 1, "axis": "x"},
    ]
    with pytest.raises(CadError) as err:
        normalise_constraints(cons, ents, {})
    assert err.value.code == "E_PARAM_TYPE" and "+1 more" in err.value.msg
    assert "parallel takes [line, line]" in err.value.msg


def test_joined_end_tangency_has_no_spurious_dof() -> None:
    """Arc B (r 3) continues fixed arc A (centre (0, 0), r 5, 0..90 deg) at A's end (0, 5): coincident A.p1 = B.p0
    plus tangent(A, B) is tangency at that end (parallel radii there), so B keeps exactly one dof, its end angle
    (free names only e1.p1), and its centre lies on A's radius through (0, 5): (0, 5 - 3) = (0, 2) within 1e-9. The
    distance form |cA - cB| = 5 - 3 repeats the coincident rows to first order at the joined end (a double root):
    least squares then stops about 2e-7 mm off and the rank decision depends on that error. The Jacobian of the
    joined form is exact too (central differences, h = 1e-6)."""
    ents = normalise_entities(
        [
            {"type": "arc", "c": [0, 0], "r": 5, "a0_deg": 0, "a1_deg": 90},
            {"type": "arc", "c": [0.3, 2.2], "r": 2.8, "a0_deg": 85, "a1_deg": 175},
        ]
    )
    cons = [
        {"type": "fix", "refs": ["e0"]},
        {"type": "coincident", "refs": ["e0.p1", "e1.p0"]},
        {"type": "tangent", "refs": ["e0", "e1"]},
        {"type": "radius", "refs": ["e1"], "value_mm": 3},
    ]
    sol = solve(ents, cons, {})
    assert sol.dof == 1 and sol.free == ["e1.p1"] and sol.redundant == []
    b = sol.entities[1]
    assert b["c"] == approx([0.0, 2.0], abs=1e-9) and b["r"] == approx(3.0, abs=1e-12)
    _records, parsed = normalise_constraints(cons, ents, {})
    lay = _layout(ents)
    from cad_for_ai.lib.sketch.solver import _initial_modes, _joined_tangents

    joined = _joined_tangents(parsed, lay)
    assert joined[2].at == ("p1", "p0")
    evaluate = _system(lay, joined, _initial_modes(joined, lay))
    x = lay.x0 + 0.01 * np.arange(lay.n)
    _f, jac, _o = evaluate(x)
    h = 1e-6
    for i in range(lay.n):
        e = np.zeros(lay.n)
        e[i] = h
        num = (evaluate(x + e)[0] - evaluate(x - e)[0]) / (2 * h)
        assert np.allclose(jac[:, i], num, atol=1e-7)


def test_tangent_without_a_join_keeps_the_distance_form() -> None:
    """Two tangent arcs that no coincident constraint joins stay tangent anywhere (the distance form): the
    constraint is not marked as a joined-end tangency."""
    ents = normalise_entities(
        [
            {"type": "line", "p0": [0, 0], "p1": [10, 0]},
            {"type": "arc", "c": [5, 3], "r": 3, "a0_deg": 180, "a1_deg": 360},
        ]
    )
    _records, parsed = normalise_constraints([{"type": "tangent", "refs": ["e0", "e1"]}], ents, {})
    from cad_for_ai.lib.sketch.solver import _joined_tangents

    assert _joined_tangents(parsed, _layout(ents))[0].at is None
