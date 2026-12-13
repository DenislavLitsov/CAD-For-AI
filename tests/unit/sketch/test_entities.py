"""Unit tests of lib/sketch/entities.py: validation, named points, exact primitives and intersections."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.lib.sketch.entities import (
    Prim,
    entity_prims,
    intersect,
    named_points,
    next_id,
    normalise_entities,
    prims_to_entities,
    transform_entities,
)
from cad_for_ai.testing import approx


def test_normalise_assigns_ids_and_lists_problems() -> None:
    """Missing ids get the smallest free e<k>; every problem is listed in one E_PARAM_TYPE."""
    ents = normalise_entities([{"id": "e1", "type": "point", "p": [0, 0]}, {"type": "circle", "c": [0, 0], "r": 1}])
    assert [e["id"] for e in ents] == ["e1", "e0"]
    assert next_id(["e0", "e1", "e3"]) == "e2"
    with pytest.raises(CadError) as err:
        normalise_entities(
            [
                {"type": "line", "p0": [0, 0], "p1": [0, 0]},
                {"type": "blob"},
                {"id": "x1", "type": "point", "p": [0, 0]},
                {"type": "circle", "c": [0, 0], "r": -1},
            ]
        )
    assert err.value.code == "E_PARAM_TYPE" and err.value.param == "entities"
    assert "zero-length" in err.value.msg and "blob" in err.value.msg and "+1 more" in err.value.msg


def test_named_points() -> None:
    """Arc ends from c, r and the angles; polylines name their points p0..p<k>."""
    arc = {"type": "arc", "c": [1, 1], "r": 2, "a0_deg": 0, "a1_deg": 90}
    pts = named_points(arc)
    assert pts["p0"] == approx((3.0, 1.0)) and pts["p1"] == approx((1.0, 3.0)) and pts["c"] == (1.0, 1.0)
    assert list(named_points({"type": "polyline", "pts": [[0, 0], [1, 0], [1, 1]]})) == ["p0", "p1", "p2"]


def test_prim_areas_and_lengths() -> None:
    """Green's theorem: a full circle r 3 encloses 9 pi; the half disc (arc of pi + its chord) pi r^2 / 2; a
    clockwise loop is negative; lengths r |sweep|."""
    circle = entity_prims({"id": "e0", "type": "circle", "c": [2, -1], "r": 3})[0]
    assert circle.closed and circle.green() == approx(9 * math.pi, rel=1e-12)
    arc = entity_prims({"id": "e0", "type": "arc", "c": [0, 0], "r": 3, "a0_deg": 0, "a1_deg": 180})[0]
    chord = Prim("line", arc.b, arc.a)
    assert arc.green() + chord.green() == approx(4.5 * math.pi, rel=1e-12)
    assert arc.reversed().green() + chord.reversed().green() == approx(-4.5 * math.pi, rel=1e-12)
    assert arc.length() == approx(3 * math.pi)


def test_prim_offset_points_and_bbox() -> None:
    """Moving a counter-clockwise arc to its right grows its radius (it is the outside); a clockwise arc shrinks;
    collapse gives None. Discretised points keep exact ends; the bbox of a quarter arc includes its axis extreme."""
    ccw = Prim("arc", (5.0, 0.0), (0.0, 5.0), (0.0, 0.0), 5.0, math.pi / 2)
    assert ccw.offset(1).r == 6.0 and ccw.reversed().offset(1).r == 4.0
    assert ccw.reversed().offset(6) is None
    pts = ccw.points(0.01)
    assert tuple(pts[0]) == (5.0, 0.0) and tuple(pts[-1]) == (0.0, 5.0)
    half = Prim("arc", (5.0, 0.0), (-5.0, 0.0), (0.0, 0.0), 5.0, math.pi)
    assert half.bbox() == approx((-5.0, 0.0, 5.0, 5.0), abs=1e-12)
    line = Prim("line", (0.0, 0.0), (10.0, 0.0))
    moved = line.offset(2)  # right of +x is -y
    assert moved.a == (0.0, -2.0) and moved.b == (10.0, -2.0)


def test_prim_params_distance_and_with_ends() -> None:
    """param_of and distance on lines and arcs; with_ends keeps the arc's direction."""
    arc = Prim("arc", (5.0, 0.0), (0.0, 5.0), (0.0, 0.0), 5.0, math.pi / 2)
    assert arc.param_of((3.0, 3.0)) == approx(0.5)
    assert arc.distance((7.0, 7.0)) == approx(math.hypot(7, 7) - 5)
    assert arc.distance((0.0, -7.0)) == approx(math.dist((0, -7), (5, 0)))
    shorter = arc.with_ends(b=(5 / math.sqrt(2), 5 / math.sqrt(2)))
    assert shorter.sweep == approx(math.pi / 4)
    line = Prim("line", (0.0, 0.0), (10.0, 0.0))
    assert line.sub(0.25, 0.75).a == (2.5, 0.0) and line.param_of((20.0, 3.0)) == 1.0


def test_intersections() -> None:
    """Line-line at (1, 1); a line through a circle r 5 at x = +-4 for y = 3 (3-4-5); two r 5 circles 6 apart at
    (3, +-4); a tangent line meets a circle once; finite pieces only within their extent."""
    a = Prim("line", (0.0, 0.0), (2.0, 2.0))
    b = Prim("line", (0.0, 2.0), (2.0, 0.0))
    assert intersect(a, b) == [approx((1.0, 1.0))]
    circle = Prim("arc", (5.0, 0.0), (5.0, 0.0), (0.0, 0.0), 5.0, 2 * math.pi)
    chord = Prim("line", (-10.0, 3.0), (10.0, 3.0))
    assert sorted(intersect(chord, circle)) == [approx((-4.0, 3.0)), approx((4.0, 3.0))]
    other = Prim("arc", (11.0, 0.0), (11.0, 0.0), (6.0, 0.0), 5.0, 2 * math.pi)
    assert sorted(intersect(circle, other)) == [approx((3.0, -4.0)), approx((3.0, 4.0))]
    tangent = Prim("line", (-10.0, 5.0), (10.0, 5.0))
    assert intersect(tangent, circle) == [approx((0.0, 5.0))]
    short = Prim("line", (-10.0, 3.0), (-8.0, 3.0))
    assert intersect(short, circle) == [] and len(intersect(short, circle, extend=True)) == 2


def test_round_trip_and_transform() -> None:
    """Prims back to entities keep arcs counter-clockwise; a rotation by 90 deg about the origin and a scale by 2
    multiply the area by 4 and keep the arc's sweep."""
    cw = Prim("arc", (0.0, 5.0), (5.0, 0.0), (0.0, 0.0), 5.0, -math.pi / 2, key="k")
    (ent,) = prims_to_entities([[cw]])
    assert (ent["a0_deg"], ent["a1_deg"]) == approx((0.0, 90.0)) and ent["key"] == "k"
    sq = normalise_entities([{"type": "polyline", "pts": [[0, 0], [2, 0], [2, 1], [0, 1]], "closed": True}])
    moved = transform_entities(sq, angle_deg=90, scale=2, offset=(1, 1))
    pts = moved[0]["pts"]
    assert pts[1] == approx([1.0, 5.0]) and pts[2] == approx([-1.0, 5.0])
    arc = {"id": "e0", "type": "arc", "c": [0, 0], "r": 1, "a0_deg": 10, "a1_deg": 40}
    out = transform_entities([arc], angle_deg=90, scale=2)[0]
    assert (out["r"], out["a0_deg"], out["a1_deg"]) == (2.0, 100.0, 130.0)
