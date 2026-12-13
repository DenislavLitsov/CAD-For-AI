"""Acceptance of part.sweep (section 8.4): a straight sweep is a prism, a quarter bend follows Pappus, paths from model
edges, and a path whose edges do not join."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.api import save
from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.ops.part import primitive as _primitive  # noqa: F401 - registers part.primitive
from cad_for_ai.ops.part import sweep as _sweep  # noqa: F401 - registers part.sweep
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops
XZ = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, -1.0, 0.0))  # sketch u = global x, v = global z


def circle(r: float, plane: tuple) -> SketchModel:
    return SketchModel(entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": r, "key": "c"}], plane=plane)


def test_straight_sweep_is_a_prism() -> None:
    """A circle r 2 at z = 0 swept along the line (0, 0, 0)-(0, 0, 30) of a sketch: V = pi 4 x 30 = 120 pi; roles
    start (z = 0), end (z = 30), side[c] (the circle entity's name)."""
    rail = SketchModel(entities=[{"id": "e0", "type": "line", "p0": [0, 0], "p1": [0, 30]}], plane=XZ)
    prof = circle(2.0, ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)))
    ref = save(rail, "rail")
    res = call("part.sweep", profile=prof, path=f"{ref}::all", feature="pipe")
    assert res.data["volume_mm3"] == approx(120.0 * math.pi, rel=REL)
    model = res.models["out"]
    assert set(model.names.names()) == {"pipe.start", "pipe.end", "pipe.side[c]"}
    assert model.face_props(model.names.ids("pipe.end")[0]).centroid_mm[2] == pytest.approx(30, abs=1e-6)


def test_quarter_bend_is_pappus() -> None:
    """A circle r 1 swept along a quarter arc of radius 10 (centre (10, 0, 0) in the XZ plane, from (10, 0, 10) down
    to the origin): V = pi r^2 x (pi / 2) R = 5 pi^2 = 49.348 (Pappus: the circle's centre follows the arc)."""
    arc = SketchModel(
        entities=[{"id": "e0", "type": "arc", "c": [10, 0], "r": 10, "a0_deg": 90, "a1_deg": 180}], plane=XZ
    )
    prof = circle(1.0, ((10.0, 0.0, 10.0), (0.0, 1.0, 0.0), (-1.0, 0.0, 0.0)))
    res = call("part.sweep", profile=prof, path=save(arc, "arc") + "::e0", feature="bend")
    assert res.data["volume_mm3"] == approx(5.0 * math.pi**2, rel=1e-5)


def test_sweep_along_model_edges() -> None:
    """A circle r 1 at a vertical box edge's foot swept along that edge (box::box.side[-x]^box.side[-y], 30 long):
    V = 30 pi; with op=cut into the same box the groove removes the quarter disc inside the box, 30 pi / 4."""
    box = call("part.primitive", shape="box", size_mm=[10, 20, 30], align="min", feature="box").models["out"]
    prof = SketchModel(
        entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": 1.0}],
        plane=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    )
    alone = call("part.sweep", profile=prof, path="box.side[-x]^box.side[-y]", model=box, op="new", feature="rod")
    assert alone.data["volume_mm3"] == approx(30.0 * math.pi, rel=REL)
    cut = call("part.sweep", profile=prof, path="box.side[-x]^box.side[-y]", model=box, op="cut", feature="groove")
    assert cut.data["volume_mm3"] == approx(6000.0 - 30.0 * math.pi / 4, rel=REL)
    assert {"box.top", "groove.side[e0]"} <= set(cut.models["out"].names.names())


def test_open_path_gap_fails() -> None:
    """Two lines with a 1 mm gap do not join into one path: E_GEOM_OP_FAILED; the joined path (no gap) sweeps an L of
    two 20 mm legs with a mitred corner: V = area x centre-line length = pi x 40 (the mitre's two wedges cancel)."""
    gap = SketchModel(
        entities=[
            {"id": "e0", "type": "line", "p0": [0, 0], "p1": [0, 20]},
            {"id": "e1", "type": "line", "p0": [1, 20], "p1": [20, 20]},
        ],
        plane=XZ,
    )
    prof = circle(1.0, ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)))
    with pytest.raises(CadError) as err:
        call("part.sweep", profile=prof, path=save(gap, "gap") + "::e0+e1")
    assert err.value.code == "E_GEOM_OP_FAILED" and err.value.param == "path"
    joined = SketchModel(
        entities=[
            {"id": "e0", "type": "line", "p0": [0, 0], "p1": [0, 20]},
            {"id": "e1", "type": "line", "p0": [0, 20], "p1": [20, 20]},
        ],
        plane=XZ,
    )
    res = call("part.sweep", profile=prof, path=save(joined, "joined") + "::all")
    assert res.data["volume_mm3"] == approx(40.0 * math.pi, rel=REL)


def test_holed_profile_keeps_start_and_end() -> None:
    """A 10 x 10 square with a centred circle r 2 swept 25 along a line: V = (100 - 4 pi) x 25 = 2185.841; the
    holed caps keep start and end, the bore wall is side[c] (the circle's key)."""
    ents = [
        {"id": "e0", "type": "line", "p0": [-5, -5], "p1": [5, -5]},
        {"id": "e1", "type": "line", "p0": [5, -5], "p1": [5, 5]},
        {"id": "e2", "type": "line", "p0": [5, 5], "p1": [-5, 5]},
        {"id": "e3", "type": "line", "p0": [-5, 5], "p1": [-5, -5]},
        {"id": "e4", "type": "circle", "c": [0, 0], "r": 2, "key": "c"},
    ]
    prof = SketchModel(entities=ents, plane=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)))
    rail = SketchModel(entities=[{"id": "e0", "type": "line", "p0": [0, 0], "p1": [0, 25]}], plane=XZ)
    res = call("part.sweep", profile=prof, path=f"{save(rail, 'rail')}::all", feature="sw")
    assert res.data["volume_mm3"] == approx((100 - 4 * math.pi) * 25, rel=REL)
    names = set(res.models["out"].names.names())
    assert {"sw.start", "sw.end", "sw.side[c]"} <= names


def test_profile_far_from_the_path_warns() -> None:
    """part_circle r 1 at the origin swept along the box edge at x -5, y -10: the profile lies sqrt(125) - 1 = 10.2
    mm or more from the path's start, more than its own size: W_PART_PROFILE_OFF_PATH (it is swept as placed); the
    op's example, with the circle centred on that edge, does not warn."""
    from cad_for_ai.testing import envelope

    edge = "fixture:box:kernel=brep::box.side[-x]^box.side[-y]"
    env = envelope("part.sweep", profile="fixture:part_circle:r_mm=1", path=edge)
    assert any(w["code"] == "W_PART_PROFILE_OFF_PATH" for w in env.get("warn", []))
    env = envelope("part.sweep", profile="fixture:part_circle:r_mm=1,cx_mm=-5,cy_mm=-10", path=edge)
    assert not any(w["code"] == "W_PART_PROFILE_OFF_PATH" for w in env.get("warn", []))
