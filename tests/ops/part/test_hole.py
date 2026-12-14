"""Acceptance of part.hole (section 8.4): the blind flat d5 x 10 hole, the face frame on a side face, through holes
and their names, spec holes through std.hole_spec (stubbed), counterbores, countersinks and tapped holes, and the
rejected faces and positions."""

from __future__ import annotations

import math

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.part import hole as _hole  # noqa: F401 - registers part.hole
from cad_for_ai.ops.part import primitive as _primitive  # noqa: F401 - registers part.primitive
from cad_for_ai.testing import approx, call, stub_op

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops
PLATE = "fixture:part_plate"  # 60 x 40 x 8, plate.end at z = 8


def centred_box() -> object:
    """A 10 x 20 x 30 box centred at the origin (part.primitive, feature box)."""
    return call("part.primitive", shape="box", size_mm=[10, 20, 30], feature="box").models["out"]


def axis_distance(props: object, point: tuple[float, float, float]) -> float:
    """Distance from a point to the axis line of a cylindrical face."""
    a = np.asarray(props.axis, dtype=float)
    o = np.asarray(props.axis_point_mm, dtype=float)
    v = np.asarray(point, dtype=float) - o
    return float(np.linalg.norm(v - float(v @ a) * a))


def test_blind_flat_hole_removes_the_cylinder() -> None:
    """d5 x 10 blind with a flat bottom removes pi 2.5^2 x 10 = 196.350 (on side[+x] of the 10 mm wide box it just
    reaches the far side; on the 30 mm high top it ends in a flat floor[0] of area pi 2.5^2 at z = 15 - 10)."""
    res = call(
        "part.hole", model=centred_box(), face="box.side[+x]", at_mm=[[0, 0]], diameter_mm=5, depth_mm=10, feature="h"
    )
    assert res.data["volume_removed_mm3"] == approx(62.5 * math.pi, rel=REL)
    assert res.data["holes"] == 1 and res.data["diameter_mm"] == 5.0
    top = call(
        "part.hole", model=centred_box(), face="box.top", at_mm=[[0, 0]], diameter_mm=5, depth_mm=10, feature="h"
    )
    assert top.data["volume_removed_mm3"] == approx(62.5 * math.pi, rel=REL)
    model = top.models["out"]
    floor = model.face_props(model.names.ids("h.floor[0]")[0])
    assert floor.area_mm2 == approx(6.25 * math.pi, rel=REL)
    assert floor.centroid_mm == pytest.approx((0, 0, 5), abs=1e-9) and floor.normal == pytest.approx((0, 0, 1))


def test_face_frame_on_a_side_face() -> None:
    """On side[+x] of the box centred at the origin (centroid (5, 0, 0), normal +x): local y = +z, x = y x n = +y.
    at (0, 0): the axis passes through (5, 0, 0) along -x; at (3, 4) it passes through (5, 3, 4); both remove 196.350;
    a Point3 (9, 3, 4) is projected along the normal onto the same spot."""
    for at, point in (([0, 0], (5, 0, 0)), ([3, 4], (5, 3, 4)), ([9, 3, 4], (5, 3, 4))):
        res = call(
            "part.hole", model=centred_box(), face="box.side[+x]", at_mm=[at], diameter_mm=5, depth_mm=10, feature="h"
        )
        assert res.data["volume_removed_mm3"] == approx(62.5 * math.pi, rel=REL)
        wall = res.models["out"].face_props(res.models["out"].names.ids("h.wall[0]")[0])
        assert wall.axis == pytest.approx((1, 0, 0), abs=1e-12)
        assert axis_distance(wall, point) == pytest.approx(0, abs=1e-9)
        assert wall.centroid_mm[0] == pytest.approx(0, abs=1e-9)  # 10 deep from x = 5: centroid at x = 0


def test_through_hole_names_and_a_second_hole() -> None:
    """d10 through the 60 x 40 x 8 plate at (15, 0) on plate.end removes 25 pi x 8 = 628.319 and names hole.wall[0];
    two positions in one call name wall[0] and wall[1] by their index in at_mm."""
    res = call("part.hole", model=PLATE, face="plate.end", at_mm=[[15, 0]], diameter_mm=10, feature="hole")
    assert res.data["volume_removed_mm3"] == approx(200 * math.pi, rel=REL)
    names = res.models["out"].names.names()
    assert "hole.wall[0]" in names and "hole.floor[0]" not in names
    two = call("part.hole", model=PLATE, face="plate.end", at_mm=[[15, 0], [-15, 0]], diameter_mm=10, feature="hole")
    model = two.models["out"]
    assert two.data["holes"] == 2
    assert model.face_props(model.names.ids("hole.wall[1]")[0]).centroid_mm == pytest.approx((-15, 0, 4), abs=1e-9)


def test_spec_takes_the_diameter_from_std_hole_spec() -> None:
    """spec M6 with std.hole_spec stubbed to diameter_mm 6.6 drills d 6.600 (wall radius 3.3); the call asks for the
    ISO 273 clearance at the requested fit; kind tapped reads tap_drill_mm."""
    with stub_op("std.hole_spec", returns={"diameter_mm": 6.6, "tap_drill_mm": 5.0}) as calls:
        res = call("part.hole", model=PLATE, face="plate.end", at_mm=[[0, 0]], spec="M6", feature="m6")
        tapped = call("part.hole", model=PLATE, face="plate.end", at_mm=[[0, 0]], spec="M6", kind="tapped")
    assert res.data["diameter_mm"] == pytest.approx(6.6)
    wall = res.models["out"].face_props(res.models["out"].names.ids("m6.wall[0]")[0])
    assert wall.radius_mm == pytest.approx(3.3, rel=1e-12)
    assert calls[0] == {"size": "M6", "kind": "clearance", "fit": "medium", "head": "auto"}
    assert calls[1]["kind"] == "tap" and tapped.data["diameter_mm"] == pytest.approx(5.0)
    with pytest.raises(CadError) as err:
        call("part.hole", model=PLATE, face="plate.end", at_mm=[[0, 0]], spec="M6", diameter_mm=6)
    assert err.value.code == "E_PARAM_CONFLICT"


def test_counterbore_countersink_and_tapped_volumes() -> None:
    """Through the 8 mm plate: cbore d6.6 with d11 x 4 removes pi 5.5^2 x 4 + pi 3.3^2 x 4; csk d6.6 with d12 at
    90 deg (cone height (6 - 3.3) / tan 45 = 2.7) removes the frustum pi h/3 (6^2 + 6 x 3.3 + 3.3^2) plus the
    cylinder pi 3.3^2 (8 - 2.7); a blind tapped d5 x 5 hole adds a 118 deg drill point: pi 2.5^2 (5 + h/3),
    h = 2.5 / tan 59 deg. Roles cbore_wall cbore_floor csk tip."""
    cb = call(
        "part.hole",
        model=PLATE,
        face="plate.end",
        at_mm=[[0, 0]],
        diameter_mm=6.6,
        kind="cbore",
        cbore_d_mm=11,
        cbore_depth_mm=4,
        feature="cb",
    )
    assert cb.data["volume_removed_mm3"] == approx(math.pi * (5.5**2 * 4 + 3.3**2 * 4), rel=REL)
    assert {"cb.cbore_wall[0]", "cb.cbore_floor[0]", "cb.wall[0]"} <= set(cb.models["out"].names.names())
    cs = call(
        "part.hole",
        model=PLATE,
        face="plate.end",
        at_mm=[[0, 0]],
        diameter_mm=6.6,
        kind="csk",
        csk_d_mm=12,
        feature="cs",
    )
    h = 2.7
    cone = math.pi * h / 3 * (36 + 6 * 3.3 + 3.3**2)
    assert cs.data["volume_removed_mm3"] == approx(cone + math.pi * 3.3**2 * (8 - h), rel=REL)
    assert {"cs.csk[0]", "cs.wall[0]"} <= set(cs.models["out"].names.names())
    tp = call(
        "part.hole",
        model=PLATE,
        face="plate.end",
        at_mm=[[0, 0]],
        diameter_mm=5,
        kind="tapped",
        depth_mm=5,
        feature="tp",
    )
    tip = 2.5 / math.tan(math.radians(59))
    assert tp.data["volume_removed_mm3"] == approx(math.pi * 6.25 * (5 + tip / 3), rel=REL)
    assert {"tp.tip[0]", "tp.wall[0]"} <= set(tp.models["out"].names.names())


def test_curved_face_and_outside_position_are_rejected() -> None:
    """A cylindrical face is E_PARAM_TYPE (fix: part.boolean with a cylinder); a position off the face is
    E_PARAM_RANGE naming at_mm; no position, or no diameter and no spec, are E_PARAM_MISSING."""
    cyl = call("part.primitive", shape="cylinder", r_mm=10, h_mm=10, feature="c").models["out"]
    with pytest.raises(CadError) as err:
        call("part.hole", model=cyl, face="c.wall", at_mm=[[0, 0]], diameter_mm=2)
    assert err.value.code == "E_PARAM_TYPE" and "part.boolean" in err.value.fix
    with pytest.raises(CadError) as err:
        call("part.hole", model=PLATE, face="plate.end", at_mm=[[100, 0]], diameter_mm=5)
    assert err.value.code == "E_PARAM_RANGE" and err.value.param == "at_mm"
    with pytest.raises(CadError) as err:
        call("part.hole", model=PLATE, face="plate.end", at_mm=[[0, 0]])
    assert err.value.code == "E_PARAM_MISSING" and err.value.param == "diameter_mm"


def test_unused_sizes_breakouts_and_repeats() -> None:
    """kind=simple with cbore_d_mm is E_PARAM_CONFLICT (retry kind=cbore); a d10 hole at x -29 on the 60 x 40 plate's
    end face lies 1 mm from its west side and breaks out (W_PART_HOLE_BREAKOUT, a notch); two equal positions drill
    one hole (W_PART_COINCIDENT)."""
    from cad_for_ai.testing import envelope

    with pytest.raises(CadError) as err:
        call("part.hole", model=PLATE, face="plate.end", at_mm=[[0, 0]], diameter_mm=6.6, cbore_d_mm=11)
    assert err.value.code == "E_PARAM_CONFLICT" and err.value.retry == {"kind": "cbore"}
    env = envelope("part.hole", model=PLATE, face="plate.end", at_mm=[[-29, 0]], diameter_mm=10)
    assert any(w["code"] == "W_PART_HOLE_BREAKOUT" for w in env.get("warn", []))
    env = envelope("part.hole", model=PLATE, face="plate.end", at_mm=[[-15, 0]], diameter_mm=10)
    assert not env.get("warn")
    env = envelope("part.hole", model=PLATE, face="plate.end", at_mm=[[-15, 0], [-15, 0]], diameter_mm=6)
    assert any(w["code"] == "W_PART_COINCIDENT" for w in env.get("warn", []))
