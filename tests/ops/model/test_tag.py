"""Acceptance tests of model.tag (sections 2.6 and 8.15) on core fixtures."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.core.refs import parse_entity_ref
from cad_for_ai.kernel.model import raw_ref
from cad_for_ai.kernel.select import select
from cad_for_ai.testing import call, envelope


def test_tag_top_face_of_box(ws: Any) -> None:
    """fixture:box (10 x 20 x 30): faces(normal=+z) is the one face box.top; the tag stores the selector, and the
    saved version resolves the tag to that face (area 10 x 20 = 200 mm2)."""
    res = call("model.tag", model="fixture:box", name="lid", select="faces(normal=+z)")
    assert res.data == {"matched": 1, "names": ["box.top"]}
    ref = res.models["out"]
    model = ws.load(ref) if isinstance(ref, str) else ref
    assert model.tags["lid"] == "faces(normal=+z)"
    sel = select(model, "lid")
    assert sel.names == ("box.top",)
    assert model.face_props(sel.ids[0]).area_mm2 == pytest.approx(200.0)


def test_tag_survives_translation(ws: Any) -> None:
    """A second tag on the tagged version keeps the first (kernel.carry unites the input's tags), and both resolve:
    lid -> box.top, sides -> the four box.side faces."""
    first = call("model.tag", model="fixture:box", name="lid", select="faces(normal=+z)")
    second = call(
        "model.tag",
        model=first.models["out"],
        name="sides",
        select="faces(normal=+x)+faces(normal=-x)+faces(normal=+y)+faces(normal=-y)",
    )
    assert second.data["matched"] == 4
    model = second.models["out"]
    model = ws.load(model) if isinstance(model, str) else model
    assert set(model.tags) == {"lid", "sides"}
    assert select(model, "lid").names == ("box.top",)
    assert len(select(model, "sides").ids) == 4


def test_errors(ws: Any) -> None:
    """Negative controls: a name that is not [a-z][a-z0-9_]* is E_PARAM_TYPE; a tag already on the model is
    E_PARAM_CONFLICT with a retry name; a selector matching nothing is E_REF_NOT_FOUND."""
    with pytest.raises(CadError) as info:
        call("model.tag", model="fixture:box", name="Lid.top", select="faces(normal=+z)")
    assert info.value.code == "E_PARAM_TYPE"
    tagged = call("model.tag", model="fixture:box", name="lid", select="faces(normal=+z)")
    with pytest.raises(CadError) as info:
        call("model.tag", model=tagged.models["out"], name="lid", select="faces(normal=-z)")
    assert info.value.code == "E_PARAM_CONFLICT" and info.value.retry == {"name": "lid_2"}
    with pytest.raises(CadError) as info:
        call("model.tag", model="fixture:box", name="holes", select="faces(type=cyl)")
    assert info.value.code == "E_REF_NOT_FOUND"


def test_point_selector_stores_a_fingerprint(ws: Any) -> None:
    """A selector by position (near=) stores the faces' fingerprints ("fp:" + JSON), which still select box.top."""
    res = call("model.tag", model="fixture:box", name="spot", select="face(near=(0,0,30))")
    model = res.models["out"]
    model = ws.load(model) if isinstance(model, str) else model
    assert model.tags["spot"].startswith("fp:")
    assert select(model, "spot").names == ("box.top",)


@pytest.mark.brep
def test_a_tag_belongs_to_its_part_not_to_its_name(ws: Any) -> None:
    """The part in front of the selector is this part, and it is not stored: the tag goes on with the part under any
    name. A face of another part is refused; it was stored, and then read as a face of this one."""
    from cad_for_ai.testing import fixture_model

    for name, z in (("lid", 10), ("lid", 11), ("base", 6)):
        ws.save(fixture_model("box", x_mm=40, y_mm=24, z_mm=z, kernel="brep")[0], name, op="test", result=None)
    for select_text, stored in (("lid::box.top", "box.top"), ("lid@v2::faces(max=z)", "faces(max=z)")):
        model = call("model.tag", model="lid@v2", name="seat", select=select_text).models["out"]
        assert model.tags["seat"] == stored and select(model, "seat").names == ("box.top",)
    near = call("model.tag", model="lid@v2", name="seat", select="lid::face(near=(0,0,20))").models["out"]
    assert select(near, "seat").names == ("box.top",)
    for other in ("base::box.top", "lid@v1::box.top"):
        with pytest.raises(CadError) as info:
            call("model.tag", model="lid@v2", name="seat", select=other)
        assert (info.value.code, info.value.param) == ("E_PARAM_CONFLICT", "select")


_BOXES = ["mesh", pytest.param("brep", marks=pytest.mark.brep)]
_RIM = "box.side[+x]^box.top"
_PLACES = [
    ("face(near=(0,0,30))", "box.top"),
    ("face(near = (0, 0, 30))", "box.top"),
    ("face( type=plane, near =(5,0,15) )", "box.side[+x]"),
    ("edge(near = (5, 0, 30))", _RIM),
    ("box.bottom + face(near = (0, 0, 30))", "box.bottom+box.top"),
]


@pytest.mark.parametrize("kernel", _BOXES)
@pytest.mark.parametrize(("pick", "names"), _PLACES)
def test_a_pick_by_place_stays_when_the_part_moves(ws: Any, kernel: str, pick: str, names: str) -> None:
    """A point picks an entity of this version, however the selector is written: the tag means this entity, not the one
    that lies at the point later. After 45 mm in x and a half turn about y (top down, +x to -x) it is the same one."""
    res = call("model.tag", model=f"fixture:box:kernel={kernel}", name="spot", select=pick)
    model = res.models["out"]
    assert "near" not in model.tags["spot"].split('"', 1)[0]
    if "edge" in pick:
        assert model.tags["spot"] == names
    for change in ({"translate_mm": [45, 0, 0]}, {"rotate_deg": [0, 180, 0]}):
        moved = call("model.transform", model=model, **change).models["out"]
        assert set(select(moved, "spot").names) == set(names.split("+") if "bottom" in names else [names])


@pytest.mark.brep
def test_corners_and_raw_indices_are_stored_by_name(ws: Any) -> None:
    """A corner picked by a point and an edge picked by its index get the names of the faces that meet there, so they
    outlive this version (the index itself is not valid for another one)."""
    box = "fixture:box:kernel=brep"
    corner = call("model.tag", model=box, name="corner", select="vertex(near=(5, 10, 30))").models["out"]
    assert corner.tags["corner"] == "box.side[+x]^box.side[+y]^box.top"
    indexed = call("model.tag", model=corner, name="edge", select=raw_ref(corner, "edge", 3)).models["out"]
    assert indexed.tags["edge"] == corner.edge_name(3)
    moved = call("model.transform", model=corner, rotate_deg=[0, 0, 180]).models["out"]
    assert moved.vertex_point(select(moved, "corner").ids[0]) == pytest.approx((-5, -10, 30))


def test_a_corner_of_a_mesh_is_kept_by_its_place(ws: Any) -> None:
    """Triangle corners have no names: the tag keeps the place, which goes along with the part."""
    model = call("model.tag", model="fixture:box", name="corner", select="vertex(near=(5.2, 10, 30))").models["out"]
    moved = call("model.transform", model=model, translate_mm=[0, 0, 7], rotate_deg=[0, 0, 180]).models["out"]
    vertices = moved.arrays()[0]
    assert vertices[select(moved, "corner").ids[0]] == pytest.approx((-5, -10, 37))


def test_a_pick_by_place_inside_an_assembly(ws: Any) -> None:
    """A point on a part of an assembly gives the name of the part's face there."""
    asm = call("asm.create", parts={"base": "fixture:cube", "lid": "fixture:box"}).models["out"]
    model = call("model.tag", model=asm, name="spot", select="lid/face(near = (5, 0, 15))").models["out"]
    assert model.tags["spot"] == "lid/box.side[+x]"


@pytest.mark.parametrize("pick", ["lid", "lid+box.bottom", "faces(tag=lid)", "spot", "spot+lid"])
@pytest.mark.parametrize("kernel", _BOXES)
def test_a_tag_can_be_written_with_other_tags(ws: Any, kernel: str, pick: str) -> None:
    """A tag that names earlier tags (one by a direction, one by a point) is stored as written, and the reply says no
    loss. Turned over, it still means the faces of these tags."""
    model = f"fixture:box:kernel={kernel}"
    for name, select_ in (("lid", "faces(normal=+z)"), ("spot", "face(near=(5, 0, 15))")):
        model = call("model.tag", model=model, name=name, select=select_, save_as="tagged").models["out"]
    env = envelope("model.tag", model=model, name="both", select=pick)
    assert "lost" not in env["summary"] and not env.get("warn")
    names = {"lid": {"box.top"}, "spot": {"box.side[+x]"}, "bottom": {"box.bottom"}}
    want = set().union(*(faces for word, faces in names.items() if word in pick))
    model = ws.load(env["models"]["out"])
    for change in ({}, {"rotate_deg": [180, 0, 0]}):
        model = call("model.transform", model=model, **change).models["out"] if change else model
        assert model.tags["both"] == pick and set(select(model, "both").names) == want


def test_a_tag_of_an_assembly_can_name_its_tags(ws: Any) -> None:
    """Two copies of a part with the tag `lid`: the assembly has lid (a's) and lid_2 (b's), and a tag may name them."""
    part = call("model.tag", model="fixture:box", name="lid", select="box.top").models["out"]
    asm = call("asm.create", parts={"a": part, "b": part}, save_as="pair").models["out"]
    env = envelope("model.tag", model=asm, name="upper", select="lid_2")
    model = ws.load(env["models"]["out"])
    assert not env.get("warn") and dict(model.tags) == {"lid": "a/box.top", "lid_2": "b/box.top", "upper": "lid_2"}
    env = envelope("model.tag", model=env["models"]["out"], name="both", select="lid+upper", save_as="pair")
    env = envelope("model.transform", model=env["models"]["out"], rotate_deg=[90, 0, 0], save_as="pair")
    model = ws.load(env["models"]["out"])
    assert not env.get("warn") and model.tags["both"] == "lid+upper" and model.tags["upper"] == "lid_2"


def _outline(at: tuple[float, float] = (0, 0)) -> Any:
    """A 40 x 20 rectangle: e1 is its east side, x = 20."""
    rect = call("sketch.rect", w_mm=40, h_mm=20).models["out"]
    return call("model.transform", model=rect, translate_mm=[*at, 0]).models["out"] if any(at) else rect


def _line(model: Any, tag: str) -> list[list[float]]:
    """The end points of the one line the tag selects, the lower one first."""
    (name,) = select(model, tag, one=False).names
    layer, _, eid = name.rpartition("/")
    entities = model.layers[layer] if layer else model.entities
    (entity,) = (e for e in entities if e["id"] == eid)
    assert entity["type"] == "line", entity
    return sorted((list(entity["p0"]), list(entity["p1"])), key=lambda p: p[1])


_DISC = "fixture:sketch_circle:r_mm=4"
_SKETCH_EDITS: dict[str, tuple[str, dict[str, Any], list[list[float]]]] = {
    "rounded": ("sketch.fillet", {"sketch": 0, "radius_mm": 3}, [[20, -7], [20, 7]]),
    "grown": ("sketch.offset", {"sketch": 0, "distance_mm": 2}, [[22, -10], [22, 10]]),
    "a hole cut": ("sketch.boolean", {"a": 0, "b": _DISC, "op": "cut"}, [[20, -10], [20, 10]]),
    "cut from a disc": ("sketch.boolean", {"a": _DISC.replace("4", "90"), "b": 0, "op": "cut"}, [[20, -10], [20, 10]]),
    "for the laser": ("draw.kerf", {"target": 0, "kerf_mm": 0.2}, [[20.1, -10], [20.1, 10]]),
    "with dimensions": ("draw.dims", {"target": 0}, [[20, -10], [20, 10]]),
}


@pytest.mark.parametrize("pick", ["entity(near=(20, 0, 0))", "e1", "entities(max=x)"])
@pytest.mark.parametrize("edit", _SKETCH_EDITS)
def test_a_side_of_a_sketch_keeps_its_tag(ws: Any, pick: str, edit: str) -> None:
    """The east side of a rectangle. Operations on sketches number their entities anew: e1 is a corner arc afterwards. The
    tag and the requirement stay on the straight side, however it was picked, also when the sketch was moved before (its
    plane moves, the lines keep their places on it)."""
    op, params, want = _SKETCH_EDITS[edit]
    for move in ([0, 0, 0], [7, 30, 0]) if op != "sketch.boolean" else ([0, 0, 0],):
        model = call("model.tag", model=_outline(), name="east", select=pick).models["out"]
        size = {"nominal_mm": 20, "plus_mm": 9, "minus_mm": 9}
        model = call("model.intent", model=model, kind="dimension", targets=[pick], params=size).models["out"]
        model = call("model.transform", model=model, translate_mm=move).models["out"]
        out = call(op, **{k: model if v == 0 else v for k, v in params.items()}).models["out"]
        assert np.allclose(_line(out, "east"), want)
        ((target,),) = (i.targets for i in out.intents)
        ref = parse_entity_ref(target)  # in a drawing with the layer in front
        assert select(out, ref.selector, qual=ref.qual, one=False).names == select(out, "east", one=False).names


def test_a_side_keeps_its_tag_when_the_corners_go(ws: Any) -> None:
    """A rectangle with corners r 2, inset by 3 mm: the corner arcs vanish, the sides are there, 3 mm further in. The tag on
    an arc is lost. With mitred corners the sides grow by a piece at each end: the tag is on the whole side."""
    model = call("sketch.fillet", sketch=_outline(), radius_mm=2).models["out"]
    model = call("model.tag", model=model, name="east", select="entity(near=(20, 0, 0))").models["out"]
    model = call("model.tag", model=model, name="corner", select="entity(near=(18, 8, 0))").models["out"]
    env = envelope("sketch.offset", sketch=model, distance_mm=-3, save_as="inner")
    inner = ws.load(env["models"]["out"])
    assert np.allclose(_line(inner, "east"), [[17, -7], [17, 7]])
    assert [w["msg"] for w in env["warn"] if w["code"] == "W_TAG_LOST"] == [
        "sketch.offset: tag corner no longer resolves"
    ]
    model = call("model.tag", model=_outline(), name="east", select="e1").models["out"]
    for join, reach in (("miter", 12), ("square", 10 + 2 * (2**0.5 - 1))):
        out = call("sketch.offset", sketch=model, distance_mm=2, join=join).models["out"]
        ends = [(e["p0"], e["p1"]) for e in out.entities if e["id"] in select(out, "east", one=False).names]
        assert len(ends) == 3 and all(p[0] == pytest.approx(22) for end in ends for p in end)
        assert max(p[1] for end in ends for p in end) == pytest.approx(reach), join


def test_a_joint_at_a_corner_belongs_to_neither_side(ws: Any) -> None:
    """A round lug r 5.658 below a rectangle with corners r 0.5, inset by 1.08 mm: the corners vanish. Where the lug meets
    the side, the inset goes round the corner point, 1.08 mm away from both. The tag on the lug has only what is 5.658 -
    1.08 mm from its centre."""
    rect = call("sketch.fillet", sketch=call("sketch.rect", w_mm=46, h_mm=58).models["out"], radius_mm=0.5).models[
        "out"
    ]
    for x in (-3.544247665016009, 1.3, 4.7):
        lug = call("model.transform", model=call("sketch.circle", r_mm=5.658).models["out"], translate_mm=[x, -23.6, 0])
        model = call("sketch.boolean", a=rect, b=lug.models["out"], op="union").models["out"]
        model = call("model.tag", model=model, name="lug", select=f"entity(near=({x}, {-23.6 - 5.658}, 0))").models[
            "out"
        ]
        inner = call("sketch.offset", sketch=model, distance_mm=-1.08).models["out"]
        on = [e for e in inner.entities if e["id"] in select(inner, "lug", one=False).names]
        far = [math.dist(e[p], (x, -23.6)) for e in on for p in ("p0", "p1")]
        assert len(on) > 5 and max(far) == pytest.approx(4.578, abs=0.01) and min(far) == pytest.approx(4.578, abs=0.01)
        reach = max(abs(e[p][0] - x) for e in on for p in ("p0", "p1"))
        assert reach < 4.578 * (5.658**2 - 5.4**2) ** 0.5 / 5.658 + 0.03


def test_a_side_of_a_sketch_that_is_gone_is_lost(ws: Any) -> None:
    """The right half of the rectangle is cut away: the new side at x = 0 does not take the place of the east side. A tool
    path leaves a hole out that is narrower than the kerf: the tag on the hole is lost, not moved to the next circle."""
    model = call("model.tag", model=_outline(), name="east", select="entity(near=(20, 0, 0))").models["out"]
    model = call("model.tag", model=model, name="west", select="e3").models["out"]
    env = envelope("sketch.boolean", a=model, b=_outline((20, 0)), op="cut", save_as="half")
    half = ws.load(env["models"]["out"])
    assert [w["msg"] for w in env["warn"]] == ["sketch.boolean: tag east no longer resolves"]
    assert np.allclose(_line(half, "west"), [[-20, -10], [-20, 10]])
    plate = call("sketch.boolean", a=_outline(), b="fixture:sketch_circle:r_mm=0.05", op="cut").models["out"]
    plate = call("model.tag", model=plate, name="pin", select="entities(type=circle)").models["out"]
    env = envelope("draw.kerf", target=plate, kerf_mm=0.2)
    assert "tag pin no longer resolves" in env["warn"][0]["msg"]


def test_a_tag_on_a_layer_goes_into_the_sketch_made_from_it(ws: Any) -> None:
    """A drawing has its lines on layers, a sketch has none: the tag on CUT/e1 is on a plain line after the fillet."""
    flat = call("draw.dims", target=_outline()).models["out"]
    flat = call("model.tag", model=flat, name="east", select="CUT/e1").models["out"]
    assert np.allclose(
        _line(call("sketch.fillet", sketch=flat, radius_mm=3).models["out"], "east"), [[20, -7], [20, 7]]
    )


def test_a_drawing_put_on_a_sheet_keeps_its_tags(ws: Any) -> None:
    """draw.sheet scales the drawing and moves it to the middle of the paper: the place where the tag was picked is
    somewhere else now, and the frame has lines of its own."""
    model = call("model.tag", model=_outline(), name="east", select="entity(near=(20, 0, 0))").models["out"]
    model = call("model.tag", model=model, name="corner", select="point(20, 10, 0)").models["out"]
    sheet = call("draw.sheet", target=model).models["out"]
    (low, high), corner = _line(sheet, "east"), select(sheet, "corner").geometry["at_mm"]
    assert low[0] == pytest.approx(high[0]) and high[1] - low[1] == pytest.approx(20 * sheet.meta["scale"])
    assert corner[:2] == pytest.approx(high)
