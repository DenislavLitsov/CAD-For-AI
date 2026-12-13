"""Acceptance tests of mesh.boolean (section 8.5): an independent volume oracle, labels, slivers, body guards."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import approx, call


def _convex_intersection_volume(planes: np.ndarray) -> float:
    """Volume of the intersection of half-spaces n . x + d <= 0 containing the origin, by qhull (scipy), a kernel
    independent of manifold3d."""
    from scipy.spatial import ConvexHull, HalfspaceIntersection

    hs = HalfspaceIntersection(planes, np.zeros(3))
    return float(ConvexHull(hs.intersections).volume)


def _face_planes(model) -> np.ndarray:
    verts, tris, _ = model.arrays()
    a, b, c = (verts[tris[:, k].astype(np.int64)] for k in range(3))
    n = np.cross(b - a, c - a)
    n /= np.linalg.norm(n, axis=1)[:, None]
    return np.column_stack([n, -np.einsum("ij,ij->i", n, a)])


def test_cube_minus_labelled_sphere_matches_independent_volume() -> None:
    """Cube 10 (centred) minus a sphere r 6 with 32 fixed segments (centred, so it breaks through all six faces):
    V = 1000 - V(cube n polyhedral sphere). Both are convex, so the intersection is the intersection of their face
    half-spaces, whose volume qhull computes independently of manifold3d; both label sets survive."""
    cube = call("mesh.primitive", shape="box", size_mm=[10, 10, 10], feature="cube").models["out"]
    ball = call("mesh.primitive", shape="sphere", r_mm=6, segments=32, feature="ball").models["out"]
    res = call("mesh.boolean", a=cube, b=ball, op="cut")
    planes = np.vstack([_face_planes(cube), _face_planes(ball)])
    expected = 1000.0 - _convex_intersection_volume(planes)
    assert res.data["volume_mm3"] == approx(expected, rel=1e-9)
    assert res.data["bodies"] == 1 and res.data["slivers_removed"] == 0
    names = res.models["out"].names.names()
    assert "ball.surface" in names
    assert {"cube.top", "cube.bottom", "cube.side[+x]", "cube.side[-x]", "cube.side[+y]", "cube.side[-y]"} <= set(names)


def test_union_and_intersect_of_boxes() -> None:
    """Two 10 mm cubes overlapping by 5 in x: union 10 x 10 x 15 = 1500, intersect 5 x 10 x 10 = 500; a list operand
    cuts every member: cube minus two disjoint 2 mm cubes inside it = 1000 - 2 x 8 = 984."""
    a = call("mesh.primitive", shape="box", size_mm=[10, 10, 10], feature="a").models["out"]
    b = a.translate((5.0, 0.0, 0.0))
    assert call("mesh.boolean", a=a, b=b, op="union").data["volume_mm3"] == approx(1500.0)
    assert call("mesh.boolean", a=a, b=b, op="intersect").data["volume_mm3"] == approx(500.0)
    small = call("mesh.primitive", shape="box", size_mm=[2, 2, 2], feature="s").models["out"]
    res = call("mesh.boolean", a=a, b=[small.translate((-2.0, 0, 0)), small.translate((2.0, 0, 0))], op="cut")
    assert res.data["volume_mm3"] == approx(984.0)


def test_sliver_removed_and_counted() -> None:
    """A 0.1 x 0.1 x 0.01 chip (1e-4 mm3 < 1e-3 mm3) far from a 10 mm cube: the union drops it with W_SLIVERS_REMOVED,
    slivers_removed = 1, one body of 1000.000 (regression R-core-0002)."""
    from cad_for_ai.testing import envelope

    chip = call("mesh.primitive", shape="box", size_mm=[0.1, 0.1, 0.01]).models["out"].translate((20.0, 0, 0))
    env = envelope("mesh.boolean", a="fixture:cube", b=chip, op="union")
    assert env["data"]["slivers_removed"] == 1 and env["data"]["bodies"] == 1
    assert env["data"]["volume_mm3"] == approx(1000.0)
    assert "W_SLIVERS_REMOVED" in [w["code"] for w in env["warn"]]


def test_expect_bodies_guard() -> None:
    """Negative control: two boxes 2 mm apart plus a 1 mm cube between them make 3 bodies, so expect_bodies=1 raises
    E_GEOM_BODIES and expect_bodies=3 passes; disjoint operands intersect to nothing (E_GEOM_EMPTY)."""
    with pytest.raises(CadError) as info:
        call("mesh.boolean", a="fixture:two_boxes:gap_mm=2", b="fixture:cube:size_mm=1", op="union", expect_bodies=1)
    assert info.value.code == "E_GEOM_BODIES"
    res = call("mesh.boolean", a="fixture:two_boxes:gap_mm=2", b="fixture:cube:size_mm=1", op="union", expect_bodies=3)
    assert res.data["bodies"] == 3
    with pytest.raises(CadError) as info:
        call("mesh.boolean", a="fixture:two_boxes:gap_mm=2", b="fixture:cube:size_mm=1", op="intersect")
    assert info.value.code == "E_GEOM_EMPTY"


@pytest.mark.brep
def test_brep_operand_is_tessellated() -> None:
    """A B-rep operand is tessellated with W_AUTO_TESSELLATED: cube (B-rep) minus a 2 mm mesh cube at its centre
    keeps 1000 - 8 = 992 and the B-rep face names."""
    from cad_for_ai.testing import envelope

    small = call("mesh.primitive", shape="box", size_mm=[2, 2, 2], feature="s").models["out"].translate((0, 0, 5.0))
    env = envelope("mesh.boolean", a="fixture:cube:kernel=brep", b=small, op="cut")
    assert env["data"]["volume_mm3"] == approx(992.0, rel=1e-6)
    assert "W_AUTO_TESSELLATED" in [w["code"] for w in env["warn"]] or "W_AUTO_TESSELLATED" in env.get("warn", [])


def test_same_names_of_different_operands_stay_apart() -> None:
    """Two primitives made without feature= are both named primitive1.*: a 20 x 20 x 10 plate (centred, top at
    z 5) minus a 10 x 10 x 4 pocket (x, y 0..10, z 0..4). The plate's top (400 mm2, centroid (0, 0, 5)) and the
    pocket's top, now the cavity ceiling (100 mm2, centroid (5, 5, 4)), become primitive1.top~1 and ~2 (pieces
    numbered by centroid x first, 2.6); the bare name still selects both (500 mm2 in all), V = 4000 - 400 = 3600
    (negative control: before, one label primitive1.top of 500 mm2 and no way to address either face)."""
    plate = call("mesh.primitive", shape="box", size_mm=[20, 20, 10]).models["out"]
    pocket = call("mesh.primitive", shape="box", size_mm=[10, 10, 4], center=False).models["out"]
    assert plate.names.names() == pocket.names.names()
    res = call("mesh.boolean", a=plate, b=pocket, op="cut")
    out = res.models["out"]
    assert res.data["volume_mm3"] == approx(3600.0)
    (one,) = out.names.ids("primitive1.top~1")
    (two,) = out.names.ids("primitive1.top~2")
    assert out.face_props(one).area_mm2 == approx(400.0) and out.face_props(two).area_mm2 == approx(100.0)
    assert out.face_props(two).centroid_mm == approx([5.0, 5.0, 4.0], abs=1e-9)
    assert sorted(out.names.ids("primitive1.top")) == sorted([one, two])
    assert "primitive1.top" not in out.names.names()


def test_distinct_features_need_no_pieces() -> None:
    """With feature= on each operand no name is shared, so the result keeps plain names (plate.top, pocket.top)."""
    plate = call("mesh.primitive", shape="box", size_mm=[20, 20, 10], feature="plate").models["out"]
    pocket = call("mesh.primitive", shape="box", size_mm=[10, 10, 4], center=False, feature="pocket").models["out"]
    names = call("mesh.boolean", a=plate, b=pocket, op="cut").models["out"].names.names()
    assert "plate.top" in names and "pocket.top" in names and not any("~" in n for n in names)
