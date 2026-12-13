"""Acceptance of part.fillet (section 8.4): r1 on all 12 edges of the 10 x 20 x 30 box, r2 on one straight edge,
blend names, the failure path (E_GEOM_OP_FAILED with retry.radius_mm <= max_fillet) and names under a parameter
change (2.6: the bracket rebuilt with the hole at x 20 and r3 fillets keeps every name)."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.part import extrude as _extrude  # noqa: F401 - registers part.extrude
from cad_for_ai.ops.part import fillet as _fillet  # noqa: F401 - registers part.fillet
from cad_for_ai.ops.part import hole as _hole  # noqa: F401 - registers part.hole
from cad_for_ai.ops.part import primitive as _primitive  # noqa: F401 - registers part.primitive
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops (abs_mm 0.01 for max_radius_mm)
BOX = "fixture:box:kernel=brep"  # 10 x 20 x 30, faces box.top bottom side[+x|-x|+y|-y]
EDGE = "box.side[+x]^box.side[+y]"  # a vertical, 30 mm straight edge


def test_r1_on_all_edges_of_a_box() -> None:
    """r 1 on all 12 edges of 10 x 20 x 30: the box shrunk by r swept by a ball, V = (a-2r)(b-2r)(c-2r) +
    2 r [(a-2r)(b-2r) + (b-2r)(c-2r) + (a-2r)(c-2r)] + pi r^2 (a + b + c - 6 r) + 4/3 pi r^3 =
    4032 + 1744 + 54 pi + 4/3 pi = 5949.8348; the largest radius is half the 10 mm side, 5 (within 0.01)."""
    res = call("part.fillet", model=BOX, edges="all", radius_mm=1)
    expected = 4032 + 1744 + 54 * math.pi + 4 / 3 * math.pi
    assert expected == pytest.approx(5949.8348, abs=1e-4)
    assert res.data["volume_mm3"] == approx(expected, rel=REL)
    assert res.data["edges_filleted"] == 12
    assert res.data["max_radius_mm"] == pytest.approx(5.0, abs=0.01)  # half the 10 mm side


def test_r2_on_one_straight_edge_removes_the_closed_form() -> None:
    """r 2 on one 30 mm edge removes r^2 (1 - pi/4) L = 4 x 0.2146 x 30 = 25.752; the largest radius on that edge
    is the 10 mm width of box.side[+y] (the blend then spans that face), within the 0.01 search tolerance."""
    res = call("part.fillet", model=BOX, edges=EDGE, radius_mm=2)
    removed = 4 * (1 - math.pi / 4) * 30
    assert removed == pytest.approx(25.752, abs=1e-3)
    assert 6000 - res.data["volume_mm3"] == approx(removed, rel=1e-6)
    assert res.data["max_radius_mm"] == pytest.approx(10.0, abs=0.01)


def test_blend_names_follow_the_edge_names() -> None:
    """The blend of edge box.side[+x]^box.side[+y] is <feature>.blend[box.side[+x]^box.side[+y]], a convex
    cylinder of r 2 and area pi/2 x 2 x 30 = 30 pi; the other six faces keep their names."""
    model = call("part.fillet", model=BOX, edges=EDGE, radius_mm=2, feature="rd").models["out"]
    blend = "rd.blend[box.side[+x]^box.side[+y]]"
    assert blend in model.names.names()
    props = model.face_props(model.names.ids(blend)[0])
    assert props.type == "cyl" and props.convex is True
    assert props.radius_mm == pytest.approx(2.0, rel=1e-12)
    assert props.area_mm2 == approx(30 * math.pi, rel=REL)
    assert {"box.top", "box.side[+x]", "box.side[+y]"} <= set(model.names.names())


def test_too_large_radius_gives_a_retry_below_the_max() -> None:
    """r 6 on all edges of the box (its 10 mm side allows at most 5) fails with E_GEOM_OP_FAILED, param radius_mm and
    retry.radius_mm = 0.95 x the largest radius that works (<= max_fillet); the retry value itself works (negative
    control: fails at 6, passes at the retry)."""
    with pytest.raises(CadError) as err:
        call("part.fillet", model=BOX, edges="all", radius_mm=6)
    exc = err.value
    assert exc.code == "E_GEOM_OP_FAILED" and exc.param == "radius_mm"
    retry = exc.retry["radius_mm"]
    assert 0 < retry <= 5.0
    ok = call("part.fillet", model=BOX, edges="all", radius_mm=retry)
    assert retry <= ok.data["max_radius_mm"] + 0.01


def test_names_survive_a_parameter_change() -> None:
    """2.6 / 8.4 naming under change: the bracket rebuilt with the hole moved from x 15 to 20 and the fillet from
    r2 to r3 has the same face and edge names; a second hole (hole2) changes no existing name."""

    def build(x: float, r: float) -> object:
        plate = call("part.extrude", profile="fixture:part_rect:w_mm=60,h_mm=40", distance_mm=8, feature="plate")
        holed = call(
            "part.hole", model=plate.models["out"], face="plate.end", at_mm=[[x, 0]], diameter_mm=10, feature="hole"
        )
        return call(
            "part.fillet", model=holed.models["out"], edges="edges(parallel=z,convex)", radius_mm=r, feature="round"
        ).models["out"]

    a, b = build(15.0, 2.0), build(20.0, 3.0)
    assert a.names.names() == b.names.names()
    assert sorted(a.edge_name_list()) == sorted(b.edge_name_list())
    wall = b.face_props(b.names.ids("hole.wall[0]")[0])
    assert wall.centroid_mm == pytest.approx((20, 0, 4), abs=1e-9)
    two = call("part.hole", model=a, face="plate.end", at_mm=[[-15, 0]], diameter_mm=10, feature="hole2")
    names = set(two.models["out"].names.names())
    assert set(a.names.names()) <= names and names - set(a.names.names()) == {"hole2.wall[0]"}
    assert set(a.edge_name_list()) <= set(two.models["out"].edge_name_list())


def test_seam_edges_are_skipped_or_rejected() -> None:
    """The 60 x 40 x 8 plate with a d10 through hole: edges(parallel=z) holds the 4 outer vertical edges and the hole
    wall's seam, which joins no two faces: it is skipped (W_PART_EDGES_SKIPPED) and edges_filleted is 4, V = 19200 -
    200 pi - 4 x (4 - pi) x 8 = 18544.212; the seam alone is E_PARAM_TYPE naming edges."""
    from cad_for_ai.testing import envelope

    plate = call("part.extrude", profile="fixture:part_rect:w_mm=60,h_mm=40", distance_mm=8, feature="plate")
    holed = call(
        "part.hole", model=plate.models["out"], face="plate.end", at_mm=[[15, 0]], diameter_mm=10, feature="hole"
    ).models["out"]
    env = envelope("part.fillet", model=holed, edges="edges(parallel=z)", radius_mm=2)
    assert env["data"]["edges_filleted"] == 4
    assert env["data"]["volume_mm3"] == pytest.approx(19200 - 200 * math.pi - 32 * (4 - math.pi), rel=REL)
    assert any(w["code"] == "W_PART_EDGES_SKIPPED" for w in env.get("warn", []))
    with pytest.raises(CadError) as err:
        call("part.fillet", model=holed, edges="hole.wall[0]^hole.wall[0]", radius_mm=0.5)
    assert err.value.code == "E_PARAM_TYPE" and err.value.param == "edges"
