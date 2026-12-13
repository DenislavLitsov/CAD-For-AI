"""Acceptance tests of sketch.create (ARCHITECTURE.md 8.3): the constraint solver's status, dof, free entities,
redundancy and conflicts on sketches with closed-form answers."""

from __future__ import annotations

import math
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call

ROUGH_RECT = [
    {"type": "line", "p0": [0, 0], "p1": [38, 1]},
    {"type": "line", "p0": [38, 1], "p1": [39, 22]},
    {"type": "line", "p0": [39, 22], "p1": [1, 21]},
    {"type": "line", "p0": [1, 21], "p1": [0, 0]},
]
CORNERS = [
    {"type": "coincident", "refs": ["e0.p1", "e1.p0"]},
    {"type": "coincident", "refs": ["e1.p1", "e2.p0"]},
    {"type": "coincident", "refs": ["e2.p1", "e3.p0"]},
    {"type": "coincident", "refs": ["e3.p1", "e0.p0"]},
    {"type": "horizontal", "refs": ["e0"]},
    {"type": "horizontal", "refs": ["e2"]},
    {"type": "vertical", "refs": ["e1"]},
    {"type": "vertical", "refs": ["e3"]},
]
WIDTH = {"type": "distance", "refs": ["e0.p0", "e0.p1"], "value_mm": "w"}
HEIGHT = {"type": "distance", "refs": ["e1.p0", "e1.p1"], "value_mm": 20}
FIX = {"type": "fix", "refs": ["e0.p0"], "at_mm": [0, 0]}


def _ents(res: Any) -> dict[str, dict[str, Any]]:
    return {e["id"]: dict(e) for e in res.models["out"].entities}


def test_rect_well() -> None:
    """A roughly drawn 4-line rectangle with 4 coincident, 2 horizontal, 2 vertical constraints, width w = 40 (a
    named dim), height 20 and one fixed corner: 16 unknowns, 16 independent rows, so dof 0 and status well; the
    area is 40 x 20 = 800.000 and the corner opposite the fix lies at (40, 20)."""
    res = call("sketch.create", entities=ROUGH_RECT, constraints=[*CORNERS, WIDTH, HEIGHT, FIX], dims={"w": 40})
    assert res.data["dof"] == 0 and res.data["status"] == "well"
    assert res.data["free"] == [] and res.data["redundant"] == []
    assert res.data["area_mm2"] == approx(800.0, rel=1e-9)
    assert res.data["perimeter_mm"] == approx(120.0, rel=1e-9)
    assert res.data["residual_mm"] <= 1e-6
    corner = _ents(res)["e1"]["p1"]
    assert corner[0] == approx(40.0, abs=1e-9) and corner[1] == approx(20.0, abs=1e-9)
    sk = res.models["out"]
    assert dict(sk.dims) == {"w": 40.0} and len(sk.constraints) == 11


def test_rect_under() -> None:
    """Dropping the width leaves one motion: the right edge e1 slides along x, carrying the ends e0.p1 and e2.p0
    (dof 1, status under, free names the entity e1)."""
    res = call("sketch.create", entities=ROUGH_RECT, constraints=[*CORNERS, HEIGHT, FIX])
    assert res.data["status"] == "under" and res.data["dof"] == 1
    assert "e1" in res.data["free"]
    assert res.data["free"] == ["e0.p1", "e1", "e2.p0"]


def test_require_well_negative_control() -> None:
    """require=well rejects the under-constrained rectangle with E_SKETCH_UNDER naming the free entity, and passes
    the repaired one (width restored)."""
    with pytest.raises(CadError) as err:
        call("sketch.create", entities=ROUGH_RECT, constraints=[*CORNERS, HEIGHT, FIX], require="well")
    assert err.value.code == "E_SKETCH_UNDER" and "e1" in err.value.msg
    ok = call(
        "sketch.create",
        entities=ROUGH_RECT,
        constraints=[*CORNERS, WIDTH, HEIGHT, FIX],
        dims={"w": 40},
        require="well",
    )
    assert ok.data["dof"] == 0


def test_triangle_345() -> None:
    """Three lines joined end to end with lengths 3, 4 and 5 form a right triangle (3^2 + 4^2 = 5^2): the angle
    between the legs of 3 and 4 is 90.000 deg; without a fix the triangle keeps its 3 rigid motions (dof 3)."""
    ents = [
        {"type": "line", "p0": [0, 0], "p1": [3.2, 0.1]},
        {"type": "line", "p0": [3.2, 0.1], "p1": [0.2, 3.9]},
        {"type": "line", "p0": [0.2, 3.9], "p1": [0, 0]},
    ]
    cons = [
        {"type": "coincident", "refs": ["e0.p1", "e1.p0"]},
        {"type": "coincident", "refs": ["e1.p1", "e2.p0"]},
        {"type": "coincident", "refs": ["e2.p1", "e0.p0"]},
        {"type": "distance", "refs": ["e0.p0", "e0.p1"], "value_mm": 3},
        {"type": "distance", "refs": ["e1.p0", "e1.p1"], "value_mm": 5},
        {"type": "distance", "refs": ["e2.p0", "e2.p1"], "value_mm": 4},
    ]
    res = call("sketch.create", entities=ents, constraints=cons)
    e = _ents(res)
    leg_a = [e["e0"]["p1"][i] - e["e0"]["p0"][i] for i in range(2)]
    leg_b = [e["e2"]["p0"][i] - e["e2"]["p1"][i] for i in range(2)]
    cos = (leg_a[0] * leg_b[0] + leg_a[1] * leg_b[1]) / (math.hypot(*leg_a) * math.hypot(*leg_b))
    assert math.degrees(math.acos(cos)) == approx(90.0, abs=1e-9)
    assert res.data["dof"] == 3 and res.data["status"] == "under"
    assert res.data["area_mm2"] == approx(6.0, rel=1e-9)  # 3 x 4 / 2


def test_free_line() -> None:
    """A line alone has 4 unknowns (two points) and no constraint: dof 4, free names the whole line."""
    res = call("sketch.create", entities=[{"type": "line", "p0": [0, 0], "p1": [10, 5]}])
    assert res.data["dof"] == 4 and res.data["free"] == ["e0"]


def test_tangent_arc() -> None:
    """An arc of radius 5 tangent to a fixed line y = 0, drawn with its centre at y = 4.5: after solving, its centre
    lies at distance r = 5 from the line within 1e-9 mm."""
    ents = [
        {"type": "line", "p0": [0, 0], "p1": [10, 0]},
        {"type": "arc", "c": [10, 4.5], "r": 4, "a0_deg": -90, "a1_deg": 0},
    ]
    cons = [
        {"type": "fix", "refs": ["e0"]},
        {"type": "tangent", "refs": ["e0", "e1"]},
        {"type": "radius", "refs": ["e1"], "value_mm": 5},
    ]
    res = call("sketch.create", entities=ents, constraints=cons)
    arc = _ents(res)["e1"]
    assert arc["r"] == approx(5.0, abs=1e-9)
    assert abs(abs(arc["c"][1]) - arc["r"]) <= 1e-9


def test_conflict() -> None:
    """Lengths 10 and 20 on one line cannot both hold: E_SKETCH_CONFLICT names both constraints (and only them,
    the minimal set: the fix of the line's start is not part of the conflict); dropping one solves (negative
    control)."""
    ents = [{"type": "line", "p0": [0, 0], "p1": [10, 0]}]
    cons = [
        {"id": "c0", "type": "fix", "refs": ["e0.p0"]},
        {"id": "c1", "type": "length", "refs": ["e0"], "value_mm": 10},
        {"id": "c2", "type": "length", "refs": ["e0"], "value_mm": 20},
    ]
    with pytest.raises(CadError) as err:
        call("sketch.create", entities=ents, constraints=cons)
    assert err.value.code == "E_SKETCH_CONFLICT"
    assert "c1" in err.value.msg and "c2" in err.value.msg and "c0" not in err.value.msg
    assert [row["ref"] for row in err.value.candidates] == ["c1", "c2"]
    ok = call("sketch.create", entities=ents, constraints=cons[:2])
    assert ok.data["status"] == "under"


def test_redundant_is_over() -> None:
    """A fully fixed line plus a horizontal constraint it already satisfies: the horizontal row depends on the fix
    rows, so dof 0, status over and redundant names it."""
    ents = [{"type": "line", "p0": [0, 0], "p1": [10, 0]}]
    cons = [{"id": "c0", "type": "fix", "refs": ["e0"]}, {"id": "c1", "type": "horizontal", "refs": ["e0"]}]
    res = call("sketch.create", entities=ents, constraints=cons)
    assert res.data["dof"] == 0 and res.data["status"] == "over" and len(res.data["redundant"]) == 1


def test_constraint_errors() -> None:
    """Malformed constraints are listed in one E_PARAM_TYPE: an unknown type (with a suggestion), a ref to a missing
    entity and an unknown dims name."""
    ents = [{"type": "line", "p0": [0, 0], "p1": [10, 0]}]
    cons = [
        {"type": "horizontl", "refs": ["e0"]},
        {"type": "length", "refs": ["e9"], "value_mm": 3},
        {"type": "length", "refs": ["e0"], "value_mm": "width"},
    ]
    with pytest.raises(CadError) as err:
        call("sketch.create", entities=ents, constraints=cons, dims={"w": 3})
    assert err.value.code == "E_PARAM_TYPE" and err.value.param == "constraints"
    assert "horizontal" in err.value.msg and "e9" in err.value.msg and "width" in err.value.msg


def test_plane() -> None:
    """The sketch lies on the requested plane: plane:z=5 has origin (0, 0, 5) and normal +z, so a circle r 5 about
    the origin spans x -5..5 at z 5; its area is 25 pi."""
    res = call("sketch.create", entities=[{"type": "circle", "c": [0, 0], "r": 5}], plane="plane:z=5")
    sk = res.models["out"]
    assert sk.plane[0] == (0.0, 0.0, 5.0) and sk.plane[2] == (0.0, 0.0, 1.0)
    lo, hi = sk.bbox()
    assert lo[2] == approx(5.0) and hi[0] == approx(5.0, abs=1e-12)
    assert res.data["area_mm2"] == approx(25 * math.pi, rel=1e-12)


def test_constrained_slot_is_well() -> None:
    """A slot drawn as line, arc, line, arc joined end to end with coincident and tangent constraints, the lower
    line horizontal and 30 long, the right radius 6 = the left one, the left centre fixed at (0, 0): every
    unknown is fixed (18 unknowns, 18 independent rows; a tangent at a joined end is tangency at that end, so it
    leaves no first-order slide), dof 0, status well; area 30 x 12 + pi 6^2 = 473.097, perimeter 2 x 30 + 2 pi 6."""
    ents = [
        {"type": "line", "p0": [-10, -5], "p1": [10, -5]},
        {"type": "arc", "c": [10, 0], "r": 5, "a0_deg": -90, "a1_deg": 90},
        {"type": "line", "p0": [10, 5], "p1": [-10, 5]},
        {"type": "arc", "c": [-10, 0], "r": 5, "a0_deg": 90, "a1_deg": 270},
    ]
    joints = [("e0.p1", "e1.p0"), ("e1.p1", "e2.p0"), ("e2.p1", "e3.p0"), ("e3.p1", "e0.p0")]
    cons = [{"type": "coincident", "refs": list(j)} for j in joints]
    cons += [{"type": "tangent", "refs": [a, b]} for a, b in (("e0", "e1"), ("e2", "e1"), ("e0", "e3"), ("e2", "e3"))]
    cons += [
        {"type": "horizontal", "refs": ["e0"]},
        {"type": "radius", "refs": ["e1"], "value_mm": 6},
        {"type": "equal", "refs": ["e1", "e3"]},
        {"type": "length", "refs": ["e0"], "value_mm": 30},
        {"type": "fix", "refs": ["e3.c"], "at_mm": [0, 0]},
    ]
    res = call("sketch.create", entities=ents, constraints=cons, require="well")
    assert (res.data["status"], res.data["dof"], res.data["free"], res.data["redundant"]) == ("well", 0, [], [])
    assert res.data["area_mm2"] == approx(360 + 36 * math.pi, rel=1e-9)
    assert res.data["perimeter_mm"] == approx(60 + 12 * math.pi, rel=1e-9)
    right = _ents(res)["e1"]
    assert right["c"] == approx([30.0, 0.0], abs=1e-9) and right["r"] == approx(6.0, abs=1e-9)


def test_overlapping_circles_are_even_odd() -> None:
    """Two r 10 circles with centres 10 apart in one sketch: their lens is inside both, so the even-odd fill (what
    mesh.extrude fills) leaves it empty: 2 pi r^2 - 2 lens with lens = 2 r^2 acos(d / 2r) - (d / 2) sqrt(4 r^2 - d^2)
    = 122.837, i.e. 382.645 in two crescents; the circles cross at (5, +-sqrt(75)): two SKETCH_SELF_INTERSECTION
    findings."""
    r, d = 10.0, 10.0
    lens = 2 * r * r * math.acos(d / (2 * r)) - d / 2 * math.sqrt(4 * r * r - d * d)
    res = call(
        "sketch.create",
        entities=[{"type": "circle", "c": [0, 0], "r": r}, {"type": "circle", "c": [d, 0], "r": r}],
    )
    assert res.data["area_mm2"] == approx(2 * math.pi * r * r - 2 * lens, rel=1e-12)
    assert (res.data["profiles"], res.data["holes"]) == (2, 0)
    hits = sorted(f.at for f in res.findings if f.code == "SKETCH_SELF_INTERSECTION")
    assert hits == [approx((5.0, -math.sqrt(75), 0.0)), approx((5.0, math.sqrt(75), 0.0))]


def test_conflict_in_a_chain() -> None:
    """A staircase of 6 lines (horizontal 10, vertical 5, alternating, joined end to end, the start fixed) ends at
    (30, 15); an extra distance of 1 between its start and end contradicts the chain: E_SKETCH_CONFLICT names the
    distance, and the residual rows (candidates) list it among the largest; the chain alone is well-constrained
    (negative control)."""
    ents, cons = [], []
    x, y = 0.0, 0.0
    for i in range(6):
        end = (x + 10.3, y + 0.2) if i % 2 == 0 else (x + 0.1, y + 5.2)
        ents.append({"type": "line", "p0": [x, y], "p1": list(end)})
        cons.append({"type": "horizontal" if i % 2 == 0 else "vertical", "refs": [f"e{i}"]})
        cons.append({"type": "length", "refs": [f"e{i}"], "value_mm": 10 if i % 2 == 0 else 5})
        if i:
            cons.append({"type": "coincident", "refs": [f"e{i - 1}.p1", f"e{i}.p0"]})
        x, y = end
    cons.append({"type": "fix", "refs": ["e0.p0"], "at_mm": [0, 0]})
    ok = call("sketch.create", entities=ents, constraints=cons)
    assert ok.data["status"] == "well" and ok.data["dof"] == 0
    bad = [*cons, {"id": "c99", "type": "distance", "refs": ["e0.p0", "e5.p1"], "value_mm": 1}]
    with pytest.raises(CadError) as err:
        call("sketch.create", entities=ents, constraints=bad)
    assert err.value.code == "E_SKETCH_CONFLICT" and "c99" in err.value.msg
    assert "c99" in [row["ref"] for row in err.value.candidates]
