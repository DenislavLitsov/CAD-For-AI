"""Acceptance tests of model.intent (sections 4.10.1 and 8.15) on core fixtures."""

from __future__ import annotations

from typing import Any

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import call, envelope, stub_op

_TARGETS = ["faces(of=box_a)", "faces(of=box_b)"]


def _model(ws: Any, ref: Any) -> Any:
    return ws.load(ref) if isinstance(ref, str) else ref


def test_clearance_intent_on_two_boxes(ws: Any) -> None:
    """A clearance intent between the two boxes of fixture:two_boxes gets id clearance_1, keeps its targets,
    params, why and near_policy, and is stored with the saved version."""
    res = call(
        "model.intent",
        model="fixture:two_boxes",
        kind="clearance",
        targets=_TARGETS,
        params={"min_gap_mm": 0.3},
        why="the boxes must not fuse",
        near_policy="fail",
    )
    assert res.data == {"intent_id": "clearance_1", "intents": 1}
    model = _model(ws, res.models["out"])
    (intent,) = model.intents
    assert intent.kind == "clearance" and intent.targets == tuple(_TARGETS)
    assert dict(intent.params) == {"min_gap_mm": 0.3}
    assert intent.why == "the boxes must not fuse" and intent.near_policy == "fail" and intent.source == "agent"


def test_unit_strings_and_default_ids(ws: Any) -> None:
    """Unit strings convert to the kind's units (350 um = 0.35 mm, 2 kN = 2000 N per component); default ids count
    per kind: clearance_1, clearance_2, load_1."""
    first = call(
        "model.intent", model="fixture:two_boxes", kind="clearance", targets=_TARGETS, params={"min_gap_mm": "350 um"}
    )
    second = call(
        "model.intent", model=first.models["out"], kind="clearance", targets=_TARGETS, params={"min_gap_mm": 0.2}
    )
    third = call(
        "model.intent",
        model=second.models["out"],
        kind="load",
        targets=["box_b.side[+x]"],
        params={"force_n": [0, 0, "-2 kN"]},
    )
    assert [first.data["intent_id"], second.data["intent_id"], third.data["intent_id"]] == [
        "clearance_1",
        "clearance_2",
        "load_1",
    ]
    model = _model(ws, third.models["out"])
    by_id = {i.id: i for i in model.intents}
    assert by_id["clearance_1"].params["min_gap_mm"] == pytest.approx(0.35)
    assert list(by_id["load_1"].params["force_n"]) == [0, 0, pytest.approx(-2000.0)]
    assert third.data["intents"] == 3


def test_errors(ws: Any) -> None:
    """Negative controls: an unknown kind (did_you_mean clearance), a wrong number of targets, an unknown param, a
    target that selects nothing, and an id already on the model."""
    cases = [
        ({"kind": "clearence", "targets": _TARGETS}, "E_PARAM_RANGE"),
        ({"kind": "clearance", "targets": _TARGETS[:1]}, "E_PARAM_RANGE"),
        ({"kind": "clearance", "targets": _TARGETS, "params": {"gap_mm": 1}}, "E_PARAM_RANGE"),
        ({"kind": "min_wall", "targets": ["faces(type=cyl)"], "params": {"min_mm": 1}}, "E_REF_NOT_FOUND"),
    ]
    for kwargs, code in cases:
        with pytest.raises(CadError) as info:
            call("model.intent", model="fixture:two_boxes", **kwargs)
        assert info.value.code == code, kwargs
        if kwargs["kind"] == "clearence":
            assert "clearance" in info.value.did_you_mean
    gap = {"min_gap_mm": 0.3}
    res = call("model.intent", model="fixture:two_boxes", kind="clearance", targets=_TARGETS, params=gap, id="gap")
    with pytest.raises(CadError) as info:
        call("model.intent", model=res.models["out"], kind="clearance", targets=_TARGETS, params=gap, id="gap")
    assert info.value.code == "E_PARAM_CONFLICT" and info.value.retry == {"id": "gap_2"}


def test_intent_survives_a_later_op(ws: Any) -> None:
    """A later op on the model (model.tag here) carries the intent to its output (kernel.carry); the lineage of the
    output names model.intent, an intent emitter."""
    res = call(
        "model.intent", model="fixture:two_boxes", kind="clearance", targets=_TARGETS, params={"min_gap_mm": 0.3}
    )
    tagged = call("model.tag", model=res.models["out"], name="left", select="faces(of=box_a)")
    model = _model(ws, tagged.models["out"])
    assert [i.id for i in model.intents] == ["clearance_1"]
    assert "model.intent" in model.provenance.lineage


def test_a_misspelt_metric_is_refused(ws: Any) -> None:
    """An assert requirement on a metric that its op does not return could never be judged: the error names the right
    one. An op that is not installed here is left to the check."""
    rule = {"op": "measure.summary", "assert": ["volume_mm3 >= 1", "volum_mm3 >= 900"]}
    for given in (rule, {**rule, "assert": "volum_mm3 >= 900"}):
        env = envelope("model.intent", model="fixture:cube", kind="assert", targets=[], params=given)
        assert not env["ok"] and env["error"]["code"] == "E_EXPR_INVALID" and env["error"]["param"] == "params", env
        assert "measure.summary returns no 'volum_mm3'" in env["error"]["msg"]
        assert env["error"]["did_you_mean"] == ["volume_mm3"]
    broken = {**rule, "assert": ["volume_mm3 >="]}
    env = envelope("model.intent", model="fixture:cube", kind="assert", targets=[], params=broken)
    assert not env["ok"] and env["error"]["code"] == "E_EXPR_INVALID", env
    later = {"op": "x.later.look", "assert": ["score >= 2"]}
    assert envelope("model.intent", model="fixture:cube", kind="assert", targets=[], params=later)["ok"]
    good = {**rule, "assert": ["volume_mm3 >= 1", "verdict != 'fail'", "len(checks) == 0", "data.volume_mm3 > pi"]}
    assert envelope("model.intent", model="fixture:cube", kind="assert", targets=[], params=good)["ok"]


def test_required_params(ws: Any) -> None:
    """A kind's required params are E_PARAM_MISSING at creation (an intent without them could never be checked and
    is carried for good): min_wall needs min_mm, load needs force_n or pressure_mpa. A dimension without nominal_mm
    stores the value measured now (section 4.10.1): the gap between box_a.side[-x] (x = -10.25) and box_b.side[+x]
    (x = 10.25) of two_boxes is 20.5 mm, so check.intent later compares 20.5 within [20.5, 20.5] and passes. Unit
    strings in params are echoed in data.converted (0.04 in = 1.016 mm)."""
    for kind, targets, missing in (
        ("min_wall", ["faces(of=box_a)"], "min_mm"),
        ("load", ["box_b.side[+x]"], "force_n or pressure_mpa"),
    ):
        with pytest.raises(CadError) as info:
            call("model.intent", model="fixture:two_boxes", kind=kind, targets=targets)
        assert info.value.code == "E_PARAM_MISSING" and info.value.param == "params", kind
        assert missing in info.value.msg and missing.split(" ")[0] in (info.value.allowed or ()), kind
    span = ["box_a.side[-x]", "box_b.side[+x]"]
    with stub_op("measure.distance", returns={"distance_mm": 20.5}) as dist:
        env = envelope("model.intent", model="fixture:two_boxes", kind="dimension", targets=span)
        assert dist[0]["a"] == "fixture:two_boxes::box_a.side[-x]" and env["data"]["nominal_mm"] == 20.5
        ref = env["models"]["out"]
        (intent,) = ws.load(ref).intents
        assert intent.params["nominal_mm"] == 20.5
        check = call("check.intent", model=ref)
    assert check.verdict == "pass" and check.data["passed"] == 1
    wall = call(
        "model.intent",
        model="fixture:two_boxes",
        kind="min_wall",
        targets=["faces(of=box_a)"],
        params={"min_mm": "0.04 in"},
    )
    assert wall.data["converted"] == ["params.min_mm: 0.04 in -> 1.016"]


@pytest.mark.brep
def test_targets_are_stored_without_the_name_of_the_part(ws: Any) -> None:
    """A distance is measured now, between the faces that are named, and the requirement goes on under another name; a
    target on another part or version is refused."""
    from cad_for_ai.testing import fixture_model

    for name, x in (("bar", 40), ("bar", 44), ("base", 50)):
        ws.save(fixture_model("box", x_mm=x, y_mm=24, z_mm=10, kernel="brep")[0], name, op="test", result=None)
    given = {"model": "bar", "kind": "dimension", "params": {"plus_mm": 0.1}}
    res = call("model.intent", **given, targets=["bar::box.side[-x]", "bar@v2::box.side[+x]"])
    assert res.data["nominal_mm"] == pytest.approx(44)
    assert res.models["out"].intents[0].targets == ("box.side[-x]", "box.side[+x]")
    for other in ("base::box.side[+x]", "bar@v1::box.side[+x]"):
        with pytest.raises(CadError) as info:
            call("model.intent", **given, targets=["box.side[-x]", other])
        assert (info.value.code, info.value.param) == ("E_PARAM_CONFLICT", "targets")
        # a requirement between two parts has a place: the assembly. For two versions of one part it is no advice
        assert ("asm.create" in info.value.fix) == other.startswith("base")


def test_targets_picked_by_a_point_are_stored_by_name(ws: Any) -> None:
    """A target near a point means the face it picked now, so its name is stored (also with blanks in the selector); a
    selector without a place stays as written."""
    box = "fixture:box"
    seen = call("model.intent", model=box, kind="no_seam", targets=["face(near = (0, 0, 30))", "faces(normal=-z)"])
    (intent,) = _model(ws, seen.models["out"]).intents
    assert intent.targets == ("box.top", "faces(normal=-z)")


@pytest.mark.parametrize("fixture", ["fixture:box", pytest.param("fixture:box:kernel=brep", marks=pytest.mark.brep)])
def test_directions_turn_with_the_part(ws: Any, fixture: str) -> None:
    """A load, a pull direction, a reinforced direction, a support that holds some axes and a symmetry plane stand in the
    frame of the part. Turned by 90 deg about y (z to x, x to -z), a force along -z points along -x, the pull direction +z
    is +x and the axis z is the axis x; a roller that held z holds x, a slot free along x is free along z; the plane z =
    15 of symmetry is x = 15. A slanted turn gives a direction as numbers. Its plane and its roller lie along no axis,
    which cannot be written: these requirements are dropped with a warning. The turn was about y, so what holds x and z
    still does."""
    model = fixture
    for kind, targets, params in (
        ("load", ["box.top"], {"force_n": [0, 1, -5]}),
        ("draft", ["box.side[+x]"], {"min_deg": 1, "pull": "+z"}),
        ("draft", ["box.side[-x]"], {"min_deg": 1, "pull": [0, 0, 2]}),
        ("solid_zone", ["box.bottom"], {"direction": "z", "reach_mm": 2}),
        ("symmetry", ["all"], {"plane": "plane:z=15"}),
        ("fixture", ["box.bottom"], {"dofs": "z"}),
        ("fixture", ["box.bottom"], {"dofs": "yz"}),
        ("fixture", ["box.bottom"], {"dofs": "xz"}),
        ("fixture", ["box.bottom"], {}),
        ("envelope", ["all"], {"max_size_mm": [10, 20, 30]}),
    ):
        model = call("model.intent", model=model, kind=kind, targets=targets, params=params).models["out"]
    turned = _model(ws, call("model.transform", model=model, rotate_deg=[0, 90, 0]).models["out"])
    now = {i.id: dict(i.params) for i in turned.intents}
    assert now["load_1"]["force_n"] == pytest.approx([-5, 1, 0], abs=1e-9)
    assert now["draft_1"]["pull"] == "+x" and now["draft_2"]["pull"] == pytest.approx([2, 0, 0], abs=1e-9)
    assert now["solid_zone_1"]["direction"] == "x" and now["symmetry_1"]["plane"] == "plane:x=15.0"
    assert [now[f"fixture_{k}"].get("dofs") for k in (1, 2, 3, 4)] == ["x", "xy", "xz", None]
    env = envelope("model.transform", model=model, rotate_deg=[0, 30, 0], detail="full")
    (warning,) = env["warn"]
    assert warning["msg"] == "model.transform: " + "; ".join(
        f"intent {what} lies along no axis any more)"
        for what in ("symmetry_1 removed (plane=plane:z=15", "fixture_1 removed (dofs=z", "fixture_2 removed (dofs=yz")
    )
    slanted = _model(ws, call("model.transform", model=model, rotate_deg=[0, 30, 0]).models["out"])
    now = {i.id: dict(i.params) for i in slanted.intents}
    assert now["draft_1"]["pull"] == pytest.approx([0.5, 0, 0.75**0.5]) and now["fixture_3"]["dofs"] == "xz"
    assert now["load_1"]["force_n"] == pytest.approx([-2.5, 1, -5 * 0.75**0.5])


def test_a_part_that_moves_keeps_its_verdicts(ws: Any) -> None:
    """A block that is symmetric about yz only, with a bump on one side in y. The requirement of symmetry about yz passes;
    turned by a quarter about z the part is symmetric about xz, and moved by 30 mm in x about another plane x = 30: the
    requirement goes along and still passes."""
    block = call("mesh.primitive", shape="box", size_mm=[30, 20, 10], feature="block").models["out"]
    bump = call("mesh.primitive", shape="box", size_mm=[10, 10, 10], feature="bump").models["out"]
    bump = call("model.transform", model=bump, translate_mm=[0, 12, 0]).models["out"]
    model = call("mesh.boolean", a=block, b=bump, op="union").models["out"]
    model = call("model.intent", model=model, kind="symmetry", targets=["all"], params={"plane": "yz"}).models["out"]
    assert call("check.intent", model=model).verdict == "pass"
    for change in ({"rotate_deg": [0, 0, 90]}, {"translate_mm": [30, 0, 0]}, {"mirror": "y"}):
        moved = call("model.transform", model=model, **change).models["out"]
        check = call("check.intent", model=moved)
        assert check.verdict == "pass" and check.data["passed"] == 1, change


def _assert(model: Any, op: str, with_: dict[str, Any], *exprs: str, **options: Any) -> dict[str, Any]:
    params = {"op": op, "with": with_, "assert": list(exprs)}
    return envelope("model.intent", model=model, kind="assert", targets=[], params=params, **options)


def test_an_assertion_that_names_its_own_model_means_the_one_that_is_checked(ws: Any) -> None:
    """measure.radius has no model parameter: the agent writes `part::` in front. The d 6 bore has to be d 9 (fail). When
    the name `part` belongs to another version later, or the next one is saved under another name, the check measures the
    bore of the model it is asked about. The name of another model stays as written."""
    box = call("mesh.primitive", shape="box", size_mm=[60, 30, 8]).models["out"]
    pins = {r: call("mesh.primitive", shape="cylinder", r_mm=r, h_mm=20).models["out"] for r in (3, 5)}
    drill = call("model.transform", model=pins[5], translate_mm=[-20, 0, 0]).models["out"]
    call("mesh.primitive", shape="box", size_mm=[5, 5, 5], save_as="lid")
    for pick in ("part::primitive1.wall", "part::face(near=(3, 0, 0))", "part@v1::faces(type=cyl)"):
        call("model.transform", model=call("mesh.boolean", a=box, b=pins[3], op="cut").models["out"], save_as="part")
        pick = pick.replace("part@v1", str(ws.resolve("part")))
        made = _assert("part", "measure.radius", {"entity": pick}, "diameter_mm >= 9", save_as="checked")
        (intent,) = _model(ws, made["models"]["out"]).intents
        assert "::" not in intent.params["with"]["entity"]
        for name in ("part", "other"):
            drilled = envelope("mesh.boolean", a="checked", b=drill, op="cut", save_as=name)
            check = envelope("check.intent", model=drilled["models"]["out"])
            assert check["verdict"] == "fail" and "6 mm vs 9 mm" in check["summary"], (pick, name, check["summary"])
    both = _assert("lid", "measure.distance", {"a": "lid::all", "b": "part::all"}, "distance_mm >= 0")
    (intent,) = _model(ws, both["models"]["out"]).intents
    assert intent.params["with"] == {"a": "(all)", "b": "part::all"}


def test_what_an_assertion_says_about_places_and_directions_moves_with_the_part(ws: Any) -> None:
    """fixture:box is 10 x 20 x 30, z from 0. A ray from z 50 meets it after 20 mm, also when the part was laid on its side
    and moved. A load in free-form params turns as well, and sizes along the axes stay."""
    ray = {"origin_mm": [1, 2, 50], "dir": "-z"}
    model = _assert("fixture:box", "measure.ray", ray, "data.hits.rows[0][0] == 20", id="ray")["models"]["out"]
    solve = {"fixtures": ["box.bottom"], "loads": [{"at": "box.top", "force_n": [0, 0, -5]}], "voxel_mm": 2}
    model = _assert(model, "fe.voxel_static", solve, "max_disp_mm <= 1", id="load")["models"]["out"]
    model = _assert(model, "check.molding", {"cavity_size_mm": [9, 8, 7], "pull": [0, 0, 1]}, "ok", id="mould")[
        "models"
    ]["out"]
    moved = call("model.transform", model=model, rotate_deg=[0, 90, 0], translate_mm=[5, 0, 0]).models["out"]
    now = {i.id: i.params["with"] for i in _model(ws, moved).intents}
    assert now["ray"] == {"origin_mm": pytest.approx([55, 2, -1]), "dir": "-x"}
    assert now["load"] == {**solve, "loads": [{"at": "box.top", "force_n": pytest.approx([-5, 0, 0])}]}
    assert now["mould"] == {"cavity_size_mm": [9, 8, 7], "pull": pytest.approx([1, 0, 0])}
    for part in (model, moved):
        status = {row[0]: row[2] for row in call("check.intent", model=part).data["intents"]["rows"]}
        assert status["ray"] == status["load"] == "pass"


def test_an_angle_to_a_plane_that_was_turned_over_is_lost(ws: Any) -> None:
    """The chamfer of a block looks up at 45 deg to the plane xy, whose normal is +z. A plane at a coordinate always has its
    normal towards plus: when the block is turned over the angle would read 135 deg. That requirement is dropped with a
    warning; the area of a section in the same plane stays, and so do both after a quarter turn about z. In an assembly
    the part is measured in its own frame, however it stands there."""
    model = "fixture:chamfer_block"
    face = "chamfer_block.chamfer"
    value = call("measure.angle", a=f"{model}::{face}", b=f"{model}::xy").data["angle_deg"]
    area = call("measure.section", model=model, plane="plane:z=1").data["area_mm2"]
    for name, op, with_, holds in (
        ("angle", "measure.angle", {"a": face, "b": "xy"}, f"abs(angle_deg - {value}) <= 0.01"),
        ("area", "measure.section", {"plane": "plane:z=1"}, f"abs(area_mm2 - {area}) <= 0.01"),
    ):
        model = _assert(model, op, with_, holds, id=name, save_as="block")["models"]["out"]
    for turn, left in (([0, 0, 90], ["angle", "area"]), ([180, 0, 0], ["area"])):
        env = envelope("model.transform", model=model, rotate_deg=turn, save_as="turned")
        assert _statuses(env["models"]["out"]) == dict.fromkeys(left, "pass"), turn
    assert [w["msg"] for w in env["warn"]] == [
        "model.transform: intent angle removed (b=(xy) has its normal the other way round now)"
    ]
    over = [[1, 0, 0, 0], [0, -1, 0, 0], [0, 0, -1, 50], [0, 0, 0, 1]]
    env = envelope("asm.create", parts={"top": "block"}, placements={"top": over}, save_as="pair")
    assert not env.get("warn") and _statuses(env["models"]["out"]) == {"angle": "pass", "area": "pass"}


def test_the_setups_of_a_milled_part_turn_with_it(ws: Any) -> None:
    """A plate with a blind pocket in its top can be milled from above: setups ["-z"], or "0,0,-1" as text. Turned over it
    still can, from the side where the pocket is now. A tilted direction is written as numbers."""
    plate = call("mesh.primitive", shape="box", size_mm=[60, 40, 12]).models["out"]
    pocket = call("mesh.primitive", shape="box", size_mm=[30, 20, 10]).models["out"]
    pocket = call("model.transform", model=pocket, translate_mm=[0, 0, 6]).models["out"]
    model = call("mesh.boolean", a=plate, b=pocket, op="cut").models["out"]
    for name, setup in (("word", "-z"), ("text", "0,0,-1")):
        with_ = {"setups": [setup]}
        model = _assert(model, "check.cnc", with_, "inaccessible_area_mm2 <= 1", id=name)["models"]["out"]
    for turn, now, numbers in (
        ([180, 0, 0], "+z", (0, 0, 1)),
        ([0, 90, 0], "-x", (-1, 0, 0)),
        ([0, 30, 0], None, (-0.5, 0, -(0.75**0.5))),
    ):
        turned = envelope("model.transform", model=model, rotate_deg=turn, save_as="turned")["models"]["out"]
        (word,), (text,) = (i.params["with"]["setups"] for i in _model(ws, turned).intents)
        assert [float(c) for c in text.split(",")] == pytest.approx(numbers, abs=1e-9)
        assert word == (now or text)
        if now:  # check.cnc does not measure tilted setups
            assert _statuses(turned) == {"word": "pass", "text": "pass"}, turn


def test_an_assertion_about_a_face_that_is_gone_is_lost(ws: Any) -> None:
    """The top is cut off: the requirement on it is removed with a warning, the one on all sides keeps them."""
    model = _assert("fixture:box", "measure.thickness", {"region": "box.top"}, "min_mm >= 2", id="lid")["models"]["out"]
    model = _assert(model, "measure.thickness", {"region": "faces(z<30)"}, "min_mm >= 2", id="rest")["models"]["out"]
    env = envelope("mesh.split", model=model, plane="plane:z=20")
    lower = _model(ws, env["models"]["below"])
    assert [i.id for i in lower.intents] == ["rest"]
    tool = call("mesh.primitive", shape="box", size_mm=[40, 40, 20]).models["out"]
    tool = call("model.transform", model=tool, translate_mm=[0, 0, 30]).models["out"]
    env = envelope("mesh.boolean", a=model, b=tool, op="cut")
    assert env["summary"].endswith("(intent lost)")
    assert [w["msg"] for w in env["warn"]] == ["mesh.boolean: intent lid removed (region=box.top gone)"]


def test_an_assertion_of_a_part_speaks_of_that_part_in_an_assembly(ws: Any) -> None:
    """A 10 mm cube has at most 1100 mm3, and its top is 10 mm above its bottom. Beside another part in an assembly both
    still hold: they are measured on the cube, not on the whole assembly (2000 mm3), which measure.thickness refuses."""
    model = _assert("fixture:cube", "measure.summary", {}, "volume_mm3 <= 1100", id="small")["models"]["out"]
    wall = {"region": "cube.top", "method": "ray"}
    model = _assert(model, "measure.thickness", wall, "min_mm >= 9", id="wall", save_as="cube")["models"]["out"]
    asm = envelope("asm.create", parts={"a": model, "b": "fixture:cube"}, save_as="pair")["models"]["out"]
    assert [i.targets for i in _model(ws, asm).intents] == [("a/all",), ("a/all",)]
    turned = envelope("model.transform", model=asm, rotate_deg=[90, 0, 0], save_as="turned")["models"]["out"]
    for ref in (asm, turned):
        check = envelope("check.intent", model=ref)
        assert check["verdict"] == "pass" and check["data"]["passed"] == 2, check["summary"]


def test_an_assertion_with_a_selector_of_nothing_is_refused(ws: Any) -> None:
    """As for targets: the error names the param."""
    env = _assert("fixture:box", "measure.thickness", {"region": "box.lid"}, "min_mm >= 2")
    assert env["error"]["code"] == "E_REF_NOT_FOUND" and env["error"]["msg"].startswith("params.with.region: ")


def _lid(ws: Any, save_as: str = "lid") -> str:
    """A 90 x 40 x 8 plate around the origin with a d 5 bore at (10, 14), 3.5 mm from the edge, and a tag `bore` on it."""
    plate = call("mesh.primitive", shape="box", size_mm=[90, 40, 8]).models["out"]
    pin = call("mesh.primitive", shape="cylinder", r_mm=2.5, h_mm=40, segments=64).models["out"]
    pin = call("model.transform", model=pin, translate_mm=[10, 14, 0]).models["out"]
    plate = call("mesh.boolean", a=plate, b=pin, op="cut").models["out"]
    env = envelope("model.tag", model=plate, name="bore", select="primitive1.wall", save_as=save_as)
    return env["models"]["out"]


def _statuses(model: Any) -> dict[str, str]:
    return {row[0]: row[2] for row in call("check.intent", model=model).data["intents"]["rows"]}


_FRONT = [
    ("measure.radius", {"entity": "{}primitive1.wall"}, "diameter_mm"),
    ("measure.radius", {"entity": "{}bore"}, "diameter_mm"),
    ("measure.distance", {"a": "{}bore", "b": "{}primitive1.side[+y]"}, "distance_mm"),
    ("measure.angle", {"a": "{}primitive1.top", "b": "+z"}, "angle_deg"),
    ("measure.clearance", {"a": "{}all", "b": "post"}, "min_gap_mm"),
]
_SIZES = {"diameter_mm": 5.0, "distance_mm": 3.5, "angle_deg": 0.0, "min_gap_mm": 2.0}


def _add_both(model: str, op: str, with_: dict[str, Any], key: str) -> str:
    """Two requirements on what `op` measures: one that holds, one that does not."""
    for name, expr in (("holds", f"abs({key} - {_SIZES[key]}) <= 0.02"), ("does_not", f"{key} >= {_SIZES[key] + 0.5}")):
        env = _assert(model, op, with_, expr, id=name, save_as=model)
        assert env["ok"], env.get("error")
    return env["models"]["out"]


@pytest.mark.parametrize(("op", "with_", "key"), _FRONT)
def test_an_assertion_about_parts_of_an_assembly(ws: Any, op: str, with_: dict[str, Any], key: str) -> None:
    """Set on an assembly, "pair::top/bore" names the bore of its part `top`, also for operations without a model param. The
    lid stands upright in the assembly and is moved, so its top looks along -y there. The requirements hold, or do not,
    before and after the assembly as a whole is laid down."""
    _lid(ws)
    call("mesh.primitive", shape="box", size_mm=[10, 10, 10], save_as="foot")
    upright = [[1, 0, 0, 0], [0, 0, -1, 0], [0, 1, 0, 0], [0, 0, 0, 1]]  # y goes to z, z to -y
    call("asm.create", parts={"top": "lid", "low": "foot"}, placements={"top": upright}, save_as="pair")
    call("mesh.primitive", shape="box", size_mm=[10, 10, 10], save_as="post")  # 2 mm beside the end of the lid at x 45
    call("model.transform", model="post", translate_mm=[52, 0, 0], save_as="post")
    call_ = {k: v.format("pair::top/") for k, v in with_.items()} | ({"b": "-y"} if key == "angle_deg" else {})
    model = _add_both("pair", op, call_, key)
    assert not any("pair" in str(v) for i in _model(ws, model).intents for v in i.params["with"].values())
    assert _statuses(model) == {"holds": "pass", "does_not": "fail"}
    if "post" not in call_.values():  # which does not turn with it
        turned = envelope("model.transform", model=model, rotate_deg=[90, 0, 30], translate_mm=[5, 60, 3], save_as="on")
        assert _statuses(turned["models"]["out"]) == {"holds": "pass", "does_not": "fail"}


def test_an_assertion_between_two_parts_of_an_assembly(ws: Any) -> None:
    """Two parts 0.5 mm apart, named by the words `top` and `low`. When there is a model `low` in the workspace, the word
    means that one, as everywhere: it stands 4.5 mm away."""
    _lid(ws)
    for name, z in (("foot", -9.5), ("other", -13.5)):
        made = call("mesh.primitive", shape="box", size_mm=[10, 10, 10]).models["out"]
        call("model.transform", model=made, translate_mm=[0, 0, z], save_as=name)
    call("asm.create", parts={"top": "lid", "low": "foot"}, save_as="pair")
    for low, gap in (("low/all", 0.5), ("low", 4.5)):
        words = {"a": "top", "b": "low"}
        env = _assert("pair", "measure.clearance", words, f"abs(min_gap_mm - {gap}) < 1e-6", id="gap", save_as="asked")
        (intent,) = _model(ws, env["models"]["out"]).intents
        assert intent.params["with"] == {"a": "top/all", "b": low}
        assert _statuses(env["models"]["out"]) == {"gap": "pass"}
        call("model.transform", model="other", save_as="low")


@pytest.mark.parametrize("front", ["lid::", ""], ids=["named", "bare"])
@pytest.mark.parametrize(("op", "with_", "key"), _FRONT)
def test_an_assertion_comes_along_with_a_part(ws: Any, op: str, with_: dict[str, Any], key: str, front: str) -> None:
    """Set on a part, with its name in front of the selectors or without: `bore` is a tag of the part, and no model has this
    name. It holds, or does not, on the part, after an unrelated hole, after a turn, and for the part in an assembly and on
    print plates: there it speaks of the part in its own frame, however it is turned."""
    _lid(ws)
    call("mesh.primitive", shape="box", size_mm=[10, 10, 10], save_as="post")
    call("model.transform", model="post", translate_mm=[52, 0, 0], save_as="post")
    call_ = {k: v.format(front) for k, v in with_.items()}
    if call_.get("a") == "all":
        call_["a"] = "lid"  # the whole model has no other name
    model = _add_both("lid", op, call_, key)
    want = {"holds": "pass", "does_not": "fail"}
    assert _statuses(model) == want
    pin = call("mesh.primitive", shape="cylinder", r_mm=4, h_mm=40).models["out"]
    pin = call("model.transform", model=pin, translate_mm=[-25, -8, 0]).models["out"]
    drilled = envelope("mesh.boolean", a=model, b=pin, op="cut", save_as="lid")
    assert _statuses(drilled["models"]["out"]) == want
    if "post" not in call_.values():
        turned = envelope("model.transform", model="lid", rotate_deg=[90, 0, 30], translate_mm=[5, 60, 3], save_as="on")
        assert _statuses(turned["models"]["out"]) == want
    upright = [[1, 0, 0, 0], [0, 0, -1, 90], [0, 1, 0, 0], [0, 0, 0, 1]]
    for step, params in (
        ("asm.create", {"parts": {"top": "lid", "low": "post"}, "placements": {"top": upright}}),
        ("print.arrange", {"models": ["lid", "post"]}),
        ("print.plate", {"models": {"top": "lid", "low": "post"}}),
    ):
        env = envelope(step, **params, save_as="plate")
        assert "lost" not in env["summary"]
        assert _statuses(next(iter(env["models"].values()))) == want, step


@pytest.mark.parametrize("ns", ["mesh", pytest.param("part", marks=pytest.mark.brep)])
def test_an_assertion_about_the_whole_part_covers_all_of_it(ws: Any, ns: str) -> None:
    """The part has to stay 5 mm clear of another one: {"a": "block", "b": "wall"}. It is 10 mm away. Then a loose block is
    added that comes within 0.5 mm: the part is all its bodies, so the requirement fails."""
    for name, size, x in (("block", [40, 40, 10], 0), ("wall", [40, 40, 10], 50), ("low", [8, 6, 6], 25.5)):
        made = call(f"{ns}.primitive", shape="box", size_mm=size).models["out"]
        call("model.transform", model=made, translate_mm=[x, 0, 0], save_as=name)
    clear = {"a": "block", "b": "wall", "search_mm": 20}
    env = _assert("block", "measure.clearance", clear, "min_gap_mm >= 5", id="clear", save_as="block")
    assert _statuses(env["models"]["out"]) == {"clear": "pass"}
    env = envelope(f"{ns}.boolean", a="block", b="low", op="union", save_as="block")
    assert _model(ws, env["models"]["out"]).intents[0].params["with"] == {**clear, "a": "(all)"}
    check = call("check.intent", model="block")
    assert check.verdict == "fail" and check.checks[0].value == pytest.approx(0.5, abs=1e-6)


def test_selectors_in_free_form_values_lose_the_name_of_the_model(ws: Any) -> None:
    """{"at": "beam::..."} and {"target": "beam::..."}: a selector with the model's own name in front, inside a value without a
    type, or as the key of a temperature. It means the model that is checked, and follows its face when a hole further left
    takes its number. A selector of another model stays as written, a word that is no selector too, and one that picks
    nothing is refused."""
    beam = call("mesh.primitive", shape="box", size_mm=[100, 20, 6]).models["out"]
    pins = {}
    for x, r in ((40, 3), (47, 1.5), (-35, 3)):
        pin = call("mesh.primitive", shape="cylinder", r_mm=r, h_mm=40).models["out"]
        pins[x] = call("model.transform", model=pin, translate_mm=[x, 0, 0]).models["out"]
    call("mesh.boolean", a=beam, b=[pins[40], pins[47]], op="cut", save_as="beam")
    hook = "beam::primitive1.wall~1"
    solve = {
        "fixtures": ["beam::primitive1.side[-x]"],
        "loads": [{"at": hook, "force_n": [0, 0, -30]}, {"at": "lid::lid.top", "pressure_mpa": 1}],
        "voxel_mm": 2,
    }
    frame = {"type": "position", "target": hook, "tol_mm": 0.2, "nominal_mm": [40, 0, 0]}
    model = _assert("beam", "fe.voxel_static", solve, "max_disp_mm <= 1", id="stiff", save_as="beam")["models"]["out"]
    model = _assert(model, "measure.gdt", {"frame": frame}, "value_mm <= 0.2", id="spot", save_as="beam")["models"][
        "out"
    ]
    heat = {"material": "material:pla", "temps": {"beam::primitive1.side[-x]": 90, hook: "20 degC"}}
    model = _assert(model, "fe.thermal", heat, "max_temp_degc <= 90", id="heat", save_as="beam")["models"]["out"]
    drilled = envelope("mesh.boolean", a=model, b=pins[-35], op="cut", save_as="beam")["models"]["out"]
    for ref, k in ((model, 1), (drilled, 2)):
        now = {i.id: i.params["with"] for i in _model(ws, ref).intents}
        assert now["spot"]["frame"] == {**frame, "target": f"primitive1.wall~{k}"}
        assert [load["at"] for load in now["stiff"]["loads"]] == [f"primitive1.wall~{k}", "lid::lid.top"]
        assert now["stiff"]["fixtures"] == ["primitive1.side[-x]"]
        assert now["heat"]["temps"] == {"primitive1.side[-x]": 90, f"primitive1.wall~{k}": "20 degC"}
        assert _statuses(ref)["spot"] == "pass"
    env = _assert("beam", "measure.gdt", {"frame": {**frame, "target": "beam::primitive1.wal"}}, "value_mm <= 0.2")
    assert env["error"]["code"] == "E_REF_NOT_FOUND" and env["error"]["msg"].startswith("params.with.frame.target: ")


def test_places_and_held_axes_in_free_form_values_move_with_the_part(ws: Any) -> None:
    """The nominal place of a bore (position tolerance of measure.gdt) goes where the part goes, also when it was given with
    units, and a roller that holds z holds y after the part was laid on its side. Where no axis says it any more, the
    requirement is dropped with a warning. The word for the kind of tolerance is no selector, although a tag has the
    same name."""
    _lid(ws)
    model = call("model.tag", model="lid", name="position", select="primitive1.top").models["out"]
    frame = {"type": "position", "target": "bore", "tol_mm": 0.2, "nominal_mm": ["1 cm", 14, 0], "axis": "+z"}
    frame["axis"] = [0, 0, 1]
    model = _assert(model, "measure.gdt", {"frame": frame}, "value_mm <= 0.2", id="spot")["models"]["out"]
    held = ["primitive1.side[-x]", {"at": "primitive1.bottom", "dofs": "z"}]
    solve = {"fixtures": held, "loads": [{"at": "primitive1.side[+x]", "force_n": [0, 0, -40]}], "voxel_mm": 4}
    model = _assert(model, "fe.voxel_static", solve, "max_disp_mm <= 1", id="roller", save_as="lid")["models"]["out"]
    for change, spot, dofs in (
        ({"translate_mm": [30, 5, 0]}, (40, 19, 0), "z"),
        ({"rotate_deg": [0, 0, 180]}, (-10, -14, 0), "z"),
        ({"rotate_deg": [90, 0, 0]}, (10, 0, 14), "y"),
    ):
        moved = envelope("model.transform", model=model, **change, save_as="moved")["models"]["out"]
        now = {i.id: i.params["with"] for i in _model(ws, moved).intents}
        assert now["spot"]["frame"]["nominal_mm"] == pytest.approx(spot, abs=1e-9)
        assert now["spot"]["frame"]["type"] == "position"
        assert now["roller"]["fixtures"] == [held[0], {**held[1], "dofs": dofs}]
        assert _statuses(moved)["spot"] == "pass", change
    env = envelope("model.transform", model=model, rotate_deg=[30, 0, 0], save_as="moved")
    assert [i.id for i in _model(ws, env["models"]["out"]).intents] == ["spot"]
    assert [w["msg"] for w in env["warn"]] == [
        "model.transform: intent roller removed (fixtures[1].dofs=z lies along no axis any more)"
    ]


def test_an_assertion_about_a_line_of_a_drawing(ws: Any) -> None:
    """The right side of a 40 x 20 rectangle may be 15 mm long at most. It is named by its id, with or without the drawing in
    front, and with its layer, which looks like a folder: CUT/e1. After corners r 3 the straight side is 14 mm long and has
    another id: the requirement holds then. The cut line for the laser is as long as before."""
    call("sketch.rect", w_mm=40, h_mm=20, save_as="plan")
    call("draw.dims", target="plan", save_as="sheet")
    long = ("length_mm >= 1", "length_mm <= 15")
    for model, pick in (("plan", "plan::e1"), ("plan", "e1"), ("sheet", "sheet::CUT/e1"), ("sheet", "CUT/e1")):
        env = _assert(model, "measure.length", {"entity": pick}, *long, id="side", save_as="asked")
        assert _statuses(env["models"]["out"]) == {"side": "fail"}, pick
        kerf = envelope("draw.kerf", target="asked", kerf_mm=0.2, save_as="cut")
        assert _statuses(kerf["models"]["out"]) == {"side": "fail"}, pick
        round_ = envelope("sketch.fillet", sketch="asked", radius_mm=3, save_as="round")
        assert _statuses(round_["models"]["out"]) == {"side": "pass"}, pick


def test_an_assertion_can_compare_with_an_earlier_version(ws: Any) -> None:
    """The top may not move, and the shape may not change, by more than 0.1 mm against the version of today: that one is
    pinned, block@v1, and is not the model that is checked. After a slab of 1 mm was put on a corner of the top the shape
    is another one, and after a move by 1 mm the top as well, also when the new version has another name. Where only the
    pinned name stands in a call it is the checked model."""
    block = call("mesh.primitive", shape="box", size_mm=[30, 20, 10], feature="block").models["out"]
    call("model.transform", model=block, save_as="block")
    now = str(ws.resolve("block"))
    top = {"a": "block::block.top", "b": f"{now}::block.top"}
    env = _assert("block", "measure.distance", top, "distance_mm <= 0.1", id="top", save_as="block")
    shape = {"a": "block", "b": now}
    env = _assert("block", "measure.deviation", shape, "hausdorff_mm <= 0.1", id="shape", save_as="block")
    size = {"a": f"{ws.resolve('block')}::block.top", "b": "block.bottom"}
    env = _assert("block", "measure.distance", size, "distance_mm <= 10.5", id="size", save_as="block")
    now_with = [i.params["with"] for i in _model(ws, env["models"]["out"]).intents]
    assert now_with == [{**top, "a": "block.top"}, {"a": "(all)", "b": now}, {"a": "block.top", "b": "block.bottom"}]
    assert _statuses("block") == {"top": "pass", "shape": "pass", "size": "pass"}
    slab = call("mesh.primitive", shape="box", size_mm=[10, 10, 1], feature="slab").models["out"]
    slab = call("model.transform", model=slab, translate_mm=[8, 3, 5.5]).models["out"]
    call("mesh.boolean", a="block", b=slab, op="union", save_as="higher")
    assert _statuses("higher") == {"top": "pass", "shape": "fail", "size": "pass"}
    call("model.transform", model="block", translate_mm=[0, 0, 1], save_as="moved")
    assert _statuses("moved") == {"top": "fail", "shape": "fail", "size": "pass"}


def test_a_tag_and_a_model_of_the_same_name(ws: Any) -> None:
    """Where an operation without a model param takes a model or a selector, a bare word is a model, as everywhere. Only when
    there is no such model does it mean the tag. An identical copy under another name is another model: a requirement
    that compares the two goes on comparing them."""
    _lid(ws)
    call("mesh.primitive", shape="box", size_mm=[10, 10, 10], save_as="post")
    model = call("model.tag", model="lid", name="post", select="primitive1.top").models["out"]
    env = _assert(model, "measure.distance", {"a": "bore", "b": "post"}, "distance_mm >= 0", save_as="tagged")
    assert _model(ws, env["models"]["out"]).intents[0].params["with"] == {"a": "(bore)", "b": "post"}
    call("model.transform", model="lid", save_as="copy")
    env = _assert("lid", "measure.clearance", {"a": "lid", "b": "copy"}, "min_gap_mm >= 0", save_as="tagged")
    assert _model(ws, env["models"]["out"]).intents[0].params["with"] == {"a": "(all)", "b": "copy"}
