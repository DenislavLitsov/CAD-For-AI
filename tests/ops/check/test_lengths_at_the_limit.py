"""Walls, gaps and bridges exactly at the limit of a check. A length meets its limit when it misses it by no more than
the 0.001 mm the checks state for lengths; the last digit of a computed one (0.34999999999999865 against 0.35) says
nothing. A miss of 0.005 mm counts."""

from __future__ import annotations

from typing import Any

import manifold3d as m3d
import pytest

from cad_for_ai.kernel import guards
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import call, envelope


def _model(*boxes: tuple[tuple[float, float, float], tuple[float, float, float]]) -> MeshModel:
    """A model of boxes (size, corner)."""
    solid = m3d.Manifold.batch_boolean([m3d.Manifold.cube(s).translate(at) for s, at in boxes], m3d.OpType.Add)
    return MeshModel.from_manifold(solid, feature="block")


def _status(result: Any, check_id: str) -> str:
    (check,) = [c for c in result.checks if c.id == check_id]
    return str(check.status)


def test_at_the_limit_is_not_below_it() -> None:
    """The rule itself: only a miss of more than the tolerance is below. Turned round it serves upper limits."""
    for value in (0.35, 0.34999999999999865, 0.349, 0.36):
        assert not guards.below(value, 0.35)
    assert guards.below(0.3489, 0.35) and guards.below(0.345, 0.35)
    assert not guards.below(10, 10.0009) and guards.below(10, 10.002)
    assert not guards.below(0.345, 0.35, 0.01) and guards.below(0.335, 0.35, 0.01)


@pytest.mark.parametrize(
    ("op", "params", "limit", "check_id", "missed"),
    [
        ("check.sla", {}, 0.5, "sla.min_wall_mm", "fail"),
        ("check.sls", {}, 0.8, "sls.min_wall_mm", "fail"),
        ("check.mjf", {"printer": "printer:mjf_generic_pa12"}, 0.8, "mjf.min_wall_mm", "fail"),
        ("check.dmls", {"printer": "printer:dmls_generic"}, 0.8, "dmls.thin_wall_min_mm", "fail"),
        ("check.casting", {"min_wall_mm": 3}, 3.0, "casting.wall_min_mm", "fail"),
        ("check.molding", {}, 1.2, "mold.wall_min_mm", "fail"),
        ("check.cnc", {}, 0.8, "cnc.thin_wall_min_mm", "warn"),
    ],
)
def test_a_wall_of_exactly_the_minimum_is_thick_enough(
    op: str, params: dict[str, Any], limit: float, check_id: str, missed: str
) -> None:
    """A plate 20 x 12 mm of the minimum thickness, lying where its two faces are rounded differently."""
    for thickness, status in ((limit, "pass"), (limit - 0.0009, "pass"), (limit - 0.005, missed)):
        result = call(op, model=_model(((20, 12, thickness), (0.3, -0.7, 0.1))), **params)
        assert _status(result, check_id) == status, (thickness, [(c.id, c.value, c.status) for c in result.checks])
        thin = [f for f in result.findings if "WALL" in f.code]
        assert bool(thin) is (status != "pass"), (thickness, thin)


@pytest.mark.parametrize(
    ("op", "params", "check_id"),
    [
        ("check.sls", {}, "sls.min_wall_mm"),
        ("check.dmls", {"printer": "printer:dmls_generic"}, "dmls.thin_wall_min_mm"),
        ("check.cnc", {}, "cnc.thin_wall_min_mm"),
    ],
)
def test_a_round_wall_at_the_minimum_is_near_it(op: str, params: dict[str, Any], check_id: str) -> None:
    """The wall of a tube is measured to 0.009 mm only. At the least 0.8 mm it is near the limit, on either side, and a
    thicker wall never has a worse status than a thinner one."""
    order = {"fail": 0, "warn": 0, "near": 1, "pass": 2}
    found = []
    for wall in (0.75, 0.8, 0.805, 0.85):
        bore = m3d.Manifold.cylinder(14, 8 - wall, 8 - wall, 96).translate((0, 0, -1))
        tube = MeshModel.from_manifold(m3d.Manifold.cylinder(12, 8, 8, 96) - bore, feature="tube")
        found.append(order[_status(call(op, model=tube, **params), check_id)])
    assert found == [0, 1, 1, 2]


@pytest.mark.parametrize(
    ("op", "printer", "limit", "check_id", "code"),
    [
        ("check.fdm", "printer:fdm_generic_0.4", 0.35, "fdm.xy_gap_min_mm", "FDM_GAP_FUSE"),
        ("check.sls", "printer:sls_generic_pa12", 0.5, "sls.min_clearance_mm", "SLS_CLEARANCE"),
        ("check.mjf", "printer:mjf_generic_pa12", 0.5, "mjf.min_clearance_mm", "MJF_CLEARANCE"),
    ],
)
def test_a_gap_of_exactly_the_least_is_wide_enough(
    op: str, printer: str, limit: float, check_id: str, code: str
) -> None:
    """Two blocks beside each other, where the gap is rounded up and where it is rounded down. The reply keeps the
    measured number."""
    for at in (0.1, 110.7):
        for gap, status in ((limit, "pass"), (limit - 0.001, "pass"), (limit - 0.005, "fail"), (limit + 0.01, "pass")):
            pair = _model(((3, 3, 3), (at, 0, 0)), ((3, 3, 3), (at + 3 + gap, 0, 0)))
            result = call(op, model=pair, printer=printer)
            assert _status(result, check_id) == status, (at, gap, result.data)
            assert (code in {f.code for f in result.findings}) is (status == "fail")
            assert result.data[check_id.partition(".")[2]] == pytest.approx(gap, abs=1e-6)


def test_first_layer_pieces_and_bridges_at_their_limits() -> None:
    """Generic printer: first-layer pieces 0.15 + 0.42 = 0.57 mm apart do not merge, and a bridge of 10 mm is allowed.
    Both are warnings. The span is measured to 0.05 mm, so 10.03 mm is near the limit and 10.2 mm is beyond it."""
    for gap, status in ((0.57, "pass"), (0.569, "pass"), (0.565, "warn")):
        result = call("check.fdm", model=_model(((10, 10, 10), (0.1, 0, 0)), ((10, 10, 10), (10.1 + gap, 0, 0))))
        assert _status(result, "fdm.first_layer_gap_min_mm") == status, gap
        assert ("FDM_FIRST_LAYER_GAP" in {f.code for f in result.findings}) is (status == "warn")
    for span, found in ((9.5, False), (10.0, False), (10.2, True)):
        roof = _model(((5, 8, 6), (0, 0, 0)), ((5, 8, 6), (5 + span, 0, 0)), ((10 + span, 8, 2), (0, 0, 6)))
        result = call("check.fdm", model=roof)
        assert result.data["bridge_max_span_mm"] == pytest.approx(span, abs=0.05)
        assert ("FDM_BRIDGE" in {f.code for f in result.findings}) is found, span
        assert (_status(result, "fdm.bridge_max_span_mm") == "warn") is found


def test_what_the_agent_reads_at_the_limit() -> None:
    """The gap of 0.35 mm that the profile asks for gets a clean row with its number, and no finding."""
    pair = _model(((10, 10, 10), (0, 0, 0)), ((10, 10, 10), (10.35, 0, 0)))
    env = envelope("check.fdm", model=pair, detail="full")
    table = env["checks"]
    (row,) = [dict(zip(table["cols"], r)) for r in table["rows"] if r[0] == "fdm.xy_gap_min_mm"]
    assert row["status"] == "pass" and (row["value"], row["limit"]) == (pytest.approx(0.35), 0.35)
    assert "FDM_GAP_FUSE" not in str(env["findings"]) and "xy gap 0.35 mm" in env["summary"]


def test_a_root_gap_of_exactly_the_most_can_be_welded() -> None:
    """check.weld allows a root gap up to max_gap_mm: 0.7 mm for a limit of 0.7 passes, 0.705 mm fails."""
    seam = {"type": "fillet", "a": "base.top", "b": "web.bottom"}
    for gap, status in ((0.7, "pass"), (0.7009, "pass"), (0.705, "fail")):
        result = call("check.weld", model=f"fixture:t_joint:gap_mm={gap}", welds=[seam], max_gap_mm=0.7)
        assert _status(result, "weld.gap_max_mm") == status, (gap, result.data["gap_max_mm"])
        assert ("WELD_GAP" in {f.code for f in result.findings}) is (status == "fail")
