"""Dowels of print.split_for_bed: real holes on both sides of every cut, one joint per pair of solid bodies, two dowels
far apart in it, and a word about everything that does not hold."""

import itertools
import math

import manifold3d
import numpy as np
import pytest
import shapely

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.testing import call, envelope

R_HOLE = 1.65  # the default 3 mm dowel with 0.15 mm clearance
WALL = 0.75  # material asked for around a hole: a quarter of the dowel
CUBE, ROD = manifold3d.Manifold.cube, manifold3d.Manifold.cylinder


def _model(shape):
    return MeshModel.from_manifold(shape, feature="p")


def _rod(axis, centre, r, half):
    turn = ((0, 90, 0), (-90, 0, 0), (0, 0, 0))["xyz".index(axis)]
    return ROD(2 * half, r, r, 96, center=True).rotate(turn).translate(tuple(centre))


def _split(shape, **params):
    """The result of a split with dowels, after every pin was found to have a real hole in both of its parts: the pin
    goes in without touching, and the hole has material all round it. Pin rows per cut."""
    result = call("print.split_for_bed", model=_model(shape), joint="dowel", **params)
    per_cut = {row[0]: [] for row in result.data["cuts"]["rows"]}
    for row in result.data["pins"]["rows"]:
        name, a, b, axis, centre, diameter, length, depth, _gap = row
        (cut,) = [
            c for c in result.data["cuts"]["rows"] if c[1] == axis and abs(c[2] - centre["xyz".index(axis)]) < 1e-6
        ]
        per_cut[cut[0]].append(row)
        assert result.models[name].bbox()[1][2] == pytest.approx(length)
        pin = _rod(axis, centre, diameter / 2, length / 2)
        ring = _rod(axis, centre, R_HOLE + WALL, depth) - _rod(axis, centre, R_HOLE + 1e-3, depth + 1)
        for part in (result.models[a].manifold, result.models[b].manifold):
            assert (part ^ pin).volume() == pytest.approx(0, abs=1e-6)
            assert (part ^ ring).volume() == pytest.approx(ring.volume() / 2, rel=2e-3)
    return result, per_cut


def _joints(result):
    """Pairs of parts whose boxes share a face."""
    boxes = {k: np.asarray(m.bbox()) for k, m in result.models.items() if k.startswith("part")}
    pairs = set()
    for a, b in itertools.combinations(boxes, 2):
        common = np.minimum(boxes[a][1], boxes[b][1]) - np.maximum(boxes[a][0], boxes[b][0])
        if sorted(common > 1) == [False, True, True] and common.min() > -1e-6:
            pairs.add((a, b))
    return pairs


@pytest.mark.parametrize("axis", [0, 1, 2])
@pytest.mark.parametrize(
    ("length", "centred", "cuts"), [(650, True, 2), (700, True, 2), (755, False, 2), (330, False, 1)]
)
def test_every_cut_of_a_bar_gets_two_dowels(axis, length, centred, cuts):
    """36 x 36 bars along x, y and z whose cuts lie at positions no float holds exactly (-108.33.., 251.66..): the piece
    above such a cut starts a rounding error below it and was taken for a piece on the same side."""
    size = [36, 36, 36]
    size[axis] = length
    result, per_cut = _split(CUBE(tuple(size), centred))
    if axis == 2 and length > 750:
        cuts = 3  # the bed is 220 mm wide, the printer 250 mm high
    assert [len(rows) for rows in per_cut.values()] == [2] * cuts
    assert f"{2 * cuts} dowels" in result.summary


@pytest.mark.parametrize(("size", "deg"), [((700, 33, 14), 3), ((620, 50, 20), 21), ((620, 50, 20), 45)])
def test_turned_bars(size, deg):
    """Bars that lie at an angle: both cuts of the first and one of the others had no dowel at all."""
    a = math.radians(deg)
    turn = np.array([[math.cos(a), -math.sin(a), 0, 0], [math.sin(a), math.cos(a), 0, 0], [0, 0, 1, 0]])
    result, per_cut = _split(CUBE(size, True).transform(turn))
    assert len(per_cut) >= 2 and all(len(rows) >= 2 for rows in per_cut.values())
    assert {tuple(row[1:3]) for row in result.data["pins"]["rows"]} >= {
        (f"part{i}", f"part{i + 1}") for i in range(1, len(per_cut))
    }


def test_every_pair_of_tiles_is_joined():
    """A 650 x 500 x 15 plate becomes 3 x 3 tiles: 12 joints of two dowels each, and none between tiles that only meet in
    a corner."""
    result, _ = _split(CUBE((650, 500, 15), True))
    pairs = [tuple(row[1:3]) for row in result.data["pins"]["rows"]]
    assert result.data["parts"] == 9 and len(_joints(result)) == 12
    assert set(pairs) == _joints(result) and len(pairs) == 24
    assert result.data["bodies"] == [1] * 9


def _legs(left, right, thick=20):
    """A U: two legs of the given widths (x 0 .. left and 120 - right .. 120), 300 mm long, on a 60 mm wide base."""
    legs = CUBE((left, 300, thick)) + CUBE((right, 300, thick)).translate((120 - right, 0, 0))
    return CUBE((120, 60, thick)) + legs


@pytest.mark.parametrize(("left", "right"), [(30, 20), (30, 30), (8, 40)])
def test_every_loose_leg_gets_its_own_dowels(left, right):
    """The cut leaves both legs of a U as loose bodies in one part. Each gets two dowels, and the reply says that the part
    is two bodies, in the summary and in a warning."""
    result, per_cut = _split(_legs(left, right))
    (rows,) = per_cut.values()
    at = sorted(row[4][0] for row in rows)
    assert len(at) == 4 and at[1] < left and at[2] > 120 - right
    assert result.data["bodies"] == [1, 2] and result.data["parts"] == 2
    env = envelope("print.split_for_bed", model=_model(_legs(left, right)), joint="dowel")
    assert "part2 is 2 loose bodies" in env["summary"]
    assert "W_PRINT_LOOSE_BODIES" in [w["code"] for w in env["warn"]]


def test_loose_bodies_of_a_flat_cut_are_reported():
    env = envelope("print.split_for_bed", model=_model(_legs(30, 20)))
    assert env["data"]["bodies"] == [1, 2] and "part2 is 2 loose bodies" in env["summary"]
    assert [w["code"] for w in env["warn"]] == ["W_PRINT_LOOSE_BODIES"]
    whole = envelope("print.split_for_bed", model="fixture:box:x_mm=400,y_mm=40,z_mm=10")
    assert whole["data"]["bodies"] == [1, 1] and "warn" not in whole


def _from_stl(shape, deg=0):
    """The shape as an STL file holds it, with its corners in single precision, turned by deg in the file and back after
    it: a face across an axis then lies up to 2e-5 mm beside its place, and with a turn it is no longer quite flat."""
    turned = shape.rotate((0, 0, deg))
    return turned.warp_batch(lambda points: points.astype(np.float32).astype(np.float64)).rotate((0, 0, -deg))


@pytest.mark.parametrize("deg", [0, 30, 45])
@pytest.mark.parametrize("prongs_up", [True, False])
def test_a_fork_from_an_stl_file_that_is_cut_at_its_shoulder(prongs_up, deg):
    """A block and three prongs of the same length, so the cut runs along the shoulder. In single precision the shoulder
    can stand a few 1e-6 mm beyond the cut: a film of the block then joined the loose prongs, and the middle one got no
    dowel and no word."""
    prongs = [CUBE((191, 20, 18)).translate((189, y, 0)) for y in (0, 65, 130)]
    fork = CUBE((190, 150, 18)) + manifold3d.Manifold.batch_boolean(prongs, manifold3d.OpType.Add)
    if not prongs_up:
        fork = fork.mirror((1, 0, 0))
    count = 0
    for x in (0, 10.1, 33.7, -5.3, 71.9):  # the rounding of the shoulder goes either way
        shape = _from_stl(fork.translate((x, 5.3, 0)), deg)
        result, per_cut = _split(shape)
        (rows,) = per_cut.values()
        at = sorted(row[4][1] - 5.3 for row in rows)
        assert len(at) == 6 and at[1] < 20 and 65 < at[2] <= at[3] < 85 and 130 < at[4]
        assert result.data["bodies"] == ([1, 3] if prongs_up else [3, 1])
        level = result.data["cuts"]["rows"][0][2]
        count += level != (shape.bounding_box()[0] + shape.bounding_box()[3]) / 2
    assert count  # at least one of them needed the cut to move


def _bars(*rects):
    """The section of a profile (y0, z0, y1, z1 rectangles) and the profile 400 mm long along x."""
    solid = manifold3d.Manifold()
    for y0, z0, y1, z1 in rects:
        solid += CUBE((400, y1 - y0, z1 - z0)).translate((-200, y0, z0))
    return shapely.union_all([shapely.box(*rect) for rect in rects]), solid


def _tube(outer, inner):
    ring = shapely.Point(0, 0).buffer(outer, quad_segs=24).difference(shapely.Point(0, 0).buffer(inner, quad_segs=24))
    return ring, (ROD(400, outer, outer, 96) - ROD(402, inner, inner, 96).translate((0, 0, -1))).rotate(
        (0, 90, 0)
    ).translate((-200, 0, 0))


PROFILES = {
    "flat 60 x 10": _bars((0, 0, 60, 10)),
    "L 60 x 60 x 8": _bars((0, 0, 60, 8), (0, 0, 8, 60)),
    "T 60 x 50 x 8": _bars((0, 0, 60, 8), (26, 0, 34, 50)),
    "I 60 x 60 x 8": _bars((0, 0, 60, 8), (0, 52, 60, 60), (26, 0, 34, 60)),
    "channel 60 x 40 x 8": _bars((0, 0, 60, 8), (0, 0, 8, 40), (52, 0, 60, 40)),
    "stair": _bars((0, 0, 60, 15), (0, 0, 20, 30)),
    "square tube 80, wall 6": _bars((0, 0, 80, 6), (0, 74, 80, 80), (0, 0, 6, 80), (74, 0, 80, 80)),
    "open box 200 x 100, wall 6": _bars((0, 0, 200, 6), (0, 0, 6, 100), (194, 0, 200, 100)),
    "tube d120, wall 10": _tube(60, 50),
    "pipe d60, bore 40": _tube(30, 20),
    "square 12 x 12": _bars((0, 0, 12, 12)),
}


@pytest.mark.parametrize("name", PROFILES)
def test_two_dowels_far_apart(name):
    """One cut through usual profiles: two dowels, so the halves cannot turn about one, at least half as far apart as any
    two safe places of the section are (most of them had one dowel, or two next to each other)."""
    section, solid = PROFILES[name]
    _, per_cut = _split(solid)
    (rows,) = per_cut.values()
    assert len(rows) == 2
    places = np.array([[row[4][1], row[4][2]] for row in rows])
    safe = section.buffer(-(R_HOLE + WALL))
    corners = shapely.get_coordinates(safe.convex_hull)
    most = max(math.dist(p, q) for p in corners for q in corners)
    assert math.dist(*places) >= max(0.45 * most, 2 * (R_HOLE + WALL))
    assert all(section.exterior.distance(shapely.Point(p)) >= R_HOLE + WALL - 1e-6 for p in places)


@pytest.mark.parametrize(("name", "thick"), [("L 60 x 60 x 8", 8), ("stair", 15), ("tube d120, wall 10", 10)])
def test_dowels_sit_deep_in_the_material(name, thick):
    """Not in the farthest corners with the least wall round them: at least half way from there to the middle of the wall."""
    section, solid = PROFILES[name]
    _, per_cut = _split(solid)
    ((*rows,),) = per_cut.values()
    least = R_HOLE + WALL
    for row in rows:
        depth = section.boundary.distance(shapely.Point(row[4][1], row[4][2]))
        assert depth >= least + 0.5 * (thick / 2 - least)


@pytest.mark.parametrize("deg", [30, 50])
@pytest.mark.parametrize("name", PROFILES)
def test_two_dowels_in_a_turned_profile(name, deg):
    """The same profiles at an angle to the bed. Their upright walls slant away behind the cut and lose the room for a
    dowel, the flat ones keep it: still two dowels between any two parts that touch, and no word about a joint that could
    turn."""
    solid = PROFILES[name][1].rotate((0, 0, deg))
    result, _ = _split(solid)
    pairs = [tuple(row[1:3]) for row in result.data["pins"]["rows"]]
    assert sorted(pairs) == sorted([*_joints(result)] * 2)
    env = envelope("print.split_for_bed", model=_model(solid), joint="dowel")
    assert not {"W_PRINT_ONE_DOWEL", "W_PRINT_NO_DOWEL"} & {w["code"] for w in env.get("warn", [])}


def test_dowels_avoid_a_bore_behind_the_cut():
    """A 60 x 20 bar with an upright bore d 12 a few mm behind the cut, right where the dowel at a quarter of the width
    would go: the dowels move aside, and both holes keep their wall over their whole depth."""
    bar = CUBE((400, 60, 20), True) - ROD(40, 6, 6, 64, center=True).translate((8, -13.8, 0))
    _, per_cut = _split(bar)
    (rows,) = per_cut.values()
    assert len(rows) == 2 and all(math.hypot(5.25 - 8, row[4][1] + 13.8) > 6 for row in rows)


def _slanted(wide, thick, deg):
    """A bar 350 mm long at an angle to the bed, and half the size (across, up) of the area in which a dowel may lie in
    its cut: the sides run away over the depth of a hole and its wall (4.5 + 0.75 mm), and the wall round the hole."""
    lean = math.radians(min(deg, 90 - deg))
    across = wide / 2 / math.cos(lean) - (4.5 + WALL) * math.tan(lean) - R_HOLE - WALL
    return CUBE((350, wide, thick), True).rotate((0, 0, deg)), across, thick / 2 - R_HOLE - WALL


@pytest.mark.parametrize("deg", [35, 40, 45, 50, 55])
@pytest.mark.parametrize(("wide", "thick", "count"), [(14, 12, 2), (14, 15, 2), (16, 12, 2), (30, 12, 2), (12, 8, 1)])
def test_a_slanted_bar_gets_the_dowels_it_has_room_for(wide, thick, count, deg):
    """The room for dowels in a slanted cut is smaller than the cut face and lies round its middle: two dowels when it is
    wide enough for two, else one in the middle with a warning."""
    bar, across, up = _slanted(wide, thick, deg)
    most = 2 * math.hypot(across, up)
    assert (most > 2 * (R_HOLE + WALL)) == (count == 2)  # the formula and the expected number agree
    _, per_cut = _split(bar)
    (rows,) = per_cut.values()
    assert len(rows) == count
    assert np.mean([row[4] for row in rows], axis=0) == pytest.approx([0, 0, 0], abs=0.01)
    if count == 2:
        assert 0.6 * most < math.dist(rows[0][4], rows[1][4]) <= most
    env = envelope("print.split_for_bed", model=_model(bar), joint="dowel")
    assert [w["code"] for w in env.get("warn", [])] == ["W_PRINT_ONE_DOWEL"] * (count == 1)


def test_a_slanted_bar_without_room_is_refused():
    """10 x 10 mm at 45 deg: within 5.25 mm of the cut the two halves have no 4.8 mm in common."""
    bar, across, _ = _slanted(10, 10, 45)
    assert across < 0
    with pytest.raises(CadError, match=r"no safe dowel location between part1 and part2 at \(0.0, 0.0, 0.0\)"):
        _split(bar)


@pytest.mark.parametrize("deg", [35, 45, 55])
def test_a_slanted_bar_that_crosses_two_cuts(deg):
    """500 x 30 x 12 at an angle becomes four parts that meet in its middle. All four joints get their dowels, though the
    holes of the first cut take room from the second."""
    result, per_cut = _split(CUBE((500, 30, 12), True).rotate((0, 0, deg)))
    joints = sorted(tuple(row[1:3]) for rows in per_cut.values() for row in rows)
    assert result.data["parts"] == 4 and len(per_cut) == 2
    assert set(joints) == _joints(result) and len(joints) == 2 * len(set(joints))


def test_both_legs_of_a_triangular_bracket_get_dowels():
    """A shelf bracket (a frame of 16 x 12 bars round a 260 x 260 triangle) is cut twice, and each cut crosses the straight
    leg and the slanted one, which are loose bodies in the middle part: two dowels in each."""
    outline = manifold3d.CrossSection([[(0, 0), (260, 0), (0, 260)]])
    frame = outline - outline.offset(-16, manifold3d.JoinType.Miter, 3.0)
    solid = manifold3d.Manifold.extrude(frame, 12)
    _, per_cut = _split(solid)
    assert [sorted(row[4][1] > 16 for row in rows) for rows in per_cut.values()] == [[False, False, True, True]] * 2
    env = envelope("print.split_for_bed", model=_model(solid), joint="dowel")
    assert [w["code"] for w in env["warn"]] == ["W_PRINT_LOOSE_BODIES"]


def test_dowels_between_bolt_holes():
    """A 400 x 120 x 12 plate with bolt holes d 8 beside the cut, two of them right where the dowels usually go. Dowels
    fit in the middle and between the outer holes (|y| < 23.6 and 36.4 .. 47.6): two, far apart."""
    bolts = [ROD(30, 4, 4, 32, center=True).translate((x, y, 0)) for x in (-7, 7) for y in (-54, -30, 30, 54)]
    plate = CUBE((400, 120, 12), True) - manifold3d.Manifold.batch_boolean(bolts, manifold3d.OpType.Add)
    _, per_cut = _split(plate)
    (rows,) = per_cut.values()
    assert sorted(math.copysign(1, row[4][1]) for row in rows) == [-1, 1]
    assert all(36.4 <= abs(row[4][1]) <= 47.6 for row in rows)
    assert "warn" not in envelope("print.split_for_bed", model=_model(plate), joint="dowel")


@pytest.mark.parametrize(("short", "solid"), [(1e-9, True), (0.01, False)])
def test_a_rounding_error_at_the_cut_is_no_gap(short, solid):
    """A piece ends a rounding error before or behind its cut. A block that ends 1e-9 mm below a cut at z 10 is solid
    right up to it, one that ends 0.01 mm below has no place for a dowel."""
    from cad_for_ai.lib.prep import divide

    block = _model(CUBE((30, 20, 10 - short)))
    assert divide._Near(block, 2, 10.0, 5.25, above=False).gaps.is_empty == solid


def test_a_frame_gets_a_dowel_in_each_side():
    """A 300 x 300 picture frame with 20 mm borders is cut twice. Each cut crosses two sides, which belong to different
    pairs of parts: two dowels in each of the four joints."""
    frame = CUBE((300, 300, 15)) - CUBE((260, 260, 17)).translate((20, 20, -1))
    result, per_cut = _split(frame)
    assert [len(rows) for rows in per_cut.values()] == [4, 4] and result.data["parts"] == 4
    for rows in per_cut.values():
        across = 0 if rows[0][3] == "y" else 1
        assert sorted(row[4][across] < 20 for row in rows) == [False, False, True, True]


def test_one_body_pair_with_two_faces_shares_its_dowels():
    """A closed 260 x 100 frame is cut once across both long sides, which stay one body on each side: one dowel per side."""
    frame = CUBE((260, 100, 20)) - CUBE((220, 60, 22)).translate((20, 20, -1))
    result, per_cut = _split(frame)
    (rows,) = per_cut.values()
    assert result.data["bodies"] == [1, 1] and sorted(row[4][1] < 20 for row in rows) == [False, True]


def test_a_single_dowel_is_reported():
    """An 8 x 8 bar holds one 3 mm dowel, in its middle: the reply says that the joint can turn about it. A 2 mm dowel
    leaves room for a second one."""
    bar = CUBE((400, 8, 8), True)
    _, per_cut = _split(bar)
    ((row,),) = per_cut.values()
    assert row[4] == pytest.approx([0, 0, 0], abs=1e-6)
    env = envelope("print.split_for_bed", model=_model(bar), joint="dowel")
    (warning,) = env["warn"]
    assert warning["code"] == "W_PRINT_ONE_DOWEL" and "between part1 and part2 at (0.0, 0.0, 0.0)" in warning["msg"]
    assert "1 dowel" in env["summary"]
    thin = envelope("print.split_for_bed", model=_model(bar), joint="dowel", dowel_mm=2)
    assert len(thin["data"]["pins"]["rows"]) == 2 and "warn" not in thin


def test_a_loose_body_without_room_is_named():
    """A fork with a 25 mm and a 4 mm prong: the thin prong has no room for a 3 mm dowel. The parts are made, and a warning
    that survives every detail level names the body without a dowel and its place (y 146 .. 150)."""
    fork = CUBE((60, 150, 20)) + CUBE((340, 25, 20)) + CUBE((340, 4, 20)).translate((0, 146, 0))
    params = {"model": _model(fork), "joint": "dowel"}
    env = envelope("print.split_for_bed", **params)
    assert len(env["data"]["pins"]["rows"]) == 2 and all(row[4][1] < 25 for row in env["data"]["pins"]["rows"])
    (msg,) = [w["msg"] for w in env["warn"] if w["code"] == "W_PRINT_NO_DOWEL"]
    assert "part1 and part2" in msg and "(170.0, 148.0, 10.0)" in msg
    assert "W_PRINT_NO_DOWEL" in envelope("print.split_for_bed", detail="summary", **params)["warn"]
    small = envelope("print.split_for_bed", dowel_mm=1.5, **params)
    assert "W_PRINT_NO_DOWEL" not in [w["code"] for w in small["warn"]]


def test_two_parts_without_room_are_named_like_a_loose_body():
    """A 300 x 300 frame with borders of 20 mm and one of 4 mm (y 296 .. 300): the thin side is cut once and joins two
    parts that meet nowhere else. The other joints keep their dowels, and a warning that survives every detail level
    names the two parts and the place."""
    frame = CUBE((300, 300, 15)) - CUBE((260, 276, 17)).translate((20, 20, -1))
    result, per_cut = _split(frame)
    pairs = [tuple(row[1:3]) for rows in per_cut.values() for row in rows]
    (bare,) = _joints(result) - set(pairs)
    assert result.data["parts"] == 4 and len(pairs) == 6
    params = {"model": _model(frame), "joint": "dowel"}
    (warning,) = envelope("print.split_for_bed", **params)["warn"]
    assert warning["code"] == "W_PRINT_NO_DOWEL"
    assert "between {} and {} at (150.0, 298.0, 7.5)".format(*bare) in warning["msg"]
    short = envelope("print.split_for_bed", detail="summary", **params)
    assert short["warn"] == ["W_PRINT_NO_DOWEL"]
    assert short["summary"] == "4 parts from 2 cuts, 6 dowels (joint without dowel)"


def test_a_cut_without_any_room_is_refused():
    """The same frame with two thin sides: one cut has no room for any dowel, so the dowels asked for are not there."""
    frame = CUBE((300, 300, 15)) - CUBE((260, 292, 17)).translate((20, 4, -1))
    with pytest.raises(CadError, match=r"no safe dowel location between part\d and part\d at \(150.0, ") as err:
        _split(frame)
    assert err.value.code == "E_GEOM_OP_FAILED" and "dowel_mm" in err.value.fix
    assert len(call("print.split_for_bed", model=_model(frame), joint="dowel", dowel_mm=1.8).data["pins"]["rows"]) == 8


def test_a_cut_without_any_dowel_is_an_error(monkeypatch):
    """Should the faces of a cut ever not be found, the call fails instead of returning parts without holes."""
    from cad_for_ai.lib.prep import divide

    monkeypatch.setattr(divide, "_caps", lambda *args: [])
    with pytest.raises(CadError, match="no dowel") as err:
        call("print.split_for_bed", model="fixture:box:x_mm=400,y_mm=40,z_mm=10", joint="dowel")
    assert err.value.code == "E_GEOM_OP_FAILED"


BAR = CUBE((350, 30, 20))
ENDS = CUBE((180, 60, 20)) + CUBE((180, 60, 20)).translate((180, 80, 0))
APART = {
    # solids, parts, cuts, dowels, cuts that touch no solid
    "two bars": (BAR + BAR.translate((0, 230, 0)), 4, 2, 4, 1),
    "two blocks": (CUBE((150, 50, 20)) + CUBE((150, 50, 20)).translate((250, 0, 0)), 2, 1, 0, 1),
    "side by side, ends at the cut": (ENDS, 2, 1, 0, 1),
    "the same from an STL file": (_from_stl(ENDS.translate((10.1, 5.3, 0))), 2, 1, 0, 1),
    "the same, turned in the file": (_from_stl(ENDS.translate((10.1, 5.3, 0)), 30), 2, 1, 0, 1),
    "four feet": (
        manifold3d.Manifold.batch_boolean(
            [CUBE((40, 40, 30)).translate((x, y, 0)) for x in (0, 400) for y in (0, 400)], manifold3d.OpType.Add
        ),
        4,
        2,
        0,
        2,
    ),
}


@pytest.mark.parametrize("name", APART)
def test_a_cut_between_separate_solids_needs_no_dowel(name):
    """A cut that only runs through the gap between separate solids leaves nothing to glue: no error, the real joints
    get their dowels, and the summary says why the others have none."""
    solids, parts, cuts, dowels, free = APART[name]
    result, per_cut = _split(solids)
    assert (result.data["parts"], len(per_cut), len(result.data["pins"]["rows"])) == (parts, cuts, dowels)
    assert sorted(len(rows) for rows in per_cut.values())[:free] == [0] * free
    text = f"{parts} parts from {cuts} cut{'s' * (cuts > 1)}, {dowels} dowels; {free} cut{'s' * (free > 1)} pass"
    assert result.summary.startswith(text) and "between separate solids" in result.summary
    assert "warn" not in envelope("print.split_for_bed", model=_model(solids), joint="dowel")
    flat = envelope("print.split_for_bed", model=_model(solids))
    assert flat["summary"] == f"{parts} parts from {cuts} cut{'s' * (cuts > 1)}, flat joints"


def test_dowels_stay_inside_a_body_that_narrows():
    """A wedge that thins from 30 mm to 6 mm over 400 mm: at the cut it is 18 mm thick, and the holes keep their wall over
    their whole depth in the thin half too."""
    outline = manifold3d.CrossSection([[(0, 0), (400, 12), (400, 18), (0, 30)]])
    _, per_cut = _split(manifold3d.Manifold.extrude(outline, 25))
    assert [len(rows) for rows in per_cut.values()] == [2]
