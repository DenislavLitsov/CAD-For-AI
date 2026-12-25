"""Mesh kernel (section 4.10.3): labels through booleans, transforms and splits, property channels, queries.

Expected values are polygon-exact (section 2.5 rule 4): manifold3d's cylinder of radius r with n segments has its
vertices on the circle, so its cross-section is the regular n-gon of area (n / 2) r^2 sin(2 pi / n) and perimeter
2 n r sin(pi / n). Boxes are exact.
"""

from __future__ import annotations

import math
from pathlib import Path

import manifold3d as m3
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel import guards
from cad_for_ai.kernel.mesh import Material, MeshModel
from cad_for_ai.kernel.names import NameTable


def ngon_area(n: int, r: float) -> float:
    return n / 2 * r * r * math.sin(2 * math.pi / n)


def ngon_perimeter(n: int, r: float) -> float:
    return 2 * n * r * math.sin(math.pi / n)


def box(feature: str, size=(10.0, 10.0, 10.0), at=(0.0, 0.0, 0.0)) -> MeshModel:
    m = m3.Manifold.cube(size, True).translate(at)
    return MeshModel.from_manifold(m, feature=feature, roles_by_normal=True)


def cylinder(feature: str, r: float, h: float, n: int, at=(0.0, 0.0, 0.0)) -> MeshModel:
    m = m3.Manifold.cylinder(h, r, -1.0, n, True).translate(at)
    return MeshModel.from_manifold(m, feature=feature, role="wall", roles_by_normal=True)


def area_of(model: MeshModel, name: str) -> float:
    return sum(model.face_props(i).area_mm2 for i in model.names.ids(name))


def rot_z(deg: float) -> np.ndarray:
    a = math.radians(deg)
    m = np.eye(4)
    m[:2, :2] = [[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]
    return m


BOX_NAMES = ["box.bottom", "box.side[+x]", "box.side[+y]", "box.side[-x]", "box.side[-y]", "box.top"]


def test_primitives_get_roles_by_normal() -> None:
    assert box("box").names.names() == BOX_NAMES
    assert cylinder("pin", 3, 20, 32).names.names() == ["pin.bottom", "pin.top", "pin.wall"]
    sphere = MeshModel.from_manifold(m3.Manifold.sphere(10, 32), feature="ball", roles_by_normal=True)
    assert set(sphere.names.names()) <= {"ball.surface", "ball.top", "ball.bottom"}
    plain = MeshModel.from_manifold(m3.Manifold.cube((1, 1, 1)), feature="blk")
    assert plain.names.names() == ["blk.surface"]
    with pytest.raises(CadError):
        MeshModel.from_manifold(m3.Manifold.cube((1, 1, 1)), feature="Bad")


def test_cube_minus_labelled_cylinder_keeps_both_label_sets() -> None:
    """V = 10^3 - A_32(3) x 10; hole wall area = P_32(3) x 10; top = 100 - A_32(3)."""
    cube = box("box")
    pin = cylinder("hole", 3, 20, 32)
    out = cube.boolean(pin, "cut", feature="cut1")
    a = ngon_area(32, 3)
    assert out.volume_mm3() == pytest.approx(1000 - a * 10, rel=1e-12)
    assert out.names.names() == [*BOX_NAMES, "hole.wall"]
    assert area_of(out, "hole.wall") == pytest.approx(ngon_perimeter(32, 3) * 10, rel=1e-12)
    assert area_of(out, "box.top") == pytest.approx(100 - a, rel=1e-12)
    labels = out.arrays()[2]
    assert set(np.unique(labels).tolist()) == {i for i, _ in out.names.items()}  # every label named, none 0
    assert out.tags == {} and out.intents == ()


def test_colliding_label_ids_are_remapped() -> None:
    a = box("a")
    b = box("b", at=(20.0, 0.0, 0.0))
    assert [i for i, _ in a.names.items()] == [i for i, _ in b.names.items()]  # both use labels 1..6
    out = a.boolean(b, "union", feature="join")
    assert len(out.names) == 12
    assert len({i for i, _ in out.names.items()}) == 12
    top_b = out.face_props(out.names.ids("b.top")[0])
    assert top_b.centroid_mm == pytest.approx((20.0, 0.0, 5.0), abs=1e-12)
    top_a = out.face_props(out.names.ids("a.top")[0])
    assert top_a.centroid_mm == pytest.approx((0.0, 0.0, 5.0), abs=1e-12)
    assert out.bodies() == 2


def test_a_name_in_both_operands_becomes_pieces() -> None:
    """2.6 one name per face (core issue fix-mesh/boolean-merges-same-names): the box and its copy moved by 5 in x
    both name their faces box.*; faces of both that survive the union become pieces ~1 (the one at the smaller x) and
    ~2, a face of one operand only (side[+x] of the copy, side[-x] of the original) keeps the bare name, and the bare
    name still selects every piece. The order of the operands does not matter."""
    a = box("box")
    out = a.boolean(a.translate((5.0, 0.0, 0.0)), "union", feature="join")
    turned_round = a.translate((5.0, 0.0, 0.0)).boolean(a, "union", feature="join")
    for model in (out, turned_round):
        assert [model.face_props(model.names.ids(f"box.top~{k}")[0]).centroid_mm[0] for k in (1, 2)] == sorted(
            model.face_props(i).centroid_mm[0] for i in model.names.ids("box.top")
        )
    pieces = [f"box.{role}~{k}" for role in ("bottom", "side[+y]", "side[-y]", "top") for k in (1, 2)]
    assert sorted(out.names.names()) == sorted([*pieces, "box.side[+x]", "box.side[-x]"])
    assert len(out.names.ids("box.top")) == 2
    assert out.volume_mm3() == pytest.approx(1500.0, rel=1e-12)


def test_labels_survive_translate_rotate_mirror() -> None:
    m = box("box").boolean(cylinder("hole", 3, 20, 32), "cut", feature="cut1")
    names = m.names.names()
    moved = m.translate((1.0, 2.0, 3.0))
    assert moved.names.names() == names
    assert moved.face_props(moved.names.ids("box.top")[0]).centroid_mm[2] == pytest.approx(8.0)
    turned = m.transform(rot_z(90))
    side = turned.face_props(turned.names.ids("box.side[+x]")[0])
    assert side.normal == pytest.approx((0.0, 1.0, 0.0), abs=1e-12)  # +x rotated to +y
    mirror = m.transform(np.diag([-1.0, 1.0, 1.0, 1.0]))
    assert mirror.volume_mm3() == pytest.approx(m.volume_mm3(), rel=1e-12)
    flipped = mirror.face_props(mirror.names.ids("box.side[+x]")[0])
    assert flipped.normal == pytest.approx((-1.0, 0.0, 0.0), abs=1e-12)
    assert flipped.centroid_mm[0] == pytest.approx(-5.0)
    for out in (moved, turned, mirror):
        assert area_of(out, "hole.wall") == pytest.approx(area_of(m, "hole.wall"), rel=1e-12)


def test_labels_survive_decompose_simplify_refine() -> None:
    two = box("a").boolean(box("b", at=(20.0, 0.0, 0.0)), "union", feature="join")
    parts = two.decompose()
    assert [p.names.names()[0].split(".")[0] for p in parts] == ["a", "b"]
    assert all(len(p.names) == 6 for p in parts)
    m = box("box").boolean(cylinder("hole", 3, 20, 32), "cut", feature="cut1")
    simple = m.simplify(0.01)
    assert simple.names.names() == m.names.names()
    assert simple.volume_mm3() == pytest.approx(m.volume_mm3(), rel=1e-9)
    fine = m.refine(2)
    assert fine.tris() == 4 * m.tris()
    assert fine.names.names() == m.names.names()
    assert area_of(fine, "hole.wall") == pytest.approx(area_of(m, "hole.wall"), rel=1e-12)
    warped = m.warp(lambda p: p * 2.0)
    assert warped.volume_mm3() == pytest.approx(8 * m.volume_mm3(), rel=1e-12)
    assert warped.names.names() == m.names.names()


def test_split_plane_names_cut_faces() -> None:
    """A 10 mm cube centred at the origin split at z = 1: above 10 x 10 x 4 = 400, below 600, cut faces 100 mm2."""
    above, below = box("box").split_plane((0.0, 0.0, 1.0), 1.0, feature="sp")
    assert above.volume_mm3() == pytest.approx(400.0, rel=1e-12)
    assert below.volume_mm3() == pytest.approx(600.0, rel=1e-12)
    assert "sp.cut" in above.names.names() and "sp.cut" in below.names.names()
    assert "box.bottom" not in above.names.names() and "box.top" not in below.names.names()
    assert area_of(above, "sp.cut") == pytest.approx(100.0, rel=1e-12)
    cut = above.face_props(above.names.ids("sp.cut")[0])
    assert cut.normal == pytest.approx((0.0, 0.0, -1.0), abs=1e-12)
    assert 0 not in above.arrays()[2]
    with pytest.raises(CadError) as info:
        box("box").split_plane((0.0, 0.0, 1.0), 20.0, feature="sp")
    assert info.value.code == "E_GEOM_EMPTY"


def test_split_plane_keeps_old_unnamed_triangles_apart() -> None:
    m = box("box")
    labels = m.arrays()[2]
    top = m.names.ids("box.top")[0]
    lab = np.where(labels == top, 0, labels)
    unnamed = m.relabel(lab, m.names.subset([i for i, _ in m.names.items() if i != top]))
    above, _ = unnamed.split_plane((0.0, 0.0, 1.0), 0.0, feature="sp")
    ids0 = above.label_groups().get(0)
    assert ids0 is not None
    cut_area = area_of(above, "sp.cut")
    assert cut_area == pytest.approx(100.0, rel=1e-12)  # the old unnamed top stayed unnamed


def test_hull_and_minkowski_reset_names() -> None:
    cube = box("box")
    with guards.collect_warnings() as warnings:
        h = cube.hull(feature="hull1")
    assert h.names.names() == ["hull1.surface"]
    assert h.volume_mm3() == pytest.approx(1000.0, rel=1e-12)
    assert [w["code"] for w in warnings] == ["W_NAMES_RESET"]
    with guards.collect_warnings() as warnings:
        mk = cube.minkowski(box("tool", size=(2.0, 2.0, 2.0)), feature="grow")
    assert mk.volume_mm3() == pytest.approx(12.0**3, rel=1e-9)
    assert mk.names.names() == ["grow.surface"]
    assert [w["code"] for w in warnings] == ["W_NAMES_RESET"]


def _uv_cube() -> MeshModel:
    base = box("box")
    verts, tris, labels = base.arrays()
    uv = verts[:, :2] / 10.0 + 0.5
    return MeshModel.from_arrays(verts, tris, labels, base.names, props=uv, prop_names=("u", "v"))


def test_uv_channels_survive_a_boolean_difference_and_simplify() -> None:
    cube = _uv_cube()
    assert cube.props == ("u", "v")
    ball = MeshModel.from_manifold(m3.Manifold.sphere(6.0, 32), feature="ball")
    out = cube.boolean(ball, "cut", feature="cut1")
    assert out.props == ("u", "v")
    assert out.manifold.num_prop() == 2
    vp, _, _ = out.prop_arrays()
    corner = np.flatnonzero(np.all(np.isclose(vp[:, :3], [5.0, 5.0, 5.0]), axis=1))
    assert len(corner) >= 1
    assert vp[corner, 3:] == pytest.approx(np.tile([1.0, 1.0], (len(corner), 1)))
    simple = out.simplify(0.05)
    assert simple.props == ("u", "v") and simple.manifold.num_prop() == 2
    surf = out.to_surface()
    assert "uv" in surf.attrs
    back = surf.to_mesh()
    assert back.props == ("u", "v")
    assert back.volume_mm3() == pytest.approx(out.volume_mm3(), rel=1e-12)


def test_materials_merge_in_booleans() -> None:
    red, blue = Material("red", (1, 0, 0, 1)), Material("blue", (0, 0, 1, 1))
    a = box("a")
    na = a.names.copy()
    na.set_material([i for i, _ in na.items()], 0)
    a = a.evolve(names=na, materials=(red,))
    b = box("b", at=(20.0, 0.0, 0.0))
    nb = b.names.copy()
    nb.set_material([i for i, _ in nb.items()], 0)
    b = b.evolve(names=nb, materials=(blue,))
    out = a.boolean(b, "union", feature="join")
    assert out.materials == (red, blue)
    assert out.names.material(out.names.ids("a.top")[0]) == 0
    assert out.names.material(out.names.ids("b.top")[0]) == 1


def test_ray_hits_are_in_mm() -> None:
    """A ray from z = -20 up through a 10 mm cube (z -5..5) hits at 15 and 25 mm."""
    cube = box("box")
    hits = cube.ray_hits(np.array([[2.0, 2.0, -20.0], [30.0, 0.0, 0.0]]), np.array([[0.0, 0.0, 2.0]]), 40.0)
    assert hits.ray.tolist() == [0, 0]
    assert hits.distance_mm == pytest.approx([15.0, 25.0])
    assert hits.at_mm == pytest.approx(np.array([[2.0, 2.0, -5.0], [2.0, 2.0, 5.0]]))
    assert hits.normal == pytest.approx(np.array([[0.0, 0.0, -1.0], [0.0, 0.0, 1.0]]))
    assert [cube.names.name(int(x)) for x in hits.label] == ["box.bottom", "box.top"]
    empty = cube.ray_hits(np.array([[30.0, 0.0, 0.0]]), np.array([[0.0, 0.0, 1.0]]), 5.0)
    assert len(empty.ray) == 0


def test_min_gap_winding_volume_area() -> None:
    a = box("a")
    b = box("b", at=(10.5, 0.0, 0.0))
    assert a.min_gap(b, 5.0) == pytest.approx(0.5, abs=1e-12)
    assert a.min_gap(box("c", at=(30.0, 0.0, 0.0)), 5.0) == pytest.approx(5.0)
    assert a.winding(np.array([[0.0, 0.0, 0.0], [6.0, 0.0, 0.0]])).tolist() == [1, 0]
    assert a.volume_mm3() == pytest.approx(1000.0)
    assert a.area_mm2() == pytest.approx(600.0)
    assert a.bodies() == 1 and a.genus() == 0
    ring = a.boolean(cylinder("hole", 3, 20, 32), "cut", feature="c")
    assert ring.genus() == 1
    assert a.bbox() == ((-5.0, -5.0, -5.0), (5.0, 5.0, 5.0))


def test_face_props_types_from_fits() -> None:
    hole = box("box").boolean(cylinder("hole", 3, 20, 32), "cut", feature="c")
    wall = hole.face_props(hole.names.ids("hole.wall")[0])
    assert wall.type == "cyl"
    assert wall.radius_mm == pytest.approx(3.0, abs=1e-9)
    assert wall.axis == pytest.approx((0.0, 0.0, 1.0), abs=1e-9)
    assert wall.convex is False
    assert wall.fit_rms_mm == pytest.approx(0.0, abs=1e-9)
    boss = cylinder("pin", 3, 20, 32)
    pin = boss.face_props(boss.names.ids("pin.wall")[0])
    assert (pin.type, pin.convex) == ("cyl", True)
    assert pin.axis_point_mm == pytest.approx((0.0, 0.0, 0.0), abs=1e-9)
    top = hole.face_props(hole.names.ids("box.top")[0])
    assert (top.type, top.normal) == ("plane", (0.0, 0.0, 1.0))
    ball = MeshModel.from_manifold(m3.Manifold.sphere(10.0, 48), feature="ball")
    sph = ball.face_props(ball.names.ids("ball.surface")[0])
    assert sph.type == "sphere"
    assert sph.radius_mm == pytest.approx(10.0, abs=1e-9)
    assert sph.convex is True
    with pytest.raises(CadError):
        ball.face_props(99)


def test_edge_names_follow_label_boundaries() -> None:
    cube = box("box")
    edges = cube.edge_names()
    assert len(edges) == 12
    assert "box.side[+x]^box.top" in edges
    poly = edges["box.side[+x]^box.top"]
    assert np.linalg.norm(np.diff(poly, axis=0), axis=1).sum() == pytest.approx(10.0)
    holed = cube.boolean(cylinder("hole", 3, 20, 32), "cut", feature="c")
    loop = holed.edge_names()["box.top^hole.wall"]
    assert np.allclose(loop[0], loop[-1])  # closed boundaries repeat their first point
    assert np.linalg.norm(np.diff(loop, axis=0), axis=1).sum() == pytest.approx(ngon_perimeter(32, 3), rel=1e-12)


def test_edges_shared_twice_get_numbered() -> None:
    """A groove across the top splits box.top in two; each piece meets box.side[+y] once: ~~1 (x < 0), ~~2."""
    bar = box("bar", size=(2.0, 30.0, 10.0), at=(0.0, 0.0, 8.0))
    grooved = box("box").boolean(bar, "cut", feature="g")
    edges = grooved.edge_names()
    assert "box.side[+y]^box.top~~1" in edges and "box.side[+y]^box.top~~2" in edges
    assert "box.side[+y]^box.top" not in edges
    assert edges["box.side[+y]^box.top~~1"][:, 0].mean() < 0 < edges["box.side[+y]^box.top~~2"][:, 0].mean()


def test_to_surface_is_lossless_and_save_load_round_trip(tmp_path: Path) -> None:
    m = box("box").boolean(cylinder("hole", 3, 20, 32), "cut", feature="c")
    m = m.evolve(tags={"mount": "hole.wall"}, meta={"units_source": "native"})
    s = m.to_surface()
    st = s.stats()
    assert st["watertight"] and st["oriented"] and st["components"] == 1
    assert s.names == m.names and dict(s.tags) == {"mount": "hole.wall"}
    back = s.to_mesh()
    assert back.version_hash() == m.version_hash()
    uv = _uv_cube().evolve(materials=(Material("pla"),))
    for model in (m, uv):
        paths = model.save(tmp_path / f"m{model.tris()}")
        assert [p.suffix for p in paths] == [".npz", ".json"]
        loaded = MeshModel.load(tmp_path / f"m{model.tris()}")
        assert loaded.version_hash() == model.version_hash()
        assert loaded.props == model.props and loaded.materials == model.materials
        assert loaded.names == model.names


def test_version_hash_sees_labels_and_names() -> None:
    m = box("box")
    other = box("box")
    assert m.version_hash() == other.version_hash()
    renamed = MeshModel.from_manifold(m3.Manifold.cube((10, 10, 10), True), feature="lid", roles_by_normal=True)
    assert renamed.version_hash() != m.version_hash()
    assert m.translate((1e-6, 0.0, 0.0)).version_hash() != m.version_hash()


def _rotation(deg: float, axis: tuple[float, float, float], at: tuple[float, float, float]) -> np.ndarray:
    a = np.asarray(axis, dtype=float) / np.linalg.norm(axis)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    t = math.radians(deg)
    m = np.eye(4)
    m[:3, :3] = np.eye(3) + math.sin(t) * k + (1 - math.cos(t)) * (k @ k)
    m[:3, 3] = at
    return m


@pytest.mark.parametrize(
    "motion",
    [_rotation(30, (0, 0, 1), (1.5, -2.0, 3.0)), _rotation(90, (0, 0, 1), (0, 0, 0)), np.diag([-1.0, 1.0, 1.0, 1.0])],
    ids=["rotate30", "rotate90", "mirror_x"],
)
def test_version_hash_and_bytes_survive_save_and_load(motion: np.ndarray, tmp_path: Path) -> None:
    """The hash is canonical (4.10.1, 4.9 raw refs, 4.11 content addressing): manifold3d reorders the vertices and
    triangles of a rotated or mirrored mesh when it is rebuilt from the stored arrays (as in another process), so
    the hash covers the triangles' corners and labels in a sorted order; load(save(m)) has m's hash, a raw index of
    the saved version still resolves on the loaded one, a second save writes the same bytes, and the surface round
    trip keeps the hash."""
    from cad_for_ai.kernel.select import select

    m = box("box").boolean(cylinder("hole", 3, 20, 32), "cut", feature="c").transform(motion)
    h = m.version_hash()
    m.save(tmp_path / "a")
    loaded = MeshModel.load(tmp_path / "a")
    assert loaded.version_hash() == h
    assert MeshModel.load(tmp_path / "a").version_hash() == h
    loaded.save(tmp_path / "b")
    assert (tmp_path / "a.npz").read_bytes() == (tmp_path / "b.npz").read_bytes()
    assert m.to_surface().to_mesh().version_hash() == h
    label = m.names.ids("hole.wall")[0]
    with guards.collect_warnings() as warned:
        assert select(loaded, f"face:{label}@{h[:8]}").names == ("hole.wall",)
    assert [w["code"] for w in warned] == ["W_REF_UNSTABLE"]
    assert m.translate((0.0, 0.0, 1e-9)).version_hash() != h  # still sensitive to the geometry


def test_mesh_face_types_check_the_facets_and_fit_cones() -> None:
    """Fits are accepted only when every facet follows the surface (normal within FACET_DEG = 20 deg of the fitted
    normal at each corner), so: a frustum (manifold cylinder 20 high, r 10 -> 4, 64 segments) is a cone of half angle
    atan(6 / 20) = 16.699 deg whose lateral-area centroid lies at z = h (r1 + 2 r2) / (3 (r1 + r2)) = 60/7 = 8.5714,
    where the radius is 10 - 6 x (60/7) / 20 = 52/7 = 7.4286 (not a sphere: its two rims lie on one); a one-label cube
    or 10 x 20 x 30 box (corners on a cylinder), the hull of a cube and a tetrahedron (corners on a sphere) are other;
    a countersink cut into a box is a concave cone; a regular n-gon wall has 180 / n deg between a facet normal and
    the circle's normal at its corners: the 12-gon (15 deg) is a cylinder, the 8-gon (22.5 deg) is not."""
    from cad_for_ai.kernel.mesh import FACET_DEG

    assert FACET_DEG == 20.0
    frustum = MeshModel.from_manifold(
        m3.Manifold.cylinder(20, 10, 4, 64), feature="f", role="wall", roles_by_normal=True
    )
    wall = frustum.face_props(frustum.names.ids("f.wall")[0])
    assert wall.type == "cone" and wall.convex is True
    assert wall.half_angle_deg == pytest.approx(math.degrees(math.atan(6 / 20)), abs=1e-9)
    assert wall.axis == (0.0, 0.0, 1.0)
    assert wall.axis_point_mm == pytest.approx((0.0, 0.0, 60 / 7), abs=1e-9)
    assert wall.radius_mm == pytest.approx(52 / 7, abs=1e-9)
    assert wall.fit_rms_mm is not None and wall.fit_rms_mm < 1e-9
    # a full cone to its apex (fixture cone r 10, h 20): half angle atan(10 / 20), lateral-area centroid at h / 3
    # with the radius 10 x (1 - 1/3) = 20/3 there
    from cad_for_ai.kernel.fixtures import get_fixture

    cone, _ = get_fixture("cone")
    tip = cone.face_props(cone.names.ids("cone.wall")[0])
    assert (tip.type, tip.convex, tip.axis) == ("cone", True, (0.0, 0.0, 1.0))
    assert tip.half_angle_deg == pytest.approx(math.degrees(math.atan(10 / 20)), abs=1e-9)
    assert tip.axis_point_mm == pytest.approx((0.0, 0.0, 20 / 3), abs=1e-9)
    assert tip.radius_mm == pytest.approx(20 / 3, abs=1e-9)
    for one_label in (
        MeshModel.from_manifold(m3.Manifold.cube((10, 10, 10), True), feature="blk"),
        MeshModel.from_manifold(m3.Manifold.cube((10, 20, 30), True), feature="blk"),
        MeshModel.from_manifold(m3.Manifold.tetrahedron(), feature="blk"),
    ):
        assert one_label.face_props(one_label.names.ids("blk.surface")[0]).type == "other"
    with guards.collect_warnings():
        hulled = box("box").hull(feature="hull1")
    assert hulled.face_props(hulled.names.ids("hull1.surface")[0]).type == "other"
    sink = m3.Manifold.cylinder(12, 3, 6, 64).translate((0, 0, -6))  # r 3 at z = -6 to r 6 at z = 6
    cutter = MeshModel.from_manifold(sink, feature="csk", role="wall", roles_by_normal=True)
    countersunk = box("box").boolean(cutter, "cut", feature="c")
    csk = countersunk.face_props(countersunk.names.ids("csk.wall")[0])
    assert (csk.type, csk.convex) == ("cone", False)
    # the cut adds vertices where the box faces cross the cone's facet diagonals, up to the sagitta
    # 6 (1 - cos(pi / 64)) = 0.0072 mm inside the cone, over a 10 mm height: 2 x 0.0072 / 10 rad = 0.083 deg
    assert csk.half_angle_deg == pytest.approx(math.degrees(math.atan(3 / 12)), abs=0.083)
    for n, kind in ((12, "cyl"), (8, "other")):
        prism = cylinder("p", 5, 20, n)
        assert prism.face_props(prism.names.ids("p.wall")[0]).type == kind, n


def test_select_and_voxelize_share_one_body_order() -> None:
    """Body ids index one order everywhere (MeshModel.body_manifolds: bbox min corner x, y, z): the 10 mm cube
    centred at (9, -24, 34) selected by its centroid voxelises to 10^3 = 1000 mm3 and the 4 mm cube at (1, 1, 25) to
    4^3 = 64 (both aligned with the 1 mm grid, which starts at the body's corner), whatever order manifold3d's
    decompose() returns them in."""
    from cad_for_ai.kernel.select import select
    from cad_for_ai.kernel.voxel import voxelize

    two = box("a", at=(9.0, -24.0, 34.0)).boolean(
        box("b", size=(4.0, 4.0, 4.0), at=(1.0, 1.0, 25.0)), "union", feature="j"
    )
    big = select(two, "body(x=9)")
    small = select(two, "body(x=1)")
    assert voxelize(two, 1.0, region=big).volume_mm3() == pytest.approx(1000.0, abs=1e-9)
    assert voxelize(two, 1.0, region=small).volume_mm3() == pytest.approx(64.0, abs=1e-9)
    assert [round(b.volume_mm3()) for b in two.decompose()] == [64, 1000]
    assert (small.ids, big.ids) == ((0,), (1,))


def test_from_arrays_rejects_open_and_inside_out_meshes() -> None:
    verts, tris, labels = box("box").arrays()
    with pytest.raises(CadError) as info:
        MeshModel.from_arrays(verts, tris[1:])
    assert info.value.code == "E_MODEL_INVALID"
    assert "mesh.repair" in (info.value.fix or "")
    with pytest.raises(CadError) as info:
        MeshModel.from_arrays(verts, tris[:, ::-1])
    assert info.value.code == "E_MODEL_INVALID"
    ok = MeshModel.from_arrays(verts, tris, labels, feature="imp")
    assert ok.names.names() == [f"imp.f{i}" for i in sorted(set(labels.tolist()))]
    soup = verts[tris].reshape(-1, 3)
    welded = MeshModel.from_arrays(soup, np.arange(len(soup)).reshape(-1, 3))
    assert welded.volume_mm3() == pytest.approx(1000.0)


def test_boolean_guards() -> None:
    a = box("a")
    with pytest.raises(CadError) as info:
        a.boolean(box("b", at=(20.0, 0.0, 0.0)), "union", feature="j", expect_bodies=1)
    assert info.value.code == "E_GEOM_BODIES"
    with pytest.raises(CadError) as info:
        a.boolean(box("b", at=(20.0, 0.0, 0.0)), "intersect", feature="j")
    assert info.value.code == "E_GEOM_EMPTY"
    assert "overlap" in (info.value.fix or "")
    with pytest.raises(CadError) as info:
        a.boolean(a, "xor", feature="j")  # type: ignore[arg-type]
    assert info.value.code == "E_PARAM_RANGE"


def test_label_groups_and_relabel() -> None:
    m = box("box")
    groups = m.label_groups()
    assert sorted(groups) == [i for i, _ in m.names.items()]
    assert sum(len(g) for g in groups.values()) == m.tris() == 12
    names = NameTable({1: "solid.all"})
    one = m.relabel(np.ones(m.tris(), dtype=np.uint32), names)
    assert one.names.names() == ["solid.all"]
    assert one.volume_mm3() == pytest.approx(1000.0)
    with pytest.raises(ValueError):
        m.relabel(np.full(m.tris(), 7), names)


def test_selection_one_on_a_mesh_lists_face_candidates() -> None:
    from cad_for_ai.kernel.model import Selection

    m = box("box")
    ids = tuple(i for i, _ in m.names.items())
    sel = Selection(m, "face", ids, tuple(m.names.name(i) or "" for i in ids))
    with pytest.raises(CadError) as info:
        sel.one()
    assert info.value.code == "E_REF_AMBIGUOUS"
    rows = info.value.candidates
    assert len(rows) == 5
    assert rows[0] == {"ref": "box.bottom", "type": "plane", "area_mm2": 100.0, "centroid_mm": [0.0, 0.0, -5.0]}


@pytest.mark.parametrize("seed", range(5))
def test_rigid_motions_preserve_volume_and_label_areas(seed: int) -> None:
    """Metamorphic: a random rotation + translation keeps the volume and every label group's area."""
    rng = np.random.default_rng(seed)
    q, _ = np.linalg.qr(rng.normal(size=(3, 3)))
    q *= np.sign(np.linalg.det(q))  # a proper rotation
    m4 = np.eye(4)
    m4[:3, :3] = q
    m4[:3, 3] = rng.uniform(-50, 50, 3)
    m = box("box").boolean(cylinder("hole", 3, 20, 32), "cut", feature="c")
    moved = m.transform(m4)
    assert moved.volume_mm3() == pytest.approx(m.volume_mm3(), rel=1e-9)
    for name in m.names.names():
        assert area_of(moved, name) == pytest.approx(area_of(m, name), rel=1e-9)
    wall = moved.face_props(moved.names.ids("hole.wall")[0])
    assert wall.type == "cyl" and wall.radius_mm == pytest.approx(3.0, rel=1e-9)
    assert abs(float(np.dot(wall.axis, q[:, 2]))) == pytest.approx(1.0, abs=1e-9)
