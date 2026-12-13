"""Acceptance of part.boolean (section 8.4): cut, union and intersection volumes, names of both operands, lists of
tools and split bodies, and the rejected inputs."""

from __future__ import annotations

import math

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.part import boolean as _boolean  # noqa: F401 - registers part.boolean
from cad_for_ai.ops.part import primitive as _primitive  # noqa: F401 - registers part.primitive
from cad_for_ai.testing import approx, call

pytestmark = pytest.mark.brep

REL = 1e-6  # declared accuracy of part ops
BOX = "fixture:box:kernel=brep"  # 10 x 20 x 30, z 0..30
PIN = "fixture:cylinder:kernel=brep,r_mm=2,h_mm=40"  # r 2, z 0..40, on the box's axis


def test_cut_union_intersect_volumes() -> None:
    """Box minus the r 2 pin through it: 6000 - 4 pi x 30 = 5623.009; union: 6000 + 4 pi x 10 (the pin's 10 mm above
    the box); intersection: 4 pi x 30."""
    cut = call("part.boolean", a=BOX, b=PIN, op="cut")
    assert cut.data["volume_mm3"] == approx(6000 - 120 * math.pi, rel=REL)
    assert cut.data["bodies"] == 1
    union = call("part.boolean", a=BOX, b=PIN, op="union")
    assert union.data["volume_mm3"] == approx(6000 + 40 * math.pi, rel=REL)
    common = call("part.boolean", a=BOX, b=PIN, op="intersect")
    assert common.data["volume_mm3"] == approx(120 * math.pi, rel=REL)


def test_names_of_both_operands_survive() -> None:
    """The cut keeps the box's faces (box.top ...) and names the bore after the pin's wall (cylinder.wall)."""
    model = call("part.boolean", a=BOX, b=PIN, op="cut").models["out"]
    names = set(model.names.names())
    assert {"box.top", "box.bottom", "box.side[+x]", "cylinder.wall"} <= names
    wall = model.face_props(model.names.ids("cylinder.wall")[0])
    assert wall.convex is False and wall.radius_mm == pytest.approx(2.0)


def test_list_of_tools_and_split_bodies() -> None:
    """Two pins in one cut remove 2 x 4 pi x 30 (b as a list); a slab 2 thick across the box's middle splits it into 2
    bodies, warns W_BODIES_CHANGED, and leaves 6000 - 10 x 20 x 2 = 5600."""
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel

    pins = [
        BrepModel.from_shape((bd.Pos(x, 0, 15) * bd.Cylinder(2, 40)).wrapped, feature=f"pin{k}")
        for k, x in enumerate((-2.5, 2.5))
    ]
    res = call("part.boolean", a=BOX, b=pins, op="cut")
    assert res.data["volume_mm3"] == approx(6000 - 240 * math.pi, rel=REL)
    slab = BrepModel.from_shape((bd.Pos(0, 0, 15) * bd.Box(40, 40, 2)).wrapped, feature="slab")
    from cad_for_ai.testing import envelope

    env = envelope("part.boolean", a=BOX, b=slab, op="cut")
    assert env["data"]["bodies"] == 2 and env["data"]["volume_mm3"] == pytest.approx(5600.0, rel=1e-6)
    assert any(w["code"] == "W_BODIES_CHANGED" for w in env.get("warn", []))


def test_disjoint_intersection_and_mesh_input_fail() -> None:
    """Disjoint bodies have an empty intersection (E_GEOM_EMPTY; overlapping ones pass above); a mesh operand is
    E_KERNEL_MISMATCH (meshes never become B-reps implicitly)."""
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel

    far = BrepModel.from_shape((bd.Pos(100, 0, 0) * bd.Box(5, 5, 5)).wrapped, feature="far")
    with pytest.raises(CadError) as err:
        call("part.boolean", a=BOX, b=far, op="intersect")
    assert err.value.code == "E_GEOM_EMPTY"
    with pytest.raises(CadError) as err:
        call("part.boolean", a="fixture:box", b=PIN, op="cut")
    assert err.value.code == "E_KERNEL_MISMATCH"


def test_a_cut_that_misses_warns() -> None:
    """A 5 mm cube at x 100 misses the box: the cut leaves 6000 and warns W_PART_NO_EFFECT; the pin cut (which
    removes 120 pi) does not warn."""
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.testing import envelope

    far = BrepModel.from_shape((bd.Pos(100, 0, 0) * bd.Box(5, 5, 5)).wrapped, feature="far")
    env = envelope("part.boolean", a=BOX, b=far, op="cut")
    assert env["data"]["volume_mm3"] == pytest.approx(6000.0, rel=REL)
    assert any(w["code"] == "W_PART_NO_EFFECT" for w in env.get("warn", []))
    env = envelope("part.boolean", a=BOX, b=PIN, op="cut")
    assert not any(w["code"] == "W_PART_NO_EFFECT" for w in env.get("warn", []))
