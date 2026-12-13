"""Acceptance of part.extrude (section 8.4): the 60 x 40 x 8 plate and its names, the bracket recipe (extrude, hole,
fillet: V, faces, edges and every name), both / negative / tapered extrusions, union and cut into a model, and until a
planar face."""

from __future__ import annotations

import math
from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.sketch import SketchModel
from cad_for_ai.lib.part.features import rect_sketch
from cad_for_ai.ops.part import extrude as _extrude  # noqa: F401 - registers part.extrude
from cad_for_ai.ops.part import fillet as _fillet  # noqa: F401 - registers part.fillet
from cad_for_ai.ops.part import hole as _hole  # noqa: F401 - registers part.hole
from cad_for_ai.ops.part import primitive as _primitive  # noqa: F401 - registers part.primitive
from cad_for_ai.testing import approx, call, envelope

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops

BRACKET_FACES = [
    "hole.wall[0]",
    "plate.end",
    "plate.side[e]",
    "plate.side[n]",
    "plate.side[s]",
    "plate.side[w]",
    "plate.start",
    "round.blend[plate.side[e]^plate.side[n]]",
    "round.blend[plate.side[e]^plate.side[s]]",
    "round.blend[plate.side[n]^plate.side[w]]",
    "round.blend[plate.side[s]^plate.side[w]]",
]


def bracket(hole_x: float = 15.0, radius: float = 2.0) -> Any:
    """The bracket recipe of 5.2 through the ops: extrude (plate), part.hole d10 through at (hole_x, 0) on plate.end
    (hole), part.fillet edges(parallel=z,convex) (round)."""
    plate = call("part.extrude", profile="fixture:part_rect:w_mm=60,h_mm=40", distance_mm=8, feature="plate")
    holed = call(
        "part.hole", model=plate.models["out"], face="plate.end", at_mm=[[hole_x, 0]], diameter_mm=10, feature="hole"
    )
    return call(
        "part.fillet", model=holed.models["out"], edges="edges(parallel=z,convex)", radius_mm=radius, feature="round"
    )


def test_plate_volume_area_and_names() -> None:
    """60 x 40 x 8: V = 19200, A = 2 x 2400 + 2 x 100 x 8 = 6400; start (z = 0), end (z = 8) and side[n|e|s|w] from
    the rectangle's edges named n e s w."""
    res = call("part.extrude", profile="fixture:part_rect:w_mm=60,h_mm=40", distance_mm=8, feature="plate")
    model = res.models["out"]
    assert res.data["volume_mm3"] == approx(19200.0, rel=REL)
    assert res.data["faces"] == 6
    from cad_for_ai.lib.part.features import area_of

    assert area_of(model.shape) == approx(6400.0, rel=REL)
    assert model.names.names() == [
        "plate.end",
        "plate.side[e]",
        "plate.side[n]",
        "plate.side[s]",
        "plate.side[w]",
        "plate.start",
    ]
    assert model.face_props(model.names.ids("plate.end")[0]).centroid_mm == pytest.approx((0, 0, 8), abs=1e-9)
    assert model.face_props(model.names.ids("plate.side[e]")[0]).centroid_mm == pytest.approx((30, 0, 4), abs=1e-9)


def test_bracket_recipe_volume_counts_and_names() -> None:
    """d10 hole at (15, 0), r2 fillets on the vertical outer edges: V = 60 x 40 x 8 - 25 pi 8 - 4 (4 - pi) 8 =
    19072 - 168 pi = 18544.2124; 11 faces, 27 edges; plate.end modified and kept, hole.wall[0], the four blends named
    by their edges; 27 distinct edge names including the seam hole.wall[0]^hole.wall[0]."""
    res = bracket()
    model = res.models["out"]
    assert res.data["volume_mm3"] == approx(19072.0 - 168.0 * math.pi, rel=REL)
    assert len(model.faces()) == 11 and len(model.edges()) == 27
    assert model.names.names() == BRACKET_FACES
    edges = model.edge_name_list()
    assert len(set(edges)) == 27 and None not in edges
    assert "hole.wall[0]^hole.wall[0]" in edges and "hole.wall[0]^plate.end" in edges
    end = model.face_props(model.names.ids("plate.end")[0])
    assert end.area_mm2 == approx(2400.0 - 25.0 * math.pi - 4 * (4 - math.pi), rel=REL)


def test_both_and_negative_distance() -> None:
    """both=true: the 20 x 10 profile extruded 5 to each side, V = 2 x 5 x 200 = 2000, from z -5 to 5 with start at
    the bottom; distance -5 runs down: z from -5 to 0, V = 1000."""
    both = call("part.extrude", profile=rect_sketch(20, 10), distance_mm=5, both=True, feature="b").models["out"]
    from cad_for_ai.lib.part.features import volume_of

    assert volume_of(both.shape) == approx(2000.0, rel=REL)
    lo, hi = both.bbox()
    assert lo[2] == pytest.approx(-5, abs=1e-6) and hi[2] == pytest.approx(5, abs=1e-6)
    assert both.face_props(both.names.ids("b.start")[0]).centroid_mm[2] == pytest.approx(-5, abs=1e-9)
    down = call("part.extrude", profile=rect_sketch(20, 10), distance_mm=-5, feature="d").models["out"]
    lo, hi = down.bbox()
    assert volume_of(down.shape) == approx(1000.0, rel=REL)
    assert lo[2] == pytest.approx(-5, abs=1e-6) and hi[2] == pytest.approx(0, abs=1e-6)
    assert down.face_props(down.names.ids("d.end")[0]).centroid_mm[2] == pytest.approx(-5, abs=1e-9)
    with pytest.raises(CadError) as err:
        call("part.extrude", profile=rect_sketch(20, 10), distance_mm=0)
    assert err.value.code == "E_PARAM_RANGE" and err.value.param == "distance_mm"


def test_taper_volume_is_a_frustum() -> None:
    """A 20 x 20 square extruded 10 with a 5 deg taper: the top square is 20 - 2 x 10 tan 5 = 18.2502 wide, V =
    h/3 (A1 + A2 + sqrt(A1 A2)) (frustum of a pyramid); the side faces keep side[s|e|n|w]."""
    res = call("part.extrude", profile=rect_sketch(20, 20), distance_mm=10, taper_deg=5, feature="t")
    top = 20 - 2 * 10 * math.tan(math.radians(5))
    a1, a2 = 400.0, top * top
    assert res.data["volume_mm3"] == approx(10 / 3 * (a1 + a2 + math.sqrt(a1 * a2)), rel=REL)
    names = res.models["out"].names.names()
    assert {"t.start", "t.end", "t.side[s]", "t.side[e]", "t.side[n]", "t.side[w]"} == set(names)


def test_union_and_cut_into_a_model() -> None:
    """A 10 x 10 square extruded 5 from z = 0 into the 60 x 40 x 8 plate: cut removes 500 (19200 - 500 = 18700) and
    names the pocket walls pocket.side[...] and its floor pocket.end... the profile sits on z = 0 so the cut opens the
    bottom; union with a profile at z = 8 adds 500 and keeps every plate name."""
    plate = call("part.extrude", profile="fixture:part_rect:w_mm=60,h_mm=40", distance_mm=8, feature="plate")
    base = plate.models["out"]
    cut = call("part.extrude", profile=rect_sketch(10, 10), distance_mm=5, model=base, op="cut", feature="pocket")
    assert cut.data["volume_mm3"] == approx(18700.0, rel=REL)
    names = set(cut.models["out"].names.names())
    assert {"pocket.side[n]", "pocket.side[e]", "pocket.end"} <= names
    assert {"plate.end", "plate.start", "plate.side[n]"} <= names
    up = SketchModel(entities=rect_sketch(10, 10).entities, plane=((0, 0, 8), (1, 0, 0), (0, 0, 1)))
    boss = call("part.extrude", profile=up, distance_mm=5, model=base, op="union", feature="boss")
    assert boss.data["volume_mm3"] == approx(19700.0, rel=REL)
    names = set(boss.models["out"].names.names())
    assert {"boss.end", "boss.side[s]", "plate.end", "plate.side[w]"} <= names
    with pytest.raises(CadError) as err:
        call("part.extrude", profile=rect_sketch(10, 10), distance_mm=5, op="cut")
    assert err.value.code == "E_PARAM_MISSING" and err.value.param == "model"


def test_until_a_planar_face() -> None:
    """A 20 x 20 square at z = 0 extruded up to the top face of a 40 x 40 x 10 box centred at the origin (z = 5):
    V = 400 x 5 = 2000 whatever distance_mm says, the cut face named end; a face behind the profile is rejected and a
    curved until face is not implemented."""
    blk = call("part.primitive", shape="box", size_mm=[40, 40, 10], feature="blk").models["out"]
    res = call("part.extrude", profile=rect_sketch(20, 20), distance_mm=1, until="blk.top", model=blk, feature="u")
    assert res.data["volume_mm3"] == approx(2000.0, rel=REL)
    model = res.models["out"]
    assert model.face_props(model.names.ids("u.end")[0]).centroid_mm[2] == pytest.approx(5, abs=1e-9)
    with pytest.raises(CadError) as err:
        call("part.extrude", profile=rect_sketch(20, 20), distance_mm=-1, until="blk.top", model=blk)
    assert err.value.code == "E_PARAM_RANGE" and err.value.param == "until"
    cyl = call("part.primitive", shape="cylinder", r_mm=30, h_mm=10, feature="c").models["out"]
    with pytest.raises(CadError) as err:
        call("part.extrude", profile=rect_sketch(20, 20), distance_mm=1, until="c.wall", model=cyl)
    assert err.value.code == "E_NOT_IMPLEMENTED"


def test_a_pocket_splitting_the_end_face_numbers_its_pieces() -> None:
    """A 10 x 50 slot cut 2 deep from z = 6 across the 60 x 40 x 8 plate splits plate.end in two: V = 19200 - 10 x
    40 x 2 = 18400; the pieces are plate.end~1 and plate.end~2 (2.6: a split face keeps its name with ~k), the
    slot's walls slot.side[e] and slot.side[w] and its floor slot.start; the other plate names do not change."""
    plate = call("part.extrude", profile="fixture:part_rect:w_mm=60,h_mm=40", distance_mm=8, feature="plate")
    res = call(
        "part.extrude",
        profile="fixture:part_rect:w_mm=10,h_mm=50,z_mm=6",
        distance_mm=2,
        model=plate.models["out"],
        op="cut",
        feature="slot",
    )
    assert res.data["volume_mm3"] == approx(18400.0, rel=REL)
    names = res.models["out"].names.names()
    for name in ("plate.end~1", "plate.end~2", "slot.side[e]", "slot.side[w]", "slot.start"):
        assert name in names, name
    assert "plate.end" not in names
    for name in ("plate.start", "plate.side[e]", "plate.side[w]"):
        assert name in names, name
    ends = [res.models["out"].face_props(res.models["out"].names.ids(n)[0]) for n in ("plate.end~1", "plate.end~2")]
    assert sorted(p.area_mm2 for p in ends) == [approx(25.0 * 40.0, rel=REL), approx(25.0 * 40.0, rel=REL)]


def test_until_on_a_model_far_from_the_origin() -> None:
    """A 4 x 4 square on z = -30 below a 10 x 20 x 30 box centred at (300, 0, 0) (top z = 15), extruded up to b.top:
    V = 16 x 45 = 720 (the trim follows the model, not the plane's origin)."""
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.lib.part.roles import primitive_roles

    far = BrepModel.from_shape(
        (bd.Pos(300, 0, 0) * bd.Box(10, 20, 30)).wrapped, feature="b", roles=primitive_roles("box")
    )
    sk = SketchModel(entities=rect_sketch(4, 4).entities, plane=((300.0, 0.0, -30.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)))
    res = call("part.extrude", profile=sk, distance_mm=1, until="b.top", model=far, feature="u")
    assert res.data["volume_mm3"] == approx(720.0, rel=REL)


def test_until_a_tilted_face_with_a_circle() -> None:
    """A circle r 10 on z = -20 (centred on the z axis) extruded up to the tilted face x + z = 10 of a wedge: each
    point runs to z = 10 - x, so V = integral over the disc of (30 - x) dA = 30 x 100 pi = 3000 pi (the odd x term
    integrates to 0), with one end face (the old flat cap is gone)."""
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel

    al = (bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)
    wedge = bd.Box(40, 40, 40) - bd.Plane(origin=(0, 0, 10), z_dir=(1, 0, 1)) * bd.Box(200, 200, 100, align=al)
    model = BrepModel.from_shape(wedge.wrapped, feature="w")
    tilted = next(
        model.names.name(i)
        for i in range(len(model.faces()))
        if model.face_props(i).normal is not None and min(abs(model.face_props(i).normal[k]) for k in (0, 2)) > 0.5
    )
    circ = SketchModel(
        entities=[{"id": "e0", "type": "circle", "c": [0, 0], "r": 10}],
        plane=((0.0, 0.0, -20.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    )
    res = call("part.extrude", profile=circ, distance_mm=1, until=tilted, model=model, feature="u")
    assert res.data["volume_mm3"] == approx(3000.0 * math.pi, rel=REL)
    assert [n for n in res.models["out"].names.names() if n.startswith("u.end")] == ["u.end"]


def test_crossing_loops_fill_even_odd() -> None:
    """Loops that cross fill even-odd, as sketch areas and mesh.extrude do. Two circles r 5 with centres 5 apart,
    extruded 1: the circles less twice their lens L = 2 r^2 acos(d / 2r) - (d / 2) sqrt(4 r^2 - d^2) = 50 pi/3 -
    2.5 sqrt(75), so V = 50 pi - 2 L = 50 pi/3 + 5 sqrt(75) = 95.661; a 20 x 20 square with a circle r 5 centred on
    its east side: 400 + 25 pi - 2 x 12.5 pi = 400 x 1. The pieces touch only where the loops cross (a compound of
    overlapping solids would count the lens twice: 50 pi)."""
    two = SketchModel(
        entities=[
            {"id": "e0", "type": "circle", "c": [20, 0], "r": 5},
            {"id": "e1", "type": "circle", "c": [25, 0], "r": 5},
        ]
    )
    res = call("part.extrude", profile=two, distance_mm=1)
    assert res.data["volume_mm3"] == approx(50 * math.pi / 3 + 5 * math.sqrt(75), rel=REL)
    notch = SketchModel(entities=[*rect_sketch(20, 20).entities, {"id": "e4", "type": "circle", "c": [10, 0], "r": 5}])
    res = call("part.extrude", profile=notch, distance_mm=1)
    assert res.data["volume_mm3"] == approx(400.0, rel=REL)


def test_a_cut_that_misses_warns() -> None:
    """A 5 x 5 pocket sketched at x 200, away from the 60 x 40 x 8 plate, removes nothing: the volume stays 19200
    and W_PART_NO_EFFECT says the tool misses the model."""
    plate = call("part.extrude", profile="fixture:part_rect:w_mm=60,h_mm=40", distance_mm=8, feature="plate")
    sk = SketchModel(entities=rect_sketch(5, 5).entities, plane=((200.0, 0.0, 8.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)))
    env = envelope("part.extrude", profile=sk, distance_mm=-2, model=plate.models["out"], op="cut")
    assert env["data"]["volume_mm3"] == pytest.approx(19200.0, rel=REL)
    assert any(w["code"] == "W_PART_NO_EFFECT" for w in env.get("warn", []))
