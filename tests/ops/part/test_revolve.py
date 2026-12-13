"""Acceptance of part.revolve (section 8.4): Pappus for the ring section, partial turns with start and end faces,
an axis from a sketch line, and a profile crossing its axis."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.ops.part import revolve as _revolve  # noqa: F401 - registers part.revolve
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops
XZ = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, -1.0, 0.0))  # sketch u = global x, v = global z


def test_full_revolution_is_pappus() -> None:
    """The rectangle r 10..20, h 5 turned 360 deg about z: V = pi (20^2 - 10^2) 5 = 1500 pi = 4712.389 (Pappus:
    area 50 x path 2 pi x 15); faces face[bottom|outer|top|inner], no start or end."""
    res = call("part.revolve", profile="fixture:part_ring_section", axis="z", angle_deg=360, feature="ring")
    assert res.data["volume_mm3"] == approx(1500.0 * math.pi, rel=REL)
    assert res.data["faces"] == 4
    assert res.models["out"].names.names() == [
        "ring.face[bottom]",
        "ring.face[inner]",
        "ring.face[outer]",
        "ring.face[top]",
    ]


def test_partial_revolution_has_start_and_end() -> None:
    """90 deg of the same ring: V = 1500 pi / 4 = 1178.097, six faces (four swept, start, end); the start face
    lies in the profile's plane (y = 0)."""
    res = call("part.revolve", profile="fixture:part_ring_section", axis="z", angle_deg=90, feature="q")
    assert res.data["volume_mm3"] == approx(1500.0 * math.pi / 4, rel=REL)
    model = res.models["out"]
    assert {"q.start", "q.end", "q.face[outer]"} <= set(model.names.names())
    start = model.face_props(model.names.ids("q.start")[0])
    assert abs(start.centroid_mm[1]) < 1e-9


def test_axis_from_a_sketch_line() -> None:
    """A 5 x 5 square at u 10..15 with a construction line u = 0 (the sketch's own axis, named axis): revolving
    about that line gives V = 25 x 2 pi x 12.5 = 625 pi; an axis that is not a line is rejected."""
    ents = [
        {"id": "e0", "type": "line", "p0": [10, 0], "p1": [15, 0]},
        {"id": "e1", "type": "line", "p0": [15, 0], "p1": [15, 5]},
        {"id": "e2", "type": "line", "p0": [15, 5], "p1": [10, 5]},
        {"id": "e3", "type": "line", "p0": [10, 5], "p1": [10, 0]},
        {"id": "e4", "type": "line", "p0": [0, -1], "p1": [0, 1], "construction": True, "key": "axis"},
        {"id": "e5", "type": "point", "p": [0, 0]},
    ]
    sk = SketchModel(entities=ents, plane=XZ)
    res = call("part.revolve", profile=sk, axis="axis", feature="r")
    assert res.data["volume_mm3"] == approx(625.0 * math.pi, rel=REL)
    with pytest.raises(CadError) as err:
        call("part.revolve", profile=sk, axis="e5")
    assert err.value.code == "E_PARAM_TYPE" and err.value.param == "axis"
    with pytest.raises(CadError) as err:
        call("part.revolve", profile=sk, axis="w")
    assert err.value.code == "E_PARAM_RANGE" and err.value.param == "axis"


def test_profile_crossing_the_axis_fails() -> None:
    """A square straddling the z axis (u -5..5) self-intersects when turned: E_GEOM_OP_FAILED (fix: keep the profile
    on one side); the repaired profile u 0..5 turns into a cylinder of V = 25 pi x 5 = 125 pi."""
    bad = SketchModel(
        entities=[
            {"id": "e0", "type": "line", "p0": [-5, 0], "p1": [5, 0]},
            {"id": "e1", "type": "line", "p0": [5, 0], "p1": [5, 5]},
            {"id": "e2", "type": "line", "p0": [5, 5], "p1": [-5, 5]},
            {"id": "e3", "type": "line", "p0": [-5, 5], "p1": [-5, 0]},
        ],
        plane=XZ,
    )
    with pytest.raises(CadError) as err:
        call("part.revolve", profile=bad, axis="z")
    assert err.value.code == "E_GEOM_OP_FAILED"
    good = SketchModel(
        entities=[
            {"id": "e0", "type": "line", "p0": [0, 0], "p1": [5, 0]},
            {"id": "e1", "type": "line", "p0": [5, 0], "p1": [5, 5]},
            {"id": "e2", "type": "line", "p0": [5, 5], "p1": [0, 5]},
            {"id": "e3", "type": "line", "p0": [0, 5], "p1": [0, 0]},
        ],
        plane=XZ,
    )
    assert call("part.revolve", profile=good, axis="z").data["volume_mm3"] == approx(125.0 * math.pi, rel=REL)


def test_axis_across_the_sketch_plane_is_rejected() -> None:
    """A circle r 5 at (20, 0) on the default XY sketch about z: the axis crosses the sketch plane, so the turn
    would be a flat disc without volume: E_PARAM_RANGE naming axis (fix: sketch on xz or yz). The same circle on
    XZ about z is a torus, V = 2 pi R x pi r^2 = 2 pi^2 x 20 x 25 = 1000 pi^2 (Pappus)."""
    ring = [{"id": "e0", "type": "circle", "c": [20, 0], "r": 5}]
    with pytest.raises(CadError) as err:
        call("part.revolve", profile=SketchModel(entities=ring), axis="z")
    assert err.value.code == "E_PARAM_RANGE" and err.value.param == "axis" and "xz" in err.value.fix
    xz = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, -1.0, 0.0))
    res = call("part.revolve", profile=SketchModel(entities=ring, plane=xz), axis="z")
    assert res.data["volume_mm3"] == approx(1000.0 * math.pi**2, rel=REL)
