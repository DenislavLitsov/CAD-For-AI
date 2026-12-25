"""model.transform on constrained sketches: the stored constraints and named dimensions fit the moved drawing as they did
the first one, so that a dimension can still be changed afterwards."""

from __future__ import annotations

from typing import Any

import pytest

from cad_for_ai.lib.sketch.entities import normalise_entities
from cad_for_ai.lib.sketch.solver import CONSTRAINT_TYPES, Solution, solve
from cad_for_ai.testing import approx, call, envelope


def line(x0: float, y0: float, x1: float, y1: float) -> dict[str, Any]:
    return {"type": "line", "p0": [x0, y0], "p1": [x1, y1]}


def con(kind: str, *refs: str, **more: Any) -> dict[str, Any]:
    return {"type": kind, "refs": list(refs), **more}


# (entities, constraints, dims) of sketches without a degree of freedom, none of them symmetric. Together they have every
# type of constraint, and every value that a constraint can take has a name.
SKETCHES: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, float]]] = {
    "plate with one round corner": (
        [
            line(2, 1, 30, 1),
            {"type": "arc", "c": [30, 7], "r": 6, "a0_deg": -90, "a1_deg": 0},
            line(36, 7, 36, 20),
            line(36, 20, 2, 20),
            line(2, 20, 2, 1),
        ],
        [
            con("coincident", "e0.p1", "e1.p0"),
            con("coincident", "e1.p1", "e2.p0"),
            con("coincident", "e2.p1", "e3.p0"),
            con("coincident", "e3.p1", "e4.p0"),
            con("coincident", "e4.p1", "e0.p0"),
            con("horizontal", "e0"),
            con("horizontal", "e3"),
            con("vertical", "e2"),
            con("vertical", "e4"),
            con("tangent", "e0", "e1"),
            con("tangent", "e1", "e2"),
            con("radius", "e1", value_mm="corner"),
            con("distance", "e0.p0", "e3.p1", axis="y", value_mm="height"),
            con("distance", "e4.p0", "e2.p1", axis="x", value_mm="width"),
            con("fix", "e0.p0", at_mm=[2, 1]),
        ],
        {"corner": 6, "height": 19, "width": 34},
    ),
    "links at angles": (
        [line(3, 2, 31, 12), line(3, 2, 8, 16), line(8, 16, 36, 26), line(36, 26, 33, 34)],
        [
            con("fix", "e0.p0", at_mm=[3, 2]),
            con("angle", "e0", value_deg="lean"),
            con("length", "e0", value_mm="long"),
            con("coincident", "e1.p0", "e0.p0"),
            con("angle", "e0", "e1", value_deg="opening"),
            con("length", "e1", value_mm="short"),
            con("coincident", "e2.p0", "e1.p1"),
            con("parallel", "e2", "e0"),
            con("equal", "e2", "e0"),
            con("coincident", "e3.p0", "e2.p1"),
            con("perpendicular", "e3", "e0"),
            con("length", "e3", value_mm=8),
        ],
        {"lean": 20, "long": 30, "opening": 50, "short": 15},
    ),
    "circles, points and a mirror line": (
        [
            {"type": "circle", "c": [5, 4], "r": 6},
            {"type": "circle", "c": [5, 4], "r": 3},
            {"type": "circle", "c": [15, 4], "r": 4},
            line(-3, 10, 17, 10),
            {"type": "point", "p": [10, 7]},
            line(-10, -9, 2, -14),
            {"type": "point", "p": [1, -3]},
            {"type": "point", "p": [-6, -20]},
            {"type": "point", "p": [-4, -11]},
            {"type": "point", "p": [7, -16]},
        ],
        [
            con("fix", "e0.c", at_mm=[5, 4]),
            con("radius", "e0", value_mm="big"),
            con("concentric", "e1", "e0"),
            con("diameter", "e1", value_mm="bore"),
            con("tangent", "e2", "e0"),
            con("radius", "e2", value_mm=4),
            con("horizontal", "e0.c", "e2.c"),
            con("tangent", "e3", "e0"),
            con("horizontal", "e3"),
            con("distance", "e0.c", "e3.p0", axis="x", value_mm="offset"),
            con("length", "e3", value_mm=20),
            con("on", "e4", "e0"),
            con("distance", "e4", "e3", value_mm="gap"),
            con("fix", "e5"),
            con("fix", "e6"),
            con("symmetric", "e6", "e7", "e5"),
            con("midpoint", "e8", "e5"),
            con("on", "e9", "e5"),
            con("distance", "e9", "e6", value_mm="reach"),
        ],
        {"big": 6, "bore": 6, "offset": -8, "gap": 3, "reach": 14},
    ),
    "arc by its length and its start": (
        [{"type": "arc", "c": [1, 2], "r": 10, "a0_deg": 20, "a1_deg": 110}],
        [
            con("fix", "e0.c", at_mm=[1, 2]),
            con("radius", "e0", value_mm="r"),
            con("length", "e0", value_mm="span"),
            con("distance", "e0.c", "e0.p0", axis="y", value_mm="rise"),
        ],
        {"r": 10, "span": 15, "rise": 3},
    ),
    "polyline by its length": (
        [{"type": "polyline", "pts": [[1, 1], [9, 1], [9, 6]]}],
        [
            con("fix", "e0.p0", at_mm=[1, 1]),
            con("horizontal", "e0.p0", "e0.p1"),
            con("distance", "e0.p0", "e0.p1", value_mm="first"),
            con("vertical", "e0.p1", "e0.p2"),
            con("length", "e0", value_mm="all"),
        ],
        {"first": 8, "all": 13},
    ),
}

MOVES: dict[str, dict[str, Any]] = {
    "moved": {"translate_mm": [10, 5, 3]},
    "turned": {"rotate_deg": [20, -35, 50], "about_mm": [3, 1, 0]},
    "scaled": {"scale": 2.5, "about_mm": [4, 0, 0]},
    "mirrored x": {"mirror": "x"},
    "mirrored y": {"mirror": "y"},
    "mirrored z": {"mirror": "z"},
    "all at once": {"scale": 0.5, "mirror": "x", "rotate_deg": [0, 0, 30], "translate_mm": [1, 2, 3]},
}


def _sketch(name: str, **dims: float) -> Any:
    entities, constraints, values = SKETCHES[name]
    res = call("sketch.create", entities=entities, constraints=constraints, dims={**values, **dims}, plane="xz")
    assert (res.data["status"], res.data["dof"]) == ("well", 0)
    return res.models["out"]


def _solved(sketch: Any, dims: dict[str, float]) -> Solution:
    """The drawing that the stored constraints give with these dimensions."""
    return solve(normalise_entities([dict(e) for e in sketch.entities]), [dict(c) for c in sketch.constraints], dims)


def _numbers(entities: Any) -> list[float]:
    """All coordinates, radii and angles (as directions: 360 deg are 0 deg) in one list."""
    out: list[float] = []
    for e in entities:
        for key in ("p0", "p1", "p", "c"):
            out += [float(v) for v in e.get(key, ())]
        out += [float(v) for p in e.get("pts", ()) for v in p]
        out += [float(e.get("r", 0)), *((float(e.get(k, 0)) + 180.0) % 360.0 for k in ("a0_deg", "a1_deg"))]
    return out


def _entries(before: Any, after: Any) -> set[tuple[str, str]]:
    """(name of a dimension, its name after the move) of every constraint with a named value."""
    keys = ("value_mm", "value_deg")
    pairs = {(c.get(k), d.get(k)) for c, d in zip(before.constraints, after.constraints) for k in keys}
    return {(old, new) for old, new in pairs if isinstance(old, str)}


def test_the_sketches_have_every_type_of_constraint() -> None:
    assert {c["type"] for _, constraints, _ in SKETCHES.values() for c in constraints} == set(CONSTRAINT_TYPES)


@pytest.mark.parametrize("move", MOVES)
@pytest.mark.parametrize("name", SKETCHES)
def test_the_constraints_fit_the_moved_drawing(name: str, move: str) -> None:
    """The moved drawing satisfies its own constraints as it stands: solving it again moves nothing. sketch.info finds it
    well-constrained as before."""
    sketch = _sketch(name)
    moved = call("model.transform", model=sketch, **MOVES[move]).models["out"]
    again = _solved(moved, dict(moved.dims))
    assert _numbers(again.entities) == approx(_numbers(moved.entities), abs=1e-7)
    assert (again.status, again.dof) == ("well", 0)
    info = call("sketch.info", sketch=moved).data
    assert (info["status"], info["dof"]) == ("well", 0)


@pytest.mark.parametrize("move", MOVES)
@pytest.mark.parametrize("name", SKETCHES)
def test_a_dimension_can_be_changed_before_or_after_the_move(name: str, move: str) -> None:
    """Each named dimension made 5 % larger in the moved sketch gives the drawing that the sketch with the larger
    dimension has after the same move."""
    sketch = _sketch(name)
    moved = call("model.transform", model=sketch, **MOVES[move]).models["out"]
    for entry, value in sketch.dims.items():
        first = call("model.transform", model=_sketch(name, **{entry: 1.05 * value}), **MOVES[move]).models["out"]
        larger = {new: 1.05 * moved.dims[new] for old, new in _entries(sketch, moved) if old == entry}
        assert larger and _numbers(_solved(moved, {**moved.dims, **larger}).entities) == approx(
            _numbers(first.entities), abs=1e-6
        )


def test_named_lengths_grow_and_fixed_points_go_along() -> None:
    """By hand: a circle of radius r = 5 round (5, 4), twice as large, has r = 10 and its fixed centre at (10, 8). The
    constraint still says r. A mirror in y takes the centre to (5, -4). A plain move changes nothing in the sketch's own
    coordinates, not even in the last digit."""
    circle = call(
        "sketch.create",
        entities=[{"type": "circle", "c": [5, 4], "r": 5}],
        constraints=[con("radius", "e0", value_mm="r"), con("fix", "e0.c", at_mm=[5, 4])],
        dims={"r": 5, "spare_mm": 7, "count": 3},
    ).models["out"]
    double = call("model.transform", model=circle, scale=2).models["out"]
    radius, centre = double.constraints
    assert (radius["value_mm"], centre["at_mm"]) == ("r", [10.0, 8.0])
    assert dict(double.dims) == {"r": 10.0, "spare_mm": 14.0, "count": 3.0}  # a name in _mm is a length, used or not
    flipped = call("model.transform", model=circle, mirror="y").models["out"]
    assert flipped.constraints[1]["at_mm"] == [5.0, -4.0] and dict(flipped.dims) == dict(circle.dims)
    turned = call("model.transform", model=circle, rotate_deg=[12.3, 45.6, 78.9], translate_mm=[1, 2, 3]).models["out"]
    for part in ("entities", "constraints", "dims", "solve"):
        assert getattr(turned, part) == getattr(circle, part)


@pytest.mark.parametrize(("mirror", "want"), [("x", -30), ("y", -30), ("z", -30), (None, 30)])
def test_the_angle_of_a_line_to_x_is_mirrored(mirror: str | None, want: float) -> None:
    """The x axis of a sketch goes along with a mirror, so a line at 30 deg to it is at -30 deg on the other side. At
    0 deg it stays there."""
    entities = [line(0, 0, 9, 5), line(0, 0, 9, 0.1)]
    angles = [con("angle", "e0", value_deg=30), con("angle", "e1", value_deg=0)]
    sketch = call("sketch.create", entities=entities, constraints=angles).models["out"]
    out = call("model.transform", model=sketch, mirror=mirror, scale=3).models["out"]
    assert [c["value_deg"] for c in out.constraints] == [want, 0]
    assert _numbers(_solved(out, {}).entities) == approx(_numbers(out.entities), abs=1e-9)


def test_the_loose_end_of_a_mirrored_arc_has_the_other_name() -> None:
    """Arcs run counter-clockwise. The arc from 20 to 110 deg whose end p1 is free runs from -110 to -20 deg after a
    mirror in y, and its free end is p0. The record of sketch.create says so, as solving it again does."""
    arc = {"type": "arc", "c": [1, 2], "r": 10, "a0_deg": 20, "a1_deg": 110}
    fixed = [
        con("fix", "e0.c"),
        con("radius", "e0", value_mm=10),
        con("distance", "e0.c", "e0.p0", axis="y", value_mm=3),
    ]
    sketch = call("sketch.create", entities=[arc], constraints=fixed).models["out"]
    assert sketch.solve["free"] == ["e0.p1"]
    out = call("model.transform", model=sketch, mirror="y").models["out"]
    assert out.solve["free"] == ["e0.p0"] == _solved(out, {}).free
    assert out.constraints[2]["refs"] == ["e0.p1", "e0.c"] and out.constraints[2]["value_mm"] == 3


def test_names_that_no_constraint_uses_are_scaled_when_they_end_in_mm() -> None:
    """Nothing says whether an unused entry is a length, except a name in _mm. The others stay as they are, and the reply
    names them: a clearance that is still 0.4 in a sketch twice as large has to be seen. An angle in use is no news."""
    dims = {"long": 30, "lean": 20, "clearance": 0.4, "gap_mm": 0.4, "holes": 3}
    held = [con("length", "e0", value_mm="long"), con("angle", "e0", value_deg="lean")]
    link = call("sketch.create", entities=[line(3, 2, 31, 12)], constraints=held, dims=dims).models["out"]
    env = envelope("model.transform", model=link, scale=2)
    assert env["summary"].endswith("; not scaled: clearance, holes")
    out = call("model.transform", model=link, scale=2).models["out"]
    assert dict(out.dims) == {"long": 60.0, "lean": 20.0, "clearance": 0.4, "gap_mm": 0.8, "holes": 3.0}
    assert "scaled" not in envelope("model.transform", model=link, translate_mm=[5, 0, 0])["summary"]


def _shared(**dims: float) -> Any:
    """Two lines from (1, 2), 30 mm long, the first at 30 deg to +x and the second at 30 deg to the first: one name `a`
    for all of it."""
    return call(
        "sketch.create",
        entities=[line(1, 2, 27, 17), line(1, 2, 16, 28)],
        constraints=[
            con("fix", "e0.p0", at_mm=[1, 2]),
            con("coincident", "e1.p0", "e0.p0"),
            con("length", "e0", value_mm="a"),
            con("length", "e1", value_mm="a"),
            con("angle", "e0", value_deg="a"),
            con("angle", "e0", "e1", value_deg="a"),
        ],
        dims={"a": 30, **dims},
    ).models["out"]


def test_one_name_for_a_length_and_an_angle() -> None:
    """Twice the size: the lines are 60 mm long at the same angles, so one entry cannot say both. The angles keep `a`,
    the lengths get an entry of their own, and the reply says so. A name that is taken stays what it is."""
    env = envelope("model.transform", model=_shared(), scale=2, save_as="twice")
    assert env["summary"].endswith("; lengths use a_mm now, angles keep a")
    twice = call("model.transform", model=_shared(), scale=2).models["out"]
    assert dict(twice.dims) == {"a": 30.0, "a_mm": 60.0}
    assert [c.get("value_mm") or c.get("value_deg") for c in twice.constraints[2:]] == ["a_mm", "a_mm", "a", "a"]
    assert _numbers(_solved(twice, dict(twice.dims)).entities) == approx(_numbers(twice.entities), abs=1e-7)
    taken = call("model.transform", model=_shared(a_mm=5), scale=2).models["out"]
    assert dict(taken.dims) == {"a": 30.0, "a_mm": 10.0, "a_mm_2": 60.0}
    assert "a_mm" not in envelope("model.transform", model=_shared(), translate_mm=[5, 0, 0])["summary"]


def test_one_name_for_an_angle_to_x_and_one_between_lines() -> None:
    """A mirror turns the line at 30 deg to -30 deg, while the angle between two lines has no sign. The reply names the
    entries whose sign has changed, new or not."""
    env = envelope("model.transform", model=_shared(), mirror="y")
    assert env["summary"].endswith("; angles to +x changed sign: a is a_mirrored now")
    leaning = envelope("model.transform", model=_sketch("links at angles"), mirror="y")
    assert leaning["summary"].endswith("; angles to +x changed sign: lean")
    out = call("model.transform", model=_shared(), mirror="y").models["out"]
    assert dict(out.dims) == {"a": 30.0, "a_mirrored": -30.0}
    assert _numbers(_solved(out, dict(out.dims)).entities) == approx(_numbers(out.entities), abs=1e-7)
