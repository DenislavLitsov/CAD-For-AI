"""measure.distance acceptance (ARCHITECTURE.md 8.9): cubes 0.5 apart, a point and a sphere, two spheres, skew
segments, two parts of an assembly with a revolute arm at 0 and 90 deg, two circles of one sketch, maximum mode."""

from __future__ import annotations

import math

import manifold3d
import numpy as np
import pytest

import cad_for_ai
from cad_for_ai.ops.measure import distance as _distance  # noqa: F401 - registers measure.distance
from cad_for_ai.testing import approx, call, envelope


def test_cubes_half_mm_apart() -> None:
    """fixture:two_boxes: two 10 mm cubes with facing faces at x = -0.25 and x = +0.25: 0.500 between the faces and
    between the bodies (solids), on both kernels; the closest points lie on the facing faces."""
    res = call("measure.distance", a="fixture:two_boxes::box_a.side[+x]", b="fixture:two_boxes::box_b.side[-x]")
    assert res.data["distance_mm"] == approx(0.5)
    assert res.data["point_a_mm"][0] == approx(-0.25) and res.data["point_b_mm"][0] == approx(0.25)
    assert (res.data["ref_a"], res.data["ref_b"]) == ("box_a.side[+x]", "box_b.side[-x]")
    bodies = call("measure.distance", a="fixture:two_boxes::bodies(nth=0)", b="fixture:two_boxes::bodies(nth=1)")
    assert bodies.data["distance_mm"] == approx(0.5)
    env = envelope("measure.distance", a="fixture:two_boxes::box_a.side[+x]", b="fixture:two_boxes::box_b.side[-x]")
    assert env["data"]["distance_mm"] == 0.5 and env["method"] == "exact_mesh"


@pytest.mark.brep
def test_cubes_half_mm_apart_brep() -> None:
    """The same on the B-rep fixture (BRepExtrema): 0.500 exactly."""
    a = "fixture:two_boxes:kernel=brep::faces(type=plane,x=-0.25)"
    b = "fixture:two_boxes:kernel=brep::faces(type=plane,x=0.25)"
    res = call("measure.distance", a=a, b=b)
    assert res.data["distance_mm"] == approx(0.5, abs=1e-9) and res.method == "exact_brep"


def test_point_to_sphere() -> None:
    """fixture:sphere (r 10, centre (0, 0, 10)): from (0, 0, 30) the nearest point is the pole (0, 0, 20), a mesh
    vertex on the sphere, so 10.000 polygon-exactly; a point inside the solid is at distance 0."""
    res = call("measure.distance", a="point(0,0,30)", b="fixture:sphere")
    assert res.data["distance_mm"] == approx(10.0) and res.data["point_b_mm"] == approx([0, 0, 20], abs=1e-12)
    assert call("measure.distance", a="point(0,0,12)", b="fixture:sphere").data["distance_mm"] == 0.0


@pytest.mark.brep
def test_point_to_sphere_brep() -> None:
    """A B-rep sphere r 10 centred at the origin: (0, 0, 20) is 20 - 10 = 10.000 away (exact); its surface from the
    centre is 10 (faces are surfaces), the solid from the centre 0."""
    from build123d import Sphere

    cad_for_ai.save(Sphere(10), "ball")
    assert call("measure.distance", a="point(0,0,20)", b="ball").data["distance_mm"] == approx(10.0, abs=1e-9)
    assert call("measure.distance", a="point(0,0,0)", b="ball").data["distance_mm"] == 0.0
    assert call("measure.distance", a="point(0,0,0)", b="ball::faces(all)").data["distance_mm"] == approx(10.0)


@pytest.mark.brep
def test_two_spheres() -> None:
    """Spheres r1 = 10 at the origin and r2 = 5 at (30, 0, 0): d - r1 - r2 = 30 - 15 = 15 (B-rep exact); maximum
    distance d + r1 + r2 = 45 within the tessellation bound."""
    from build123d import Pos, Sphere

    cad_for_ai.save(Sphere(10), "s1")
    cad_for_ai.save(Pos(30, 0, 0) * Sphere(5), "s2")
    res = call("measure.distance", a="s1", b="s2")
    assert res.data["distance_mm"] == approx(15.0, abs=1e-9)
    assert res.data["point_a_mm"] == approx([10, 0, 0], abs=1e-6)
    far = call("measure.distance", a="s1", b="s2", mode="max")
    assert far.method == "tess" and far.data["distance_mm"] == approx(45.0, abs=2 * far.accuracy["abs_mm"])


def test_two_spheres_mesh() -> None:
    """Two UV spheres (fixture r 10 and r 5, the second moved by +30 in x): their equator vertices at angle 0 and
    pi lie on the x axis through both centres, on the true spheres, so the polyhedra are d - r1 - r2 = 15 apart
    exactly (inscribed polyhedra cannot be closer)."""
    from cad_for_ai.kernel.fixtures import get_fixture

    s1, _ = get_fixture("sphere", r_mm=10)
    s2, _ = get_fixture("sphere", r_mm=5)
    cad_for_ai.save(s1, "m1")
    cad_for_ai.save(s2.translate((30.0, 0.0, 5.0)), "m2")  # centre (30, 0, 10), level with the first
    res = call("measure.distance", a="m1", b="m2")
    assert res.data["distance_mm"] == approx(15.0) and res.method == "exact_mesh"


@pytest.mark.brep
def test_skew_segments_closed_form() -> None:
    """Segment (0,0,0)-(10,0,0) and the skew segment (5,-5,3)-(5,5,3): the common normal |(p2 - p1) . (d1 x d2)| /
    |d1 x d2| = 3 meets both inside; moved to x = 12 the closest points are the end (10,0,0) and (12,0,3):
    sqrt(2^2 + 3^2) = sqrt(13)."""
    from build123d import Edge

    cad_for_ai.save(Edge.make_line((0, 0, 0), (10, 0, 0)), "seg1")
    cad_for_ai.save(Edge.make_line((5, -5, 3), (5, 5, 3)), "seg2")
    cad_for_ai.save(Edge.make_line((12, -5, 3), (12, 5, 3)), "seg3")
    res = call("measure.distance", a="seg1::edges(all)", b="seg2::edges(all)")
    assert res.data["distance_mm"] == approx(3.0, abs=1e-9)
    assert res.data["point_a_mm"] == approx([5, 0, 0], abs=1e-9) and res.data["point_b_mm"] == approx([5, 0, 3])
    res = call("measure.distance", a="seg1::edges(all)", b="seg3::edges(all)")
    assert res.data["distance_mm"] == approx(math.sqrt(13.0), abs=1e-9)


def test_skew_segments_on_mesh_edges() -> None:
    """The same closed form on mesh edges: a straight edge of box a (the top edge of its +x side) and a point."""
    res = call("measure.distance", a="fixture:cube::cube.side[+x]^cube.top", b="point(5,3,13)")
    assert res.data["distance_mm"] == approx(3.0) and res.data["point_a_mm"] == approx([5, 3, 10])


def _save_arm_assembly() -> None:
    """Parts base (fixed), arm (revolute about z through the origin) and target (fixed): arm x 0..40, y -2..2,
    z 0..4; target a 10 mm cube at x 50..60, y -5..5, z 0..10."""
    from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
    from cad_for_ai.kernel.mesh import MeshModel

    base = MeshModel.from_manifold(
        manifold3d.Manifold.cube((10, 10, 4), True).translate((0.0, 0.0, -2.0)), feature="base", roles_by_normal=True
    )
    arm = MeshModel.from_manifold(
        manifold3d.Manifold.cube((40, 4, 4)).translate((0.0, -2.0, 0.0)), feature="arm", roles_by_normal=True
    )
    target = MeshModel.from_manifold(
        manifold3d.Manifold.cube((10, 10, 10)).translate((50.0, -5.0, 0.0)), feature="target", roles_by_normal=True
    )
    refs = {}
    for name, model in (("base", base), ("arm", arm), ("target", target)):
        saved = cad_for_ai.save(model, name)
        refs[name] = PartRef(hash=model.version_hash(), source=saved)
    hinge = Joint("hinge", "revolute", "base", "arm", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, 180.0))
    fix = Joint("fix", "fixed", "base", "target", (0.0, 0.0, 0.0))
    cad_for_ai.save(AsmModel(parts=refs, joints=(hinge, fix)), "rig")


def test_assembly_arm_two_poses() -> None:
    """At 0 deg the arm ends at x = 40 and faces the target 10 mm away (gap 50 - 40 = 10); at 90 deg it points
    along +y (x -2..2, y 0..40) and the gap along x is 50 - 2 = 48, as the y ranges [0, 40] and [-5, 5] overlap."""
    _save_arm_assembly()
    at0 = call("measure.distance", a="rig::arm/all", b="rig::target/all", pose={"hinge": 0})
    assert at0.data["distance_mm"] == approx(10.0)
    assert at0.data["ref_a"].startswith("arm/") and at0.data["ref_b"].startswith("target/")
    at90 = call("measure.distance", a="rig::arm/all", b="rig::target/all", pose={"hinge": "90deg"})
    assert at90.data["distance_mm"] == approx(48.0)
    parts = call("measure.distance", a="rig::parts(name=arm)", b="rig::parts(name=target)", pose={"hinge": 90})
    assert parts.data["distance_mm"] == approx(48.0)


def test_sketch_circles() -> None:
    """Circles e1 (c (0,0), r 3) and e2 (c (10,0), r 2) of one sketch: centre distance - r1 - r2 = 10 - 5 = 5,
    exact (analytic); a circle inside another: |r1 - r2| - d; on a sketch plane z = 4 the points lift to z = 4."""
    from cad_for_ai.kernel.sketch import SketchModel

    ents = [
        {"id": "e1", "type": "circle", "c": [0, 0], "r": 3},
        {"id": "e2", "type": "circle", "c": [10, 0], "r": 2},
        {"id": "e3", "type": "circle", "c": [0.5, 0], "r": 1},
    ]
    cad_for_ai.save(SketchModel(entities=ents, plane=((0.0, 0.0, 4.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0))), "sk")
    res = call("measure.distance", a="sk::e1", b="sk::e2")
    assert res.data["distance_mm"] == approx(5.0) and res.method == "analytic"
    assert res.data["point_a_mm"] == approx([3, 0, 4], abs=1e-12)
    assert res.data["point_b_mm"] == approx([8, 0, 4], abs=1e-12)
    assert (res.data["ref_a"], res.data["ref_b"]) == ("e1", "e2")
    assert call("measure.distance", a="sk::e1", b="sk::e3").data["distance_mm"] == approx(3 - 1 - 0.5)


def test_max_mode() -> None:
    """Maximum distance from (0, 0, 30) to the 10 mm cube (x, y in [-5, 5], z in [0, 10]): a bottom corner,
    sqrt(5^2 + 5^2 + 30^2) = 30.822; between the faces of two_boxes facing away: 10 + 0.5 + 10 = 20.5 (corners)."""
    res = call("measure.distance", a="fixture:cube", b="point(0,0,30)", mode="max")
    assert res.data["distance_mm"] == approx(math.sqrt(950.0))
    res = call(
        "measure.distance", a="fixture:two_boxes::box_a.side[-x]", b="fixture:two_boxes::box_b.side[+x]", mode="max"
    )
    assert res.data["distance_mm"] == approx(math.sqrt(20.5**2 + 10**2 + 10**2))


def test_search_cap_and_constructs() -> None:
    """A gap beyond search_mm reports search_mm with W_ESTIMATE; point to plane:z=4 is |z - 4|; two skew axes."""
    env = envelope("measure.distance", a="fixture:cube", b="point(0,0,300)", search_mm=5)
    assert env["data"] == {"distance_mm": 5} and env["warn"][0]["code"] == "W_ESTIMATE"
    assert call("measure.distance", a="point(1,2,9)", b="plane:z=4").data["distance_mm"] == approx(5.0)
    assert np.isclose(call("measure.distance", a="point(0,0,0)", b="point(3,4,0)").data["distance_mm"], 5.0)


def test_far_constructs_nested_solids_and_search() -> None:
    """A mesh box at x 20000..20010, z 5..15 is 5 above plane:z=0 (the plane's stand-in square used to end 1e4
    from its origin and gave 10000.00125); two planes that are not parallel meet: distance 0 at (3, 0, 0), the
    point of the line z = 0, x = 3 nearest the first origin; a 2 mm cube inside the 10 mm cube is at distance 0 and
    the container has no ref (the point lies on none of its faces); a gap beyond search_mm is an estimate (method
    estimate, no accuracy band: search_mm is only a lower bound)."""
    from cad_for_ai.kernel.mesh import MeshModel

    far = MeshModel.from_manifold(manifold3d.Manifold.cube((10, 10, 10)).translate((20000, 0, 5)), feature="far")
    cad_for_ai.save(far, "far")
    res = call("measure.distance", a="plane:z=0", b="far")
    assert res.data["distance_mm"] == approx(5.0)
    meet = call("measure.distance", a="plane:z=0", b="plane:x=3")
    assert meet.data["distance_mm"] == 0.0 and meet.data["point_a_mm"] == approx([3.0, 0.0, 0.0], abs=1e-12)
    inner = MeshModel.from_manifold(manifold3d.Manifold.cube((2, 2, 2), center=True).translate((0, 0, 5)), feature="in")
    cad_for_ai.save(inner, "inner")
    nested = call("measure.distance", a="fixture:cube", b="inner")
    assert nested.data["distance_mm"] == 0.0 and "ref_a" not in nested.data and nested.data["ref_b"].startswith("in.")
    env = envelope("measure.distance", a="fixture:cube", b="point(0,0,300)", search_mm=5)
    assert env["method"] == "estimate" and env["data"] == {"distance_mm": 5}


@pytest.mark.brep
def test_tessellated_mesh_is_tess() -> None:
    """A coarse tessellation of the B-rep sphere r 10 (centre (0, 0, 10); 0.05 mm, 10 deg) is a mesh with
    provenance.tess: distances on it are method tess with abs_mm = its chord tolerance 0.05, which covers the gap
    to the exact |(8, 8.3, 13.7) - (0, 0, 10)| - 10 = 2.10702 (it read exact_mesh, abs_mm 1e-9, 2.13227)."""
    from cad_for_ai.kernel.convert import to_mesh
    from cad_for_ai.testing import fixture_model

    mesh = to_mesh(fixture_model("sphere", kernel="brep")[0], tol_mm=0.05, angle_deg=10.0)
    cad_for_ai.save(mesh, "coarse")
    res = call("measure.distance", a="point(8,8.3,13.7)", b="coarse")
    exact = math.sqrt(8**2 + 8.3**2 + 3.7**2) - 10.0
    assert res.method == "tess" and res.accuracy["abs_mm"] == approx(0.05)
    assert abs(res.data["distance_mm"] - exact) <= res.accuracy["abs_mm"]
