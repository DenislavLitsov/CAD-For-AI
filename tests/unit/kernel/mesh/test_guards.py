"""Kernel guards (section 4.10.6, appendix A): the normative check-status rule of 4.6, orientation-proof sections
(R-core-0001), validated boolean results (R-core-0002), clustering, and the kernel warning channel."""

from __future__ import annotations

import warnings

import manifold3d as m3
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel import guards


class FakeCtx:
    def __init__(self) -> None:
        self.warned: list[tuple[str, str, dict]] = []

    def warn(self, code: str, msg: str, **data: object) -> None:
        self.warned.append((code, msg, data))


@pytest.mark.parametrize(
    ("value", "limit", "cmp", "tol", "policy", "expected"),
    [
        (0, 0, "<=", 0.0, "warn", ("pass", 0.0)),  # a count at its limit passes
        (2, 2, ">=", 0.0, "warn", ("pass", 0.0)),
        (0.344, 0.35, ">=", 0.01, "warn", ("near", -0.006)),
        (0.344, 0.35, ">=", 0.01, "fail", ("fail", -0.006)),
        (0.356, 0.35, ">=", 0.01, "fail", ("near", 0.006)),  # near_policy fail only on the failing side
        (0.344, 0.35, ">=", 0.01, "pass", ("pass", -0.006)),  # near_policy pass: tol is how far off still meets it
        (0.30, 0.35, ">=", 0.01, "pass", ("fail", -0.05)),
        (0.30, 0.35, ">=", 0.01, "warn", ("fail", -0.05)),
        (1.0, 1.0, "<", 0.0, "warn", ("fail", 0.0)),  # '<' at equality with tol 0 fails
        (3.0, 1.0, "<=", 0.0, "warn", ("fail", -2.0)),
        (5.0, 5.0, "==", 0.0, "warn", ("pass", 0.0)),
        (5.0, 4.0, "==", 0.0, "warn", ("fail", -1.0)),
        (True, False, "==", 0.0, "warn", ("fail", None)),  # booleans have no margin
        ("a", "a", "!=", 0.0, "warn", ("fail", None)),
        ("a", "b", "!=", 0.0, "warn", ("pass", None)),
        (1.0, None, "<=", 0.0, "warn", ("pass", None)),
    ],
)
def test_status_rule(value: object, limit: object, cmp: str, tol: float, policy: str, expected: tuple) -> None:
    state, margin = guards.status(value, limit, cmp, tol, near_policy=policy)
    assert state == expected[0]
    if expected[1] is None:
        assert margin is None
    else:
        assert margin == pytest.approx(expected[1], abs=1e-12)


def test_status_sev_and_input_checks() -> None:
    assert guards.status(3.0, 1.0, "<=", 0.0, sev="warn") == ("warn", -2.0)
    assert guards.status(None, 1.0, "<=", 0.0) == ("fail", None)
    margin = guards.status(1.0, 1.0, ">=", 0.0)[1]
    assert margin == 0.0 and str(margin) == "0.0"  # never -0.0
    with pytest.raises(ValueError):
        guards.status(1, 1, "=<", 0.0)
    with pytest.raises(ValueError):
        guards.status(1, 1, "<=", 0.0, near_policy="never")


def test_section_any_orientation_r_core_0001() -> None:
    """A clockwise 10 x 10 outline gives the same area as a counter-clockwise one: 100.000."""
    ccw = np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]])
    cw = ccw[::-1]
    assert m3.CrossSection([cw]).area() == 0.0  # the positive fill rule drops it (appendix B)
    for loop in (ccw, cw):
        for fill in ("even_odd", "non_zero"):
            assert guards.section([loop], fill=fill).area() == pytest.approx(100.0, abs=1e-12)
    # a closing point equal to the first is accepted; a hole of any orientation is subtracted (even-odd)
    hole = np.array([[2.0, 2.0], [2.0, 4.0], [4.0, 4.0], [4.0, 2.0]])
    assert guards.section([np.vstack([cw, cw[:1]]), hole]).area() == pytest.approx(96.0)
    with pytest.raises(CadError) as info:
        guards.section([np.array([[0.0, 0.0], [1.0, 1.0], [2.0, 2.0]])])
    assert info.value.code == "E_GEOM_EMPTY"
    with pytest.raises(CadError):
        guards.section([])
    with pytest.raises(CadError) as bad:
        guards.section([ccw], fill="positive")  # type: ignore[arg-type]
    assert bad.value.code == "E_PARAM_RANGE"


def test_section_rejects_non_finite_contours() -> None:
    """A 10 x 10 outline with a 6 x 6 hole has area 100 - 36 = 64; one NaN in the hole must not drop the hole
    (area 100) silently: E_PARAM_TYPE names the contour. A 2-point contour encloses nothing and is left out."""
    outer = np.array([[0.0, 0.0], [10.0, 0.0], [10.0, 10.0], [0.0, 10.0]])
    hole = np.array([[2.0, 2.0], [2.0, 8.0], [8.0, 8.0], [8.0, 2.0]])
    assert guards.section([outer, hole]).area() == pytest.approx(64.0, abs=1e-12)
    bad_hole = hole.copy()
    bad_hole[1, 0] = np.nan
    with guards.collect_warnings(), pytest.raises(CadError) as err:
        guards.section([outer, bad_hole])
    assert err.value.code == "E_PARAM_TYPE" and "contour 1" in err.value.msg
    with pytest.raises(CadError):
        guards.section([np.array([[0.0, 0.0], [np.inf, 0.0], [10.0, 10.0]])])
    assert guards.section([outer, hole, np.array([[0.0, 0.0], [5.0, 5.0]])]).area() == pytest.approx(64.0, abs=1e-12)


def test_checked_removes_slivers_r_core_0002() -> None:
    """A 10 mm cube united with a 0.1 x 0.1 x 0.01 chip (1e-4 mm3) 20 mm away: the chip is removed."""
    cube = m3.Manifold.cube((10, 10, 10))
    chip = m3.Manifold.cube((0.1, 0.1, 0.01)).translate((20, 0, 0))
    ctx = FakeCtx()
    out = guards.checked(cube + chip, op="mesh.boolean", expect_bodies=1, ctx=ctx)
    assert out.volume() == pytest.approx(1000.0)
    assert len(out.decompose()) == 1
    assert [w[0] for w in ctx.warned] == ["W_SLIVERS_REMOVED"]
    assert ctx.warned[0][2]["count"] == 1
    assert ctx.warned[0][2]["volume_mm3"] == pytest.approx(1e-4)


def test_checked_body_count_and_empty_r_core_0002() -> None:
    a = m3.Manifold.cube((10, 10, 10))
    b = a.translate((20, 0, 0))
    with pytest.raises(CadError) as info:
        guards.checked(a + b, op="mesh.boolean", expect_bodies=1)
    assert info.value.code == "E_GEOM_BODIES"
    assert info.value.param == "expect_bodies"
    assert guards.checked(a + b, op="mesh.boolean", expect_bodies=2).volume() == pytest.approx(2000.0)
    with pytest.raises(CadError) as empty:
        guards.checked(a ^ b, op="mesh.boolean")
    assert empty.value.code == "E_GEOM_EMPTY"
    fix = empty.value.fix or ""
    assert "clockwise" in fix and "overlap" in fix and "cutter" in fix
    with pytest.raises(CadError) as only:
        guards.checked(m3.Manifold.cube((0.1, 0.1, 0.01)), op="tiny")
    assert only.value.code == "E_GEOM_EMPTY"
    assert guards.checked(m3.Manifold.cube((0.1, 0.1, 0.01)), op="tiny", sliver_mm3=0.0).volume() > 0


def test_warnings_reach_ctx_collector_or_python() -> None:
    ctx = FakeCtx()
    guards.warn("W_NAMES_RESET", "reset", ctx=ctx, feature="h")
    assert ctx.warned == [("W_NAMES_RESET", "reset", {"feature": "h"})]
    with guards.collect_warnings() as outer:
        guards.warn("W_NAMES_RESET", "a")
        with guards.collect_warnings() as inner:
            guards.warn("W_TAG_LOST", "b")
        guards.warn("W_INTENT_LOST", "c")
    assert [w["code"] for w in outer] == ["W_NAMES_RESET", "W_INTENT_LOST"]
    assert [w["code"] for w in inner] == ["W_TAG_LOST"]
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        guards.warn("W_SLIVERS_REMOVED", "lost")
    assert len(caught) == 1
    assert isinstance(caught[0].message, guards.KernelWarning)
    assert caught[0].message.code == "W_SLIVERS_REMOVED"


def test_cluster_merges_nearby_points() -> None:
    pts = np.array([[0.0, 0.0, 0.0], [1.5, 0.0, 0.0], [3.0, 0.0, 0.0], [10.0, 0.0, 0.0], [10.0, 0.0, 1.0]])
    sizes = np.array([1.0, 4.0, 1.0, 0.5, 0.25])
    out = guards.cluster(pts, sizes, radius_mm=2.0)
    assert [c.count for c in out] == [3, 2]
    assert out[0].at_mm == (1.5, 0.0, 0.0)  # the largest size is the worst spot
    assert out[0].size == pytest.approx(6.0)
    assert out[0].extent_mm == (0.0, 0.0, 0.0, 3.0, 0.0, 0.0)
    assert out[1].at_mm == (10.0, 0.0, 0.0)
    assert [c.count for c in guards.cluster(pts, sizes, radius_mm=0.0)] == [1, 1, 1, 1, 1]
    assert guards.cluster(np.zeros((0, 3)), np.zeros(0)) == []
    flat = guards.cluster(np.array([[0.0, 0.0], [0.5, 0.0]]), np.array([1.0, 2.0]))
    assert flat[0].at_mm == (0.5, 0.0, 0.0) and flat[0].count == 2
