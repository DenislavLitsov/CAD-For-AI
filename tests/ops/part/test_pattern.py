"""Acceptance of part.pattern (section 8.4): three d5 holes (linear n 3, step 15 along x) through the 60 x 40 x 8 plate
remove 471.239 and name pat.wall[0..2]; polar unions keep the tool's keys with the copy index; include_original and
the rejected specs."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.brep import BrepModel
from cad_for_ai.kernel.select import select
from cad_for_ai.lib.part.roles import primitive_roles
from cad_for_ai.ops.part import pattern as _pattern  # noqa: F401 - registers part.pattern
from cad_for_ai.ops.part import primitive as _primitive  # noqa: F401 - registers part.primitive
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops
PLATE = "fixture:part_plate"  # 60 x 40 x 8


def cylinder_at(x: float, r: float = 2.5, h: float = 20.0) -> BrepModel:
    """A cylinder tool (faces cyl.top bottom wall) centred at (x, 0, 4), built with build123d in the test."""
    import build123d as bd

    shape = bd.Pos(x, 0, 4) * bd.Cylinder(r, h)
    return BrepModel.from_shape(shape.wrapped, feature="cyl", roles=primitive_roles("cylinder"))


def test_linear_cut_of_three_holes() -> None:
    """A d5 cylinder at x = -15 (copy 0) cut 3 times 15 apart along +x removes 3 x pi 2.5^2 x 8 = 471.239; the walls
    are pat.wall[0], pat.wall[1], pat.wall[2] at x = -15, 0, 15."""
    res = call(
        "part.pattern", model=PLATE, tool=cylinder_at(-15.0), linear={"n": 3, "step_mm": 15, "dir": "+x"}, feature="pat"
    )
    assert res.data["copies"] == 3
    assert 19200 - res.data["volume_mm3"] == approx(150 * math.pi, rel=REL)
    model = res.models["out"]
    walls = [model.face_props(model.names.ids(f"pat.wall[{k}]")[0]) for k in range(3)]
    assert [w.axis_point_mm[0] for w in walls] == pytest.approx([-15, 0, 15], abs=1e-9)
    assert {"plate.end", "plate.start"} <= set(model.names.names())


def test_polar_union_and_side_keys() -> None:
    """Four 4 x 4 x 4 lugs (box faces lug.side[+x] ...) placed at x = 12 and copied every 90 deg about z, united with a
    d20 x 4 disc: they do not touch it, so V = 400 pi + 4 x 64 and 5 bodies; the copy index joins the key:
    pat.side[+x,2], pat.top[1]."""
    disc = call("part.primitive", shape="cylinder", r_mm=10, h_mm=4, feature="disc").models["out"]
    import build123d as bd

    lug = BrepModel.from_shape(
        (bd.Pos(14, 0, 0) * bd.Box(4, 4, 4)).wrapped, feature="lug", roles=primitive_roles("box")
    )
    res = call("part.pattern", model=disc, tool=lug, op="union", polar={"n": 4}, feature="pat")
    assert res.data["copies"] == 4
    assert res.data["volume_mm3"] == approx(400 * math.pi + 256, rel=REL)
    names = set(res.models["out"].names.names())
    assert {"pat.side[+x,2]", "pat.top[1]", "pat.side[-y,3]", "disc.wall"} <= names


def test_include_original_and_bad_specs() -> None:
    """include_original=false leaves copy 0 out: two holes (x = 0 and 15), pat.wall[1] and pat.wall[2]; linear and
    polar together are E_PARAM_CONFLICT, neither E_PARAM_MISSING, an unknown key E_PARAM_UNKNOWN with
    did_you_mean."""
    res = call(
        "part.pattern",
        model=PLATE,
        tool=cylinder_at(-15.0),
        linear={"n": 3, "step_mm": 15},
        include_original=False,
        feature="pat",
    )
    assert res.data["copies"] == 2
    assert 19200 - res.data["volume_mm3"] == approx(100 * math.pi, rel=REL)
    names = set(res.models["out"].names.names())
    assert {"pat.wall[1]", "pat.wall[2]"} <= names and "pat.wall[0]" not in names
    tool = cylinder_at(-15.0)
    with pytest.raises(CadError) as err:
        call("part.pattern", model=PLATE, tool=tool, linear={"n": 2, "step_mm": 5}, polar={"n": 2})
    assert err.value.code == "E_PARAM_CONFLICT"
    with pytest.raises(CadError) as err:
        call("part.pattern", model=PLATE, tool=tool)
    assert err.value.code == "E_PARAM_MISSING"
    with pytest.raises(CadError) as err:
        call("part.pattern", model=PLATE, tool=tool, linear={"n": 2, "stepmm": 5})
    assert err.value.code == "E_PARAM_UNKNOWN" and "step_mm" in err.value.did_you_mean


def test_dict_values_are_checked() -> None:
    """Values inside linear and polar convert like op parameters: angle_deg "120deg" and center_mm ["0 in", 0, 0]
    run (3 lugs, 400 pi + 3 x 64); NaN, zero and absurd steps are E_PARAM_RANGE on linear; a boolean n and a word
    for a number are E_PARAM_TYPE (never E_INTERNAL)."""
    import build123d as bd

    disc = call("part.primitive", shape="cylinder", r_mm=10, h_mm=4, feature="disc").models["out"]
    lug = BrepModel.from_shape((bd.Pos(14, 0, 0) * bd.Box(4, 4, 4)).wrapped, feature="lug")
    polar = {"n": 3, "angle_deg": "120deg", "center_mm": ["0 in", 0, 0]}
    res = call("part.pattern", model=disc, tool=lug, op="union", polar=polar)
    assert res.data["volume_mm3"] == approx(400 * math.pi + 192, rel=REL)
    for step, code in ((float("nan"), "E_PARAM_RANGE"), (0, "E_PARAM_RANGE"), (1e200, "E_PARAM_RANGE")):
        with pytest.raises(CadError) as err:
            call("part.pattern", model=PLATE, tool=cylinder_at(-15.0), linear={"n": 2, "step_mm": step})
        assert err.value.code == code and err.value.param == "linear"
    for spec in ({"n": True, "step_mm": 5}, {"n": 2, "step_mm": "five"}):
        with pytest.raises(CadError) as err:
            call("part.pattern", model=PLATE, tool=cylinder_at(-15.0), linear=spec)
        assert err.value.code == "E_PARAM_TYPE" and err.value.param == "linear"


def test_coinciding_copies_and_missed_tools_warn() -> None:
    """A pin on the polar axis copied 4 times falls on itself: one hole of 25 pi x 8 = 628.319 and
    W_PART_COINCIDENT; tools at x 100, off the plate, remove nothing: W_PART_NO_EFFECT."""
    from cad_for_ai.testing import envelope

    pin = BrepModel.from_shape(cylinder_at(0.0, r=5.0).shape, feature="pin")
    env = envelope("part.pattern", model=PLATE, tool=pin, polar={"n": 4})
    assert 19200 - env["data"]["volume_mm3"] == pytest.approx(200 * math.pi, abs=0.01)  # envelopes round to 0.01
    assert any(w["code"] == "W_PART_COINCIDENT" for w in env.get("warn", []))
    env = envelope("part.pattern", model=PLATE, tool=cylinder_at(100.0), linear={"n": 2, "step_mm": 10})
    assert any(w["code"] == "W_PART_NO_EFFECT" for w in env.get("warn", []))


def test_a_tag_on_the_tool_stays_with_copy_0() -> None:
    """Copy 0 is the tool where it stands: a tag on its wall is on the first hole of the row, not on the block's own
    wall of the same name. Without copy 0 the tool is not there, and the tag is lost."""
    block = call("part.primitive", shape="cylinder", r_mm=20, h_mm=5).models["out"]
    pin = call("part.primitive", shape="cylinder", r_mm=1, h_mm=30).models["out"]
    pin = call("model.tag", model=pin, name="bore", select="primitive1.wall").models["out"]
    row = {"n": 2, "step_mm": 6, "dir": "+x"}
    out = call("part.pattern", model=block, tool=pin, linear=row, feature="pat").models["out"]
    assert select(out, "bore").names == ("pat.wall[0]",)
    out = call("part.pattern", model=block, tool=pin, linear=row, include_original=False, feature="pat").models["out"]
    assert not out.tags
