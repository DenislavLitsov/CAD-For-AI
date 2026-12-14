"""measure.clearance acceptance: a 1 mm overlap of two 10 mm cubes, cubes 0.5 apart, exact
B-rep gaps with face names, bodies of one model, assembly parts at two poses, faces, edges, points and search_mm."""

from __future__ import annotations

import manifold3d as m3d
import pytest

import cad_for_ai
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.ops.measure import clearance as _clearance  # noqa: F401 - registers measure.clearance
from cad_for_ai.testing import approx, call, envelope


def _cube(name: str, x_mm: float) -> str:
    """A 10 mm cube from (x, 0, 0) to (x + 10, 10, 10), faces named <name>.side[+x] ... by their normals."""
    solid = m3d.Manifold.cube((10, 10, 10)).translate((x_mm, 0, 0))
    cad_for_ai.save(MeshModel.from_manifold(solid, feature=name, roles_by_normal=True), name)
    return name


def _brep_cube(name: str, x_mm: float) -> str:
    from build123d import Align, Box, Pos

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.fixtures import _normal_roles

    shape = Pos(x_mm, 0, 0) * Box(10, 10, 10, align=(Align.MIN, Align.MIN, Align.MIN))
    cad_for_ai.save(BrepModel.from_shape(shape, feature=name, roles=_normal_roles()), name)
    return name


def test_one_mm_overlap_is_100_mm3() -> None:
    """Cubes at x 0..10 and 9..19 share 1 x 10 x 10 = 100.000 mm3 (Manifold intersection, exact on meshes); the gap
    is 0 and the reported point is the centroid of the shared block (9.5, 5, 5)."""
    res = call("measure.clearance", a=_cube("a", 0.0), b=_cube("b", 9.0))
    assert res.data["interference_mm3"] == approx(100.0) and res.data["min_gap_mm"] == 0.0
    assert res.data["point_a_mm"] == approx([9.5, 5.0, 5.0])
    assert res.method == "exact_mesh"
    env = envelope("measure.clearance", a="a", b="b")
    assert env["summary"].startswith("interference 100.000 mm3")


def test_cubes_half_a_mm_apart() -> None:
    """fixture:two_boxes: two 10 mm cubes with facing faces at x = -0.25 and +0.25: gap 0.500, no interference, the
    closest points on the facing faces, named box_a.side[+x] and box_b.side[-x]. Two separate models 0.5 apart give
    the same."""
    res = call("measure.clearance", a="fixture:two_boxes::body(min=x)", b="fixture:two_boxes::body(max=x)")
    assert res.data["min_gap_mm"] == approx(0.5) and res.data["interference_mm3"] == 0.0
    assert res.data["point_a_mm"][0] == approx(-0.25) and res.data["point_b_mm"][0] == approx(0.25)
    assert (res.data["ref_a"], res.data["ref_b"]) == ("box_a.side[+x]", "box_b.side[-x]")
    apart = call("measure.clearance", a=_cube("left", 0.0), b=_cube("right", 10.5))
    assert apart.data["min_gap_mm"] == approx(0.5)
    assert (apart.data["ref_a"], apart.data["ref_b"]) == ("left.side[+x]", "right.side[-x]")


@pytest.mark.brep
def test_brep_exact_gap_and_names() -> None:
    """Two B-rep cubes 0.5 apart: BRepExtrema gives 0.500 exactly (method exact_brep) between the named facing
    faces; overlapping by 1 mm the common volume is 1 x 10 x 10 = 100.000 mm3 (BRepAlgoAPI_Common, exact)."""
    res = call("measure.clearance", a=_brep_cube("ba", 0.0), b=_brep_cube("bb", 10.5))
    assert res.data["min_gap_mm"] == approx(0.5, abs=1e-9) and res.method == "exact_brep"
    assert (res.data["ref_a"], res.data["ref_b"]) == ("ba.side[+x]", "bb.side[-x]")
    over = call("measure.clearance", a="ba", b=_brep_cube("bc", 9.0))
    assert over.data["interference_mm3"] == approx(100.0, rel=1e-9) and over.data["min_gap_mm"] == 0.0
    fixture = call(
        "measure.clearance",
        a="fixture:two_boxes:kernel=brep::body(min=x)",
        b="fixture:two_boxes:kernel=brep::body(max=x)",
    )
    assert fixture.data["min_gap_mm"] == approx(0.5, abs=1e-9)
    assert fixture.data["ref_a"].startswith("box_a.side[+x]") and fixture.data["ref_b"].startswith("box_b.side[-x]")


def test_bodies_of_one_model() -> None:
    """The two bodies of one model (two_boxes, gap_mm 1.25) selected by index: gap 1.250 along x."""
    res = call(
        "measure.clearance",
        a="fixture:two_boxes:gap_mm=1.25::bodies(nth=0)",
        b="fixture:two_boxes:gap_mm=1.25::bodies(nth=1)",
    )
    assert res.data["min_gap_mm"] == approx(1.25) and res.data["interference_mm3"] == 0.0


def _save_arm_assembly() -> None:
    """Parts base (fixed), arm (revolute about z through the origin) and target (fixed): arm x 0..55, y -2..2,
    z 0..4; target a 10 mm cube at x 50..60, y -5..5, z 0..10."""
    from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef

    parts = {
        "base": m3d.Manifold.cube((10, 10, 4), True).translate((0.0, 0.0, -2.0)),
        "arm": m3d.Manifold.cube((55, 4, 4)).translate((0.0, -2.0, 0.0)),
        "target": m3d.Manifold.cube((10, 10, 10)).translate((50.0, -5.0, 0.0)),
    }
    refs = {}
    for name, solid in parts.items():
        model = MeshModel.from_manifold(solid, feature=name, roles_by_normal=True)
        refs[name] = PartRef(hash=model.version_hash(), source=cad_for_ai.save(model, name))
    hinge = Joint("hinge", "revolute", "base", "arm", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, 180.0))
    fix = Joint("fix", "fixed", "base", "target", (0.0, 0.0, 0.0))
    cad_for_ai.save(AsmModel(parts=refs, joints=(hinge, fix)), "rig")


def test_assembly_parts_at_two_poses() -> None:
    """At 0 deg the arm (x 0..55) enters the target (x 50..60) by 5 mm: 5 x 4 x 4 = 80.000 mm3 of interference, refs
    part-qualified. At 90 deg the arm lies along +y (x -2..2), 50 - 2 = 48.000 from the target (search 60)."""
    _save_arm_assembly()
    at0 = call("measure.clearance", a="rig::arm/all", b="rig::target/all", pose={"hinge": 0})
    assert at0.data["interference_mm3"] == approx(80.0) and at0.data["min_gap_mm"] == 0.0
    assert at0.data["ref_a"].startswith("arm/") and at0.data["ref_b"].startswith("target/")
    at90 = call("measure.clearance", a="rig::arm/all", b="rig::target/all", pose={"hinge": "90deg"}, search_mm=60)
    assert at90.data["min_gap_mm"] == approx(48.0) and at90.data["interference_mm3"] == 0.0
    assert at90.data["point_a_mm"][0] == approx(2.0) and at90.data["point_b_mm"][0] == approx(50.0)
    parts = call("measure.clearance", a="rig::parts(name=arm)", b="rig::parts(name=target)", pose={"hinge": 90})
    assert parts.data["min_gap_mm"] == approx(5.0) and parts.data["point_a_mm"] is None  # beyond search_mm 5


def test_faces_and_points() -> None:
    """two_boxes faces box_a.side[+x] and box_b.side[-x]: 0.500. The fixture cube (x, y -5..5, z 0..10) and the
    point (8, 0, 5): 8 - 5 = 3.000 to the face cube.side[+x]; a point inside the cube touches its volume: 0.
    Two parallel top edges 0.5 apart: 0.500, each named."""
    faces = call("measure.clearance", a="fixture:two_boxes::box_a.side[+x]", b="fixture:two_boxes::box_b.side[-x]")
    assert faces.data["min_gap_mm"] == approx(0.5)
    point = call("measure.clearance", a="fixture:cube", b="point(8,0,5)")
    assert point.data["min_gap_mm"] == approx(3.0) and point.data["ref_a"] == "cube.side[+x]"
    assert point.data["point_a_mm"] == approx([5.0, 0.0, 5.0])
    inside = call("measure.clearance", a="fixture:cube", b="point(1,2,3)")
    assert inside.data["min_gap_mm"] == 0.0 and inside.data["interference_mm3"] == 0.0
    edges = call(
        "measure.clearance",
        a="fixture:two_boxes::box_a.side[+x]^box_a.top",
        b="fixture:two_boxes::box_b.side[-x]^box_b.top",
    )
    assert edges.data["min_gap_mm"] == approx(0.5)
    assert (edges.data["ref_a"], edges.data["ref_b"]) == ("box_a.side[+x]^box_a.top", "box_b.side[-x]^box_b.top")


def test_search_limit() -> None:
    """Gaps beyond search_mm are reported as search_mm, a lower bound: no points or refs, method estimate and the
    critical warning W_ESTIMATE (it survives field projections): two_boxes (gap 0.5) with search_mm 0.2 reads 0.200;
    with the default 5 mm it reads 0.500 exactly."""
    sel = {"a": "fixture:two_boxes::body(min=x)", "b": "fixture:two_boxes::body(max=x)"}
    capped = call("measure.clearance", **sel, search_mm=0.2)
    assert capped.data["min_gap_mm"] == approx(0.2) and capped.method == "estimate"
    assert capped.data["point_a_mm"] is None and capped.data["ref_a"] is None
    assert capped.summary == "min gap > 0.2 mm (beyond search_mm) (estimate)"
    env = envelope("measure.clearance", **sel, search_mm=0.2)
    assert "W_ESTIMATE" in _codes(env)
    full = envelope("measure.clearance", **sel)
    assert full["data"]["min_gap_mm"] == approx(0.5) and "W_ESTIMATE" not in _codes(full)


def _codes(env: dict) -> list[str]:
    """Warning codes of an envelope (entries are codes, or {code, msg} at detail normal)."""
    return [w["code"] if isinstance(w, dict) else str(w) for w in env.get("warn", [])]


def _brep_box(name: str, size_mm: float, centre: tuple[float, float, float]) -> str:
    from build123d import Box, Pos

    from cad_for_ai.kernel.brep import BrepModel
    from cad_for_ai.kernel.fixtures import _normal_roles

    shape = Pos(*centre) * Box(size_mm, size_mm, size_mm)
    cad_for_ai.save(BrepModel.from_shape(shape, feature=name, roles=_normal_roles()), name)
    return name


@pytest.mark.brep
def test_part_inside_another_brep() -> None:
    """A B-rep cube 40 (-20..20 on every axis) holds a cube 4 at x 15..19, y and z -2..2, and the point (1, 2, 3).
    Solids are volumes: a part wholly inside another touches it (gap 0) and its whole 4^3 = 64.000 mm3 interferes
    (BRepAlgoAPI_Common, exact), reported at the small cube's centroid (17, 0, 0); the refs name the faces where the
    two boundaries come closest, big.side[+x] (x 20) and near.side[+x] (x 19). The point inside is 0 away. The same
    cubes as meshes give 0 and 64.000 too (Manifold intersection)."""
    _brep_box("big", 40.0, (0.0, 0.0, 0.0))
    _brep_box("near", 4.0, (17.0, 0.0, 0.0))
    res = call("measure.clearance", a="big", b="near", search_mm=50)
    assert res.data["min_gap_mm"] == 0.0 and res.data["interference_mm3"] == approx(64.0, rel=1e-9)
    assert res.data["point_a_mm"] == approx([17.0, 0.0, 0.0], abs=1e-9) and res.method == "exact_brep"
    assert (res.data["ref_a"], res.data["ref_b"]) == ("big.side[+x]", "near.side[+x]")
    default = call("measure.clearance", a="big", b="near")  # the default search_mm 5 changes nothing
    assert default.data["min_gap_mm"] == 0.0 and default.data["interference_mm3"] == approx(64.0, rel=1e-9)
    point = call("measure.clearance", a="big", b="point(1,2,3)")
    assert point.data["min_gap_mm"] == 0.0 and point.data["point_a_mm"] == approx([1.0, 2.0, 3.0])
    outer = MeshModel.from_manifold(m3d.Manifold.cube((40, 40, 40), center=True), feature="mbig", roles_by_normal=True)
    inner = MeshModel.from_manifold(
        m3d.Manifold.cube((4, 4, 4), center=True).translate((17, 0, 0)), feature="mnear", roles_by_normal=True
    )
    cad_for_ai.save(outer, "mbig")
    cad_for_ai.save(inner, "mnear")
    mesh = call("measure.clearance", a="mbig", b="mnear")
    assert mesh.data["min_gap_mm"] == 0.0 and mesh.data["interference_mm3"] == approx(64.0)
    assert mesh.data["point_a_mm"] == approx([17.0, 0.0, 0.0], abs=1e-9)


def test_crossing_faces_and_edges_mesh() -> None:
    """A mesh plate 100 x 100 x 2 (top face z = 1, two triangles) and a 10 mm cube centred at (30, -10, 1) that
    spans z -4..6: no vertex of either lies on or in the other, yet they meet. The plate's top face against the
    cube, against the cube's side[+x] face (x = 35) and against the cube's vertical edge side[+x]^side[+y] (x 35,
    y -5) all read 0: the edge pierces the face at (35, -5, 1) (Moller-Trumbore). B-reps give 0 too (BRepExtrema)."""
    cad_for_ai.save(
        MeshModel.from_manifold(m3d.Manifold.cube((100, 100, 2), center=True), feature="plate", roles_by_normal=True),
        "plate",
    )
    cube = m3d.Manifold.cube((10, 10, 10), center=True).translate((30, -10, 1))
    cad_for_ai.save(MeshModel.from_manifold(cube, feature="cube", roles_by_normal=True), "cube")
    face_solid = call("measure.clearance", a="plate::plate.top", b="cube")
    assert face_solid.data["min_gap_mm"] == 0.0 and face_solid.data["ref_a"] == "plate.top"
    faces = call("measure.clearance", a="plate::plate.top", b="cube::cube.side[+x]")
    assert faces.data["min_gap_mm"] == 0.0 and faces.data["point_a_mm"][0] == approx(35.0)
    assert faces.data["point_a_mm"][2] == approx(1.0)
    edge = call("measure.clearance", a="plate::plate.top", b="cube::cube.side[+x]^cube.side[+y]")
    assert edge.data["min_gap_mm"] == 0.0 and edge.data["point_a_mm"] == approx([35.0, -5.0, 1.0])
    assert edge.data["ref_b"] == "cube.side[+x]^cube.side[+y]"
    apart = call("measure.clearance", a="plate::plate.top", b="cube::cube.top")  # z 6 above z 1: 5.000
    assert apart.data["min_gap_mm"] == approx(5.0) and apart.method == "exact_mesh"


def test_bodies_sharing_labels() -> None:
    """Two 10 mm cubes 0.5 mm apart (x 0..10 and 10.5..20.5) in one mesh: named by normal, both bodies share the
    labels side[+x] ... top; with one label for everything they share it too. Each body's own triangles are used,
    so bodies(nth=0) against bodies(nth=1) is 0.500 both ways, between side[+x] of one and side[-x] of the other."""
    two = m3d.Manifold.cube((10, 10, 10)) + m3d.Manifold.cube((10, 10, 10)).translate((10.5, 0, 0))
    cad_for_ai.save(MeshModel.from_manifold(two, feature="pair", roles_by_normal=True), "pair")
    res = call("measure.clearance", a="pair::bodies(nth=0)", b="pair::bodies(nth=1)")
    assert res.data["min_gap_mm"] == approx(0.5) and res.data["interference_mm3"] == 0.0
    assert (res.data["ref_a"], res.data["ref_b"]) == ("pair.side[+x]", "pair.side[-x]")
    assert res.data["point_a_mm"][0] == approx(10.0) and res.data["point_b_mm"][0] == approx(10.5)
    cad_for_ai.save(MeshModel.from_manifold(two, feature="one"), "one")
    single = call("measure.clearance", a="one::body(min=x)", b="one::body(max=x)")
    assert single.data["min_gap_mm"] == approx(0.5)
