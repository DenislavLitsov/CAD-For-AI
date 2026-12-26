"""Unit tests of kernel/bodies.py: which closed bodies of a mesh are material, and what is wrong with them. The volumes are
sums and differences of boxes, worked out by hand next to each case."""

from __future__ import annotations

import time

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.bodies import CONTACT_MM, each, judge, judge_arrays, judge_model, say
from cad_for_ai.kernel.mesh import Material, MeshModel
from cad_for_ai.kernel.names import NameTable

Box = tuple[tuple[float, ...], tuple[float, ...]]
TURNS = ((0.0, 0.0, 0.0), (13.0, 27.0, 41.0))


def _box(lo: tuple[float, ...], hi: tuple[float, ...]) -> manifold3d.Manifold:
    return manifold3d.Manifold.cube(tuple(float(b - a) for a, b in zip(lo, hi))).translate(tuple(map(float, lo)))


def _float32(points: np.ndarray) -> np.ndarray:
    return np.ascontiguousarray(np.asarray(points).astype(np.float32).astype(float))


def _joined(*bodies: tuple[manifold3d.Manifold, int], rng: np.random.Generator | None = None) -> manifold3d.Manifold:
    """Bodies in one mesh as they are, not united; -1: with its triangles the other way round. rng shuffles them."""
    verts, tris, n = [], [], 0
    for body, sense in bodies:
        mesh = body.to_mesh64()
        v, t = np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts).astype(np.uint64)
        verts.append(v)
        tris.append((t if sense > 0 else t[:, ::-1]) + np.uint64(n))
        n += len(v)
    t = np.vstack(tris)
    if rng is not None:
        t = np.array([np.roll(tri, k) for tri, k in zip(t[rng.permutation(len(t))], rng.integers(0, 3, len(t)))])
    return manifold3d.Manifold(manifold3d.Mesh64(np.ascontiguousarray(np.vstack(verts)), np.ascontiguousarray(t)))


def _each_a_face(m: manifold3d.Manifold) -> manifold3d.Manifold:
    """The mesh with a label of its own on each triangle, as a painted one has in a union: the kernel then merges none."""
    mesh = m.to_mesh64()
    tris = np.asarray(mesh.tri_verts)
    own = np.arange(1, len(tris) + 1, dtype=np.uint64)
    return manifold3d.Manifold(manifold3d.Mesh64(np.asarray(mesh.vert_properties), tris, face_id=own))


BLOCK = _box((0, 0, 0), (20, 20, 20))  # 8000
ROOM = _box((7, 7, 7), (13, 13, 13))  # 216, inside the block
HAIR = _box((6.997,) * 3, (13.003,) * 3)  # 6.006 ** 3, the room and 0.003 mm more all round
NUT = _box((9, 9, 9), (11, 11, 11))  # 8, inside the room
FAR = _box((40, 0, 0), (45, 5, 5))  # 125, apart
POST = _box((8, 8, 15), (12, 12, 40))  # 400, 80 of it in the block
ROD = _box((8, 8, 0), (12, 12, 20))  # 320, flush with the top and the bottom of the block
HALL = _box((2, 2, 2), (18, 18, 18))  # 4096, a room that leaves walls of 2 mm
U = _box((0, 0, 0), (40, 30, 20)) - _box((10, 10, -1), (30, 31, 21))  # 24000 - 8000 = 16000
BAR = _box((2, 20, 5), (38, 26, 15))  # 2160, all its corners in the legs of the U, 960 of it
CASES = {
    "one": ([(BLOCK, 1)], 8000, []),
    "one inside out": ([(BLOCK, -1)], 8000, ["inside_out"]),
    "apart": ([(BLOCK, 1), (FAR, 1)], 8125, []),
    "one of two inside out": ([(BLOCK, 1), (FAR, -1)], 8125, ["inside_out"]),
    "both inside out": ([(BLOCK, -1), (FAR, -1)], 8125, ["inside_out"] * 2),
    "touching": ([(BLOCK, 1), (_box((20, 3, 0), (30, 9, 9)), 1)], 8540, []),
    "cavity": ([(BLOCK, 1), (ROOM, -1)], 7784, []),
    "cavity through the block": ([(BLOCK, 1), (ROD, -1)], 7680, []),
    "loose body in a cavity": ([(BLOCK, 1), (ROOM, -1), (NUT, 1)], 7792, []),
    # two parts that touch all round: neither is there twice
    "insert that fills its cavity": ([(BLOCK, 1), (ROOM, -1), (ROOM, 1)], 8000, []),
    "hollow insert": ([(BLOCK, 1), (ROOM, -1), (ROOM, 1), (NUT, -1)], 7992, []),
    "hollow insert, all inside out": ([(BLOCK, -1), (ROOM, 1), (ROOM, -1), (NUT, 1)], 7992, ["inside_out"]),
    "insert twice": ([(BLOCK, 1), (ROOM, -1), (ROOM, 1), (ROOM, 1)], 8000, ["copy"]),
    # a skin of 0.003 mm of it lies in the material, which is a contact; its outer and its inner side are not thick bodies
    "insert a hair larger than its cavity": ([(BLOCK, 1), (ROOM, -1), (HAIR, 1)], 7784 + 6.006**3, []),
    "hollow insert a hair larger": ([(BLOCK, 1), (ROOM, -1), (HAIR, 1), (NUT, -1)], 7784 + 6.006**3 - 8, []),
    "insert a hair larger, inside out": ([(BLOCK, 1), (ROOM, -1), (HAIR, -1)], 8000 - 6.006**3, ["void"]),
    # both a hair larger than their holes: 6.006 ** 3 less 2 ** 3 and 2.004 ** 3
    "sleeve with a core": (
        [(BLOCK, 1), (ROOM, -1), (HAIR, 1), (NUT, -1), (_box((8.998,) * 3, (11.002,) * 3), 1)],
        7784 + 6.006**3 - 8 + 2.004**3,
        [],
    ),
    # the wall of 0.005 mm and the core reach 0.002 mm into each other: the core fills the room, and not the wall
    "skin with a core": (
        [(BLOCK, 1), (_box((0.005,) * 3, (19.995,) * 3), -1), (_box((0.003,) * 3, (19.997,) * 3), 1)],
        8000 - 19.99**3 + 19.994**3,
        [],
    ),
    "insert 0.05 mm larger than its cavity": (
        [(BLOCK, 1), (ROOM, -1), (_box((6.95,) * 3, (13.05,) * 3), 1)],
        8000,
        ["buried"],
    ),
    "insert a hair larger that sticks out at the top": (
        [(BLOCK, 1), (ROOM, -1), (HAIR + _box((8, 8, 12), (12, 12, 25)), 1)],
        8000 + 16 * 5,
        ["overlap"],
    ),
    "loose body and its inside out copy": ([(BLOCK, 1), (HALL, -1), (NUT, 1), (NUT, -1)], 8000 - 4096 + 8, ["copy"]),
    "skin of 0.005 mm": ([(BLOCK, 1), (_box((0.005,) * 3, (19.995,) * 3), -1)], 8000 - 19.99**3, []),
    "hollow part inside out": ([(BLOCK, -1), (ROOM, 1)], 7784, ["inside_out"]),
    "all of three inside out": ([(BLOCK, -1), (ROOM, 1), (NUT, -1)], 7792, ["inside_out"]),
    "outer skin inside out": ([(BLOCK, -1), (ROOM, -1)], 7784, ["inside_out"]),
    "cavity drawn outwards": ([(BLOCK, 1), (ROOM, 1)], 8000, ["buried"]),
    "flush in the block": ([(BLOCK, 1), (ROD, 1)], 8000, ["buried"]),
    "hollow body in the block": ([(BLOCK, 1), (ROOM, 1), (NUT, -1)], 8000, ["buried"]),
    "cavity in a cavity": ([(BLOCK, 1), (ROOM, -1), (NUT, -1)], 7784, ["void"]),
    "twice": ([(BLOCK, 1), (BLOCK, 1)], 8000, ["copy"]),
    "three times": ([(BLOCK, 1), (BLOCK, 1), (BLOCK, 1)], 8000, ["copy"] * 2),
    "both senses": ([(BLOCK, 1), (BLOCK, -1)], 8000, ["copy"]),
    "hollow part twice": ([(BLOCK, 1), (ROOM, -1), (BLOCK, 1), (ROOM, -1)], 7784, ["copy"] * 2),
    "post": ([(BLOCK, 1), (POST, 1)], 8320, ["overlap"]),
    "post inside out": ([(BLOCK, 1), (POST, -1)], 8320, ["inside_out", "overlap"]),
    "bar between two legs": ([(U, 1), (BAR, 1)], 17200, ["overlap"]),
    "bar between two legs inside out": ([(U, 1), (BAR, -1)], 17200, ["inside_out", "overlap"]),
    # a rod 30 x 4 x 4 through the block and its room: 4 x 4 x 10 stick out, 4 x 4 x 6 cross the room
    "rod through a hollow block": (
        [(BLOCK, 1), (ROOM, -1), (_box((-5, 8, 8), (25, 12, 12)), 1)],
        7784 + 16 * (10 + 6),
        ["overlap"],
    ),
    "cavities that overlap": (
        [(BLOCK, 1), (ROOM, -1), (_box((10, 10, 10), (16, 16, 16)), -1)],
        8000 - (216 + 216 - 27),
        ["cavities"],
    ),
    # a room that lies in two bodies is empty only where the other body has one as well: 21 x 20 x 20 less 15 x 16 x 16
    "hollow block twice, 1 mm apart": (
        [(BLOCK, 1), (HALL, -1), (BLOCK.translate((1, 0, 0)), 1), (HALL.translate((1, 0, 0)), -1)],
        8400 - 15 * 256,
        ["overlap"],
    ),
    # a square tube, 6 x 6 with a bore of 4 x 4, that ends in both walls of a hollow block: 16 mm of it cross the hall
    "tube across a hollow block": (
        [(BLOCK, 1), (HALL, -1), (_box((1, 7, 7), (19, 13, 13)), 1), (_box((1.5, 8, 8), (18.5, 12, 12)), -1)],
        8000 - 4096 + 16 * (36 - 16),
        ["overlap"],
    ),
    "block over the room of a hollow one": (
        [(BLOCK, 1), (ROOM, -1), (_box((5, 5, 5), (30, 15, 15)), 1)],
        8000 + 1000,
        ["overlap"],
    ),
    "rib from wall to wall": (
        [(BLOCK, 1), (HALL, -1), (_box((1, 9, 9), (19, 11, 11)), 1)],
        8000 - 4096 + 64,
        ["overlap"],
    ),
    # a loose body in the common part of two rooms is as loose as in one of them, and the nut in it lies in its material
    "loose body in two cavities, and one in it": (
        [(BLOCK, 1), (ROOM, -1), (_box((6, 6, 8), (14, 14, 14)), -1), (_box((8, 8, 8), (12, 12, 12)), 1), (NUT, 1)],
        8000 - (216 + 384 - 180) + 64,
        ["buried", "cavities"],
    ),
    "body in two that overlap": (
        [(BLOCK, 1), (POST, 1), (_box((9, 9, 16), (11, 11, 19)), 1)],
        8320,
        ["buried", "overlap"],
    ),
    # a cavity that reaches a hair through the top of its block is a pocket
    "cavity through the top by a hair": (
        [(BLOCK, 1), (_box((5, 5, 10), (15, 15, 20.004)), -1)],
        7000,
        ["open"],
    ),
}


@pytest.mark.parametrize("turn", TURNS, ids=["straight", "turned"])
@pytest.mark.parametrize("case", CASES)
def test_each_way_bodies_can_lie(case: str, turn: tuple[float, ...]) -> None:
    """The volume of the material, the faults, and a result with nothing wrong any more, for the bodies in two places, with
    the triangles in the order they were made and in three random ones. A mesh without a fault stays the same object."""
    bodies, volume, faults = CASES[case]
    placed = [(body.rotate(turn).translate((100.0 * sum(turn), -7.0, 3.0)), sense) for body, sense in bodies]
    for seed in (None, 1, 2, 3):
        mesh = _joined(*placed, rng=None if seed is None else np.random.default_rng(seed))
        found = judge(mesh)
        assert found.volume_mm3 == pytest.approx(volume, rel=1e-9)
        assert sorted(f.kind for f in found.faults) == sorted(faults)
        assert (found.solid is mesh) is (not faults) and found.changed is bool(faults)
        assert not judge(found.solid).faults


def test_the_place_and_the_words() -> None:
    """The far box, 125 mm3 around (42.5, 2.5, 2.5), is inside out: the plain sum is 7875. The post and the block share the
    80 mm3 around (10, 10, 17.5)."""
    found = judge(_joined((BLOCK, 1), (FAR, -1)))
    (fault,) = found.faults
    assert fault.volumes_mm3 == pytest.approx((125.0,)) and fault.at_mm == pytest.approx((42.5, 2.5, 2.5))
    assert found.sum_mm3 == pytest.approx(7875.0)
    assert say(found) == (
        "1 body is inside out, turned round: 125 mm3 at (42.5, 2.5, 2.5); "
        "volume 8125 mm3, the plain sum is 7875 mm3 (+3.17 %)"
    )
    found = judge(_joined((POST, 1), (BLOCK, 1)))
    (fault,) = found.faults
    assert sorted(fault.volumes_mm3) == pytest.approx([400.0, 8000.0]) and fault.at_mm == pytest.approx((10, 10, 17.5))
    assert fault.common_mm3 == pytest.approx(80.0)
    assert "2 bodies overlap, united" in say(found) and "2 bodies overlap:" in say(found, solid=False)


@pytest.mark.parametrize("turn", TURNS, ids=["straight", "turned"])
def test_each_body_comes_with_its_own_cavities(turn: tuple[float, ...]) -> None:
    """A block whose room reaches 0.005 mm through the top, a hollow block that faces inwards, a nut in its room: three bodies
    as they are, 8000 - 1000.5, -8000 + 216 and 8 mm3, and three pieces of material. A cavity is no body."""
    beside = [(BLOCK.translate((40, 0, 0)), -1), (ROOM.translate((40, 0, 0)), 1), (NUT.translate((40, 0, 0)), -1)]
    parts = [(BLOCK, 1), (_box((5, 5, 10), (15, 15, 20.005)), -1), *beside]
    mesh = _joined(*((body.rotate(turn), sense) for body, sense in parts))
    found = judge(mesh)
    assert sorted(body.volume() for body in each(mesh, found)) == pytest.approx([-7784.0, -8.0, 6999.5])
    assert found.pieces == 3 and found.cavities == 1 and found.volume_mm3 == pytest.approx(7000 + 7784 + 8)
    assert [body.volume() for body in each(BLOCK, judge(BLOCK))] == pytest.approx([8000.0])


def _round(form: str, steps: int, part: int = 0) -> manifold3d.Manifold:
    """A ball of radius 6 or a barrel of height 10 around (10, 10, 10), in so many steps from its middle to its pole and in 24
    round it; 1: its upper half, -1: its lower half. The corners in the middle are the same for every number of steps."""
    way = np.linspace(0, np.pi / 2, steps + 1)
    if form == "ball":
        up = [*zip(6 * np.cos(way[:-1]), 6 * np.sin(way[:-1])), (0.0, 6.0)]
    else:
        up = [*zip(4 + np.cos(2 * way), 10 * way / np.pi), (0.0, 5.0)]
    down = [(r, -z) for r, z in reversed(up)]
    section = {0: down + up[1:], 1: [(0.0, 0.0), *up], -1: [*down, (0.0, 0.0)]}[part]
    return manifold3d.CrossSection([np.array(section)]).revolve(24).translate((10.0, 10.0, 10.0))


@pytest.mark.parametrize("steps", [(40, 50), (50, 40)], ids=["finer than the room", "coarser"])
@pytest.mark.parametrize("cut", ["upper and lower half", "left and right half", "quarters"])
@pytest.mark.parametrize("form", ["ball", "barrel"])
def test_pieces_that_fill_a_round_room(form: str, cut: str, steps: tuple[int, int]) -> None:
    """The pieces reach into the walls of the room and stay clear of them by some thousandths of a millimetre in turns, and
    they have the corners on the cut in common with the room: what they share with it hangs together there. Still each piece
    is a body. Beside the whole form, or in the material of the block, each adds nothing, and each is named."""
    room, pieces = _round(form, steps[0]), [_round(form, steps[1])]
    if cut != "left and right half":
        pieces = [_round(form, steps[1], part) for part in (1, -1)]
    if cut != "upper and lower half":
        pieces = [side for piece in pieces for side in piece.split_by_plane((1.0, 0.0, 0.0), 10.0)]
    volume = sum(piece.volume() for piece in pieces)
    assert volume == pytest.approx(room.volume(), rel=1e-3)
    for seed in range(3):
        rng = np.random.default_rng(seed)
        found = judge(_joined((BLOCK, 1), (room, -1), *((piece, 1) for piece in pieces), rng=rng))
        assert not found.faults and found.pieces == 1 + len(pieces) and found.cavities == 1
        assert found.volume_mm3 == pytest.approx(8000 - room.volume() + volume, rel=1e-9)
        for whole in (room, BLOCK):
            found = judge(_joined((whole, 1), *((piece, 1) for piece in pieces), rng=rng))
            assert sum(len(f.volumes_mm3) for f in found.faults) == len(pieces)
            assert {f.kind for f in found.faults} == {"buried"}
            assert found.volume_mm3 == pytest.approx(whole.volume(), rel=1e-9) and found.pieces == 1


@pytest.mark.parametrize("gap", [0.0, 1e-6, -1e-6, 5e-4, -5e-4])
def test_a_contact_is_no_overlap(gap: float) -> None:
    """Faces that meet, miss each other or reach into each other by rounding (0.0005 mm) leave two bodies: a tilted plate with
    a block on it, a pin in a hole of the same radius whose 48 facets are turned by half a facet (they cross by up to
    3 (1 - cos(pi / 48)) = 0.006 mm). Sunk in by 0.05 mm they overlap."""
    plate = _box((0, 0, 0), (30, 30, 4))
    block = _box((5, 5, 4 + gap), (15, 15, 9))
    hole = manifold3d.Manifold.cylinder(8.0, 3.0, 3.0, 48).translate((22.0, 22.0, -2.0))
    pin = manifold3d.Manifold.cylinder(4.0, 3.0, 3.0, 48).rotate((0.0, 0.0, 3.75)).translate((22.0, 22.0, 0.0))
    parts = [(p.rotate((21.0, 33.0, 5.0)), 1) for p in (plate - hole, block, pin)]
    found = judge(_joined(*parts))
    assert not found.faults and len(found.solid.decompose()) == 3
    sunk = judge(_joined((plate, 1), (block.translate((0.0, 0.0, -0.05)), 1)))
    assert [f.kind for f in sunk.faults] == ["overlap"]


def test_a_flat_body_is_left_alone() -> None:
    """A tetrahedron squeezed flat encloses nothing, so nobody can say which way it faces: it stays, and the words say so. A
    mesh of nothing else is empty."""
    tet = manifold3d.Manifold.tetrahedron()
    flat = tet.warp_batch(lambda p: np.ascontiguousarray(np.asarray(p) * [1.0, 1.0, 0.0] + [50.0, 0.0, 0.0]))
    found = judge(_joined((BLOCK, 1), (flat, 1)))
    assert [f.kind for f in found.faults] == ["flat"] and found.solid.num_tri() == 16 and not found.changed
    assert "1 body encloses nothing, left alone: 0 mm3 at (50" in say(found) and found.pieces == 1
    assert judge(flat).empty and not found.empty


def test_a_room_that_is_tied_to_the_body_beside_it() -> None:
    """A block with two rooms of 64 mm3 that have an edge in common, each filled by a cube. Where a file is joined by the
    positions of its corners, one room and the cube in the other one can hang together at that edge: a shell that encloses
    nothing, but is no flat one. What it is nobody can tell, so all that is near it stays, 8000 mm3, and the words say so.
    The far box is judged as ever."""
    one, other = _box((4, 4, 4), (8, 8, 8)), _box((8, 8, 4), (12, 12, 8))
    (v, t), (w, u) = (
        (np.asarray(m.vert_properties)[:, :3], np.asarray(m.tri_verts).astype(np.int64))
        for m in (one.to_mesh64(), other.to_mesh64())
    )
    corners, index = np.unique(np.vstack([v, w]), axis=0, return_inverse=True)
    tris = index.reshape(-1)[np.vstack([t[:, ::-1], u + len(v)])].astype(np.uint64)
    # which triangles the kernel ties at the common edge depends on their order
    orders = (np.random.default_rng(k).permutation(24) for k in range(99))
    ties = (manifold3d.Manifold(manifold3d.Mesh64(corners, np.ascontiguousarray(tris[order]))) for order in orders)
    tied = next(m for m in ties if len(m.decompose()) == 1)
    assert tied.volume() == pytest.approx(0, abs=1e-9)
    mesh = _joined((BLOCK, 1), (tied, 1), (one, 1), (other, -1), (FAR, -1))
    found = judge(mesh)
    assert found.volume_mm3 == pytest.approx(8125) and {f.kind for f in found.faults} == {"unsure", "inside_out"}
    assert "4 bodies could not be judged, left alone: " in say(found) and "encloses nothing" not in say(found)
    assert judge(_joined((BLOCK, 1), (one, -1), (other, -1), (one, 1), (other, 1))).faults == ()


def test_a_sheet_with_two_sides_is_no_body() -> None:
    """Triangles that lie on each other close, but enclose nothing: an error that the readers understand."""
    square = np.array([(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0)], float)
    with pytest.raises(CadError) as told:
        judge_arrays(square, np.array([(0, 1, 2), (0, 2, 3), (0, 2, 1), (0, 3, 2)]))
    assert told.value.code == "E_MODEL_INVALID"


def test_a_boolean_that_fails_is_no_judgement(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the kernel cannot unite two bodies that overlap, or gives a solid that cannot be right, both stay as they are and
    the words say that they could not be judged."""
    from cad_for_ai.kernel import bodies

    mesh = _joined((BLOCK, 1), (POST, 1), (FAR, 1))
    for union in (lambda solids: solids[0], lambda solids: manifold3d.Manifold()):
        monkeypatch.setattr(bodies, "_union", union)
        found = judge(mesh)
        assert [f.kind for f in found.faults] == ["unsure"] and found.solid is mesh
        assert "2 bodies could not be judged, left alone: 8000 + 400 mm3 at (10, 10, 17.5)" in say(found)


def test_labels_and_properties_go_with_their_faces() -> None:
    """A post (label 2, colour 0.75) in a block (label 1, colour 0.25), both with a property per vertex: the union keeps
    each on its own faces. The post shows its top, 16 mm2, and four sides of 20 x 4 mm; the block 2400 mm2 less 16."""

    def body(solid: manifold3d.Manifold, label: int, value: float) -> tuple[np.ndarray, ...]:
        mesh = solid.to_mesh64()
        verts = np.asarray(mesh.vert_properties)[:, :3]
        tris = np.asarray(mesh.tri_verts).astype(np.int64)
        return np.column_stack([verts, np.full(len(verts), value)]), tris, np.full(len(tris), label)

    (va, ta, la), (vb, tb, lb) = body(BLOCK, 1, 0.25), body(POST, 2, 0.75)
    mesh = manifold3d.Mesh64(
        np.ascontiguousarray(np.vstack([va, vb])),
        np.ascontiguousarray(np.vstack([ta, tb[:, ::-1] + len(va)]).astype(np.uint64)),  # the post is inside out
        face_id=np.concatenate([la, lb]).astype(np.uint64),
    )
    out = judge(manifold3d.Manifold(mesh)).solid.to_mesh64()
    verts, tris, labels = (np.asarray(x) for x in (out.vert_properties, out.tri_verts, out.face_id))
    corners = verts[tris.astype(np.int64)]
    area = np.linalg.norm(
        np.cross(corners[:, 1, :3] - corners[:, 0, :3], corners[:, 2, :3] - corners[:, 0, :3]), axis=1
    )
    for label, value, wanted in ((1, 0.25, 2400 - 16), (2, 0.75, 16 + 4 * 80)):
        assert area[labels == label].sum() / 2 == pytest.approx(wanted)
        assert np.ptp(corners[labels == label][:, :, 3]) < 1e-12 and corners[labels == label][0, 0, 3] == value


def test_many_bodies_take_no_time() -> None:
    """2000 crumbs, half of them inside a ball, are compared with it in one step and not one by one: seconds at most."""
    ball = manifold3d.Manifold.sphere(50.0, 256)
    crumb = manifold3d.Manifold.tetrahedron().scale((0.2, 0.2, 0.2))
    rng = np.random.default_rng(7)
    way = rng.normal(size=(2000, 3))
    way /= np.linalg.norm(way, axis=1)[:, None]
    at = way * np.where(np.arange(2000) < 1000, rng.uniform(10, 48, 2000), rng.uniform(52, 90, 2000))[:, None]
    grid = np.unique(np.round(at), axis=0)  # on a grid of 1 mm they keep clear of each other
    inside = int((np.linalg.norm(grid, axis=1) < 50).sum())
    mesh = _joined((ball, 1), *((crumb.translate(tuple(p)), 1) for p in grid))
    start = time.perf_counter()
    found = judge(mesh)
    assert time.perf_counter() - start < 20
    assert [f.kind for f in found.faults] == ["buried"] * inside
    assert len(found.solid.decompose()) == 1 + len(grid) - inside


def _cells(boxes: list[tuple[tuple[int, ...], tuple[int, ...], int]]) -> float:
    """The volume where the winding number of whole-number boxes is positive, counted cell by cell."""
    around = np.zeros((20, 20, 20), dtype=int)
    for lo, hi, sense in boxes:
        around[tuple(slice(a, b) for a, b in zip(lo, hi))] += sense
    return float((around > 0).sum())


@pytest.mark.parametrize("seed", range(4))
def test_random_hollow_boxes(seed: int) -> None:
    """Two or three boxes that overlap, most of them hollow, some with a rib or a loose body in the room: the material is
    where the winding number is positive, straight and turned, and what comes out has no fault any more."""
    rng = np.random.default_rng(seed)
    turn = (17.0, 31.0, 5.0)
    for k in range(60):
        boxes = []
        for _ in range(int(rng.integers(2, 4))):
            lo, size = rng.integers(0, 7, 3), rng.integers(6, 10, 3)
            boxes.append((tuple(lo), tuple(lo + size), 1))
            if rng.random() < 0.7:
                a, b = rng.integers(1, 3, 3), rng.integers(1, 3, 3)
                boxes.append((tuple(lo + a), tuple(lo + size - b), -1))
            if rng.random() < 0.3:
                boxes.append((tuple(lo + size // 2 - 1), tuple(lo + size // 2 + 1), 1))
        boxes = list(dict.fromkeys(boxes))
        held = [
            any(o[2] > 0 and all(np.less_equal(o[0], b[0])) and all(np.less_equal(b[1], o[1])) for o in boxes)
            for b in boxes
        ]
        if not all(ok or b[2] > 0 for ok, b in zip(held, boxes)):
            continue  # a room that sticks out of its box is another matter
        parts = [(_box(lo, hi).rotate(turn if k % 2 else (0, 0, 0)), sense) for lo, hi, sense in boxes]
        found = judge(_joined(*parts, rng=rng))
        assert found.volume_mm3 == pytest.approx(_cells(boxes), rel=1e-6), boxes
        assert not judge(found.solid).faults, boxes
        assert found.pieces == len(found.solid.decompose())


FLUSH = [  # boxes that cross, with rooms that end in a face of another box
    [((5, 5, 1), (11, 12, 7), 1), ((0, 2, 7), (13, 13, 13), 1), ((1, 3, 9), (12, 11, 11), -1), ((7, 7, 4), (13, 20, 10), 1), ((8, 9, 4), (11, 18, 8), -1)],
    [((1, 1, 7), (10, 10, 13), 1), ((4, 2, 10), (10, 9, 13), -1), ((1, 0, 6), (10, 6, 17), 1), ((4, 2, 7), (7, 5, 15), -1), ((2, 6, 4), (14, 18, 13), 1)],
    [((4, 2, 2), (16, 12, 8), 1), ((5, 4, 3), (14, 9, 6), 1), ((5, 4, 5), (13, 9, 7), -1), ((4, 4, 6), (15, 13, 17), 1), ((5, 6, 7), (13, 12, 17), -1)],
]  # fmt: skip


@pytest.mark.parametrize("boxes", FLUSH, ids=["one", "two", "three"])
def test_faces_that_lie_on_each_other_leave_no_crumbs(boxes: list) -> None:
    """Where faces of what is cut and what cuts lie in one plane and each triangle is a face of its own, as on a painted mesh,
    the kernel leaves closed crumbs without a volume. They are no bodies, and the solid has none."""
    for seed in range(12):
        parts = [(_box(lo, hi), sense) for lo, hi, sense in boxes]
        found = judge(_each_a_face(_joined(*parts, rng=np.random.default_rng(seed))))
        assert found.volume_mm3 == pytest.approx(_cells(boxes))
        again = judge(found.solid)
        assert not again.faults and again.pieces == found.pieces == len(found.solid.decompose())


def test_rooms_that_other_bodies_fill_leave_nothing() -> None:
    """Four boxes, of which two have a room, and each room lies in the material of the others: 1637 mm3 without a cavity. In
    float32 numbers the faces lie only nearly in one plane, and what is left of the rooms may be less than nothing by a
    millionth of a mm3 (in 6 of these 60 turns). That is no reason to give up."""
    boxes = [((1, 2, 6), (10, 10, 16), 1), ((2, 2, 8), (8, 7, 13), -1), ((2, 2, 6), (15, 11, 19), 1)]
    boxes += [((3, 3, 6), (13, 8, 18), 1), ((5, 4, 7), (12, 6, 17), -1), ((5, 2, 5), (11, 8, 14), 1)]
    assert _cells(boxes) == 1637
    rng = np.random.default_rng(2)
    for _ in range(60):
        turn, at = tuple(rng.uniform(0, 360, 3)), tuple(rng.uniform(-50, 50, 3))
        parts = [(_box(lo, hi).rotate(turn).translate(at).warp_batch(_float32), sense) for lo, hi, sense in boxes]
        found = judge(_each_a_face(_joined(*parts)))
        assert found.volume_mm3 == pytest.approx(1637, rel=1e-5) and found.pieces == 1 and found.cavities == 0
        assert "unsure" not in {f.kind for f in found.faults}


FAR_OFF = [(0.0, 0.0, 0.0), (1e7, 0.0, 0.0), (5e8, 5.4e9, 0.0)]  # the last one: map coordinates in mm


@pytest.mark.parametrize("at", FAR_OFF, ids=["here", "10 km", "map"])
def test_bodies_far_from_the_origin(at: tuple[float, ...]) -> None:
    """A wall of 4000 x 240 x 2500 mm is a wall wherever it stands, and two that overlap by 40 mm, or one that is inside out,
    are found there as well. The numbers are doubles: they are exact to a thousandth of a millimetre on the whole earth."""
    wall = _box((0, 0, 0), (4000, 240, 2500)).translate(at)
    alone = judge(_joined((wall, 1)))
    assert not alone.faults and not alone.empty and alone.volume_mm3 == pytest.approx(2.4e9, rel=1e-6)
    across = _box((0, 200, 0), (300, 2200, 2500)).translate(at)
    beside = _box((0, 3000, 0), (4000, 3240, 2500)).translate(at)
    touching = _box((0, 240, 0), (300, 2240, 2500)).translate(at)
    assert not judge(_joined((wall, 1), (touching, 1), (beside, 1))).faults
    found = judge(_joined((wall, 1), (across, 1)))
    assert [f.kind for f in found.faults] == ["overlap"]
    assert found.volume_mm3 == pytest.approx(2.4e9 + 300 * 1960 * 2500, rel=1e-6)
    found = judge(_joined((wall, 1), (beside, -1)))
    assert [f.kind for f in found.faults] == ["inside_out"] and found.volume_mm3 == pytest.approx(4.8e9, rel=1e-6)


@pytest.mark.parametrize("km", [0, 1, 10, 20, 100])
def test_sheets_that_overlap_far_away(km: int) -> None:
    """Two sheets of 100 x 60 x 6 mm, one 4 mm above the other, at whole millimetres along x. Such numbers could be float32,
    whose last digit is worth 2 mm at 20 km, but 2 mm in z are 2 mm: 60000 mm3, and with a room of 2 mm in each 48000."""
    at = (km * 1e6, 0.0, 0.0)
    low, high = _box((0, 0, 0), (100, 60, 6)).translate(at), _box((0, 0, 4), (100, 60, 10)).translate(at)
    found = judge(_joined((low, 1), (high, 1)))
    assert [f.kind for f in found.faults] == ["overlap"] and found.volume_mm3 == pytest.approx(60000)
    rooms = [_box((20, 10, z), (70, 50, z + 2)).translate(at) for z in (1, 7)]
    found = judge(_joined((low, 1), (high, 1), *((room, -1) for room in rooms)))
    assert [f.kind for f in found.faults] == ["overlap"] and found.volume_mm3 == pytest.approx(60000 - 8000)


THIN = {
    "foil of 0.016 x 300 mm x 30 m": ((30000, 300, 0.016), (0, 0, 0)),
    "film of 0.001 mm": ((1500, 1000, 0.001), (0, 0, 0)),
    "wire of 0.1 mm x 60 m": ((60000, 0.1, 0.1), (0, 0, 0)),
    "cube of 0.001 mm": ((0.001, 0.001, 0.001), (0, 0, 0)),
    "sheet of 6 mm, 10 km away": ((100, 60, 6), (1e7, 0, 0)),
    "sheet of 1 mm across the way there": ((1, 60, 50), (1e7, 0, 0)),
}


@pytest.mark.parametrize("digits", ["double", "float32"])
@pytest.mark.parametrize("case", THIN)
def test_long_thin_and_far_bodies_are_bodies(case: str, digits: str) -> None:
    """Whatever has a volume that is more than the rounding of its corners is a solid, alone and beside another body."""
    size, at = THIN[case]
    body = _box((0, 0, 0), size).translate(at)
    if digits == "float32":
        body = body.warp_batch(_float32)
    other = _box((0, 0, 0), size).translate(tuple(a + 3.0 * max(size) for a in at))
    for mesh in (_joined((body, 1)), _joined((body, 1), (other, 1))):
        found = judge(mesh)
        assert not found.faults and not found.empty and found.pieces == mesh.num_tri() // 12
    assert judge(_joined((body, -1))).faults[0].kind == "inside_out"


@pytest.mark.parametrize("unit", [1.0, 25.4, 1000.0], ids=["mm", "inch", "metre"])
def test_a_sheet_of_rounded_corners_is_none(unit: float) -> None:
    """Two skins over the same corners, cut along different diagonals and rounded to float32 in the unit of the file, enclose
    up to some mm3 that nobody has drawn: flat, whatever their sign, alone and beside a block. In numbers that are more than
    float32 the same shape is a body, if a thin one."""
    volumes = []
    for seed in range(8):
        turn = np.linalg.qr(np.random.default_rng(seed).normal(size=(3, 3)))[0]
        corners = np.array([(0, 0, 0), (800, 0, 0), (800, 600, 0), (0, 600, 0)], float) @ turn + 1000.0
        verts = _float32(corners / unit) * unit
        skins = np.array([(0, 1, 2), (0, 2, 3), (0, 3, 1), (1, 3, 2)], dtype=np.uint64)
        sheet = manifold3d.Manifold(manifold3d.Mesh64(verts, np.ascontiguousarray(skins[:, :: 1 - 2 * (seed % 2)])))
        volumes.append(abs(sheet.volume()))
        assert sheet.num_tri() == 4 and judge(sheet).empty
        block = manifold3d.Manifold(
            manifold3d.Mesh64(
                _float32(np.asarray(BLOCK.to_mesh64().vert_properties) / unit) * unit,
                np.asarray(BLOCK.to_mesh64().tri_verts),
            )
        )
        found = judge(_joined((sheet, 1), (block, 1)))
        assert [f.kind for f in found.faults] == ["flat"] and found.pieces == 1
    assert max(volumes) > 1.0
    k = int(np.argmax(volumes))
    turn = np.linalg.qr(np.random.default_rng(k).normal(size=(3, 3)))[0]
    corners = np.array([(0, 0, 0), (800, 0, 0), (800, 600, 0), (0, 600, 0)], float) @ turn + 1000.0
    finer = _float32(corners / unit) * unit + np.random.default_rng(1).normal(size=(4, 3)) * 1e-9
    assert not judge(manifold3d.Manifold(manifold3d.Mesh64(np.ascontiguousarray(finer), skins))).empty


@pytest.mark.parametrize(
    ("size", "deep", "faults"),
    [(20.0, 0.008, []), (20.0, 0.013, ["overlap"]), (1.0, 0.004, []), (1.0, 0.006, ["overlap"])],
)
def test_how_deep_a_contact_may_be(size: float, deep: float, faults: list[str]) -> None:
    """Bodies that reach 0.008 mm into each other touch, 0.013 mm is an overlap; for bodies of 1 mm 0.006 mm is one, too."""
    assert CONTACT_MM == 0.01
    one = _box((0, 0, 0), (size,) * 3)
    other = one.translate((size - deep, size / 4, 0.0))
    for turn in TURNS:
        found = judge(_joined((one.rotate(turn), 1), (other.rotate(turn), 1)))
        assert [f.kind for f in found.faults] == faults
        assert found.volume_mm3 == pytest.approx(2 * size**3 - (deep * size * 0.75 * size if faults else 0.0), rel=1e-9)


@pytest.mark.parametrize(("high", "faults"), [(0.009, []), (0.018, []), (0.03, ["overlap"])])
def test_a_spot_of_a_contact_may_be_twice_as_thick(high: float, faults: list[str]) -> None:
    """Curved faces that touch are both off by the tolerance of their tessellation, so here and there they reach twice as far
    into each other: a spot of 1 mm2 on a face of 400 mm2. The whole face may not, whatever the spot is like."""
    spot = _box((20 - high, 5, 5), (21, 6, 6))
    beside = _box((20, 0, 0), (40, 20, 20))
    found = judge(_joined((BLOCK, 1), (beside + spot, 1)))
    assert [f.kind for f in found.faults] == faults
    sunk = judge(_joined((BLOCK, 1), (beside.translate((-min(high, 0.018), 0.0, 0.0)), 1)))
    assert [f.kind for f in sunk.faults] == ([] if high < 0.01 else ["overlap"])


# --- colours -----------------------------------------------------------------------------------------------------------

LETTER = _box((10, 4, 2), (18, 6, 3)) + _box((10, 4, 2), (12, 16, 3))  # an L, 36 mm2 and 1 mm deep
PLATE = _box((0, 0, 0), (60, 20, 3))  # 3600 mm3, the letter is flush with its top


def _painted(*bodies: tuple[manifold3d.Manifold, int], how: str) -> MeshModel:
    """Bodies as they are in one mesh, each with the material (or the colour at its corners) of this number."""
    verts, tris, labels, n = [], [], [], 0
    for body, number in bodies:
        mesh = body.to_mesh64()
        at = np.asarray(mesh.vert_properties)[:, :3]
        shade = np.tile([number / 4, 0.0, 1.0, 1.0], (len(at), 1))
        verts.append(np.column_stack([at, shade]) if how == "colours" else at)
        tris.append(np.asarray(mesh.tri_verts).astype(np.int64) + n)
        labels.append(np.full(len(tris[-1]), number + 1 if how == "materials" else 1))
        n += len(at)
    mesh = manifold3d.Mesh64(
        np.ascontiguousarray(np.vstack(verts)),
        np.ascontiguousarray(np.vstack(tris).astype(np.uint64)),
        face_id=np.concatenate(labels).astype(np.uint64),
    )
    table = NameTable()
    for number in sorted({number for _, number in bodies}):
        table.add(f"part.f{number + 1}", [number + 1], material=number)
    names = table if how == "materials" else NameTable({1: "part.f1"})
    return MeshModel(
        manifold=manifold3d.Manifold(mesh),
        names=names,
        props=("r", "g", "b", "a") if how == "colours" else (),
        materials=tuple(Material(f"paint{k}") for k in range(3)) if how == "materials" else (),
    )


@pytest.mark.parametrize("turn", TURNS, ids=["straight", "turned"])
@pytest.mark.parametrize("how", ["materials", "colours"])
def test_an_inlay_of_another_colour_stays(how: str, turn: tuple[float, ...]) -> None:
    """A letter in a plate, flush with its top, with a dot of the colour of the plate in it: the volume of the plate, in three
    bodies that touch, each with all of its faces: the letter has 2 x 36 + 40 mm2 and in it the four sides and the bottom of
    the dot. In one colour nothing of them is left."""
    dot = _box((10.5, 8, 2.5), (11.5, 9, 3))
    bodies = [(body.rotate(turn), number) for body, number in ((PLATE, 0), (LETTER, 1), (dot, 0))]
    found = judge_model(_painted(*bodies, how=how))
    assert [f.kind for f in found.faults] == ["inlay", "inlay"] and found.pieces == 3
    assert found.volume_mm3 == pytest.approx(3600) and not judge(found.solid).faults
    volumes = sorted(body.volume() for body in found.solid.decompose())
    assert volumes == pytest.approx([0.5, 36 - 0.5, 3600 - 36])
    area = sorted(body.surface_area() for body in found.solid.decompose())
    assert area == pytest.approx([2 * 1 + 4 * 0.5, 2 * 36 + 40 + 4 * 0.5, 2 * 1200 + 3 * 160 + 40])
    for body in found.solid.decompose():  # one colour on all of each
        mesh = body.to_mesh64()
        seen = np.asarray(mesh.face_id) if how == "materials" else np.asarray(mesh.vert_properties)[:, 3]
        assert np.ptp(seen.astype(float)) < 1e-9
        assert float(seen[0]) == pytest.approx(
            (1 if how == "materials" else 0.25) * (abs(body.volume() - 35.5) < 1) + (how == "materials")
        )
    same = judge_model(_painted(*((body, 0) for body, _ in bodies), how=how))
    assert [f.kind for f in same.faults] == ["buried", "buried"] and same.pieces == 1 and same.solid.num_tri() == 12


def test_an_inlay_in_rounded_numbers_leaves_no_skin() -> None:
    """Turned and rounded to float32 the top of the letter lies a millionth of a millimetre above or below that of the plate:
    the pocket is open all the same, and the plate has no skin over it."""
    for k in range(6):
        turn = tuple(np.random.default_rng(k).uniform(0, 360, 3))
        plate, letter = (body.rotate(turn).translate((3, -2, 7)).warp_batch(_float32) for body in (PLATE, LETTER))
        found = judge_model(_painted((plate, 0), (letter, 1), how="materials"))
        assert [f.kind for f in found.faults] == ["inlay"]
        assert sum(b.surface_area() for b in found.solid.decompose()) == pytest.approx(
            2880 + 40 + 2 * 36 + 40, rel=1e-4
        )
