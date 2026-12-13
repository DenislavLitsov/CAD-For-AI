"""Acceptance tests of sketch.info (ARCHITECTURE.md 8.3)."""

from __future__ import annotations

import math

from cad_for_ai.testing import approx, call


def test_plate() -> None:
    """fixture:sketch_plate (60 x 40, d10 hole at (15, 0)): area 2400 - 25 pi, perimeter 200 + 10 pi, 2 loops, 1
    hole; the narrowest feature is 10 mm (the hole's width, and the wall from the hole to the right edge: 30 - 20)
    within twice the 0.001 mm sagitta; no open ends or crossings; status well (fixed by its parameters)."""
    res = call("sketch.info", sketch="fixture:sketch_plate")
    d = res.data
    assert d["area_mm2"] == approx(2400 - 25 * math.pi, rel=1e-12)
    assert d["perimeter_mm"] == approx(200 + 10 * math.pi, rel=1e-12)
    assert (d["loops"], d["holes"], d["self_intersections"]) == (2, 1, 0)
    assert d["min_feature_mm"] == approx(10.0, abs=0.002)
    assert d["open_ends"] == [] and d["status"] == "well" and d["dof"] == 0
    assert res.findings == []


def test_open_ends() -> None:
    """A U of three lines (0,0)-(10,0)-(10,10)-(0,10) has two open ends 10 mm apart: the table lists both with
    gap 10 and two SKETCH_OPEN_END findings point at them; closing the U (negative control) leaves none."""
    pts = [[0, 0], [10, 0], [10, 10], [0, 10]]
    u = call("sketch.polygon", points_mm=pts, closed=False).models["out"]
    res = call("sketch.info", sketch=u)
    rows = res.data["open_ends"]
    assert sorted(tuple(r["at_mm"]) for r in rows) == [(0.0, 0.0), (0.0, 10.0)]
    assert all(r["gap_mm"] == approx(10.0) for r in rows)
    assert [f.code for f in res.findings] == ["SKETCH_OPEN_END", "SKETCH_OPEN_END"]
    closed = call("sketch.polygon", points_mm=pts).models["out"]
    assert call("sketch.info", sketch=closed).data["open_ends"] == []


def test_crossing() -> None:
    """Two lines crossing at (5, 5) report one self-intersection with a finding there (and 4 open ends)."""
    sk = call(
        "sketch.create",
        entities=[{"type": "line", "p0": [0, 0], "p1": [10, 10]}, {"type": "line", "p0": [0, 10], "p1": [10, 0]}],
    ).models["out"]
    res = call("sketch.info", sketch=sk)
    assert res.data["self_intersections"] == 1
    hit = [f for f in res.findings if f.code == "SKETCH_SELF_INTERSECTION"]
    assert len(hit) == 1 and hit[0].at == approx((5.0, 5.0, 0.0))
    assert len(res.data["open_ends"]) == 4


def test_dof_states() -> None:
    """A sketch from sketch.create keeps its constraints, so info re-solves them: a line with one length is under
    with dof 3 (its 4 coordinates minus 1 row)."""
    sk = call(
        "sketch.create",
        entities=[{"type": "line", "p0": [0, 0], "p1": [10, 0]}],
        constraints=[{"type": "length", "refs": ["e0"], "value_mm": 12}],
    ).models["out"]
    res = call("sketch.info", sketch=sk)
    assert res.data["status"] == "under" and res.data["dof"] == 3


def test_repeated_entities_count_once() -> None:
    """Repeated entities (as DXF exports often have) count once and are reported as overlaps: a 50 mm square on CUT
    with the same r 5 circle twice encloses 2500 - 25 pi with one hole (not two); the square with one side drawn
    twice encloses 2500 in one loop (not an open U); each repeat is one SKETCH_SELF_INTERSECTION finding."""
    from cad_for_ai.kernel.flat import FlatModel

    corners = [[-25, -25], [25, -25], [25, 25], [-25, 25]]
    square = [{"id": f"e{k}", "type": "line", "p0": corners[k], "p1": corners[(k + 1) % 4]} for k in range(4)]
    hole = {"type": "circle", "c": [0, 0], "r": 5}
    twice = FlatModel(layers={"CUT": [*square, {"id": "e4", **hole}, {"id": "e5", **hole}]})
    res = call("sketch.info", sketch=twice)
    assert res.data["area_mm2"] == approx(2500 - 25 * math.pi, rel=1e-12)
    assert (res.data["loops"], res.data["holes"], res.data["self_intersections"]) == (2, 1, 1)
    side = FlatModel(layers={"CUT": [*square, {**square[0], "id": "e4", "p0": square[0]["p1"], "p1": square[0]["p0"]}]})
    res = call("sketch.info", sketch=side)
    assert res.data["area_mm2"] == approx(2500.0, rel=1e-12)
    assert (res.data["loops"], res.data["self_intersections"]) == (1, 1) and res.data["open_ends"] == []
    assert [f.code for f in res.findings] == ["SKETCH_SELF_INTERSECTION"]
