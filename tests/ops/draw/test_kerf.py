"""Acceptance tests of draw.kerf (ARCHITECTURE.md 8.3): kerf compensation as an exact round offset by k / 2."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call


def test_square() -> None:
    """A 50 mm square with kerf 0.2: the tool path encloses a^2 + 2 a k + pi k^2 / 4 = 2520.031 mm2 (sides moved out
    by k / 2, quarter circles of r k / 2 at the corners), +20.031; one outer contour."""
    res = call("draw.kerf", target="fixture:flat_square", kerf_mm=0.2)
    a, k = 50.0, 0.2
    assert res.data["area_mm2"] == approx(a * a + 2 * a * k + math.pi * k * k / 4, rel=1e-12)
    assert round(res.data["area_mm2"], 3) == 2520.031
    assert res.data["area_change_mm2"] == approx(2 * a * k + math.pi * k * k / 4, rel=1e-9)
    assert (res.data["contours_outer"], res.data["contours_inner"]) == (1, 0)
    arcs = [e for e in res.models["out"].layers["CUT"] if e["type"] == "arc"]
    assert len(arcs) == 4 and all(e["r"] == approx(0.1) for e in arcs)


def test_hole_shrinks() -> None:
    """The 60 x 40 plate with a d10 hole (sketch target): the outline grows by k / 2 = 0.25 and the hole shrinks to
    r 4.75: (60.5 x 40.5 - (4 - pi) 0.25^2) - pi 4.75^2; one outer and one inner contour."""
    res = call("draw.kerf", target="fixture:sketch_plate", kerf_mm=0.5)
    expect = 60.5 * 40.5 - (4 - math.pi) * 0.25**2 - math.pi * 4.75**2
    assert res.data["area_mm2"] == approx(expect, rel=1e-12)
    assert (res.data["contours_outer"], res.data["contours_inner"]) == (1, 1)


def test_open_contour() -> None:
    """A square missing one side is an open contour: E_GEOM_EMPTY naming where it ends (negative control of the
    closed square above); an unknown layer is E_REF_NOT_FOUND listing the layers."""
    from cad_for_ai.kernel.flat import FlatModel

    lines = [
        {"id": "e0", "type": "line", "p0": [0, 0], "p1": [50, 0]},
        {"id": "e1", "type": "line", "p0": [50, 0], "p1": [50, 50]},
        {"id": "e2", "type": "line", "p0": [50, 50], "p1": [0, 50]},
    ]
    flat = FlatModel(layers={"CUT": lines})
    with pytest.raises(CadError) as err:
        call("draw.kerf", target=flat, kerf_mm=0.2)
    assert err.value.code == "E_GEOM_EMPTY" and "(0, 0)" in err.value.msg
    with pytest.raises(CadError) as err:
        call("draw.kerf", target="fixture:flat_square", kerf_mm=0.2, layer="ENGRAVE")
    assert err.value.code == "E_REF_NOT_FOUND" and err.value.allowed == ("CUT",)


def test_repeated_hole_is_one_hole() -> None:
    """A 50 mm square with the same r 5 hole drawn twice is cut as one hole: the outline grows by k / 2 = 0.1
    (+ 4 x 50 x 0.1 + pi 0.1^2) and the hole shrinks to r 4.9 (+ pi (5^2 - 4.9^2)): +23.1416 in all, 1 outer and
    1 inner contour (the doubled hole once counted twice: +101.70)."""
    from cad_for_ai.kernel.flat import FlatModel

    corners = [[0, 0], [50, 0], [50, 50], [0, 50]]
    cut = [{"id": f"e{k}", "type": "line", "p0": corners[k], "p1": corners[(k + 1) % 4]} for k in range(4)]
    cut += [{"id": f"e{k}", "type": "circle", "c": [25, 25], "r": 5} for k in (4, 5)]
    res = call("draw.kerf", target=FlatModel(layers={"CUT": cut}), kerf_mm=0.2)
    expect = 4 * 50 * 0.1 + math.pi * 0.1**2 + math.pi * (5**2 - 4.9**2)
    assert res.data["area_change_mm2"] == approx(expect, rel=1e-9)
    assert (res.data["contours_outer"], res.data["contours_inner"]) == (1, 1)


def _square(x0: float, a: float, base: int) -> list[dict]:
    pts = [[x0, 0], [x0 + a, 0], [x0 + a, a], [x0, a]]
    return [{"id": f"e{base + k}", "type": "line", "p0": pts[k], "p1": pts[(k + 1) % 4]} for k in range(4)]


def test_close_contours_keep_their_paths() -> None:
    """Two 50 mm squares 0.1 mm apart with kerf 0.2: each keeps its own tool path (2 outer contours, 2 x (a^2 + 2 a
    k + pi k^2 / 4) = 5040.063, exact), and the paths overlap: SKETCH_KERF_GAP with size 0.1 (once merged into
    one path of 5035.05 that never cut between them); a d 0.16 hole in a 50 mm square is narrower than the 0.2
    kerf: no inner contour, SKETCH_KERF_HOLE_LOST at its centre with size 0.16; a d 0.24 hole is cut (an inner
    path of r 0.02; negative control)."""
    from cad_for_ai.kernel.flat import FlatModel

    a, k = 50.0, 0.2
    two = FlatModel(layers={"CUT": _square(0, a, 0) + _square(a + 0.1, a, 4)})
    res = call("draw.kerf", target=two, kerf_mm=k)
    assert res.data["contours_outer"] == 2 and res.method == "analytic"
    assert res.data["area_mm2"] == approx(2 * (a * a + 2 * a * k + math.pi * k * k / 4), rel=1e-12)
    (gap,) = res.findings
    assert gap.code == "SKETCH_KERF_GAP" and gap.size == approx(0.1, abs=1e-9)
    for d, inner in ((0.16, 0), (0.24, 1)):
        hole = FlatModel(layers={"CUT": [*_square(0, a, 0), {"id": "e4", "type": "circle", "c": [25, 25], "r": d / 2}]})
        res = call("draw.kerf", target=hole, kerf_mm=k)
        assert res.data["contours_inner"] == inner
        lost = [f for f in res.findings if f.code == "SKETCH_KERF_HOLE_LOST"]
        if inner:
            assert lost == [] and any(e.get("r") == approx(d / 2 - k / 2) for e in res.models["out"].layers["CUT"])
        else:
            assert len(lost) == 1 and lost[0].size == approx(d) and lost[0].at == approx((25.0, 25.0, 0.0))
