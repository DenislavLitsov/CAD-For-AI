"""Acceptance of part.chamfer (section 8.4): d1 on a 30 mm straight edge removes 15, two distances and distance +
angle, bevel names, and the failure path with retry.distance_mm."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.part import chamfer as _chamfer  # noqa: F401 - registers part.chamfer
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops
BOX = "fixture:box:kernel=brep"  # 10 x 20 x 30
EDGE = "box.side[+x]^box.side[+y]"  # vertical, 30 mm


def test_d1_on_a_straight_edge_removes_the_closed_form() -> None:
    """d 1 on the 30 mm edge removes the prism of the right triangle 1 x 1 / 2: 0.5 x 30 = 15.000."""
    res = call("part.chamfer", model=BOX, edges=EDGE, distance_mm=1)
    assert 6000 - res.data["volume_mm3"] == approx(15.0, rel=REL)


def test_two_distances_and_distance_angle() -> None:
    """distance 1 on box.side[+x] (the first operand of the edge name) and distance2 2 on box.side[+y] remove
    1 x 2 / 2 x 30 = 30; distance 1 with a 30 deg bevel from the first face sets the other leg to tan 30, removing
    0.5 tan(30 deg) x 30 = 8.660; distance2 and angle together are exclusive (E_PARAM_CONFLICT)."""
    two = call("part.chamfer", model=BOX, edges=EDGE, distance_mm=1, distance2_mm=2)
    assert 6000 - two.data["volume_mm3"] == approx(30.0, rel=REL)
    model = two.models["out"]
    bevel = model.face_props(model.names.ids("chamfer1.bevel[box.side[+x]^box.side[+y]]")[0])
    # the bevel strip spans sqrt(1 + 4) across, 30 long
    assert bevel.area_mm2 == approx(30 * math.sqrt(5.0), rel=REL)
    ang = call("part.chamfer", model=BOX, edges=EDGE, distance_mm=1, angle_deg=30)
    assert 6000 - ang.data["volume_mm3"] == approx(15.0 * math.tan(math.radians(30)), rel=REL)
    with pytest.raises(CadError) as err:
        call("part.chamfer", model=BOX, edges=EDGE, distance_mm=1, distance2_mm=2, angle_deg=30)
    assert err.value.code == "E_PARAM_CONFLICT"


def test_bevel_names_and_too_large_distance() -> None:
    """The bevel face is <feature>.bevel[<edge name>]; d 12 on all edges of the 10 x 20 x 30 box fails with
    E_GEOM_OP_FAILED and retry.distance_mm (0.95 x the largest distance that works), and that retry works."""
    model = call("part.chamfer", model=BOX, edges=EDGE, distance_mm=1, feature="cf").models["out"]
    assert "cf.bevel[box.side[+x]^box.side[+y]]" in model.names.names()
    with pytest.raises(CadError) as err:
        call("part.chamfer", model=BOX, edges="all", distance_mm=12)
    exc = err.value
    assert exc.code == "E_GEOM_OP_FAILED" and exc.param == "distance_mm"
    retry = exc.retry["distance_mm"]
    assert 0 < retry < 12
    assert call("part.chamfer", model=BOX, edges="all", distance_mm=retry).data["volume_mm3"] < 6000


def test_angle_on_60_degree_edges() -> None:
    """The three vertical edges of an equilateral prism (circumradius 10, height 10) have a dihedral angle phi of
    60 deg. A chamfer d 1 at a deg from the first face leaves d2 = d sin a / sin(phi + a) on the second (law of
    sines; d tan a only when phi = 90), removing 3 x 1/2 d d2 sin phi x 10: a 30 -> d2 0.5, 6.4952; a 45 ->
    d2 0.7320508, 9.5096."""
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel

    prism = BrepModel.from_shape(bd.extrude(bd.RegularPolygon(10, 3), 10).wrapped, feature="t")
    v0 = 0.75 * math.sqrt(3) * 100 * 10  # 3 sqrt(3) / 4 R^2 h
    for a in (30.0, 45.0):
        d2 = math.sin(math.radians(a)) / math.sin(math.radians(60 + a))
        res = call("part.chamfer", model=prism, edges="edges(parallel=z)", distance_mm=1, angle_deg=a)
        assert v0 - res.data["volume_mm3"] == approx(3 * 0.5 * d2 * math.sin(math.radians(60)) * 10, rel=1e-6)


def test_retry_keeps_the_distance_ratio() -> None:
    """distance_mm 1 on box.side[+x] with distance2_mm 12 on the 10 mm wide box.side[+y] cannot be built: the retry
    holds both distances in the same 1 : 12 ratio (distance2_mm < 10), and applying it works."""
    with pytest.raises(CadError) as err:
        call("part.chamfer", model=BOX, edges=EDGE, distance_mm=1, distance2_mm=12)
    retry = dict(err.value.retry)
    assert set(retry) == {"distance_mm", "distance2_mm"} and retry["distance2_mm"] < 10
    assert retry["distance2_mm"] == pytest.approx(12 * retry["distance_mm"], abs=0.002)
    res = call("part.chamfer", model=BOX, edges=EDGE, **retry)
    assert 6000 - res.data["volume_mm3"] == approx(0.5 * retry["distance_mm"] * retry["distance2_mm"] * 30, rel=1e-6)
