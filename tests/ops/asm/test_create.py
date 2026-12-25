"""Assembly construction through the registry and workspace."""

import math

import numpy as np
import pytest

from cad_for_ai import call as run
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.refs import parse_entity_ref
from cad_for_ai.kernel.model import Intent
from cad_for_ai.kernel.select import select
from cad_for_ai.lib.meshops.pattern import matrix
from cad_for_ai.testing import call, envelope, fixture_model


def test_coupled_gear_and_rack() -> None:
    gear = {"name": "input", "kind": "revolute", "parent": "case", "child": "a", "range_deg": [0, "360 deg"]}
    output = dict(gear, name="output", child="b", range_deg=[-720, 0])
    slide = {"name": "slide", "kind": "prismatic", "parent": "case", "child": "rack", "axis": "+x"}
    result = call(
        "asm.create",
        parts=dict.fromkeys(["case", "a", "b", "rack"], "fixture:cube"),
        joints=[gear, output, slide],
        couplings=[
            {"driver": "input", "driven": "output", "ratio": -2},
            {"driver": "input", "driven": "slide", "ratio": math.pi * 40 / 360},
        ],
    )
    assert result.data == {"parts": 4, "joints": 3, "dof": 1}
    model = result.models["out"]
    assert model.joint_values({"input": "30deg"})["output"] == pytest.approx(-60)
    assert model.pose({"input": 360})["rack"][0, 3] == pytest.approx(125.664, abs=0.001)
    with pytest.raises(CadError) as err:
        model.pose({"slide": 0})
    assert err.value.code == "E_PARAM_CONFLICT"


def test_saved_instances(ws) -> None:
    cube, _ = fixture_model("cube")
    tagged = cube.evolve(tags={"cap": "cube.top"}, intents=(Intent("wall", "min_wall", ("cap",), {"min_mm": 1.0}),))
    result = run("asm.create", parts={"lid": tagged, "body": tagged}, materials={"lid": "material:pla"})
    assert result.ok, result.error
    asm = ws.load(result.models["out"])
    assert asm.part_model("lid").version_hash() == tagged.version_hash()
    assert asm.parts["lid"].material == "material:pla"
    assert asm.tags == {"cap": "body/cube.top", "cap_2": "lid/cube.top"}
    assert [i.targets for i in asm.intents] == [("body/cap",), ("lid/cap",)]


def test_derived_and_home_limits() -> None:
    first = {"name": "a", "kind": "prismatic", "parent": "base", "child": "a"}
    second = dict(first, name="b", child="b", range_mm=[0, 2])
    parts = dict.fromkeys(["base", "a", "b"], "fixture:cube")
    coupling = {"driver": "a", "driven": "b", "ratio": 2, "offset": "1mm"}
    asm = call("asm.create", parts=parts, joints=[first, second], couplings=[coupling]).models["out"]
    assert asm.joint_values({"a": 0.5})["b"] == 2
    for pose, code in (({"a": 1}, "E_PARAM_RANGE"), ({"a": "30deg"}, "E_UNIT_DIMENSION")):
        with pytest.raises(CadError) as err:
            asm.pose(pose)
        assert err.value.code == code
    with pytest.raises(CadError) as err:
        call("asm.create", parts=parts, joints=[dict(second, home_mm=3)])
    assert err.value.code == "E_PARAM_RANGE"


@pytest.mark.parametrize(
    "params",
    [
        {"parts": {}},
        {"joints": [{"name": "bad"}]},
        {"joints": [{"name": "j", "parent": "a", "child": "a"}]},
        {"joints": [{"name": "j", "parent": "a", "child": "b", "axis": [0, 0]}]},
        {"joints": [{"name": "j", "parent": "a", "child": "b", "kind": "revolute", "home_mm": 1}]},
        {"couplings": [{"driver": "missing", "driven": "other", "ratio": 3}]},
        {"materials": {"extra": "material:pla"}},
        {"placements": {"a": [[0, 0, 0, 1]] * 4}},
    ],
)
def test_bad_definition(params: dict) -> None:
    params.setdefault("parts", dict.fromkeys(("a", "b"), "fixture:cube"))
    with pytest.raises(CadError) as err:
        call("asm.create", **params)
    assert err.value.code.startswith(("E_MODEL_", "E_PARAM_"))


def _upright(x: float) -> list[list[float]]:
    """Turned over about x (top down) and moved by x."""
    return [[1, 0, 0, x], [0, -1, 0, 0], [0, 0, -1, 0], [0, 0, 0, 1]]


def _names(asm, target: str) -> set[str]:
    """The faces that a tag of the assembly or a "part/selector" picks, by their names in the part."""
    part, pick = asm.tags.get(target, target).split("/", 1)
    return {asm.part_model(part).names.name(i) for i in select(asm, pick, qual=part, one=False).ids}


def test_what_a_part_brings_stays_on_its_faces(ws) -> None:
    """A part with two bores, a tag and a requirement on the d 8 one, and a tag on its top. It stands in the assembly as
    it is, turned by half a turn about z, and turned over and moved by 200 mm: the tags and requirements mean the same
    faces of the part, whether they were stored by name, by a direction or by a place (as older versions of the toolkit
    did). check.intent measures 8 mm every time."""
    part = call("mesh.primitive", shape="box", size_mm=[60, 40, 6], feature="pl").models["out"]
    for x, r, feature in ((-15, 2.5, "small"), (15, 4, "big")):
        pin = call("mesh.primitive", shape="cylinder", r_mm=r, h_mm=20, segments=64, feature=feature).models["out"]
        pin = call("model.transform", model=pin, translate_mm=[x, 0, 0]).models["out"]
        part = call("mesh.boolean", a=part, b=pin, op="cut").models["out"]
    size = {"nominal_mm": 8, "plus_mm": 0.1, "minus_mm": 0.1}
    old = "face(near=(11,0,0))"
    part = part.evolve(
        tags={"bore": "big.wall", "near": old, "lid": "faces(normal=+z)"},
        intents=tuple(
            Intent(id=k, kind="dimension", targets=(t,), params=size)
            for k, t in {"by_name": "big.wall", "by_place": old, "by_tag": "near"}.items()
        ),
    )
    half = [[-1, 0, 0, 0], [0, -1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
    places = {"b": half, "c": _upright(200)}
    made = call("asm.create", parts=dict.fromkeys("abc", part), placements=places, save_as="asm")
    asm = made.models["out"]
    asm = ws.load(asm) if isinstance(asm, str) else asm
    assert len(asm.tags) == 9 and len(asm.intents) == 9
    for tag in asm.tags:
        assert _names(asm, tag) == {"pl.top" if tag.startswith("lid") else "big.wall"}
    assert all(_names(asm, t) == {"big.wall"} for i in asm.intents for t in i.targets)
    check = call("check.intent", model="asm")
    assert check.verdict == "pass" and check.data["passed"] == 9


def test_an_assembly_turned_as_a_whole_keeps_its_tags() -> None:
    """model.transform of an assembly moves every part: tags by name, by a direction and by a place (both as the parts
    stand in the assembly) still select the faces they selected."""
    asm = call("asm.create", parts={"base": "fixture:cube", "lid": "fixture:box"}, placements={"lid": _upright(40)})
    asm = asm.models["out"]
    picks = {"low": "lid/faces(normal=+z)", "side": "lid/face(near=(45, 0, -15))", "top": "base/cube.top"}
    for name, pick in picks.items():
        asm = call("model.tag", model=asm, name=name, select=pick).models["out"]
    before = {t: _names(asm, t) for t in asm.tags}
    assert before == {"low": {"box.bottom"}, "side": {"box.side[+x]"}, "top": {"cube.top"}}
    for change in ({"rotate_deg": [180, 0, 0]}, {"rotate_deg": [0, 90, 0]}, {"translate_mm": [0, 70, 0]}):
        moved = call("model.transform", model=asm, **change).models["out"]
        assert {t: _names(moved, t) for t in moved.tags} == before, change


@pytest.mark.parametrize("ns", ["mesh", pytest.param("part", marks=pytest.mark.brep)])
def test_a_corner_goes_where_the_part_goes(ns: str) -> None:
    """A tag and a requirement on one corner of a block, picked by a point. A mesh has no names for corners, so the place is
    stored. Wherever the block stands in the assembly, they are on this corner of it: after a move, after a turn that
    brings another corner to the old place, after a slanted turn, and when the assembly is turned as a whole."""
    at = (30, 15, 4)
    pick = "vertex(near=(30, 15, 4))"
    part = call(f"{ns}.primitive", shape="box", size_mm=[60, 30, 8]).models["out"]
    part = call("model.tag", model=part, name="corner", select=pick).models["out"]
    part = call("model.intent", model=part, kind="no_seam", targets=[pick], id="clean").models["out"]
    places = {
        "moved": matrix(translate_mm=(5, 6, 7)),
        "half": matrix(rotate_deg=(0, 0, 180)),
        "over": matrix(rotate_deg=(180, 0, 0), translate_mm=(200, 0, 0)),
        "slanted": matrix(rotate_deg=(20, -35, 77), translate_mm=(0, 90, 0)),
    }
    rows = {name: m.round(9).tolist() for name, m in places.items()}
    asm = call("asm.create", parts=dict.fromkeys(["still", *places], part), placements=rows).models["out"]
    for model in (asm, call("model.transform", model=asm, rotate_deg=[0, 90, 180]).models["out"]):
        records = [*model.tags.values(), *(i.targets[0] for i in model.intents)]
        assert len(records) == 10
        for text in records:
            ref = parse_entity_ref(text)
            (corner,) = select(model, ref.selector, qual=ref.qual, one=False).ids
            block = model.part_model(ref.qual)
            where = block.arrays()[0][corner] if ns == "mesh" else np.asarray(block.vertex_point(corner))
            assert where == pytest.approx(at, abs=1e-6), text


@pytest.mark.parametrize("ns", ["mesh", pytest.param("part", marks=pytest.mark.brep)])
def test_what_is_about_the_whole_part_comes_along(ns: str) -> None:
    """A largest mass, a bounding box and a tag for all of a part, written `all` or `(all)`: they are about this part in the
    assembly, and stay when the assembly is turned as a whole."""
    part = call(f"{ns}.primitive", shape="box", size_mm=[60, 30, 8]).models["out"]
    part = call("model.tag", model=part, name="whole", select="all").models["out"]
    part = call("model.tag", model=part, name="skin", select="(faces(all))").models["out"]
    for target in ("all", "(all)"):
        part = call("model.intent", model=part, kind="max_mass", targets=[target], params={"max_g": 5}).models["out"]
    asm = call("asm.create", parts={"lid": part, "foot": "fixture:cube"}).models["out"]
    asm = call("model.tag", model=asm, name="both", select="(all)").models["out"]
    for model in (asm, call("model.transform", model=asm, rotate_deg=[0, 90, 0]).models["out"]):
        assert model.tags == {"whole": "lid/all", "skin": "lid/(faces(all))", "both": "(all)"}
        assert [i.targets for i in model.intents] == [("lid/all",), ("lid/(all)",)]


_KERNELS = ["mesh", pytest.param("part", marks=pytest.mark.brep)]


def _made(ns: str, shape: str, at: tuple[float, float, float] = (0, 0, 0), **size):
    model = call(f"{ns}.primitive", shape=shape, **size).models["out"]
    return call("model.transform", model=model, translate_mm=list(at)).models["out"] if any(at) else model


@pytest.mark.parametrize("ns", _KERNELS)
def test_a_requirement_on_a_place_is_measured_on_the_part(ws, ns: str) -> None:
    """Requirements on things without a name, and none of them is met: a loose block is 3 mm thick instead of 4, the bore is
    38.54 mm from a point and 33.01 mm from a corner instead of 40, the section at x 10 has 280 mm2 instead of 300. In an
    assembly the places are written in its coordinates, but each part is measured in its own ones. The values stay
    wherever the part stands, also when the assembly is turned as a whole, and on a print plate. Where the part stands
    aslant no axis says the plane any more: only this requirement is gone, with a warning."""
    plate, block = _made(ns, "box", size_mm=[90, 40, 8]), _made(ns, "box", (60, 0, 0), size_mm=[10, 10, 3])
    part = call(f"{ns}.boolean", a=plate, b=_made(ns, "cylinder", (10, 14, 0), r_mm=2.5, h_mm=40), op="cut")
    part = call(f"{ns}.boolean", a=part.models["out"], b=block, op="union").models["out"]
    want = {"thin": 3, "point": 38.54, "corner": 33.01, "cut": 280}
    part = call(
        "model.intent", model=part, kind="min_wall", targets=["body(near=(60, 0, 0))"], params={"min_mm": 4}, id="thin"
    ).models["out"]
    for name, op, with_, holds in (
        ("point", "measure.distance", {"a": "primitive1.wall", "b": "point(40, -14, 0)"}, "distance_mm >= 40"),
        ("corner", "measure.distance", {"a": "vertex(near=(45, 20, 4))", "b": "primitive1.wall"}, "distance_mm >= 40"),
        ("cut", "measure.section", {"plane": "plane:x=10"}, "area_mm2 >= 300"),
    ):
        params = {"op": op, "with": with_, "assert": [holds]}
        part = call("model.intent", model=part, kind="assert", targets=[], params=params, id=name).models["out"]
    places = {
        "half": matrix(rotate_deg=(0, 0, 180), translate_mm=(5, 6, 7)),
        "over": matrix(rotate_deg=(180, 0, 0), translate_mm=(0, 90, 0)),
        "laid": matrix(rotate_deg=(0, 90, 90), translate_mm=(0, 200, 0)),
        "slanted": matrix(rotate_deg=(20, -35, 77), translate_mm=(0, 400, 0)),
    }
    rows = {name: m.round(12).tolist() for name, m in places.items()}
    call("model.transform", model=part, save_as="part")
    env = envelope("asm.create", parts=dict.fromkeys(places, "part"), placements=rows, save_as="asm")
    assert [w["msg"] for w in env["warn"]] == [
        "asm.create: intent cut removed (plane=plane:x=10 lies along no axis any more)"
    ]
    call("model.transform", model="asm", rotate_deg=[0, 90, 180], translate_mm=[1, 2, 3], save_as="turned")
    (bed,) = envelope("print.arrange", models=["part"], save_as="bed")["models"].values()
    call("print.plate", models={"a": "part"}, save_as="plate")
    for ref, copies in (("part", 1), ("asm", 4), ("turned", 4), (bed, 1), ("plate", 1)):
        found = {}
        for name, _, status, value, *_ in call("check.intent", model=ref).data["intents"]["rows"]:
            assert status == "fail", (ref, name, value)
            found.setdefault(name.partition("_")[0], []).append(value)
        assert {k: len(v) for k, v in found.items()} == {**dict.fromkeys(want, copies), "cut": max(1, copies - 1)}, ref
        for name, values in found.items():
            assert values == pytest.approx([want[name]] * len(values), abs=0.03), (ref, name)


@pytest.mark.parametrize("ns", _KERNELS)
def test_a_requirement_set_on_an_assembly_means_the_place_there(ws, ns: str) -> None:
    """The part has a block of 10 mm at x -30 and one of 3 mm at x 30, and stands turned by half: the thin one is at x -30 in
    the assembly. Picked there, by a point or as the one with the smallest x, its wall is 3 mm thick."""
    blocks = [_made(ns, "box", (x, 0, 0), size_mm=[20, 20, h]) for x, h in ((-30, 10), (30, 3))]
    part = call(f"{ns}.boolean", a=blocks[0], b=blocks[1], op="union").models["out"]
    half = matrix(rotate_deg=(0, 0, 180)).round(12).tolist()
    call("asm.create", parts={"top": part, "low": "fixture:cube"}, placements={"top": half}, save_as="asm")
    for pick in ("body(near=(-30, 0, 0))", "bodies(min=x)"):
        params = {"min_mm": 4}
        call("model.intent", model="asm", kind="min_wall", targets=[f"top/{pick}"], params=params, save_as="asked")
        ((_, _, status, value, *_),) = call("check.intent", model="asked").data["intents"]["rows"]
        assert status == "fail" and value == pytest.approx(3, abs=0.01), pick


@pytest.mark.parametrize("ns", _KERNELS)
def test_a_part_checked_in_its_assembly_keeps_its_region(ws, ns: str) -> None:
    """Other parts have to stay 2 mm away from the top of a lid, faces(normal=+z). In the assembly the lid is turned over, and its
    top is 0.5 mm above another part: the check of the lid with asm= says so, as the check of the assembly does."""
    lid = _made(ns, "box", size_mm=[40, 30, 6], feature="lid")
    region = {"kind": "keep_out", "targets": ["faces(normal=+z)"], "params": {"min_gap_mm": 2}}
    call("model.intent", model=lid, **region, save_as="lid")
    low = _made(ns, "box", (0, 0, 13.5), size_mm=[40, 30, 6], feature="low")
    over = matrix(rotate_deg=(180, 0, 0), translate_mm=(0, 0, 20)).round(12).tolist()
    call("asm.create", parts={"lid": "lid", "low": low}, placements={"lid": over}, save_as="pair")
    for params in ({"model": "pair"}, {"model": "lid", "asm": "pair"}, {"model": ws.load("lid"), "asm": "pair"}):
        ((_, _, status, value, *_),) = call("check.intent", **params).data["intents"]["rows"]
        assert status == "fail" and value == pytest.approx(0.5, abs=1e-6), params


@pytest.mark.parametrize("ns", _KERNELS)
def test_a_requirement_at_a_pose_is_about_the_same_face(ws, ns: str) -> None:
    """The top of a lid, faces(normal=+z), has to stay 31 mm away from a post. The hinge turns the lid up by 90 deg: its top is
    32.65 mm from the post then, and the end that looks up now 29.15 mm. The requirement is about the top at every pose,
    whether the assembly has it or the lid, and so is one on its loose knob, which only a place tells from the lid."""
    lid = _made(ns, "box", (22, 0, 0), size_mm=[40, 30, 4], feature="lid")
    lid = call(f"{ns}.boolean", a=lid, b=_made(ns, "box", (22, 0, -20), size_mm=[4, 4, 4]), op="union").models["out"]
    region = {"kind": "keep_out", "targets": ["faces(normal=+z, area>500)"], "params": {"min_gap_mm": 31}}
    call("model.intent", model=lid, **region, id="top", save_as="lid")
    root = _made(ns, "box", (0, 0, -60), size_mm=[10, 10, 4])
    post = _made(ns, "box", (30, 0, 60), size_mm=[6, 6, 6])
    hinge = {"name": "j", "kind": "revolute", "parent": "root", "child": "lid", "origin_mm": [0, 0, 0]}
    parts = {"lid": "lid", "post": post, "root": root}
    call("asm.create", parts=parts, joints=[{**hinge, "axis": [0, -1, 0]}], save_as="asm")
    targets = ["lid/faces(normal=+z, area>500)", "post/all"]
    clear = {"kind": "clearance", "params": {"min_gap_mm": 31}}
    call("model.intent", model="asm", **clear, targets=targets, id="clear", save_as="asm")
    knob = ["lid/body(near=(22, 0, -20))", "post/all"]
    call("model.intent", model="asm", **clear, targets=knob, id="knob", save_as="asm")
    for params, ids in (({"model": "asm"}, {"top", "clear", "knob"}), ({"model": "lid", "asm": "asm"}, {"top"})):
        rows = call("check.intent", **params, pose={"j": 90}).data["intents"]["rows"]
        found = {row[0]: row[3] for row in rows}
        want = {"top": 32.65, "clear": 32.65, "knob": math.dist((27, 57), (22, 24))}
        assert found == {k: pytest.approx(want[k], abs=0.01) for k in ids}, params


@pytest.mark.parametrize("ns", _KERNELS)
def test_a_tag_read_through_its_part_means_the_same_there(ns: str) -> None:
    """Tags of a part, set by a direction, a place, the order along an axis or another tag. With the part in front, "top/lid",
    they mean the same entities on an assembly, however the part stands in it or is moved by a joint; a point, a plane
    and an axis go with the part. The tags of the assembly itself stay on their faces at every pose, too."""
    part = call(
        f"{ns}.boolean",
        a=_made(ns, "box", size_mm=[60, 40, 8]),
        b=_made(ns, "cylinder", (20, 5, 0), r_mm=3, h_mm=30),
        op="cut",
    )
    part = part.models["out"]
    picks = {
        "lid": "faces(normal=+z)",
        "end": "faces(max=x)",
        "corner": "vertex(near=(30, 20, 4))",
        "both": "lid+end",
        "rims": "edges(z>3)",
        "spot": "point(1, 2, 3)",
        "level": "plane:x=7",
        "bore": "axis(faces(type=cyl))",
        "whole": "all",
    }
    for name, pick in picks.items():
        part = call("model.tag", model=part, name=name, select=pick).models["out"]
    over = matrix(rotate_deg=(90, 0, 0), translate_mm=(0, 0, 50))
    slanted = matrix(rotate_deg=(20, -35, 77), translate_mm=(9, 8, 7))
    hinge = {
        "name": "j",
        "kind": "revolute",
        "parent": "foot",
        "child": "over",
        "origin_mm": [0, 0, 0],
        "axis": [0, 1, 0],
    }
    asm = call(
        "asm.create",
        parts={"foot": "fixture:cube", "over": part, "slanted": part},
        placements={"over": over.round(12).tolist(), "slanted": slanted.round(12).tolist()},
        joints=[hinge],
    ).models["out"]
    asm = call("model.tag", model=asm, name="up", select="over/faces(normal=+z)").models["out"]
    turned = matrix(rotate_deg=(0, 90, 0)) @ over
    for name, place, pose in (("over", over, None), ("slanted", slanted, None), ("over", turned, {"j": 90})):
        for tag in picks:
            here, there = select(part, tag, one=False), select(asm, tag, qual=name, pose=pose, one=False)
            assert there.ids == here.ids or tag == "whole", (name, tag)
            for key, value in (here.geometry or {}).items():
                if key != "x_dir":
                    want = place[:3, :3] @ value + (place[:3, 3] if key.endswith("_mm") else 0)
                    assert there.geometry[key] == pytest.approx(want, abs=1e-9), (name, tag, key)
        assert select(asm, "faces(tag=lid)", qual=name, pose=pose).ids == select(part, "lid").ids
    before, after = (select(asm, "up", pose=pose, one=False) for pose in (None, {"j": 90}))
    assert before.ids == after.ids and len(before.ids) == 1
