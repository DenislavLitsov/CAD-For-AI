"""Bed-fit proofs, registration dowels and slicer-only support exclusion meshes."""

import math

import manifold3d
import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.select import select
from cad_for_ai.testing import call, envelope, fixture_model

BAR = "fixture:box:x_mm=400,y_mm=40,z_mm=10"


def test_two_halves():
    result = call("print.split_for_bed", model=BAR, feature="seam")
    assert result.data["parts"] == 2
    assert result.data["volume_mm3"] == pytest.approx(160000)
    assert result.data["cuts"]["rows"] == [["seam.cut[1]", "x", 0]]
    assert result.data["pins"]["rows"] == []
    assert set(result.models) == {"part1", "part2"}
    for i, part in enumerate(result.models.values()):
        assert part.volume_mm3() == pytest.approx(80000)
        assert part.bbox()[0][0] == pytest.approx(-200 + 200 * i)
        assert "seam.cut[1]" in part.names.names()
        assert call("print.place", model=part).data["fits_bed"]


def test_dowel():
    result = call("print.split_for_bed", model=BAR, joint="dowel", dowel_mm=4, clearance_mm=0.2)
    assert result.data["parts"] == 2 and len(result.data["pins"]["rows"]) == 2
    a, b = result.models["part1"], result.models["part2"]
    for row in result.data["pins"]["rows"]:
        pin, left, right, axis, point, dia, length, depth, gap = row
        assert [left, right, axis] == ["part1", "part2", "x"]
        assert dia == 4 and gap == 0.2 and point[0] == 0 and 0 < length < 2 * depth
        actual = result.models[pin]
        assert np.subtract(*actual.bbox()[::-1]) == pytest.approx([dia, dia, length])
        fitted = actual.manifold.translate((0, 0, -length / 2)).rotate((0, 90, 0)).translate(point)
        assert all((part.manifold ^ fitted).volume() == pytest.approx(0, abs=1e-8) for part in (a, b))
    # Two 48-sided bores across two halves, depth 6 mm per half.
    removed = 2 * 12 * 24 * 2.2**2 * math.sin(math.tau / 48)
    assert result.data["socket_volume_mm3"] == pytest.approx(removed)
    assert result.data["volume_mm3"] + removed == pytest.approx(result.data["input_volume_mm3"])


@pytest.mark.parametrize(
    ("size", "n", "cuts"), [((400, 400, 10), 4, 2), ((100, 40, 510), 3, 2), ((221, 40, 10), 1, 0), ((40, 60, 10), 1, 0)]
)
def test_grid(size, n, cuts):
    result = call("print.split_for_bed", model="fixture:box:x_mm={},y_mm={},z_mm={}".format(*size))
    assert result.data["parts"] == n and len(result.data["cuts"]["rows"]) == cuts
    assert result.data["volume_mm3"] == pytest.approx(math.prod(size))
    for key, angle, extents, volume in result.data["pieces"]["rows"]:
        piece = result.models[key]
        assert call("print.place", model=piece, rotate_deg=angle).data["fits_bed"]
        assert np.all(np.asarray(extents) <= np.array([220, 220, 250]) + 1e-6)
        assert volume == pytest.approx(piece.volume_mm3())


def test_unsafe_joint():
    with pytest.raises(CadError, match="dowel location"):
        call("print.split_for_bed", model="fixture:box:x_mm=400,y_mm=10,z_mm=2", joint="dowel")
    with pytest.raises(CadError, match="clearance"):
        call("print.split_for_bed", model=BAR, joint="dowel", dowel_mm=2, clearance_mm=1)
    with pytest.raises(CadError) as err:
        call("print.split_for_bed", model="fixture:box:x_mm=100000,y_mm=10,z_mm=2")
    assert err.value.code == "E_TOO_LARGE"


def test_blockers():
    result = call("print.support_blocker", model="fixture:cube", region="cube.top+cube.bottom")
    assert result.data == pytest.approx({"zones": 2, "volume_mm3": 200})
    assert sorted(m.bbox()[0][2] for m in result.models.values()) == pytest.approx([-0.5, 9.5])
    for zone in result.models.values():
        assert zone.meta["zone"]["role"] == "modifier"
        assert zone.meta["zone"]["settings"] == {"enable_support": False}
    a, _ = fixture_model("cube")
    bodies = a.evolve(manifold=a.manifold + a.translate((24, 0, 0)).manifold)
    both = call("print.support_blocker", model=bodies, region="all")
    assert both.data == pytest.approx({"zones": 2, "volume_mm3": 2000})


def _solid(shape, name):
    return MeshModel.from_manifold(shape, feature=name, roles_by_normal=True)


def _box(size, at=(0, 0, 0)):
    return manifold3d.Manifold.cube(size, True).translate(at)


def _supported(model, zones, layer):
    """Overhang area (mm2) a slicer still supports: it cuts part and blockers at the middle of every layer, and the new
    area of layer k beyond layer k - 1 (grown by one layer height: 45 deg) counts unless a blocker covers it there."""
    man, left, before = model.manifold, 0.0, None
    (_, _, lo), (_, _, hi) = model.bbox()
    for k in range(math.ceil((hi - lo) / layer - 1e-9)):
        z = lo + (k + 0.5) * layer
        cut = man.slice(z)
        if before is not None:
            new = cut - before.offset(layer, manifold3d.JoinType.Miter, 3.0)
            for zone in zones:
                new = new - zone.manifold.slice(z)
            left += new.area()
        before = cut
    return left


@pytest.mark.parametrize("roof", [0.0, 0.07, 0.13])
@pytest.mark.parametrize("layer", [0.2, 0.45])
@pytest.mark.parametrize(
    ("hollow", "most"),
    [
        (_box((40, 60, 10)), 5.0),  # a slot through the block
        (_box((30, 40, 12), (0, -20, 0)), 6.0),  # a pocket from the side
        (manifold3d.Manifold.cylinder(60, 4, 4, 48, True).rotate((90, 0, 0)), 4.0),  # cross holes
        (manifold3d.Manifold.cylinder(60, 10, 10, 64, True).rotate((90, 0, 0)), 10.0),
    ],
    ids=["slot", "pocket", "hole8", "hole20"],
)
def test_blocker_of_a_hollow_reaches_its_roof(hollow, most, layer, roof):
    """A blocker for all faces of a slot, pocket or cross hole leaves no overhang of its roof supported, also when the
    roof lies between two layer heights. Beside the hollow the box ends exactly at it."""
    part = _solid(_box((60, 40, 30)), "block").boolean(
        _solid(hollow.translate((0, 0, roof)), "void"), "cut", feature="cut"
    )
    result = call("print.support_blocker", model=part, region="faces(of=void)")
    (zone,) = result.models.values()
    assert _supported(part, [], layer) > 20
    assert _supported(part, [zone], layer) == pytest.approx(0, abs=1e-6)
    lo, hi = np.asarray(zone.bbox())
    v, t, labels = part.arrays()
    faces = v[np.unique(t[np.isin(labels, [i for i, name in part.names.items() if name.startswith("void.")])])]
    assert lo == pytest.approx(faces.min(axis=0)) and hi[:2] == pytest.approx(faces.max(axis=0)[:2])
    assert faces.max(axis=0)[2] == pytest.approx(roof + most) and hi[2] == pytest.approx(roof + most + 0.5)


def test_blocker_leaves_the_neighbours_alone():
    """Blocking one of two ledges side by side keeps the support of the other, and a blocker on the wall below a ledge
    reaches neither above the wall nor, sideways, more than 0.5 mm."""
    stem = _solid(_box((10, 40, 30), (0, 0, 15)), "stem")
    ledges = [_solid(_box((20, 20, 5), (15, y, 27.5)), name) for name, y in (("left", -10), ("right", 10))]
    part = stem.boolean(ledges, "union", feature="part")
    (zone,) = call("print.support_blocker", model=part, region="left.bottom").models.values()
    assert np.asarray(zone.bbox()) == pytest.approx(np.array([[5, -20, 24.5], [25, 0, 25.5]]))
    assert _supported(part, [], 0.2) - _supported(part, [zone], 0.2) == pytest.approx(19.8 * 20, rel=0.02)
    (wall,) = call("print.support_blocker", model=part, region="stem.side[+x]").models.values()
    assert np.asarray(wall.bbox()) == pytest.approx(np.array([[4.5, -20, 0], [5.5, 20, 25]]))


@pytest.mark.parametrize("deg", [12, 30, 45, 90])
def test_blocker_of_a_face_that_is_flat_only_to_rounding(deg):
    """A table stored tilted in single precision (STL, PLY) and set upright again: its underside and its side are flat to
    about 1e-6 mm only, and still get the full 1 mm across the face."""
    table = _solid(_box((40, 30, 4), (0, 0, 12)), "slab").boolean(
        _solid(_box((10, 10, 20)), "leg"), "union", feature="t"
    )
    turned = table.transform(np.array(_turn_x(deg)))
    v, t, labels = turned.arrays()
    stored = MeshModel.from_arrays(v.astype(np.float32).astype(float), t, labels, turned.names)
    upright = stored.transform(np.array(_turn_x(-deg)))
    (under,) = call("print.support_blocker", model=upright, region="slab.bottom").models.values()
    lo, hi = np.asarray(under.bbox())
    assert hi - lo == pytest.approx([40, 30, 1.0], abs=1e-4) and (lo + hi)[2] / 2 == pytest.approx(10, abs=1e-4)
    assert under.manifold.slice(10.1).area() == pytest.approx(1200, abs=0.01)
    (side,) = call("print.support_blocker", model=upright, region="slab.side[+y]").models.values()
    lo, hi = np.asarray(side.bbox())
    assert hi - lo == pytest.approx([40, 1.0, 4], abs=1e-4) and (lo + hi)[1] / 2 == pytest.approx(15, abs=1e-4)


def _turn_x(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [[1, 0, 0, 0], [0, c, -s, 0], [0, s, c, 0], [0, 0, 0, 1]]


def test_qualified_region():
    result = call("print.support_blocker", model="fixture:cube", region="fixture:cube::cube.top")
    assert result.data["zones"] == 1 and result.models["zone_1"].bbox()[0][2] == pytest.approx(9.5)
    with pytest.raises(CadError) as err:
        call("print.support_blocker", model="fixture:cube", region="fixture:box::all")
    assert err.value.code == "E_PARAM_CONFLICT" and "fixture:box" in err.value.msg and "fixture:cube" in err.value.msg
    with pytest.raises(CadError):
        call("print.support_blocker", model="fixture:cube", region="edges(all)")


def _marked():
    """BAR with a tag on the end at x 200 and a rule for the bottom, which both halves have."""
    bar = call("model.tag", model=BAR, name="mount", select="box.side[+x]").models["out"]
    bar = call("model.intent", model=bar, kind="min_wall", targets=["all"], params={"min_mm": 1}).models["out"]
    return call("model.intent", model=bar, kind="no_seam", targets=["mount"], id="seam").models["out"]


def test_a_blocker_does_not_say_that_the_model_lost_something():
    """A support blocker is a separate body for the slicer: the model keeps its tags and rules, so the summary does not
    end with (tag lost, intent lost). The blocker reaches 0.5 mm to both sides of the 400 x 40 bottom."""
    env = envelope("print.support_blocker", model=_marked(), region="box.bottom")
    assert env["summary"] == "zones 1, volume_mm3 16000"
    assert {w["code"] for w in env["warn"]} == {"W_TAG_LOST", "W_INTENT_LOST"}
    assert all("the model keeps its intents and tags" in w["msg"] for w in env["warn"])


def test_a_tag_on_one_piece_is_not_lost():
    """The end face is on part2 only: its tag and its rule are there, and the summary names no loss. The warnings are
    marked as resolved and say where they are."""
    env = envelope("print.split_for_bed", model=_marked())
    assert "lost" not in env["summary"]
    assert [w["msg"].split(" (resolved")[0] for w in env["warn"]] == [
        "print.split_for_bed: tag mount only on part2",
        "print.split_for_bed: intent seam only on part2",
    ]
    parts = call("print.split_for_bed", model=_marked()).models
    assert not parts["part1"].tags and [i.id for i in parts["part1"].intents] == ["min_wall_1"]
    end = parts["part2"].face_props(select(parts["part2"], "mount").ids[0])
    assert end.normal == pytest.approx((1, 0, 0)) and end.centroid_mm[0] == pytest.approx(200)
    assert [i.id for i in parts["part2"].intents] == ["min_wall_1", "seam"]
