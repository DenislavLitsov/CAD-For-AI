"""Acceptance tests of mesh.split (section 8.5)."""

from __future__ import annotations

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.kernel.select import select
from cad_for_ai.testing import approx, call, envelope, polygon


def test_cube_at_mid_height() -> None:
    """Splitting fixture:cube (z 0..10) at z = 5 gives models above and below of 500.000 each; each side's new face is
    <feature>.cut, a 10 x 10 = 100 plane facing -z (above) or +z (below), and the old names stay."""
    res = call("mesh.split", model="fixture:cube", plane="plane:z=5", feature="cut1")
    assert res.data["volumes_mm3"] == approx([500.0, 500.0])
    above, below = res.models["above"], res.models["below"]
    for side, nz in ((above, -1.0), (below, 1.0)):
        face = side.face_props(side.names.ids("cut1.cut")[0])
        assert face.area_mm2 == approx(100.0) and face.normal == approx((0.0, 0.0, nz), abs=1e-12)
    assert "cube.top" in above.names.names() and "cube.bottom" in below.names.names()


def test_cutter_inside_outside() -> None:
    """A 32-segment cylinder r 3 (z 0..20) through the cube: inside = the 32-gon prism part in the cube,
    16 x 9 sin(2 pi/32) x 10; inside + outside = 1000; the cutter's faces become <feature>.cut."""
    res = call("mesh.split", model="fixture:cube", cutter="fixture:cylinder:r_mm=3,h_mm=20,segments=32", feature="core")
    inside_v, outside_v = res.data["volumes_mm3"]
    assert inside_v == approx(polygon(32).cylinder_mm3(3, 10))
    assert inside_v + outside_v == approx(1000.0)
    assert "core.cut" in res.models["inside"].names.names() and "core.cut" in res.models["outside"].names.names()


def test_split_errors() -> None:
    """Negative controls: a plane above the part leaves one side empty (E_GEOM_EMPTY on plane, naming the cube's z
    span 0 .. 10 and a retry through its middle, plane:z=5); xz (normal -y) beside a box spanning y 0..10 likewise
    retries plane:y=5; a cutter apart from the model leaves nothing inside it (E_GEOM_EMPTY on cutter); neither plane
    nor cutter is E_PARAM_MISSING; both is E_PARAM_CONFLICT."""
    with pytest.raises(CadError) as info:
        call("mesh.split", model="fixture:cube", plane="plane:z=20")
    assert info.value.code == "E_GEOM_EMPTY" and info.value.param == "plane"
    assert info.value.retry == {"plane": "plane:z=5"} and "0 .. 10" in info.value.msg
    box = call("mesh.primitive", shape="box", size_mm=[10, 10, 10], center=False).models["out"]
    with pytest.raises(CadError) as info:
        call("mesh.split", model=box, plane="xz")
    assert info.value.param == "plane" and info.value.retry == {"plane": "plane:y=5"}
    far = call("mesh.primitive", shape="box", size_mm=[2, 2, 2], center=False).models["out"].translate((50, 0, 0))
    with pytest.raises(CadError) as info:
        call("mesh.split", model="fixture:cube", cutter=far)
    assert info.value.code == "E_GEOM_EMPTY" and info.value.param == "cutter"
    with pytest.raises(CadError) as info:
        call("mesh.split", model="fixture:cube")
    assert info.value.code == "E_PARAM_MISSING"
    with pytest.raises(CadError) as info:
        call("mesh.split", model="fixture:cube", plane="xy", cutter="fixture:cube")
    assert info.value.code == "E_PARAM_CONFLICT"


def test_every_trim_gets_a_cut_face_of_its_own() -> None:
    """A 40 x 30 x 20 block is trimmed three times, at x = 15, x = 10 (the first cut face goes) and y = 5: the last cut
    face is split3.cut, not a second part of split2.cut, which stays the plane x = 10 (20 high, 20 wide after the last
    trim). A tag on it stays there."""
    part = call("mesh.primitive", shape="box", size_mm=[40, 30, 20]).models["out"]
    for plane in ("plane:x=15", "plane:x=10"):
        part = call("mesh.split", model=part, plane=plane).models["below"]
    part = call("model.tag", model=part, name="end", select="split2.cut").models["out"]
    part = call("mesh.split", model=part, plane="plane:y=5").models["above"]  # its normal is -y: y -15..5
    assert {n for n in part.names.names() if ".cut" in n} == {"split2.cut", "split3.cut"}
    for name, axis, at, area in (("split2.cut", 0, 10.0, 400.0), ("split3.cut", 1, 5.0, 600.0)):
        (label,) = part.names.ids(name)
        face = part.face_props(label)
        assert face.type == "plane" and face.normal == approx(np.eye(3)[axis], abs=1e-12)
        assert face.centroid_mm[axis] == approx(at) and face.area_mm2 == approx(area)
    assert select(part, "end").names == ("split2.cut",)


def test_a_feature_id_used_twice_gives_two_pieces() -> None:
    """feature=trim for two trims: the cut faces are trim.cut~1 (the plane y = 5, centred at x = -5) and trim.cut~2 (the
    plane x = 10). The name without a number means both, but a tag put on the first cut face before the second trim
    stays on that face."""
    part = call("mesh.primitive", shape="box", size_mm=[40, 30, 20]).models["out"]
    part = call("mesh.split", model=part, plane="plane:x=10", feature="trim").models["below"]
    part = call("model.tag", model=part, name="end", select="trim.cut").models["out"]
    part = call("mesh.split", model=part, plane="plane:y=5", feature="trim").models["above"]  # y -15..5
    faces = {n: part.face_props(part.names.ids(n)[0]) for n in part.names.names() if n.startswith("trim.")}
    assert {n: f.normal for n, f in faces.items()} == {
        "trim.cut~1": approx((0.0, 1.0, 0.0), abs=1e-12),
        "trim.cut~2": approx((1.0, 0.0, 0.0), abs=1e-12),
    }
    assert len(select(part, "trim.cut").ids) == 2 and select(part, "end").names == ("trim.cut~2",)


def test_the_cutter_keeps_what_is_about_all_of_it() -> None:
    """A cutter with a requirement on its whole wall thickness and a tag on all of it: neither of the two halves takes them, and
    the summary speaks of no loss. The tag that the block has stays."""
    block = call("mesh.primitive", shape="box", size_mm=[40, 30, 20], feature="b").models["out"]
    block = call("model.tag", model=block, name="block", select="all").models["out"]
    knife = call("mesh.primitive", shape="box", size_mm=[10, 40, 30], feature="knife").models["out"]
    knife = call("model.tag", model=knife, name="whole", select="all").models["out"]
    knife = call("model.intent", model=knife, kind="min_wall", targets=["all"], params={"min_mm": 9}).models["out"]
    halves = call("mesh.split", model=block, cutter=knife).models
    assert all(dict(half.tags) == {"block": "all"} and not half.intents for half in halves.values())
    env = envelope("mesh.split", model=block, cutter=knife)
    assert "lost" not in env["summary"] and all("no part of the result" in w["msg"] for w in env["warn"])


def test_a_cut_away_face_is_lost_not_replaced() -> None:
    """The end face of a block carries a tag and a fingerprint tag. A trim takes this end off: the new end looks alike
    (30 x 20, 5 mm further in), but both tags are dropped with W_TAG_LOST and the summary says so; on the piece cut off
    they would still be right."""
    part = call("mesh.primitive", shape="box", size_mm=[40, 30, 20], feature="b").models["out"]
    part = call("model.tag", model=part, name="end", select="b.side[+x]").models["out"]
    part = call("model.tag", model=part, name="spot", select="face(near=(20, 0, 0))").models["out"]
    knife = call("mesh.primitive", shape="box", size_mm=[10, 40, 30], feature="knife").models["out"]
    knife = call("model.transform", model=knife, translate_mm=[20, 0, 0]).models["out"]
    for op in ("mesh.boolean", "mesh.boolean_exact"):
        env = envelope(op, a=part, b=knife, op="cut")
        assert env["summary"].endswith("(tag lost)")
        assert [w["msg"] for w in env["warn"]] == [f"{op}: tags end, spot no longer resolve"]
        assert not call(op, a=part, b=knife, op="cut").models["out"].tags
    env = envelope("mesh.split", model=part, plane="plane:x=15")
    assert "lost" not in env["summary"]
    split = call("mesh.split", model=part, plane="plane:x=15").models
    assert not split["below"].tags and set(split["above"].tags) == {"end", "spot"}
