"""Exact clipping, including coincident planes, internal shells, repeated names and small overlaps."""

import math
import random
from collections import Counter
from fractions import Fraction
from itertools import permutations, product
from types import SimpleNamespace

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.ops.mesh import rebuild as _rebuild  # noqa: F401
from cad_for_ai.testing import call, envelope, fixture_model


def box(feature, low, high):
    """A block between two corners."""
    size = [b - a for a, b in zip(low, high)]
    made = call("mesh.primitive", shape="box", size_mm=size, center=False, feature=feature).models["out"]
    return made.translate(low)


def loose(feature, *solids):
    """Solids of the kernel as bodies of one part. They may touch."""
    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.kernel.names import NameTable

    verts, tris, labels = [np.zeros((0, 3))], [], []
    for k, solid in enumerate(solids, start=1):
        mesh = solid.to_mesh64()
        tris.append(np.asarray(mesh.tri_verts).astype(int) + sum(map(len, verts)))
        verts.append(np.asarray(mesh.vert_properties)[:, :3])
        labels += [k] * len(tris[-1])
    names = NameTable({k: f"{feature}{k}.wall" for k in range(1, len(solids) + 1)})
    return MeshModel.from_arrays(np.vstack(verts), np.vstack(tris), np.array(labels), names)


def bodies(feature, *boxes, turn=(0, 0, 0)):
    """Such boxes as bodies of one part that may touch, and their cells."""
    from manifold3d import Manifold

    solids = [
        Manifold.cube([float(b - a) for a, b in zip(low, high)]).translate([float(c) for c in low]).rotate(turn)
        for low, high in boxes
    ]
    return loose(feature, *solids), cells_of(*boxes)


def cells_of(*boxes):
    """The unit cells that boxes (low corner, high corner) in whole numbers fill together."""
    return {cell for low, high in boxes for cell in product(*(range(a, b) for a, b in zip(low, high)))}


def blocks(feature, *boxes):
    """A part joined from such boxes, and its cells."""
    from manifold3d import Manifold, OpType

    from cad_for_ai.kernel.mesh import MeshModel

    solids = [
        Manifold.cube([float(b - a) for a, b in zip(lo, hi)]).translate([float(c) for c in lo]) for lo, hi in boxes
    ]
    whole = Manifold.batch_boolean(solids, OpType.Add)
    return MeshModel.from_manifold(whole, feature=feature, roles_by_normal=True), cells_of(*boxes)


def meet_at_an_edge(cells):
    """Whether two of the unit cells share an edge and nothing else fills the space round it."""
    for cell in cells:
        for i, j in ((0, 1), (0, 2), (1, 2)):
            for a, b in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                one, two, far = list(cell), list(cell), list(cell)
                one[i] += a
                two[j] += b
                far[i] += a
                far[j] += b
                if tuple(far) in cells and tuple(one) not in cells and tuple(two) not in cells:
                    return True
    return False


def solid(result, *, thin=False):
    """The mesh of a result that check.solid finds valid (thin: but for places where the shape itself is that thin)."""
    found = call("check.solid", model=result.models["out"])
    reasons = set() if found.verdict == "pass" else set(found.checks[0].why.split(", "))
    assert reasons <= ({"slivers", "a body without thickness"} if thin else set()), found.summary
    assert found.data["degenerate_tris"] == 0 and (thin or found.data["bodies"] == result.data["bodies"])
    return result.models["out"]


def quick(first, second, op, flaw=lambda model: None):
    """(mesh, volume) from the library. The nested check.solid finds what `flaw` says about a model (None: valid). The large
    tests leave it out in this way, since it takes longer than the boolean."""
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.lib.meshops.rational import boolean

    class Quick(Ctx):
        def call(self, op, /, model):
            check = SimpleNamespace(id="solid.valid", why=flaw(model))
            spot = SimpleNamespace(code="SOLID_SELF_INTERSECTION", at=(7.0, 8.0, 9.0))
            return SimpleNamespace(data={"valid": check.why is None}, checks=[check], findings=[spot])

    return boolean(Quick(op="mesh.boolean_exact", feature="exact1"), first, second, op)[:2]


def wrong_volumes(a, b):
    """What comes out of two parts of `blocks` where the unit cells say something else."""
    (first, ours), (second, theirs) = a, b
    wrong = []
    for op, cells in (("union", ours | theirs), ("cut", ours - theirs), ("intersect", ours & theirs)):
        try:
            got = quick(first, second, op)[1]
        except CadError as err:
            got = err.code
        if got != (pytest.approx(len(cells), rel=1e-12) if cells else "E_GEOM_EMPTY"):
            wrong.append((op, got, len(cells)))
    return wrong


@pytest.mark.parametrize(("op", "volume"), [("cut", 500), ("intersect", 500), ("union", 1500)])
def test_box_clipping(op, volume):
    result = call("mesh.boolean_exact", a="fixture:cube", b="fixture:mesh_cube_shifted:dx_mm=5", op=op)
    assert result.data["volume_mm3"] == volume
    mesh = solid(result)
    assert mesh.volume_mm3() == pytest.approx(volume) and result.data["bodies"] == mesh.bodies() == 1
    assert all(mesh.names.name(int(i)) for i in mesh.arrays()[2])
    if op == "union":
        assert {"cube.top~1", "cube.top~2"} <= set(mesh.names.names())


def test_bore_and_rotation():
    cube, _ = fixture_model("cube")
    drill, _ = fixture_model("cylinder", r_mm=2, h_mm=16, segments=16)
    cut = call("mesh.boolean_exact", a=cube, b=drill.translate((0, 0, -1)), op="cut")
    assert cut.data["volume_mm3"] == pytest.approx(1000 - 10 * 8 * 4 * math.sin(math.pi / 8), abs=1e-10)
    assert any("cylinder" in n for n in solid(cut).names.names())
    diamond = cube.evolve(manifold=cube.manifold.rotate((0, 0, 45)))
    common = call("mesh.boolean_exact", a=cube, b=diamond, op="intersect")
    assert common.data["volume_mm3"] == pytest.approx(2000 * (math.sqrt(2) - 1), abs=1e-10) and solid(common)
    rotated = cube.evolve(manifold=cube.manifold.rotate((26, 14, 39)))
    results = {op: call("mesh.boolean_exact", a=cube, b=rotated, op=op) for op in ("union", "cut", "intersect")}
    values = {op: result.data["volume_mm3"] for op, result in results.items() if solid(result)}
    assert values["union"] + values["intersect"] == pytest.approx(2000, abs=1e-10)
    assert values["cut"] + values["intersect"] == pytest.approx(1000, abs=1e-10)


def test_overlap_and_thin_sliver():
    cube, _ = fixture_model("cube")
    shifted = cube.translate((2, 3, 4))
    common = call("mesh.boolean_exact", a=cube, b=shifted, op="intersect")
    assert common.data["volume_mm3"] == 8 * 7 * 6 and solid(common)
    thin = 2.0**-20
    sliver = call("mesh.boolean_exact", a=cube, b=cube.translate((thin, 0, 0)), op="cut")
    assert sliver.data["volume_mm3"] == 100 * thin
    assert solid(sliver, thin=True).volume_mm3() == pytest.approx(100 * thin, rel=1e-8)
    # in whatever words the check says that it is thin
    said = quick(cube, cube.translate((thin, 0, 0)), "cut", flaw=lambda model: "a body without thickness, slivers")
    assert said[1] == 100 * thin
    # The skin that a ball leaves when it is moved a little runs out to nothing all round. Its volume is the way times
    # the shadow of the ball.
    ball, way = primitive(shape="sphere", r_mm=10, segments=16), 2.0**-19 * np.array([1, 1 / 3, 1 / 7])
    verts, tris, _ = ball.arrays()
    corners = verts[tris]
    shadow = (np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]) @ way).clip(0).sum() / 2
    skin = call("mesh.boolean_exact", a=ball, b=ball.translate(way), op="cut")
    assert skin.data["volume_mm3"] == pytest.approx(shadow, rel=1e-5) and solid(skin, thin=True)
    # such a leftover is the result, with a word about it: it is no body, neither here nor for check.solid
    reply = envelope("mesh.boolean_exact", a=cube, b=cube.translate((thin, 0, 0)), op="cut")
    (warning,) = reply["warn"]
    assert reply["data"]["bodies"] == 0 and warning["code"] == "W_BODIES_FAULTY"
    assert warning["msg"] == "the result is no more than 1 film too thin for a body (9.54e-05 mm3 in total)"


def test_corners_next_to_each_other_are_one():
    """A step of 1e-8 mm in a part of 40 mm: the volume is exact, the mesh has no edge that short."""
    from scipy.spatial import cKDTree

    step = 2.0**-27
    a, b = box("a", (0, 0, 0), (20, 20, 20)), box("b", (0, 0, 0), (20, 20, 20)).translate((20, 0, step))
    result = call("mesh.boolean_exact", a=a, b=b, op="union")
    assert result.data == {"volume_mm3": 16000, "bodies": 1}
    verts = solid(result).arrays()[0]
    assert cKDTree(verts).query(verts, k=2)[0][:, 1].min() > 1 and len(verts) < 16


def test_coincident_contained_and_disjoint():
    a, _ = fixture_model("cube")
    inner, _ = fixture_model("cube", size_mm=4)
    for dx in (0, 10, 14):
        whole = call("mesh.boolean_exact", a=a, b=a.translate((dx, 0, 0)), op="union")
        assert whole.data == {"volume_mm3": 2000 if dx else 1000, "bodies": 2 if dx > 10 else 1} and solid(whole)
        with pytest.raises(CadError) as err:
            call("mesh.boolean_exact", a=a, b=a.translate((dx, 0, 0)), op="intersect" if dx else "cut")
        assert err.value.code == "E_GEOM_EMPTY"
    hollow = call("mesh.boolean_exact", a=a, b=inner.translate((0, 0, 1)), op="cut")
    assert hollow.data["volume_mm3"] == 936
    filled = call("mesh.boolean_exact", a=solid(hollow), b=inner.translate((0, 0, 1)), op="union")
    assert filled.data["volume_mm3"] == 1000 and solid(filled)


def test_complexity_guard():
    with pytest.raises(CadError) as err:
        call("mesh.boolean_exact", a="fixture:sphere:r_mm=10", b="fixture:sphere:r_mm=10", op="cut")
    assert err.value.code == "E_TOO_LARGE" and "mesh.decimate" in err.value.fix


LEG, ARM = ((0, 0, 0), (3, 4, 4)), ((2, 0, 4), (7, 4, 8))  # a Z bracket: at z = 4 it looks up (x 0-2) and down (x 3-7)
UNDER = ((0, 1, 0), (7, 3, 4))  # its top lies in that plane
UPON = ((0, 1, 4), (7, 3, 8))  # its bottom does


@pytest.mark.parametrize(
    ("block", "first", "op", "faces"),
    [
        (UNDER, "bracket", "union", {"leg.top": 8, "arm.bottom": 8}),
        (UNDER, "bracket", "cut", {"leg.top": 4, "arm.bottom": 16, "block.top": 2}),
        (UNDER, "bracket", "intersect", {"leg.top": 4, "block.top": 2}),
        (UNDER, "block", "union", {"block.top": 4, "leg.top": 4, "arm.bottom": 8}),
        (UNDER, "block", "cut", {"block.top": 8}),
        (UNDER, "block", "intersect", {"block.top": 6}),
        (UPON, "bracket", "union", {"leg.top": 4, "arm.bottom": 16}),
        (UPON, "bracket", "cut", {"leg.top": 8, "arm.bottom": 8, "block.bottom": 2}),
        (UPON, "bracket", "intersect", {"arm.bottom": 8, "block.bottom": 2}),
        (UPON, "block", "union", {"block.bottom": 8, "leg.top": 4, "arm.bottom": 8}),
        (UPON, "block", "cut", {"block.bottom": 4}),
        (UPON, "block", "intersect", {"block.bottom": 10}),
    ],
)
def test_faces_that_lie_flush(block, first, op, faces):
    """A Z bracket and a block under or upon its step. Where two faces lie flush and look the same way, one of them is
    left in a union and an intersection, that of the first part, and none in a cut. Where they look at each other, a cut
    keeps that of the first part, a union and an intersection keep none. The areas in the plane z = 4 are counted by hand
    on the unit squares; block.top in a cut is the ceiling or floor that the block leaves in the bracket."""
    bracket = call("mesh.boolean", a=box("leg", *LEG), b=box("arm", *ARM), op="union").models["out"]
    parts = {"bracket": (bracket, cells_of(LEG, ARM)), "block": (box("block", *block), cells_of(block))}
    one, ours = parts.pop(first)
    ((two, theirs),) = parts.values()
    result = call("mesh.boolean_exact", a=one, b=two, op=op)
    cells = {"union": ours | theirs, "cut": ours - theirs, "intersect": ours & theirs}[op]
    assert result.data["volume_mm3"] == len(cells)
    mesh = solid(result)
    verts, tris, labels = mesh.arrays()
    corners = verts[tris]
    area = np.linalg.norm(np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1) / 2
    found = Counter()
    for k in np.flatnonzero((corners[:, :, 2] == 4).all(axis=1)):
        found[mesh.names.name(int(labels[k]))] += area[k]
    assert dict(found) == pytest.approx(faces)


def test_parts_that_overlap_are_not_called_apart():
    """Two parts of two blocks each share 250 mm3: 5 x 5 x 10 of the post on the left, counted on the cells."""
    a = call("mesh.boolean", a=box("a1", (5, 10, 10), (10, 15, 25)), b=box("a2", (5, 5, 0), (20, 10, 15)), op="union")
    b = call("mesh.boolean", a=box("b1", (5, 10, 5), (15, 15, 20)), b=box("b2", (5, 0, 0), (15, 5, 15)), op="union")
    a, b = a.models["out"], b.models["out"]
    values = {
        op: call("mesh.boolean_exact", a=a, b=b, op=op).data["volume_mm3"] for op in ("union", "cut", "intersect")
    }
    assert values == {"union": 2750, "cut": 1250, "intersect": 250}


def test_every_pair_of_small_stepped_parts():
    """All 135 parts that fill cells of a 2 x 2 x 2 grid without meeting themselves at an edge, each with each in both
    orders. A pair that only stands otherwise in space (48 turns and mirrors) is tried once. Every way in which axis
    parallel faces can lie flush round a corner is among them."""
    grid = list(product((0, 1), repeat=3))
    parts = [frozenset(c for k, c in enumerate(grid) if mask >> k & 1) for mask in range(1, 256)]
    parts = [cells for cells in parts if not meet_at_an_edge(cells)]
    assert len(parts) == 135
    places = [
        {c: tuple(c[axis] ^ flip for axis, flip in zip(axes, flips)) for c in grid}
        for axes in permutations(range(3))
        for flips in product((0, 1), repeat=3)
    ]
    number = {cells: k for k, cells in enumerate(parts)}
    moved = [[number[frozenset(place[c] for c in cells)] for cells in parts] for place in places]
    pairs = [(i, j) for i, j in product(range(len(parts)), repeat=2) if all((i, j) <= (to[i], to[j]) for to in moved)]
    made = {
        (feature, k): blocks(feature, *((c, tuple(x + 1 for x in c)) for c in sorted(cells)))
        for feature in "ab"
        for k, cells in enumerate(parts)
    }
    wrong = [
        (sorted(parts[i]), sorted(parts[j]), *w) for i, j in pairs for w in wrong_volumes(made["a", i], made["b", j])
    ]
    assert len(pairs) == 550 and wrong == []


def test_random_parts_of_three_blocks():
    """Parts of up to three blocks on a grid of five, where a plane holds faces that lie apart, in both directions."""
    rng = random.Random(35)

    def part(feature):
        while True:
            boxes = []
            for _ in range(rng.randint(2, 3)):
                low = [rng.randrange(4) for _ in range(3)]
                boxes.append((tuple(low), tuple(rng.randint(c + 1, 5) for c in low)))
            made = blocks(feature, *boxes)
            if not meet_at_an_edge(made[1]):
                return boxes, made

    pairs = [(part("a"), part("b")) for _ in range(80)]
    wrong = [(a, b, *w) for (a, one), (b, two) in pairs for w in wrong_volumes(one, two)]
    assert wrong == []


def loose_boxes(rng, most, *, overlap):
    """Up to so many random boxes on a grid of five."""
    while True:
        boxes = []
        for _ in range(rng.randint(1, most)):
            low = [rng.randrange(4) for _ in range(3)]
            boxes.append((tuple(low), tuple(rng.randint(c + 1, 5) for c in low)))
        volume = sum(math.prod(b - a for a, b in zip(low, high)) for low, high in boxes)
        if overlap or len(cells_of(*boxes)) == volume:
            return boxes


def test_bodies_that_touch_within_one_part():
    """What lies in front of a face of one body can be inside the next one. The volumes of parts of up to three loose
    boxes that touch at faces, edges and corners, as they stand and turned, are those of the cells."""
    rng = random.Random(16)
    wrong = []
    for k in range(60):
        turn = (0, 0, 0) if k % 2 else [rng.randint(-90, 90) for _ in range(3)]
        a, b = (loose_boxes(rng, 3, overlap=False) for _ in "ab")
        found = wrong_volumes(bodies("a", *a, turn=turn), bodies("b", *b, turn=turn))
        wrong += [(turn, a, b, *w) for w in found]
    assert wrong == []


def test_bodies_that_overlap_within_one_part():
    """A union, and a cut with such a tool, count what several bodies have in common once."""
    rng = random.Random(17)
    for k in range(40):
        turn = (0, 0, 0) if k % 2 else [rng.randint(-90, 90) for _ in range(3)]
        (a, ours), (b, theirs) = (bodies(n, *loose_boxes(rng, 4, overlap=True), turn=turn) for n in "ab")
        assert quick(a, b, "union")[1] == pytest.approx(len(ours | theirs), rel=1e-12)
        block, whole = bodies("c", ((-1, -1, -1), (6, 6, 6)), turn=turn)
        assert quick(block, b, "cut")[1] == pytest.approx(len(whole - theirs), rel=1e-12)


PAIR = (((0, 0, 0), (2, 2, 2)), ((2, 0, 0), (4, 2, 2)))  # two blocks side by side


@pytest.mark.parametrize(
    ("op", "a", "b", "count", "common"),
    [
        ("union", PAIR, [((9, 0, 0), (10, 1, 1))], 2, 0),  # the pair becomes one, the block far away is the second
        ("union", PAIR, [((1, 0, 1), (3, 2, 4))], 1, 0),
        ("cut", PAIR, [((-1, 0, 0), (5, 1, 1))], 2, 6),  # each has its own face there, 3 mm2
        ("cut", [((-1, -1, -1), (5, 3, 3))], PAIR, 1, 0),  # no wall stays between the two halves of the tool
        ("intersect", PAIR, [((1, 0, 0), (3, 2, 2))], 2, 8),
        ("intersect", PAIR, [((0, 0, 0), (4, 1, 2)), ((0, 1, 0), (4, 2, 2))], 4, 8),
    ],
)
def test_what_becomes_of_touching_bodies(op, a, b, count, common):
    """A union joins all that touches. A cut and an intersection leave the bodies of a part as they are, and two touching
    bodies of a tool cut like one. common: the area of the faces in the plane x = 2, where the pair touches."""
    (one, ours), (two, theirs) = bodies("a", *a), bodies("b", *b)
    mesh, volume = quick(one, two, op)
    cells = {"union": ours | theirs, "cut": ours - theirs, "intersect": ours & theirs}[op]
    verts, tris, _ = mesh.arrays()
    corners = verts[tris]
    area = np.linalg.norm(np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]), axis=1) / 2
    assert volume == len(cells) and mesh.volume_mm3() == pytest.approx(volume) and mesh.bodies() == count
    assert area[(corners[:, :, 0] == 2).all(axis=1)].sum() == pytest.approx(common)


def block_and_lid(shape, at):
    """A block with a void that reaches its top with a tip or an edge, and a lid that lies on it."""
    from manifold3d import CrossSection, Manifold

    void = {
        "cone": Manifold.cylinder(6, 4, 0, 16),
        "lying bar": Manifold.cylinder(8, 3, 3, 16, True).rotate((0, 90, 0)),
        "roof": Manifold.extrude(CrossSection([[(-4, 0), (4, 0), (0, 5)]]), 8).rotate((90, 0, 0)),
        "tilted box": Manifold.cube((5, 4, 3), True).rotate((25, 35, 10)),
    }[shape]
    verts = np.asarray(void.to_mesh64().vert_properties)[:, :3]
    void = void.translate(np.array([*at, 10]) - verts[verts[:, 2].argmax()])
    return Manifold.cube((20, 20, 20), True) - void, Manifold.cube((20, 20, 4), True).translate((0, 0, 12))


VOIDS = {  # the turns are some of those for which the kernel's decompose() gives the void to the lid
    "cone": ((3, 1), (-38, -69, 85)),
    "lying bar": ((-3, 0), (56, 64, -78)),
    "roof": ((3, 3), (39, 37, -25)),
    "tilted box": ((2, 2), (67, 52, -67)),
}


@pytest.mark.parametrize("shape", VOIDS)
def test_a_void_stays_with_the_body_that_holds_it(shape):
    """Its tip lies on the wall of a second body as well, so that a corner of the void does not tell which one it is in. The
    bar that is joined, cut and used for a cut runs through the lid, the void and the block. The volumes are those of the
    single bodies."""
    from manifold3d import Manifold

    from cad_for_ai.kernel.mesh import MeshModel

    at, turn = VOIDS[shape]
    block, lid = block_and_lid(shape, at)
    bar = Manifold.cube((5, 6, 30), True).translate((*at, 3))
    common, whole = (block ^ bar).volume() + (lid ^ bar).volume(), block.volume() + lid.volume()
    assert lid.volume() == pytest.approx(1600) and 100 < common < 700
    part = loose("part", block.rotate(turn), lid.rotate(turn))
    tool = MeshModel.from_manifold(bar.rotate(turn), feature="bar")
    for a, b, op, volume in (
        (part, tool, "union", whole + bar.volume() - common),
        (part, tool, "cut", whole - common),
        (part, tool, "intersect", common),
        (tool, part, "cut", bar.volume() - common),
    ):
        mesh, found = quick(a, b, op)
        assert found == pytest.approx(volume, rel=1e-12) and mesh.volume_mm3() == pytest.approx(volume, rel=1e-8)


def test_a_wrong_division_into_bodies_is_noticed(monkeypatch):
    """Should a void go with the wrong body all the same, the volume of the other kernel gives it away: that takes the part as
    it is. A box that is cut with such a part would come out too small, or as nothing."""
    from dataclasses import replace

    from cad_for_ai.kernel import bodies as kernel

    block, lid = block_and_lid("tilted box", (2, 2))
    part, tool = loose("part", block, lid), box("tool", (-1, -1, 4), (5, 5, 11))
    right = quick(tool, part, "cut")[1]
    assert right == pytest.approx(6 * 6 * 7 - sum((m ^ tool.manifold).volume() for m in (block, lid)))
    each = kernel.each

    def astray(solid, found):
        if len(found.body_of) == 1:
            return each(solid, found)
        ((void, home),) = ((i, body) for i, body in enumerate(found.body_of) if i != body)
        other = next(body for body in found.body_of if body not in (void, home))
        return each(
            solid, replace(found, body_of=tuple(other if i == void else k for i, k in enumerate(found.body_of)))
        )

    monkeypatch.setattr(kernel, "each", astray)
    for a, b, op in ((tool, part, "cut"), (part, tool, "cut"), (part, tool, "union"), (part, tool, "intersect")):
        with pytest.raises(CadError) as err:
            quick(a, b, op)
        assert err.value.code == "E_GEOM_OP_FAILED" and "floating-point kernel differ by" in err.value.msg


@pytest.mark.parametrize("turn", [(0, 0, 0), (180, 0, 0), (13, 27, 41)])
def test_a_void_too_thin_to_be_judged(turn):
    """A slit of 5e-7 mm in the block, as parts that nearly fit leave behind. One of its corners reaches the lid, which is the
    first or the second body, depending on the turn. The slit counts as part of the block, and the volume is exact to its
    last share."""
    from manifold3d import Manifold

    from cad_for_ai.kernel.mesh import MeshModel

    slit, height = Manifold.cube((6, 6, 2.0**-21), True).rotate((20, 30, 0)), 2.0**-21
    block, lid = Manifold.cube((20, 20, 20), True), Manifold.cube((20, 20, 4), True).translate((0, 0, 12))
    slit = slit.translate((0, 0, 10 - slit.bounding_box()[5]))
    verts, tris, labels = loose("part", *(m.rotate(turn) for m in (block, slit, lid))).arrays()
    part = MeshModel.from_arrays(verts, np.where(labels[:, None] == 2, tris[:, ::-1], tris), labels)
    assert part.volume_mm3() == pytest.approx(9600 - 36 * height, rel=1e-12)
    # a box that takes in the whole slit, and one beside it
    for low, inside in (((-5, -5, 0), 36 * height), ((5, 5, 5), 0)):
        tool = Manifold.cube((10, 10, 30)).translate(low)
        common = (block ^ tool).volume() + (lid ^ tool).volume() - inside
        tool = MeshModel.from_manifold(tool.rotate(turn), feature="tool")
        assert quick(part, tool, "cut")[1] == pytest.approx(9600 - 36 * height - common, rel=1e-12)
        assert quick(part, tool, "intersect")[1] == pytest.approx(common, rel=1e-12)
        assert quick(tool, part, "cut")[1] == pytest.approx(3000 - common, rel=1e-12)


@pytest.mark.parametrize(
    ("low", "high"),
    [
        ((9, 0, 0), (11, 2, 2)),
        ((4, 1, 1), (6, 3, 3)),
        ((4, 4, 0), (6, 6, 2)),
        ((3, 1, 1), (5, 3, 3)),
        ((1, 1, 2), (3, 3, 5)),
    ],
)
def test_a_body_that_is_inside_out_is_named(low, high):
    """Clear of the other body, at a face, at an edge, half in it and for the most part in it. An intersection with a block
    inside of it would find nothing, since such a body counts as empty. It is named, whatever the other part is, and
    mesh.repair puts it right."""
    from cad_for_ai.kernel.mesh import MeshModel

    part, cells = bodies("part", ((0, 0, 0), (4, 4, 4)), (low, high))
    verts, tris, labels = part.arrays()
    part = MeshModel.from_arrays(verts, np.where(labels[:, None] == 2, tris[:, ::-1], tris), labels, part.names)
    repaired = call("mesh.repair", model=part).models["out"]
    for place, inside in (([c - 1.5 for c in high], 1), ((0, 0, 0), 1), ((-9, 0, 0), 0)):
        block = box("block", place, [c + 1 for c in place])
        for a, b, op, volume in (
            (part, block, "union", len(cells) + 1 - inside),
            (part, block, "cut", len(cells) - inside),
            (part, block, "intersect", inside),
            (block, part, "cut", 1 - inside),
        ):
            with pytest.raises(CadError) as err:
                call("mesh.boolean_exact", a=a, b=b, op=op)
            name = "a" if a is part else "b"
            assert err.value.code == "E_MODEL_INVALID" and err.value.param == name
            middle = [(c + d) / 2 for c, d in zip(low, high)]
            assert err.value.msg == f"{name} is not a valid solid: the body at {middle} is inside out"
            if volume:
                a, b = (repaired if m is part else m for m in (a, b))
                assert quick(a, b, op)[1] == pytest.approx(volume, rel=1e-12)


def test_a_film_that_is_inside_out_is_named():
    """Beside a plate, 5e-7 mm thick. mesh.repair leaves it alone, because it encloses nothing, so that the advice is another one,
    which works. In the plate it is a slit, and no fault."""
    from cad_for_ai.kernel.mesh import MeshModel

    tool = box("tool", (5, 5, -9), (10, 10, 9))
    for low, volume in (((50, 0, 0), None), ((20, 10, 3), 40 * 30 * 6 - 150)):
        film = box("film", low, (low[0] + 6, low[1] + 6, low[2] + 2.0**-21))
        verts, tris, labels = loose("part", box("plate", (0, 0, 0), (40, 30, 6)).manifold, film.manifold).arrays()
        part = MeshModel.from_arrays(verts, np.where(labels[:, None] == 2, tris[:, ::-1], tris), labels)
        if volume:
            assert quick(part, tool, "cut")[1] == pytest.approx(volume - 36 * 2.0**-21, rel=1e-12)
            continue
        for model in (part, call("mesh.repair", model=part).models["out"]):
            with pytest.raises(CadError) as err:
                call("mesh.boolean_exact", a=model, b=tool, op="cut")
            assert err.value.code == "E_MODEL_INVALID" and "is inside out and has no thickness" in err.value.msg
            assert "mesh.bodies" in err.value.fix and "drop_small" in err.value.fix
        plate = call("mesh.bodies", model=part, action="drop_small").models["out"]
        assert call("mesh.boolean_exact", a=plate, b=tool, op="cut").data == {"volume_mm3": 7050, "bodies": 1}


def turned(model, degrees, move=(0.0, 0.0, 0.0)):
    return call("model.transform", model=model, rotate_deg=list(degrees), translate_mm=list(move)).models["out"]


def primitive(**params):
    return call("mesh.primitive", **params).models["out"]


@pytest.mark.parametrize("op", ["cut", "union", "intersect"])
@pytest.mark.parametrize("case", ["centred hole", "tilted bar", "tilted pin", "slot in a flange"])
def test_round_and_tilted_cuts_are_valid_solids(case, op):
    """The triangles of a turned face, and those of a round one across the middle of a square, lie in planes that differ in
    the last digit. Each used to cut strips of no width. The result is a valid solid with about as many triangles as that
    of mesh.boolean, an independent kernel, and has the same volume and the same faces."""
    plate = primitive(shape="box", size_mm=[40, 30, 10], feature="plate")
    if case == "centred hole":
        plate = primitive(shape="box", size_mm=[40, 40, 6], feature="plate")
        tool = primitive(shape="cylinder", r_mm=3.2, h_mm=30, segments=32, feature="tool")
    elif case == "tilted bar":
        tool = turned(primitive(shape="box", size_mm=[8, 8, 40], feature="tool"), (20, 35, 10))
    elif case == "tilted pin":
        tool = turned(primitive(shape="cylinder", r_mm=5, h_mm=30, segments=64, feature="tool"), (20, 35, 10))
    else:
        plate = primitive(shape="cylinder", r_mm=25, h_mm=8, segments=48, feature="plate")
        tool = turned(primitive(shape="box", size_mm=[6, 60, 20], feature="tool"), (10, 0, 30))
    exact = call("mesh.boolean_exact", a=plate, b=tool, op=op)
    plain = call("mesh.boolean", a=plate, b=tool, op=op)
    mesh, other = solid(exact), plain.models["out"]
    assert exact.data["volume_mm3"] == pytest.approx(plain.data["volume_mm3"], rel=1e-11)
    assert exact.data["bodies"] == plain.data["bodies"] and mesh.names.names() == other.names.names()
    assert mesh.tris() <= other.tris() + 4
    for name in mesh.names.names():
        one, two = (m.face_props(m.names.ids(name)[0]) for m in (mesh, other))
        assert one.area_mm2 == pytest.approx(two.area_mm2, rel=1e-9) and one.type == two.type
        assert one.centroid_mm == pytest.approx(two.centroid_mm, abs=1e-9)


def test_two_balls():
    """The rim between two balls is thinner than any limit, so check.solid finds slivers there, and nothing else."""
    a, b = (primitive(shape="sphere", r_mm=r, segments=16, feature=f"ball{r}") for r in (10, 8))
    b = b.translate((6.3, 2.1, 1.7))
    for op in ("cut", "union", "intersect"):
        exact = call("mesh.boolean_exact", a=a, b=b, op=op)
        plain = call("mesh.boolean", a=a, b=b, op=op)
        assert exact.data["volume_mm3"] == pytest.approx(plain.data["volume_mm3"], rel=1e-11)
        assert solid(exact, thin=True).tris() <= plain.models["out"].tris() + 4


@pytest.mark.parametrize("block", [UNDER, UPON])
@pytest.mark.parametrize(
    ("degrees", "move"), [((0, 0, 45), (0, 0, 0)), ((20, 35, 10), (0, 0, 0)), ((-63, 14, 39), (9000.3, -20000.1, 70.7))]
)
def test_parts_that_were_turned_together(block, degrees, move):
    """Faces that lay flush miss each other by the last digit once both parts are turned. They still count as flush: the
    result has the volume, the faces, the bodies and the triangles of the parts that stand straight."""
    bracket = call("mesh.boolean", a=box("leg", *LEG), b=box("arm", *ARM), op="union").models["out"]
    straight = {"bracket": bracket, "block": box("block", *block)}
    tilted = {name: turned(model, degrees, move) for name, model in straight.items()}
    for first, second in (("bracket", "block"), ("block", "bracket")):
        for op in ("union", "cut", "intersect"):
            want = call("mesh.boolean_exact", a=straight[first], b=straight[second], op=op)
            got = call("mesh.boolean_exact", a=tilted[first], b=tilted[second], op=op)
            mesh, plain = solid(got), want.models["out"]
            assert got.data["bodies"] == want.data["bodies"] and mesh.tris() == plain.tris(), (first, op)
            assert got.data["volume_mm3"] == pytest.approx(want.data["volume_mm3"], rel=1e-9 if any(move) else 1e-12)
            assert mesh.names.names() == plain.names.names()


def test_corners_where_more_than_three_faces_meet():
    """At the foot of a pyramid stump upon a block, and where a ramp meets the side of a cube, four planes run through a
    corner. Rounding leaves no point in all of them. The faces that lie flush with the other part come first."""
    from manifold3d import CrossSection, Manifold

    from cad_for_ai.kernel.mesh import MeshModel

    square = CrossSection([[(-5, -5), (5, -5), (5, 5), (-5, 5)]])
    stump = Manifold.extrude(square, 4, 0, 0, (0.5, 0.5)) + Manifold.cube((10, 10, 3)).translate((-5, -5, -3))
    slope = CrossSection([[(3, 0), (8, 0), (4, 4), (3, 4)]])
    ramp = Manifold.cube((4, 4, 4)) + Manifold.extrude(slope, 2).rotate((90, 0, 0)).translate((0, 2.5, 0))
    pairs = [
        (ramp, Manifold.cube((5, 6, 3)).translate((-1, -1, 4))),  # upon the cube
        (ramp, Manifold.cube((3, 5, 5)).translate((4, 2.5, -1))),  # against its side
        (stump, Manifold.cube((5, 5, 4)).translate((-2.5, -2.5, 4))),  # upon the stump
        (stump, Manifold.cube((6, 6, 6)).translate((-1, -1, -3))),  # in the block, flush below
    ]
    for a, b in pairs:
        for op in ("union", "cut"):
            want, got = (
                quick(*(MeshModel.from_manifold(m.rotate(turn), feature=n) for m, n in ((a, "a"), (b, "b"))), op)
                for turn in ((0, 0, 0), (-41, 17, 68))
            )
            assert got[1] == pytest.approx(want[1], rel=1e-12) and got[0].tris() == want[0].tris()


def test_a_corner_that_two_bodies_leave_open():
    """Two blocks of one part meet along a line, one straight, one at 45 degrees. The ramp below fits in between. After a
    turn the blocks overlap by a hair along the line, or leave one free."""
    from manifold3d import CrossSection, Manifold

    from cad_for_ai.kernel.mesh import MeshModel

    slope = CrossSection([[(3, 0), (8, 0), (4, 4), (3, 4)]])
    ramp = Manifold.cube((4, 4, 4)) + Manifold.extrude(slope, 2).rotate((90, 0, 0)).translate((0, 2.5, 0))
    lid = Manifold.cube((8, 6, 2)).rotate((0, 45, 0)).translate((4, -1, 4))
    pair = Manifold.cube((5, 6, 3)).translate((-1, -1, 4)) + lid
    rng = random.Random(3)
    for _ in range(8):
        turn = [rng.randint(-90, 90) for _ in range(3)]
        a, b = (MeshModel.from_manifold(m.rotate(turn), feature=n) for m, n in ((ramp, "ramp"), (pair, "pair")))
        assert quick(a, b, "union")[1] == pytest.approx(80 + 90 + 96, rel=1e-12)
        assert quick(a, b, "cut")[1] == pytest.approx(80, rel=1e-12)


def touching_itself(shape):
    """A part that touches itself at x = y = 0, in a point or along a line, and the height of the contact. As the part stands,
    the contact is exact. Once it is turned, rounding makes the part cross itself there by a hair."""
    from manifold3d import CrossSection, Manifold

    def bar(r, sides):
        return Manifold.cylinder(20, r, r, sides, True).rotate((0, 90, 0))

    level = -6
    if shape == "bore above the underside":  # along a line in x
        part = Manifold.cube((40, 30, 12), True) - bar(4, 24).translate((0, 0, -2))
    elif shape == "ball in a cube":  # in a corner of the ball
        part, level = Manifold.cube((20, 20, 20), True) - Manifold.sphere(10, 16), -10
    elif shape == "bore across a bore":  # in a point where two edges cross
        part, level = Manifold.cube((40, 40, 24), True), 0
        part = part - bar(4, 24).translate((0, 0, 4)) - bar(4, 24).rotate((0, 0, 90)).translate((0, 0, -4))
    elif shape == "bore in a wedge":  # along a line in x, on a face that is one triangle
        part = CrossSection([[(-18, -8), (19, -8), (0, 14)]]).extrude(12).translate((0, 0, -6))
        part = part - bar(3, 16).translate((0, 0, -3))
    return part, level


@pytest.mark.parametrize("turn", [(0, 15, 0), (0, 0, 30), (26, 14, 39)])
@pytest.mark.parametrize(
    "shape", ["bore above the underside", "ball in a cube", "bore across a bore", "bore in a wedge"]
)
def test_a_part_that_touches_itself(shape, turn):
    """Rounding pushes the tip of a void through the wall that it touches. The little that sticks out must not decide what the
    whole space in front of the wall is: small cubes all round and inside of the part count for what they are."""
    from manifold3d import Manifold, OpType

    from cad_for_ai.kernel.mesh import MeshModel

    part, level = touching_itself(shape)
    low, high = np.reshape(part.bounding_box(), (2, 3))
    cubes = [
        Manifold.cube((1, 1, 1), True).translate(tuple(at))
        for at in product(*(np.linspace(a - 4.3, b + 3.9, 7) for a, b in zip(low, high)))
    ]
    cubes = [cube for cube in cubes if part.min_gap(cube, 0.2) >= 0.2 or (part ^ cube).volume() > 1 - 1e-9]
    inside = sum(round((part ^ cube).volume()) for cube in cubes)
    assert 0 < inside < len(cubes) - 100
    a, b = (
        MeshModel.from_manifold(m.rotate(turn), feature=n)
        for m, n in ((part, "a"), (Manifold.batch_boolean(cubes, OpType.Add), "b"))
    )
    volume, loose = part.volume(), len(cubes) - inside
    assert quick(a, b, "union")[1] == pytest.approx(volume + loose, rel=1e-12)
    assert quick(a, b, "cut")[1] == pytest.approx(volume - inside, rel=1e-12)
    assert quick(a, b, "intersect")[1] == pytest.approx(inside, rel=1e-12)
    # blocks that end at the contact: a plate upon it and under it, and one to cut the part in half, across and along
    for low, size in (
        ((-25, -25, level), (50, 50, 4)),
        ((-25, -25, level - 4), (50, 50, 4)),
        ((0, -25, -25), (50, 50, 50)),
        ((-25, 0, -25), (50, 50, 50)),
    ):
        block = Manifold.cube(size).translate(low)
        b, common = MeshModel.from_manifold(block.rotate(turn), feature="b"), (part ^ block).volume()
        for op, want in (("union", volume + math.prod(size) - common), ("cut", volume - common), ("intersect", common)):
            if want > 1e-9:
                assert quick(a, b, op)[1] == pytest.approx(want, rel=1e-12), (low, op)
            else:
                with pytest.raises(CadError) as err:
                    quick(a, b, op)
                assert err.value.code == "E_GEOM_EMPTY"


def ring(end, turn=(0, 0, 0)):
    """A bar of 4 x 4 mm bent into a square ring, 20 mm wide. Its ends meet at x = 0, y = -8. The end on the right is flat.
    end: where the other one is flat as well, or None for a tip that reaches 1e-9 mm into the first end."""
    from cad_for_ai.kernel.mesh import MeshModel

    way = [(0, -8, 0, -1), (8, -8, 1, -1), (8, 8, 1, 1), (-8, 8, -1, 1), (-8, -8, -1, -1)]
    way.append((-2 if end is None else end, -8, 0, -1))
    verts = [(x + i * s, y + j * s, z) for x, y, i, j in way for z, s in ((-2, -2), (-2, 2), (2, 2), (2, -2))]
    tris = [(0, 1, 2), (0, 2, 3)]
    for a in range(20):
        b = a + 1 if a % 4 < 3 else a - 3
        tris += [(b, a, b + 4), (b + 4, a, a + 4)]
    if end is None:
        tris += [(20 + (k + 1) % 4, 20 + k, 24) for k in range(4)]
        verts.append((2.0**-30, -8, 0))
    else:
        tris += [(22, 21, 20), (23, 22, 20)]
    made = MeshModel.from_arrays(np.array(verts, float), np.array(tris))
    return made.evolve(manifold=made.manifold.rotate(turn))


@pytest.mark.parametrize(("end", "volume"), [(0, 1024), (None, 1024 - 64 / 3)])
def test_a_ring_whose_ends_touch(end, volume):
    """Face to face, and with a tip that pricks into the other end. The faces of the joint tell nothing about what is round
    them, and the turn decides whether they come last in the partition."""
    rng = random.Random(5)
    for _ in range(20):
        turn = [rng.uniform(-90, 90) for _ in range(3)]
        a = ring(end, turn)
        assert a.volume_mm3() == pytest.approx(volume)
        # in the end that is flat, in the other one behind the tip, half in the flat one, and beside the joint
        for low, inside in (
            ((0.25, -8.5, -0.5), 1),
            ((-3.25, -8.5, -0.5), 1),
            ((0.25, -8.5, 1.5), 0.5),
            ((-0.5, -5, 0), 0),
        ):
            b = box("b", low, [c + 1 for c in low])
            b = b.evolve(manifold=b.manifold.rotate(turn))
            values = [quick(a, b, op)[1] for op in ("union", "cut", "intersect")[: 3 if inside else 2]]
            assert values == pytest.approx([volume + 1 - inside, volume - inside, inside][: len(values)], rel=1e-8), low


def test_an_operand_that_crosses_itself():
    """The ends of this ring run 3 mm into each other. What is inside of it cannot be told, so that it is named, also when an
    intersection finds nothing or a clean solid: someone may be looking for a collision."""
    rng = random.Random(5)
    for k in range(6):
        turn = [rng.uniform(-90, 90) for _ in range(3)]
        crossed, block = ring(3, turn), box("block", (0.5, -9, -1), (2.5, -7, 1))
        block = block.evolve(manifold=block.manifold.rotate(turn))
        a, b, name = (block, crossed, "b") if k % 2 else (crossed, block, "a")
        for op in ("intersect", "union", "cut"):
            with pytest.raises(CadError) as err:
                call("mesh.boolean_exact", a=a, b=b, op=op)
            assert err.value.code == "E_MODEL_INVALID" and err.value.param == name, (op, err.value.msg)
            assert f"{name} is not a valid solid at [" in err.value.msg and "self-intersecting" in err.value.msg


def test_a_volume_that_the_other_kernel_does_not_find(monkeypatch):
    """What a mistake in the partition would give is not returned: that nothing is left of two parts that overlap, or half
    of what is left."""
    from cad_for_ai.lib.meshops import rational

    a, b = box("a", (0, 0, 0), (4, 4, 4)), bodies("b", ((1, 1, 1), (2, 2, 2)), ((2, 1, 1), (3, 2, 2)))[0]
    assert quick(a, b, "intersect")[1] == 2
    solids = rational._solids
    for count, volume in ((0, "0 mm3, and"), (1, "1 mm3, and")):
        monkeypatch.setattr(rational, "_solids", lambda *args, n=count: solids(*args)[:n])
        with pytest.raises(CadError) as err:
            quick(a, b, "intersect")
        assert err.value.code == "E_GEOM_OP_FAILED" and volume in err.value.msg
        assert err.value.msg.endswith(f"differ by {2 - count} mm3") and err.value.fix


def test_bodies_that_keep_clear_are_cut_together():
    """Each group of bodies is judged against every other one, so slanted bars whose boxes overlap have to be one group. Bodies
    that touch, or of which one is inside of the other, are not."""
    from manifold3d import Manifold, OpType

    from cad_for_ai.kernel.mesh import MeshModel
    from cad_for_ai.lib.meshops.rational import _groups

    def groups(*solids):
        whole = Manifold.batch_boolean(solids, OpType.Add)
        return [len(group) for group in _groups("a", MeshModel.from_manifold(whole, feature="a"), 1e-9)]

    bar = Manifold.cube((0.8, 60, 0.8), True).rotate((0, 40, 35))
    assert groups(*(bar.translate((1.5 * k, 0, 0)) for k in range(30))) == [30]
    room = Manifold.cube((9, 9, 9), True) - Manifold.cube((5, 5, 5), True)
    assert groups(room, Manifold.cube((3, 3, 3), True)) == [2]
    for low in ((2, 0, 0), (2, 2, 0), (2, 2, 2), (0.5, 0.5, 0.5)):  # at a face, an edge, a corner; within
        pair = bodies("a", ((0, 0, 0), (2, 2, 2)), ((0, 0, 0), (1, 1, 1)))[0]
        verts, tris, labels = pair.arrays()
        verts = np.where(np.arange(len(verts))[:, None] < 8, verts, verts + low)
        assert [len(g) for g in _groups("a", MeshModel.from_arrays(verts, tris, labels, pair.names), 1e-9)] == [1, 1]


def faces_of(model):
    """The triangles of a model as exact polygons."""
    from cad_for_ai.lib.meshops.rational import _point, _polygons

    verts, _, labels = model.arrays()
    return _polygons(model, [_point(*at) for at in verts.tolist()], {int(i): 1 for i in set(labels.tolist())})


def test_a_ray_tells_inside_from_outside():
    """Beside small triangles with corners on a quarter millimetre grid, so that many rays run through edges and corners. The
    solid is a stepped part with a void that sticks out of it: what the void alone fills is outside as well."""
    from cad_for_ai.lib.meshops.rational import Polygon, _deep, _plane, _point, _turned

    part, filled = blocks("part", ((0, 0, 0), (4, 4, 3)), ((2, 1, 3), (6, 3, 5)))
    void, empty = blocks("void", ((1, 1, 1), (3, 2, 4)))
    boundary = faces_of(part) + [Polygon(p.vertices[::-1], _turned(p.plane), p.label) for p in faces_of(void)]
    corners = np.array([[[c / p[3] for c in p[:3]] for p in face.vertices] for face in boundary]).T
    rng, found = random.Random(8), Counter()
    for _ in range(600):
        cell = np.array([rng.randint(-1, 6), rng.randint(-1, 4), rng.randint(-1, 5)])
        flat = {rng.randrange(3): rng.choice([0, 1])} if rng.random() < 0.5 else {}  # in a face of the cell
        at = [cell + [flat.get(i, rng.randint(0, 4) / 4) for i in range(3)] for _ in range(3)]
        points = [_point(*p.astype(float).tolist()) for p in at]
        plane = _plane(*points)
        if plane is None:
            continue
        normal = np.cross(at[1] - at[0], at[2] - at[0])
        for side in (1, -1):
            beside = np.floor(sum(at) / 3 + side * 1e-6 * normal / np.linalg.norm(normal))
            inside = tuple(beside.astype(int).tolist()) in filled - empty
            assert _deep(Polygon(points, plane, 1), side, boundary, corners, 1e-9) == inside, (at, side)
            found[inside] += 1
    assert min(found.values()) > 150


def test_an_open_surface_is_refused(monkeypatch):
    """A triangle in the plane x = 0 is missing. The volume is the same without it, so that the mesh has to tell."""
    from cad_for_ai.lib.meshops import rational

    a, b = box("a", (0, 0, 0), (4, 5, 6)), box("b", (1, 1, 1), (9, 2, 2))
    assert quick(a, b, "cut")[1] == 117
    solids = rational._solids

    def holed(*args):
        (pieces,) = solids(*args)
        gone = next(p for p in pieces if not any(x for x, *_ in p.vertices))
        return [[p for p in pieces if p is not gone]]

    monkeypatch.setattr(rational, "_solids", holed)
    with pytest.raises(CadError) as err:
        quick(a, b, "cut")
    assert err.value.code == "E_GEOM_OP_FAILED"
    assert err.value.msg == "no mesh of floating-point numbers holds the result. The exact volume is 117 mm3"


def test_a_result_has_a_volume(monkeypatch):
    """What is left is a film that is inside out, as crossed operands might leave it: nothing, and not a volume below zero."""
    from cad_for_ai.lib.meshops import rational

    film = faces_of(box("film", (0, 0, 0), (1, 1, 2.0**-23)))
    turned_over = [rational.Polygon(p.vertices[::-1], rational._turned(p.plane), p.label) for p in film]
    monkeypatch.setattr(rational, "_solids", lambda *args: [turned_over])
    with pytest.raises(CadError) as err:
        quick(box("a", (0, 0, 0), (9, 9, 9)), box("b", (9, 0, 0), (18, 9, 9)), "intersect")
    assert err.value.code == "E_GEOM_EMPTY"


def test_a_pocket_with_a_floor_that_is_not_convex():
    """The floor and the ceiling that an L-shaped tool leaves in a block are cut out of one piece each."""
    block, _ = blocks("block", ((0, 0, 0), (9, 9, 9)))
    tool, cells = blocks("tool", ((2, 2, 2), (7, 4, 6)), ((2, 2, 2), (4, 7, 6)))
    result = call("mesh.boolean_exact", a=block, b=tool, op="cut")
    mesh = solid(result)
    assert result.data == {"volume_mm3": 729 - len(cells), "bodies": 1}
    areas = {name: mesh.face_props(i).area_mm2 for i, name in mesh.names.items() if name.startswith("tool.")}
    assert areas["tool.bottom"] == areas["tool.top"] == pytest.approx(len(cells) / 4)
    assert mesh.tris() == 12 + 2 * 4 + 2 * 6  # the block, the two L of four triangles, six walls


def test_outlines_that_meet_in_a_corner():
    """Three pieces of a face round one corner: each outline goes on with the edge of its own piece."""
    from cad_for_ai.lib.meshops.rational import _rings

    at = np.array([(0, 0), *((math.cos(a), math.sin(a)) for a in np.arange(6) * math.pi / 3)])
    edges = [(0, 1), (1, 2), (2, 0), (0, 3), (3, 4), (4, 0), (0, 5), (5, 6), (6, 0)]
    rings = [ring[ring.index(0) :] + ring[: ring.index(0)] for ring in _rings(edges, at)]
    assert sorted(rings) == [[0, 1, 2], [0, 3, 4], [0, 5, 6]]


def test_parts_that_only_touch():
    """Two blocks end to end, 3.1 and 6.6 mm long: as binary numbers their ends are 4e-16 mm apart. A union joins them,
    they have nothing in common, and a cut leaves the first one as it is. The same after both are turned."""
    one, two = box("a", (0, 0, 0), (3.1, 5, 5)), box("b", (0, 1, 1), (6.6, 4, 4)).translate((3.1000000000000005, 0, 0))
    for a, b in ((one, two), (turned(one, (20, 35, 10)), turned(two, (20, 35, 10)))):
        whole = call("mesh.boolean_exact", a=a, b=b, op="union")
        assert whole.data == {"volume_mm3": pytest.approx(77.5 + 59.4, rel=1e-12), "bodies": 1} and solid(whole)
        left = call("mesh.boolean_exact", a=a, b=b, op="cut")
        assert (
            left.data["volume_mm3"] == pytest.approx(77.5, rel=1e-12) and solid(left).names.names() == a.names.names()
        )
        with pytest.raises(CadError) as err:
            call("mesh.boolean_exact", a=a, b=b, op="intersect")
        assert err.value.code == "E_GEOM_EMPTY"


@pytest.mark.parametrize(
    ("angle", "both"), [(120, (10, 20, 30)), (165, (45, 30, 0)), (210, (0, 30, 60)), (225, (15, 0, 45))]
)
def test_parts_that_touch_along_an_edge(angle, both):
    """Two blocks that meet along an upright edge, the second one turned about it, then both together. Rounding leaves them
    a strip in common that is 10 mm long and 1e-15 mm wide. Who looks for a collision has to hear that there is none."""
    one, two = box("a", (0, 0, 0), (20, 20, 20)), turned(box("b", (0, 0, 4), (10, 10, 14)), (0, 0, angle))
    one, two = turned(one, both), turned(two, both)
    for a, b in ((one, two), (two, one)):
        with pytest.raises(CadError) as err:
            call("mesh.boolean_exact", a=a, b=b, op="intersect")
        assert err.value.code == "E_GEOM_EMPTY", err.value.msg
        left = call("mesh.boolean_exact", a=a, b=b, op="cut")
        assert left.data == {"volume_mm3": pytest.approx(a.volume_mm3(), rel=1e-12), "bodies": 1} and solid(left)


def test_holes_one_after_another():
    """Each result is the next operand. Five holes on the diagonals of a square plate used to end in a refusal, and a
    longer row at the limit of 8,192 triangles."""
    plate = plain = primitive(shape="box", size_mm=[40, 40, 6], feature="plate")
    pin = primitive(shape="cylinder", r_mm=2.2, h_mm=30, segments=32, feature="pin")
    one = 16 * 2.2**2 * math.sin(math.pi / 16) * 6
    for k, (x, y) in enumerate([(0, 0), (15, 15), (-15, 15), (-15, -15), (15, -15)], start=1):
        tool = pin.translate((x, y, 0))
        result = call("mesh.boolean_exact", a=plate, b=tool, op="cut")
        assert result.data == {"volume_mm3": pytest.approx(9600 - k * one, rel=1e-12), "bodies": 1}
        plate, plain = solid(result), call("mesh.boolean", a=plain, b=tool, op="cut").models["out"]
    assert plate.tris() <= plain.tris() + 4


def in_twelve_digits(model, scale=1.0):
    """The corners as a 3MF file holds them."""
    from cad_for_ai.kernel.mesh import MeshModel

    verts, tris, labels = model.arrays()
    digits = [float(f"{c * scale:.12g}") for c in verts.ravel()]
    return MeshModel.from_arrays(np.reshape(digits, (-1, 3)), tris, labels, model.names)


@pytest.mark.parametrize("scale", [1, 1.7, 0.31])
def test_parts_from_a_file_with_twelve_digits(scale):
    """A lid with a plug, and the block that it fits, no longer meet in one plane to the last digit once they were turned and
    stored. They still become one body, which can be cut again."""
    plug = primitive(shape="cylinder", r_mm=5, h_mm=8, segments=8)
    block = call("mesh.boolean", a=box("block", (-15, -12, -10), (15, 12, 10)), b=plug.translate((0, 0, 6)), op="cut")
    lid = call("mesh.boolean", a=plug.translate((0, 0, 6)), b=box("lid", (-13, -10, 10), (13, 10, 13)), op="union")
    bar = box("bar", (-2, -20, -1), (4, 20, 5))
    whole = 30 * 24 * 20 + 26 * 20 * 3
    for turn in ((20, 35, 10), (-63, 14, 39), (77, -50, 121)):
        stored = [in_twelve_digits(turned(m, turn), scale) for m in (block.models["out"], lid.models["out"], bar)]
        one = call("mesh.boolean_exact", a=stored[0], b=stored[1], op="union")
        assert one.data == {"volume_mm3": pytest.approx(whole * scale**3, rel=1e-11), "bodies": 1}
        left = call("mesh.boolean_exact", a=solid(one), b=stored[2], op="cut")
        assert left.data["volume_mm3"] == pytest.approx((whole - 6 * 24 * 6) * scale**3, rel=1e-11) and solid(left)


@pytest.mark.parametrize("turn", [(10, 20, 30), (20, 35, 10), (45, 30, 0), (60, 20, 0)])
def test_parts_that_meet_in_a_narrow_rim(turn):
    """A box with walls of 2 mm and its lid from such files. The rim is 120 mm long, and no triangle of it is higher than its 2 mm,
    so that none tells where the other side of the box is to the last digit."""
    hollow = call(
        "mesh.boolean", a=box("box", (0, 0, 0), (120, 80, 40)), b=box("room", (2, 2, 2), (118, 78, 42)), op="cut"
    )
    lid = call(
        "mesh.boolean", a=box("lid", (0, 0, 40), (120, 80, 42)), b=box("plug", (2, 2, 36), (118, 78, 42)), op="union"
    )
    a, b = (in_twelve_digits(turned(result.models["out"], turn)) for result in (hollow, lid))
    volume = 120 * 80 * 42 - 116 * 76 * 34
    closed = call("mesh.boolean_exact", a=a, b=b, op="union")
    assert closed.data == {"volume_mm3": pytest.approx(volume, rel=1e-9), "bodies": 1} and solid(closed)
    with pytest.raises(CadError) as err:
        call("mesh.boolean_exact", a=a, b=b, op="intersect")
    assert err.value.code == "E_GEOM_EMPTY"


@pytest.mark.parametrize("turn", [(0, 0, 0), (20, 35, 10), (45, 30, 0)])
def test_a_rim_with_a_step_is_not_made_flat(turn):
    """Half of the rim is 1.2e-7 mm lower. That is within the tilt of a triangle that is 2 mm high, but it is no rounding: a plane
    through both halves would miss each of them. The lid lies on the higher half and leaves a gap above the other one."""
    from manifold3d import Manifold

    from cad_for_ai.kernel.mesh import MeshModel

    step = 2.0**-23
    hollow = Manifold.cube((60, 80, 40)) + Manifold.cube((60, 80, 39)).translate((60, 0, 0))
    hollow -= Manifold.cube((116, 76, 40)).translate((2, 2, 2))
    # the corners at z = 39 go up: unlike a union of boxes that differ by so little, that is exact
    hollow = hollow.warp_batch(lambda p: np.where(p == [-1, -1, 39], 40 - step, p))
    lid = Manifold.cube((120, 80, 2)).translate((0, 0, 40))
    a, b = (MeshModel.from_manifold(m.rotate(turn), feature=n) for m, n in ((hollow, "box"), (lid, "lid")))
    mesh, volume = quick(a, b, "union")
    assert volume == pytest.approx(120 * 80 * 42 - 116 * 76 * 38 - step * (60 * 80 - 58 * 76), rel=1e-14)
    assert mesh.bodies() == 1 and mesh.volume_mm3() == pytest.approx(volume, rel=1e-8)
    with pytest.raises(CadError) as err:
        quick(a, b, "intersect")
    assert err.value.code == "E_GEOM_EMPTY"


def enclosed(model):
    """The volume of a model as a fraction, from its corners as they are."""
    verts, tris, _ = model.arrays()
    points = [[Fraction(c) for c in p] for p in verts.tolist()]
    six = Fraction(0)
    for (a, b, c), (d, e, f), (g, h, i) in ([points[k] for k in tri] for tri in tris.tolist()):
        six += a * (e * i - f * h) + b * (f * g - d * i) + c * (d * h - e * g)
    return six / 6


@pytest.mark.parametrize(
    ("size", "move", "least"),
    [
        ((120, 80, 40), (0, 0, 0), 1e-12),
        ((120, 80, 0.2), (0, 0, 0), 1e-11),  # a sheet: the same shift of its faces is a larger share
        ((120, 80, 40), (3e8, -5e8, 2e8), 1e-6),  # 500 km from the origin such a number ends at 0.001 mm
    ],
)
def test_the_stated_accuracy_covers_what_was_moved(size, move, least):
    """Corners that rounding has put beside their planes are moved back into them, and the volume changes with them. Of plain
    numbers nothing is moved, and the volume is exact."""
    sheet, far = box("sheet", (0, 0, 0), size), box("far", (130, 0, 0), (135, 5, 5))
    plain = call("mesh.boolean_exact", a=sheet, b=far, op="union")
    assert plain.accuracy == {"rel": 1e-12} and plain.data["volume_mm3"] == pytest.approx(
        math.prod(size) + 125, rel=1e-15
    )
    stated = []
    for turn in ((20, 35, 10), (-67, -32, -83), (65, 32, -10), (5, 22, 88)):
        a, b = (in_twelve_digits(turned(part, turn, move)) for part in (sheet, far))
        result = call("mesh.boolean_exact", a=a, b=b, op="union")
        wrong = abs(Fraction(result.data["volume_mm3"]) / (enclosed(a) + enclosed(b)) - 1)
        assert wrong <= result.accuracy["rel"], (float(wrong), result.accuracy)
        stated.append(result.accuracy["rel"])
    assert least < max(stated) < 1000 * least


def test_the_stated_accuracy_covers_a_corner_that_goes():
    """In the middle of two edges of a sheet a corner stands out by less than what counts as flat, 1.35e-9 mm here. It is merged
    with a neighbour before the cut, which may move the surface by as much. So that is the least that has to be stated."""
    from cad_for_ai.kernel.mesh import MeshModel

    outline = [(0, 0), (50, -(2.0**-31)), (100, 0), (100, 1), (0, 1)]
    tris = [t for k in range(5) for t in ((k, (k + 1) % 5, 5 + (k + 1) % 5), (k, 5 + (k + 1) % 5, 5 + k))]
    tris += [t for k in range(3) for t in ((4, k + 1, k), (9, 5 + k, 6 + k))]
    sheet = MeshModel.from_arrays(np.array([(x, y, z) for z in (0, 100) for x, y in outline], float), np.array(tris))
    far = box("far", (130, 0, 0), (135, 5, 5))
    result = call("mesh.boolean_exact", a=sheet, b=far, op="union")
    wrong = abs(Fraction(result.data["volume_mm3"]) / (enclosed(sheet) + enclosed(far)) - 1)
    assert result.models["out"].tris() == 24 and 1e-11 < wrong
    assert max(wrong, 1.35e-9 * (20400 + 150) / 10125) <= result.accuracy["rel"] < 1e-8


def in_single_precision(model):
    """The corners rounded to 7 digits, as in an STL file."""
    from cad_for_ai.kernel.mesh import MeshModel

    verts, tris, labels = model.arrays()
    return MeshModel.from_arrays(verts.astype(np.float32), tris, labels, model.names)


def test_numbers_of_single_precision():
    """A tilted cut on parts whose corners were rounded."""
    plate = turned(primitive(shape="box", size_mm=[40, 30, 10], feature="plate"), (0, 0, 17))
    plate = in_single_precision(plate)
    pin = primitive(shape="cylinder", r_mm=5, h_mm=30, segments=32, feature="pin")
    pin = in_single_precision(turned(pin, (20, 35, 10)))
    for op in ("cut", "union", "intersect"):
        exact, plain = (call(o, a=plate, b=pin, op=op) for o in ("mesh.boolean_exact", "mesh.boolean"))
        assert exact.data["volume_mm3"] == pytest.approx(plain.data["volume_mm3"], rel=1e-11) and solid(exact)


def plate_with_bosses(turn):
    """A plate with four bosses, and a block that takes them off, flush with the plate, out of STL files."""
    plate = primitive(shape="box", size_mm=[60, 60, 5], feature="plate")
    for x, y in product((-18, 18), repeat=2):
        boss = primitive(shape="cylinder", r_mm=5, h_mm=13, segments=32, feature="boss").translate((x, y, 4))
        plate = call("mesh.boolean", a=plate, b=boss, op="union").models["out"]
    block = box("block", (-30, -30, 2.5), (30, 30, 10.5))
    return tuple(in_single_precision(turned(part, turn)) for part in (plate, block))


@pytest.mark.parametrize("turn", [(20, 35, 10), (-63, 14, 39), (-82, -84, -89), (50, 89, 82)])
def test_films_that_rounding_leaves_are_no_bodies(turn):
    """With 7 digits the faces miss each other by some millionths of a mm, now this way, now that way. What is left between them is
    taken out and named, as by mesh.boolean. The volume holds it still."""
    plate, block = plate_with_bosses(turn)
    reply = envelope("mesh.boolean_exact", a=plate, b=block, op="cut")
    assert reply["data"]["bodies"] == 1 and reply["data"]["volume_mm3"] == pytest.approx(18000, rel=1e-6)
    (warning,) = reply["warn"]
    assert warning["code"] == "W_SLIVERS_REMOVED" and " film" in warning["msg"]
    result = call("mesh.boolean_exact", a=plate, b=block, op="cut")
    mesh = solid(result)
    assert result.data["volume_mm3"] == pytest.approx(mesh.volume_mm3(), rel=1e-6)
    assert not any(name.startswith("boss.side") for name in mesh.names.names())


def test_a_film_of_full_numbers_is_no_body():
    """A block is cut away but for 4.8e-7 mm. After a turn all digits of the corners count, so that this is no rounding, but what is
    that thin encloses nothing (check.solid)."""
    turn, film = (20, 35, 10), 2.0**-21
    a = bodies("a", ((0, 0, 0), (9, 9, 9)), ((20, 0, 0), (29, 9, 9)), turn=turn)[0]
    b = turned(box("b", (20 + film, -1, -1), (30, 10, 10)), turn)
    result = call("mesh.boolean_exact", a=a, b=b, op="cut")
    assert result.data == {"volume_mm3": pytest.approx(729 + 81 * film, rel=1e-12), "bodies": 1}
    assert solid(result).volume_mm3() == pytest.approx(729, rel=1e-12)


@pytest.mark.parametrize("turn", [(-30, -13, -64), (12, 50, -16), (-75, -34, 43), (-19, -68, 50)])
def test_parts_from_stl_files_that_touch_do_not_collide(turn):
    """A block of 20 mm upon a plate of 180 mm. Rounding gives them a wedge in common, up to 1e-5 mm thick. The reply has its
    volume, but no body, and says what it is."""
    a, b = box("a", (0, 0, 0), (180, 180, 60)), box("b", (150, 150, 60), (170, 170, 80))
    a, b = (in_single_precision(turned(part, turn)) for part in (a, b))
    reply = envelope("mesh.boolean_exact", a=a, b=b, op="intersect")
    (warning,) = reply["warn"]
    assert 0 < reply["data"]["volume_mm3"] < 400 * 2e-5 and reply["data"]["bodies"] == 0
    assert warning["code"] == "W_BODIES_FAULTY" and "no more than 1 film too thin for a body" in warning["msg"]


@pytest.mark.parametrize("away", [0, 2**20])
def test_a_thin_body_is_no_film(away):
    """A leaf of 1/8 mm beside a block stays, also a kilometre from the origin, where an STL file could not hold it: its numbers
    are exact."""
    a, _ = bodies("a", ((0, 0, 0), (20, 20, 20)), ((30, 0, 0), (31, 10, 10)))
    a = a.evolve(
        manifold=a.manifold.warp_batch(lambda p: np.where(p == [31, -1, -1], [30.125, 0, 0], p) + [away, 0, 0])
    )
    reply = envelope("mesh.boolean_exact", a=a, b=box("b", (away - 5, -5, -5), (away + 5, 5, 25)), op="cut")
    assert reply["data"] == {"volume_mm3": 8000 - 500 + 12.5, "bodies": 2} and "warn" not in reply


def slab_with_bore(low=0.0):
    """A slab with a bore of eight sides that touches the underside, or breaks through by `low`, and a block in the bore
    that cuts 0.14 mm into its wall. They have a wedge 12 mm long in common: a triangle between the corner of the block at
    y = -3, z = -4.75 and the wall, which goes from y = -2.83, z = -4.83 to y = -4, z = -2. Its volume comes last."""
    from cad_for_ai.kernel.mesh import MeshModel

    slab = primitive(shape="box", size_mm=[40, 30, 12])
    bore = turned(primitive(shape="cylinder", r_mm=4, h_mm=20, segments=8), (0, 90, 0)).translate((0, 0, -2 - low))
    (verts, tris, labels), (inner, sides, walls) = slab.arrays(), bore.arrays()
    tris, labels = np.vstack([tris, sides[:, ::-1] + len(verts)]), np.concatenate([labels, walls + labels.max()])
    part = MeshModel.from_arrays(np.vstack([verts, inner]), tris, labels)
    slope = math.sqrt(2) - 1
    wide = 3 - 2 * math.sqrt(2) - (2 * math.sqrt(2) - 2.75) * slope
    return part, box("block", (-3.5, -3, -4.75), (8.5, 2, -3.75)), 12 * wide**2 / slope / 2


def test_a_narrow_wedge_in_single_precision():
    """Of so little volume, a mesh without needless corners would lose too large a share."""
    slab, block, volume = slab_with_bore()
    for turn in ((8, 56, -1), (88, -7, 48), (85, -57, -11), (69, 40, 21), (50, 89, 82), (58, 10, 75), (-67, 51, -25)):
        a, b = (in_single_precision(turned(part, turn)) for part in (slab, block))
        exact = call("mesh.boolean_exact", a=a, b=b, op="intersect")
        assert exact.data["volume_mm3"] == pytest.approx(volume, rel=1e-4) and solid(exact, thin=True)


def test_a_bore_that_breaks_through_by_a_hair():
    """As after rounding to single precision. The slab crosses itself, and the kernel takes the bore for a body that is
    inside out. What does not hold that place is right all the same."""
    slab, block, volume = slab_with_bore(2.0**-20)
    assert [m.volume() > 0 for m in slab.body_manifolds()] == [True, False]
    common = call("mesh.boolean_exact", a=slab, b=block, op="intersect")
    assert common.data["volume_mm3"] == pytest.approx(volume, rel=1e-4) and solid(common)
    with pytest.raises(CadError) as err:  # it is still there after the cut, and a repair does not change that
        call("mesh.boolean_exact", a=slab, b=block, op="cut")
    assert err.value.code == "E_MODEL_INVALID" and "self-intersecting" in err.value.msg
    assert "mesh.boolean" in err.value.fix
    # a foot that fills the lowest millimetre of the bore: 2.41 of its 45.3 mm2
    foot, left = box("foot", (-22, -17, -8), (22, 17, -5)), 32 * math.sqrt(2) - 1 / (math.sqrt(2) - 1)
    whole = call("mesh.boolean_exact", a=foot, b=slab, op="union")
    volume = 40 * 30 * 12 + 44 * 34 * 3 - 40 * 30 - 20 * left
    assert whole.data["volume_mm3"] == pytest.approx(volume, rel=1e-7) and solid(whole)


@pytest.mark.parametrize("turn", [(0, 0, 0), (26, 14, 39)])
def test_openings_of_a_hair_are_closed(turn):
    """The bore breaks through by 1e-9 mm, as in a file that holds twelve digits. check.solid finds nothing wrong with the slab.
    Blocks that end where it crosses itself leave openings of that width between the faces."""
    slab, bore = slab_with_bore(2.0**-30)[0], 32 * math.sqrt(2)
    assert call("check.solid", model=slab).data["valid"]
    for low, high, common in (
        ((0, -25, -25), (50, 25, 25), 20 * 30 * 12 - 10 * bore),  # half of it
        ((-25, -25, -6), (25, 25, -2), 40 * 30 * 4 - 20 * bore / 2),  # from the underside to the middle of the bore
        ((-25, -25, -10), (25, 25, -6), 0),  # below it
    ):
        whole, block = 40 * 30 * 12 - 20 * bore, math.prod(p - q for p, q in zip(high, low))
        a, b = turned(slab, turn), turned(box("block", low, high), turn)
        for op, volume in (("union", whole + block - common), ("cut", whole - common), ("intersect", common)):
            if volume:
                mesh, found = quick(a, b, op)
                assert found == pytest.approx(volume, abs=1e-6) == mesh.volume_mm3(), (low, op)
            else:  # what is left is a strip 5e-9 mm wide
                with pytest.raises(CadError) as err:
                    quick(a, b, op)
                assert err.value.code == "E_GEOM_EMPTY" and "what is left is a film" in err.value.msg
        if not any(turn):
            assert all(solid(call("mesh.boolean_exact", a=slab, b=b, op=op)) for op in ("union", "cut"))


def test_an_operand_with_a_strip_of_no_width():
    """Models that an older version has stored have such strips. This cube has one across its top, 1e-15 mm wide and turned
    over at one end. It is taken out before the cut."""
    from cad_for_ai.kernel.mesh import MeshModel

    e = 2.0**-50
    corners = [(0, 0, 0), (8, 0, 0), (8, 8, 0), (0, 8, 0), (0, 0, 8), (8, 0, 8), (8, 8, 8), (0, 8, 8)]
    # 8 and 9 in front, 10 and 11 behind, where they are crossed over
    corners += [(3 - e, 0, 8), (3 + e, 0, 8), (3 + e, 8, 8), (3 - e, 8, 8)]
    tris = [(0, 2, 1), (0, 3, 2), (1, 2, 6), (1, 6, 5), (3, 0, 4), (3, 4, 7)]  # bottom, right, left
    tris += [(0, 1, 5), (0, 5, 9), (0, 9, 8), (0, 8, 4)]  # front
    tris += [(2, 3, 7), (2, 7, 10), (2, 10, 11), (2, 11, 6)]  # behind
    tris += [(4, 8, 10), (4, 10, 7), (8, 9, 11), (8, 11, 10), (9, 5, 6), (9, 6, 11)]  # top, the strip in the middle
    cube = MeshModel.from_arrays(np.array(corners, float), np.array(tris))
    bar = turned(box("bar", (-2, -2, -10), (2, 2, 10)), (20, 35, 10), (3, 4, 6))
    for op in ("cut", "union", "intersect"):
        exact, plain = (
            call(o, a=a, b=bar, op=op)
            for o, a in (("mesh.boolean_exact", cube), ("mesh.boolean", box("c", (0, 0, 0), (8, 8, 8))))
        )
        assert exact.data["volume_mm3"] == pytest.approx(plain.data["volume_mm3"], rel=1e-11) and solid(exact)


def test_an_operand_without_extent():
    """A body whose corners all lie in one point or on one line, as a bad file may hold it, changes nothing."""
    from cad_for_ai.kernel.mesh import MeshModel

    cube = box("cube", (0, 0, 0), (4, 4, 4))
    verts, tris, _ = cube.arrays()
    for shape in ((0, 0, 0), (1, 0, 0)):
        nothing = MeshModel.from_arrays(verts * shape + 1, tris)
        for op in ("cut", "union"):
            assert call("mesh.boolean_exact", a=cube, b=nothing, op=op).data == {"volume_mm3": 64, "bodies": 1}
        with pytest.raises(CadError) as err:
            call("mesh.boolean_exact", a=nothing, b=cube, op="cut")
        assert err.value.code == "E_GEOM_EMPTY"
    # a needle that a cut of an older version has left beside the cube, 2e-15 mm thick
    p, q = np.array((7.3, 6, 6)), np.array((2.7, 2.7, 7.3))
    needle = [p, q, p + (q - p) / 3 + (0, 2.0**-49, 0), p + (q - p) * 2 / 3 + (0, 0, 2.0**-49)]
    sides = np.array([(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]) + len(verts)
    pair = MeshModel.from_arrays(np.vstack([verts, needle]), np.vstack([tris, sides]))
    block = box("block", (2, 2, 2), (5, 6, 7))
    for op, volume in (("cut", 56), ("union", 116), ("intersect", 8)):
        assert call("mesh.boolean_exact", a=pair, b=block, op=op).data == {"volume_mm3": volume, "bodies": 1}


def test_what_a_refusal_says():
    """Which operand is broken, where a solid would touch itself, and that next to nothing is left."""
    from cad_for_ai.kernel.mesh import MeshModel

    a = box("a", (0, 0, 0), (2, 2, 2))
    beside = box("b", (2, 2, 0), (4, 4, 2))
    # the exact arithmetic knows the contact, whatever the check says about the mesh
    with pytest.raises(CadError) as err:
        quick(a, beside, "union", flaw=lambda model: None if model in (a, beside) else "self-intersecting")
    contact = "the result would touch itself along an edge only, at [2.0, 2.0, 1.0]. The exact volume is 16 mm3"
    assert err.value.msg == contact and "leave a gap" in err.value.fix
    # both kernels have found the volume, so that it is stated also when there is no mesh for it
    beyond = box("b", (1, 1, 1), (4, 4, 4))
    with pytest.raises(CadError) as err:
        quick(a, beyond, "union", flaw=lambda model: None if model in (a, beyond) else "self-intersecting")
    assert err.value.code == "E_GEOM_OP_FAILED" and "move one part" in err.value.fix
    text = "the mesh of the result is not valid at [7.0, 8.0, 9.0]: self-intersecting. The exact volume is 34 mm3"
    assert err.value.msg == text
    # what the check has against the simplified mesh is not settled by the mesh as it was before
    words = iter(["self-intersecting"] * 2)
    with pytest.raises(CadError) as err:
        quick(a, beside, "union", flaw=lambda model: next(words, None))
    assert "an edge only, at [2.0, 2.0, 1.0]" in err.value.msg
    with pytest.raises(CadError) as err:
        quick(a, beside.translate((5, 0, 0)), "union", flaw=lambda model: "self-intersecting")
    assert err.value.msg == "a is not a valid solid at [7.0, 8.0, 9.0]: self-intersecting"
    verts, tris, _ = a.arrays()
    crossing = MeshModel.from_arrays(np.vstack([verts, verts + 1]), np.vstack([tris, tris + len(verts)]))
    away, across = a.translate((9, 0, 0)), box("c", (0, 0, 0), (3, 3, 3))
    outer, faces, _ = across.arrays()
    inward = MeshModel.from_arrays(np.vstack([outer, verts + 5]), np.vstack([faces, tris[:, ::-1] + len(outer)]))
    for op, params, name, why in (
        ("cut", {"a": crossing, "b": away}, "a", "self-intersecting"),
        ("intersect", {"a": across, "b": crossing}, "b", "self-intersecting"),
        ("union", {"a": away, "b": inward}, "b", "the body at [6.0, 6.0, 6.0] is inside out"),
    ):
        with pytest.raises(CadError) as err:
            call("mesh.boolean_exact", **params, op=op)
        assert err.value.code == "E_MODEL_INVALID" and err.value.param == name and "mesh.repair" in err.value.fix
        assert err.value.msg.startswith(f"{name} is not a valid solid") and why in err.value.msg
    tilted = turned(primitive(shape="box", size_mm=[10, 10, 10]), (26, 14, 39))
    with pytest.raises(CadError) as err:
        call("mesh.boolean_exact", a=tilted, b=tilted.translate((3e-10, 1e-10, 2e-10)), op="cut")
    assert err.value.code == "E_GEOM_EMPTY" and "film of" in err.value.msg
    # as thin as the rounding of an STL file, if no mesh holds it
    skin = a.translate((2.0 - 2.0**-23, 0, 0))
    assert quick(a, skin, "intersect")[1] == 4 * 2.0**-23
    with pytest.raises(CadError) as err:
        quick(a, skin, "intersect", flaw=lambda model: None if model in (a, skin) else "self-intersecting")
    assert err.value.code == "E_GEOM_EMPTY" and "a film of 4.77e-07 mm3" in err.value.msg


def test_the_way_out_for_a_broken_operand():
    """mesh.repair unites bodies that overlap, and the cut works. A surface that crosses itself it leaves as it is. mesh.boolean
    takes that one, but counts twice what overlaps in it: the error says so instead of sending somebody to a wrong number."""
    pair, block = bodies("pair", ((0, 0, 0), (4, 4, 4)), ((2, 2, 2), (6, 6, 6)))[0], box("block", (2, 2, 2), (3, 3, 4))
    with pytest.raises(CadError) as err:
        call("mesh.boolean_exact", a=pair, b=block, op="intersect")
    assert err.value.code == "E_MODEL_INVALID" and err.value.fix == "repair it with mesh.repair"
    pair = call("mesh.repair", model=pair).models["out"]
    assert call("mesh.boolean_exact", a=pair, b=block, op="intersect").data["volume_mm3"] == 2
    crossed, block = ring(3), box("block", (0.5, -9, -1), (2.5, -7, 1))
    # with a film beside it, which encloses nothing and which mesh.repair leaves alone, too
    flat = loose("flat", crossed.manifold, box("film", (0, 0, 9), (1, 1, 9 + 2.0**-24)).manifold)
    for a in (crossed, call("mesh.repair", model=crossed).models["out"], flat):
        with pytest.raises(CadError) as err:
            call("mesh.boolean_exact", a=a, b=block, op="intersect")
        assert err.value.code == "E_MODEL_INVALID" and "mesh.repair does not help" in err.value.fix
        assert err.value.fix.endswith("use mesh.boolean, which counts twice what overlaps in it")
    assert call("mesh.boolean", a=crossed, b=block, op="intersect").data["volume_mm3"] == pytest.approx(2 * 8)


def test_a_small_overlap_is_not_called_empty():
    """Two parts of 1,600 mm3 share two posts of 1/64 x 1/64 x 1 mm that meet at an edge only. When the check does not
    take them for a solid, the answer is not that nothing is left: someone may be looking for a collision."""
    s = 1 / 64
    posts = [box("p", (0, 0, 0), (s, s, 1)), box("q", (s, s, 0), (2 * s, 2 * s, 1))]
    a = call("mesh.boolean", a=box("a", (-40, s, 0), (s, 40, 1)), b=posts, op="union").models["out"]
    b = call("mesh.boolean", a=box("b", (s, -40, 0), (40, s, 1)), b=posts, op="union").models["out"]
    with pytest.raises(CadError) as err:
        quick(a, b, "intersect", flaw=lambda model: None if model in (a, b) else "non-manifold")
    assert err.value.code == "E_GEOM_OP_FAILED" and "an edge only, at [0.015625, 0.015625, 0.5]" in err.value.msg
    assert err.value.msg.endswith(f"The exact volume is {2 * s * s:.6g} mm3")


def test_colours_stay_on_their_faces():
    """A red plate with a yellow top and a blue bar, whose list of materials begins with one that it does not use: every
    face of the result has the colour it had, the walls that the bar leaves in the plate too, as after mesh.boolean."""
    from cad_for_ai.kernel.mesh import Material

    red, yellow, blue = (
        Material(n, (*rgb, 1.0)) for n, rgb in (("red", (1, 0, 0)), ("yellow", (1, 1, 0)), ("blue", (0, 0, 1)))
    )
    plate, bar = box("plate", (0, 0, 0), (20, 20, 5)), box("bar", (5, 5, -5), (9, 9, 10))
    names = plate.names.copy()
    names.set_material([i for i, _ in names.items()], 0)
    names.set_material(names.ids("plate.top"), 1)
    plate = plate.evolve(names=names, materials=(red, yellow))
    names = bar.names.copy()
    names.set_material([i for i, _ in names.items()], 1)
    bar = bar.evolve(names=names, materials=(Material("grey"), blue))

    def colours(mesh):
        return {n: mesh.materials[mesh.names.material(i)].name for i, n in mesh.names.items()}

    for op in ("union", "cut", "intersect"):
        exact, plain = (call(o, a=plate, b=bar, op=op).models["out"] for o in ("mesh.boolean_exact", "mesh.boolean"))
        found = colours(exact)
        assert found == colours(plain) and set(found.values()) == {"red", "yellow", "blue"}
        assert all(
            colour == ("blue" if n.startswith("bar") else "yellow" if n == "plate.top" else "red")
            for n, colour in found.items()
        )


def test_lost_vertex_data_is_named():
    """Texture coordinates and vertex colours do not go through the exact arithmetic: the warning names those there are."""
    cube, _ = fixture_model("cube")
    verts, tris, labels = cube.arrays()
    from cad_for_ai.kernel.mesh import MeshModel

    uv = MeshModel.from_arrays(verts, tris, labels, cube.names, props=verts[:, :2] / 10, prop_names=("u", "v"))
    tint = np.ones((len(verts), 4))
    tinted = MeshModel.from_arrays(verts, tris, labels, cube.names, props=tint, prop_names=("r", "g", "b", "a"))
    moved = cube.translate((5, 0, 0))
    for a, b, lost in ((uv, moved, "uv"), (moved, tinted, "color"), (uv, tinted.translate((5, 0, 0)), "color, uv")):
        (warning,) = envelope("mesh.boolean_exact", a=a, b=b, op="union")["warn"]
        assert warning["code"] == "W_ATTRIBUTES_LOST" and f"dropped: {lost}" in warning["msg"]
        # the other operation is named only where it helps: it refuses two parts with different data
        try:
            kept = bool(call("mesh.boolean", a=a, b=b, op="union").models["out"].props)
        except CadError:
            kept = False
        assert ("mesh.boolean keeps it" in warning["msg"]) == kept == (lost != "color, uv")
    assert "warn" not in envelope("mesh.boolean_exact", a=cube, b=moved, op="union")


def test_a_colour_that_a_union_covers_is_named():
    """A red bar sunk into a white plate without a pocket for it, flush with the top: a union makes one body of the two, and
    the face of the plate is the one that is left. A blue pin keeps its colour, as far as it sticks out."""
    from cad_for_ai.kernel.mesh import Material

    colours = {
        n: Material(n, (*rgb, 1.0)) for n, rgb in (("white", (1, 1, 1)), ("red", (1, 0, 0)), ("blue", (0, 0, 1)))
    }

    def painted(model, *used):
        names = model.names.copy()
        for k, label in enumerate(sorted(i for i, _ in names.items())):
            names.set_material([label], min(k, len(used) - 1))
        return model.evolve(names=names, materials=tuple(colours[n] for n in used))

    part = painted(bodies("part", ((0, 0, 0), (40, 30, 6)), ((15, 13, 4), (25, 17, 6)))[0], "white", "red")
    pin, inside = (painted(box("pin", (30, 20, 2), (34, 24, top)), "blue") for top in (12, 5))
    for b, lost in ((pin, ["red"]), (inside, ["red", "blue"])):
        reply = envelope("mesh.boolean_exact", a=part, b=b, op="union")
        (warning,) = reply["warn"]
        assert warning["code"] == "W_ATTRIBUTES_LOST" and f"material {', '.join(lost)} is left" in warning["msg"]
        assert reply["data"]["volume_mm3"] == 40 * 30 * 6 + (16 * 6 if b is pin else 0)
    # what a cut takes away, and what lies outside of an intersection, goes as it should
    pair = painted(bodies("pair", ((0, 0, 0), (9, 9, 9)), ((20, 0, 0), (29, 9, 9)))[0], "white", "red")
    for op, low in (("cut", 19), ("intersect", -1)):
        tool = painted(box("tool", (low, -1, -1), (low + 11, 10, 10)), "blue")
        reply = envelope("mesh.boolean_exact", a=pair, b=tool, op=op)
        assert reply["data"] == {"volume_mm3": 729, "bodies": 1} and "warn" not in reply
