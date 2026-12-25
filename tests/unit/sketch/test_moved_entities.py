"""Moving the entities of sketches and drawings (kernel.sketch.moved_entity): whatever is drawn goes where the points of
the plane go, and no field of an entity stays behind."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.flat import FlatModel
from cad_for_ai.kernel.sketch import ENTITY_FIELDS, entity_edges, moved_entity
from cad_for_ai.lib.draw.hlr import move_entity
from cad_for_ai.lib.formats.dxf import scaled_entities
from cad_for_ai.lib.sketch.entities import ENTITY_TYPES, transform_entities
from cad_for_ai.testing import approx, call


def _fitted() -> dict[str, Any]:
    """The closed curve of sketch.spline_fit through an egg, with its exact cubics."""
    t = np.linspace(0, 2 * math.pi, 24, endpoint=False)
    egg = np.column_stack([(9 + 2 * np.cos(t)) * np.cos(t) + 4, 5 * np.sin(t) - 1])
    sketch = call("sketch.spline_fit", points_mm=egg.tolist(), closed=True, tol_mm=0.01).models["out"]
    (entity,) = sketch.entities
    assert "cubic_poles_mm" in entity
    return dict(entity)


# One entity of each type with every field that the operations write.
DRAWN: dict[str, dict[str, Any]] = {
    "line": {"id": "e0", "type": "line", "p0": [1, 2], "p1": [8, -3], "key": "n", "construction": True, "ref": "bend1"},
    "arc": {"id": "e1", "type": "arc", "c": [3, 1], "r": 5, "a0_deg": 20, "a1_deg": 130, "key": "ne"},
    "circle": {"id": "e2", "type": "circle", "c": [-4, 6], "r": 2.5, "key": "c"},
    "point": {"id": "e3", "type": "point", "p": [7, 9]},
    "polyline": {"id": "e4", "type": "polyline", "pts": [[0, 0], [6, 1], [2, 5]], "closed": True, "part": 3},
    "spline": {"id": "e5", "type": "spline", "pts": [[0, 0], [3, 4], [9, 2]], "closed": False},
    "text": {"id": "e7", "type": "text", "at": [2, 3], "h_mm": 4, "s": "H1", "bold": True, "role": "caption"},
    "dim": {"id": "e8", "type": "dim", "p0": [0, 5], "p1": [9, 5], "value_mm": 9, "h_mm": 2, "label": "9 x"},
}

MOVES = {
    "scaled": (2.0, 0.0, False),
    "turned": (1.0, 35.0, False),
    "mirrored x": (1.0, 180.0, True),
    "mirrored y": (1.0, 0.0, True),
    "all at once": (0.4, -70.0, True),
}
SHIFT = np.array([5.0, -8.0])


def _matrix(name: str) -> np.ndarray:
    """A mirror in y if there is one, then the turn, then the scale."""
    scale, deg, mirrored = MOVES[name]
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return scale * np.array([[c, -s], [s, c]]) @ np.diag([1.0, -1.0 if mirrored else 1.0])


def _along(entity: dict[str, Any]) -> np.ndarray:
    """Points along what an entity draws, an arc from its start to its end, by formulas of this test."""
    t = np.linspace(0, 1, 9)[:, None]
    if entity["type"] in ("line", "dim"):
        return (1 - t) * np.array(entity["p0"]) + t * np.array(entity["p1"])
    if entity["type"] in ("arc", "circle"):
        a0, a1 = np.radians([entity.get("a0_deg", 0.0), entity.get("a1_deg", 360.0)])
        assert a1 > a0  # counter-clockwise
        a = a0 + t * (a1 - a0)
        return np.array(entity["c"]) + entity["r"] * np.hstack([np.cos(a), np.sin(a)])
    if entity["type"] in ("polyline", "spline"):
        return np.array(entity["pts"], dtype=float)
    return np.array([entity.get("p", entity.get("at"))], dtype=float)


def _cubics(entity: dict[str, Any]) -> np.ndarray:
    """Points on the exact curve of a fitted spline."""
    poles, t = np.array(entity["cubic_poles_mm"]), np.linspace(0, 1, 9)[:, None]
    b = [(1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t**2, t**3]
    return np.vstack([sum(w * p for w, p in zip(b, poles[i : i + 4])) for i in range(0, len(poles) - 1, 3)])


@pytest.mark.parametrize("name", MOVES)
@pytest.mark.parametrize("kind", [*DRAWN, "fitted"])
def test_what_is_drawn_goes_with_the_plane(kind: str, name: str) -> None:
    """The points of the moved entity are the moved points, also those on the exact curve of a fitted spline, which
    exact parts are built from. A mirrored arc starts where it ended before."""
    entity, linear, mirrored = _fitted() if kind == "fitted" else DRAWN[kind], _matrix(name), MOVES[name][2]
    moved = moved_entity(entity, linear, SHIFT)
    want = _along(entity) @ linear.T + SHIFT
    if kind == "circle":  # its first point is at 0 deg again
        assert np.linalg.norm(want - moved["c"], axis=1) == approx(np.full(len(want), moved["r"]))
        return
    assert _along(moved) == approx(want[::-1] if mirrored and kind == "arc" else want, abs=1e-12)
    if kind == "fitted":
        assert _cubics(moved) == approx(_cubics(entity) @ linear.T + SHIFT, abs=1e-12)


def _behind(entity: dict[str, Any], linear: np.ndarray) -> dict[str, Any]:
    """What older versions stored: the drawn points were moved, the exact curve was not."""
    return {**entity, "pts": moved_entity(entity, linear)["pts"]}


@pytest.mark.brep
@pytest.mark.parametrize("name", MOVES)
def test_an_exact_curve_that_stayed_behind_is_refused(name: str) -> None:
    """An outline that was stored so ends in an error and not in a part of another size. Moved as a whole it is fine."""
    (edge,) = entity_edges(moved_entity(_fitted(), _matrix(name), SHIFT))
    assert [*edge.position_at(0)][:2] == approx(_matrix(name) @ _fitted()["pts"][0] + SHIFT)
    with pytest.raises(CadError, match="is not where it is drawn") as err:
        entity_edges(_behind(_fitted(), _matrix(name)))
    assert err.value.code == "E_MODEL_INVALID" and "model.transform" in err.value.fix


@pytest.mark.brep
@pytest.mark.parametrize("scale", [2.0, 1.005, 0.995, 0.04])
def test_a_curve_from_the_origin_with_another_scale_is_refused(scale: float) -> None:
    """A scale leaves the first point of an outline that begins at the origin where it is. The box tells then."""
    from_origin = moved_entity(_fitted(), np.eye(2), -np.array(_fitted()["pts"][0]))
    assert len(entity_edges(from_origin)) == 1
    with pytest.raises(CadError, match="is not where it is drawn"):
        entity_edges(_behind(from_origin, scale * np.eye(2)))


def test_no_field_stays_behind() -> None:
    """Each type and each field of the table is seen here, and what the table calls plain is what a move leaves alone:
    names, texts and the parameter of a fitted curve. Letters and stated lengths grow with the drawing."""
    drawn = [*DRAWN.values(), _fitted()]
    assert {e["type"] for e in drawn} == {*ENTITY_TYPES, "text", "dim"}
    assert set().union(*drawn) == set(ENTITY_FIELDS)
    for entity in drawn:
        moved = moved_entity(entity, _matrix("all at once"), SHIFT)
        assert {k for k in entity if moved[k] == entity[k]} == {k for k in entity if ENTITY_FIELDS[k] == "plain"}
        assert set(moved) == set(entity)
    text, dim = (moved_entity(DRAWN[k], _matrix("scaled")) for k in ("text", "dim"))
    assert (text["h_mm"], dim["h_mm"], dim["value_mm"]) == (8.0, 4.0, 18.0)


@pytest.mark.parametrize("ext", ["dxf", "svg"])
def test_what_a_file_brings_is_known_as_well(ws: Any, ext: str) -> None:
    """The examples of the operations are checked in tests/contract. Here all types go through a file and back."""
    drawing = FlatModel(layers={"CUT": [*DRAWN.values(), {**_fitted(), "id": "e6"}]})
    call("io.write", model=drawing, path=f"all.{ext}", sidecar=False)
    back = call("io.read", path=f"all.{ext}", as_kind="flat").models["out"]
    entities = [e for layer in back.layers.values() for e in layer]
    assert len(entities) >= len(DRAWN) and set().union(*entities) <= set(ENTITY_FIELDS)


def test_a_turn_keeps_sizes_to_the_last_digit() -> None:
    """The columns of a turn are 1 long but for the rounding (0.9999999999999999 at 5 deg). A radius of 5 mm and a stated
    length of 9 mm stay what they are at every angle."""
    for deg in range(0, 360, 5):
        a = math.radians(deg)
        turn = ((math.cos(a), -math.sin(a)), (math.sin(a), math.cos(a)))
        assert moved_entity(DRAWN["arc"], turn)["r"] == 5 and moved_entity(DRAWN["dim"], turn)["value_mm"] == 9


def test_a_drawing_on_paper_states_the_sizes_of_the_part() -> None:
    """A drawing shown at 1:2 has half the size on paper, with smaller letters. Its dimension of 9 mm is still 9 mm."""
    dim = move_entity(DRAWN["dim"], 0.5, 10.0, 0.0)
    assert (dim["p0"], dim["p1"], dim["h_mm"], dim["value_mm"]) == ([10.0, 2.5], [14.5, 2.5], 1.0, 9)


@pytest.mark.parametrize(
    "twice",
    [
        lambda e: scaled_entities({"CUT": [e]}, 2.0)["CUT"][0],
        lambda e: move_entity(e, 2.0, 0.0, 0.0),
        lambda e: transform_entities([e], scale=2.0)[0],
    ],
    ids=["file units", "drawing scale", "sketch"],
)
def test_every_way_to_scale_takes_the_exact_curve_along(twice: Any) -> None:
    """Units of a DXF or SVG file, the scale of a drawing and transform_entities scale the drawn points and the exact
    cubics of a fitted outline alike."""
    entity = _fitted()
    moved = twice(entity)
    for key in ("pts", "cubic_poles_mm"):
        assert np.array(moved[key]) == approx(2 * np.array(entity[key]), abs=1e-12)
    assert moved["cubic_knots"] == entity["cubic_knots"]
