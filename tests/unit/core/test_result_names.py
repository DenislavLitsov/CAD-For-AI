"""What a result is called when nobody names it (section 4.11). Who works with plain names, "house" and not "house@v2",
must be able to change a part twice: an op that changes its main input saves the next version of it, whatever the
parameter is called, and an op that makes something else of it leaves the name alone and saves "<input>-<op>". The
reply says which version a plain name stood for."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal

import pytest

import cad_for_ai as cad
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.execute import CallOptions, execute
from cad_for_ai.core.op import Metric, OpSpecError, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.render import render_text
from cad_for_ai.core.result import Result
from cad_for_ai.core.types import AsmIn, MeshIn, ModelRef
from cad_for_ai.testing import approx, fixture_model


def _ok(op_name: str, /, **params: Any) -> Any:
    env = cad.call(op_name, **params)
    assert env.ok, (op_name, env.error)
    return env


def _read(env: Any) -> list[str] | None:
    """Which versions the reply says it has read; None when it says nothing about it."""
    return json.loads(env.to_json("normal"))["meta"].get("read")  # type: ignore[no-any-return]


def _volume(ref: str) -> float:
    return float(_ok("measure.volume", model=ref).data["volume_mm3"])


# --- an op that changes its main input -------------------------------------------------------------------------------


@pytest.mark.brep
def test_two_openings_in_one_wall(ws: Any) -> None:
    """A door 900 x 2100 and a window 1200 x 1000 in a wall 6000 x 2500 x 200, both made on the plain name: the window
    was cut into the closed wall."""
    _ok("arch.wall", path_mm=[[0, 0], [6000, 0]], height_mm=2500, thickness_mm=200, save_as="house")
    door = _ok("arch.opening", wall="house", at_mm=[-1500, 0], width_mm=900, height_mm=2100)
    window = _ok("arch.opening", wall="house", at_mm=[1500, 900], width_mm=1200, height_mm=1000)
    assert (door.models["out"], window.models["out"]) == ("house@v2", "house@v3")
    assert _volume("house") == approx((6000 * 2500 - 900 * 2100 - 1200 * 1000) * 200, rel=1e-9)
    assert _volume("house@v1") == approx(6000 * 2500 * 200, rel=1e-9)  # the closed wall is still there
    features = {name.split(".")[0] for name in ws.load("house").names.names()}
    assert {"opening1", "opening2"} <= features  # two openings, not one feature twice


@pytest.mark.brep
@pytest.mark.parametrize("op_name", ["part.boolean", "mesh.boolean", "mesh.boolean_exact"])
def test_two_cuts_in_one_plate(ws: Any, op_name: str) -> None:
    ws.save(fixture_model("box", x_mm=40, y_mm=30, z_mm=5, kernel="brep")[0], "plate", op="test", result=None)
    for name, x in (("pin", -10), ("rod", 12)):
        tool = _ok("model.transform", model="fixture:box:x_mm=4,y_mm=6,z_mm=9,kernel=brep", translate_mm=[x, 0, -2])
        ws.save(tool.model(), name, op="test", result=None)
    for tool, version in (("pin", "plate@v2"), ("rod", "plate@v3")):
        assert _ok(op_name, a="plate", b=tool, op="cut").models["out"] == version
    assert _volume("plate") == approx(40 * 30 * 5 - 2 * 4 * 6 * 5, rel=1e-6)


def test_two_mates_and_two_joints_in_one_assembly(ws: Any) -> None:
    for name in ("a", "b", "c"):
        ws.save(fixture_model("cube")[0], f"p{name}", op="test", result=None)
    _ok("asm.create", parts={"a": "pa", "b": "pb", "c": "pc"}, save_as="rig")
    for child, face, other, gap in (("b", "top", "bottom", 2), ("c", "side[+x]", "side[-x]", 3)):
        done = _ok("asm.mate", asm="rig", a=f"a/cube.{face}", b=f"{child}/cube.{other}", kind="distance", value_mm=gap)
    assert done.models["out"] == "rig@v3"
    placed = ws.load("rig").pose({})
    assert placed["b"][2, 3] - placed["a"][2, 3] == approx(12) and placed["c"][0, 3] - placed["a"][0, 3] == approx(13)
    for child in ("b", "c"):
        joint = _ok(
            "asm.add_joint", asm="rig", name=f"j_{child}", kind="ball", parent="a", child=child, origin_mm=[0, 0, 5]
        )
    assert joint.models["out"] == "rig@v5"
    assert sorted(link.name for link in ws.load("rig").joints) == ["j_b", "j_c"]


def test_a_sketch_and_a_drawing_keep_their_names(ws: Any) -> None:
    """A rectangle 40 x 20 rounded with r 3 and then grown by 1 mm: 42 x 22 with corners r 4."""
    import math

    ws.save(fixture_model("sketch_rect", w_mm=40, h_mm=20)[0], "plate", op="test", result=None)
    assert _ok("sketch.fillet", sketch="plate", radius_mm=3).models["out"] == "plate@v2"
    assert _ok("sketch.offset", sketch="plate", distance_mm=1).models["out"] == "plate@v3"
    assert _ok("sketch.info", sketch="plate").data["area_mm2"] == approx(42 * 22 - (4 - math.pi) * 16, rel=1e-6)


# --- an op that makes something else ---------------------------------------------------------------------------------


def test_a_second_setting_starts_from_the_same_part(ws: Any) -> None:
    """A house scaled 1:100 and then 1:50: the second model is not made from the first."""
    ws.save(fixture_model("box", x_mm=6000, y_mm=4000, z_mm=2500)[0], "house", op="test", result=None)
    sizes = []
    for scale in (0.01, 0.02):
        env = _ok("arch.scale_for_print", model="house", scale_ratio=scale, min_wall_mm=1.2)
        assert env.models["out"].partition("@")[0] == "house-scale_for_print"
        sizes.append(_ok("measure.bbox", model=env.models["out"]).data["size_mm"])
    assert sizes == [approx([60, 40, 25]), approx([120, 80, 50])]
    assert str(ws.resolve("house")) == "house@v1"


def test_a_lighter_part_does_not_replace_the_part(ws: Any) -> None:
    """60 % and then 50 % of a beam of 1536 mm3: the second is half of the beam, not half of the first."""
    ws.save(fixture_model("box", x_mm=24, y_mm=8, z_mm=8)[0], "beam", op="test", result=None)
    given = {
        "fixtures": ["box.side[-x]"],
        "loads": [{"faces": "box.side[+x]", "force_n": [0, 0, -10]}],
        "material": "material:pla",
        "voxel_mm": 2,
        "iterations": 4,
    }
    found = [_ok("opt.topology", model="beam", volume_ratio=v, **given) for v in (0.6, 0.5)]
    assert [env.models["out"] for env in found] == ["beam-topology@v1", "beam-topology@v2"]
    assert str(ws.resolve("beam")) == "beam@v1"
    assert _volume("beam-topology") == approx(1536 / 2, rel=1e-6)


@pytest.mark.brep
def test_a_painted_part_can_still_be_weighed(ws: Any) -> None:
    """The coloured surface for a picture has no volume: it was saved as the next version of the part."""
    ws.save(fixture_model("cylinder", r_mm=10, h_mm=20, kernel="brep")[0], "peg", op="test", result=None)
    red = _ok("asset.materials", model="peg", assign={"all": "paint_red"})
    assert red.models["out"] == "peg-materials@v1"
    assert _ok("measure.mass", model="peg", material="material:pla").data["mass_g"] > 0
    assert _ok("io.write", model="peg", path="peg.step").data["format"] == "step"
    # another colour for the picture is a change of the picture
    assert (
        _ok("asset.materials", model="peg-materials", assign={"all": "paint_blue"}).models["out"] == "peg-materials@v2"
    )


def test_a_pose_and_a_sheet_are_no_edits(ws: Any) -> None:
    ws.save(fixture_model("asm_hinge")[0], "box", op="test", result=None)
    joint = next(link.name for link in ws.load("box").joints if link.kind == "revolute")
    assert _ok("asm.pose", asm="box", pose={joint: 30}).models["out"] == "box-pose@v1"
    ws.save(fixture_model("flat_square")[0], "panel", op="test", result=None)
    assert _ok("draw.kerf", target="panel", kerf_mm=0.2).models["out"] == "panel-kerf@v1"
    assert str(ws.resolve("box")) == "box@v1" and str(ws.resolve("panel")) == "panel@v1"


@pytest.mark.brep
@pytest.mark.parametrize("op_name", ["part.boolean", "mesh.boolean", "mesh.boolean_exact"])
def test_a_look_at_an_overlap_leaves_the_part_alone(ws: Any, op_name: str) -> None:
    """An intersection is often made for its volume only: do lid and case collide? The case must not be the sliver of
    0.5 mm afterwards. A cut goes on from the case, not from the sliver."""
    for name, z, kernel in (("case", 6, "brep"), ("lid", 3, "brep")):
        ws.save(fixture_model("box", x_mm=50, y_mm=40, z_mm=z, kernel=kernel)[0], name, op="test", result=None)
    _ok("model.transform", model="lid", translate_mm=[0, 0, 5.5])
    overlap = _ok(op_name, a="case", b="lid", op="intersect")
    assert overlap.data["volume_mm3"] == approx(50 * 40 * 0.5, rel=1e-6)
    assert overlap.models["out"] == f"case-{op_name.split('.')[1]}@v1" and _read(overlap) == ["case@v1", "lid@v2"]
    assert not [w for w in overlap.warn if "the exact part is" in w["msg"]]  # case still means the exact part
    assert str(ws.resolve("case")) == "case@v1" and _volume("case") == approx(12000)
    cut = _ok(op_name, a="case", b="lid", op="cut")
    assert cut.models["out"] == "case@v2" and _volume("case") == approx(50 * 40 * 5.5, rel=1e-6)


def test_an_intersection_of_sketches_too(ws: Any) -> None:
    for name, w in (("plate", 40), ("slot", 10)):
        ws.save(fixture_model("sketch_rect", w_mm=w, h_mm=20)[0], name, op="test", result=None)
    assert _ok("sketch.boolean", a="plate", b="slot", op="intersect").models["out"] == "plate-boolean@v1"
    assert _ok("sketch.boolean", a="plate", b="slot", op="cut").models["out"] == "plate@v2"
    assert _ok("sketch.info", sketch="plate").data["area_mm2"] == approx(30 * 20)


# --- the version that was read ---------------------------------------------------------------------------------------


@pytest.fixture
def block(ws: Any) -> Any:
    for size in (10, 12):
        ws.save(fixture_model("box", x_mm=size, y_mm=8, z_mm=6)[0], "block", op="test", result=None)
    return ws


def test_the_reply_says_which_version_a_plain_name_was(block: Any) -> None:
    env = _ok("model.transform", model="block", translate_mm=[5, 0, 0])
    assert env.models["out"] == "block@v3" and _read(env) == ["block@v2"]
    assert "read block@v2" in render_text(env.full).splitlines()
    # a version that the caller has named needs no echo, and neither does a call without a model
    assert _read(_ok("measure.volume", model="block@v1")) is None
    assert _read(_ok("measure.volume", model="fixture:cube")) is None
    # every name once, in the order of the call
    block.save(block.load("block@v1"), "bar", op="test", result=None)
    both = _ok("mesh.boolean", a="block", b=["block@v1", "bar", "block"], op="union", save_as="sum")
    assert _read(both) == ["block@v3", "bar@v1"]


def test_a_call_with_many_parts_does_not_fill_the_reply(ws: Any) -> None:
    names = [f"p{i:02d}" for i in range(30)]
    for name in names:
        ws.save(fixture_model("cube")[0], name, op="test", result=None)
    env = _ok("asm.create", parts={name: name for name in names}, save_as="rig")
    assert _read(env) == [*(f"{name}@v1" for name in names[:12]), "+18"]
    assert json.loads(env.to_json("full"))["meta"]["read"] == [f"{name}@v1" for name in names]


def test_a_name_in_front_of_a_face_is_the_version_in_the_call(block: Any) -> None:
    """block::box.top beside model=block@v1 is a face of v1, and the reply and the record of the call say so. Where a call
    has no model of its own, the name in front of the face is the newest version."""
    given = {"region": "block::box.side[+x]", "samples": 200}
    env = _ok("measure.thickness", model="block@v1", **given)
    assert _read(env) == ["block@v1"] and env.full["inputs"]["region"] == "block@v1::box.side[+x]"
    assert env.data["min_mm"] == approx(10)  # v2 is 12 mm long
    env = _ok("measure.thickness", model="block", **given)
    assert _read(env) == ["block@v2"] and env.data["min_mm"] == approx(12)
    assert _read(_ok("measure.distance", a="block::box.top", b="block@v1::box.bottom")) == ["block@v2"]
    assert _read(_ok("mesh.boolean", a="block@v1", b="block", op="union", save_as="sum")) == ["block@v2"]


def test_a_stored_answer_belongs_to_the_version_that_was_named(block: Any) -> None:
    """What block::... beside block@v1 has answered must not answer for a face of v2, which is refused; and it stays
    good when v3 is saved."""

    def ask(front: str, **more: Any) -> Any:
        return cad.call(
            "measure.thickness", **{"model": "block@v1", "samples": 200, **more}, region=f"{front}::box.bottom"
        )

    first = ask("block")
    assert first.ok and ask("block@v1").meta["cached"]
    for front in ("block@v2", "block@latest"):
        assert ask(front).error.code == "E_PARAM_CONFLICT", front
    # the same for a model passed in memory, which is known by its content
    old = block.load("block@v1")
    assert ask("block", model=old).ok and ask("block@v2", model=old).error.code == "E_PARAM_CONFLICT"
    block.save(fixture_model("cube")[0], "block", op="test", result=None)
    again = ask("block")
    assert again.meta["cached"] and again.id == first.id


def test_a_stored_answer_says_the_version_of_this_call(block: Any) -> None:
    """v3 holds what v1 held: the answer comes from the cache, but the name stands for v3 now."""
    first = _ok("measure.volume", model="block@v1")
    block.save(block.load("block@v1"), "block", op="test", result=None)
    again = _ok("measure.volume", model="block")
    assert again.meta["cached"] and again.id == first.id and _read(again) == ["block@v3"]
    assert _read(_ok("measure.volume", model="block@v1")) is None


def test_a_pool_worker_says_it_too(block: Any) -> None:
    given = {"model": "block"}
    env = execute("measure.volume", given, CallOptions(workspace=Path(block.root), parallel=True, cache=False))
    assert env.ok and _read(env) == ["block@v2"]


# --- recipes and races -----------------------------------------------------------------------------------------------


@pytest.mark.brep
def test_who_has_read_the_newest_version_misses_nothing(ws: Any) -> None:
    """The newest version is the tool of this very union, so the result has what is in it: no version moved behind the
    back of the call."""
    ws.save(fixture_model("box", x_mm=40, y_mm=30, z_mm=5, kernel="brep")[0], "plate", op="test", result=None)
    _ok("model.transform", model="plate", translate_mm=[0, 0, 20])
    # a plane on the newest version is not the newest version: the copy lies at z 0 to 5 as v1 does
    mirrored = _ok("part.mirror", model="plate@v1", plane="plate@v2::plane(box.side[+x])", keep_original=False)
    assert mirrored.models["out"] == "plate@v3" and [w["code"] for w in mirrored.warn] == ["W_VERSION_RACE"]
    both = _ok("part.boolean", a="plate@v2", b=["plate@v3"], op="union")
    assert both.models["out"] == "plate@v4" and not both.warn and _volume("plate") == approx(2 * 6000)


def test_a_result_with_a_name_of_its_own_is_in_no_race(ws: Any) -> None:
    """The first pose is the home position, so rig-pose@v1 holds what rig@v1 holds. The third one is made from rig, which
    has not moved, and not from an old version of rig-pose."""
    ws.save(fixture_model("asm_hinge")[0], "rig", op="test", result=None)
    ws.save(ws.load("rig"), "rig-pose", op="test", result=None)
    joint = next(link.name for link in ws.load("rig").joints if link.kind == "revolute")
    for angle, version in ((20, "rig-pose@v2"), (40, "rig-pose@v3")):
        env = _ok("asm.pose", asm="rig", pose={joint: angle})
        assert env.models["out"] == version and not env.warn


def test_who_names_an_older_version_hears_what_is_missing(ws: Any) -> None:
    """A second cut from plate@v1, by choice or by mistake: nothing has moved meanwhile, but the first cut is not in it.
    No retry comes with it: the newest version is the result itself by then, so `plate` would be cut twice."""
    ws.save(fixture_model("box", x_mm=40, y_mm=30, z_mm=5)[0], "plate", op="test", result=None)
    for name, x in (("pin", -10), ("rod", 12)):
        tool = _ok("model.transform", model="fixture:box:x_mm=4,y_mm=6,z_mm=9", translate_mm=[x, 0, -2]).model()
        ws.save(tool, name, op="test", result=None)
    assert not _ok("mesh.boolean", a="plate@v1", b="pin", op="cut").warn
    for version, made, missing, volume in ((1, 3, 2, 6000 - 120), (2, 4, 3, 6000 - 2 * 120)):
        env = _ok("mesh.boolean", a=f"plate@v{version}", b="rod", op="cut")
        assert env.models["out"] == f"plate@v{made}" and _volume("plate") == approx(volume)
        (warning,) = env.warn
        assert (warning["code"], warning.get("retry")) == ("W_VERSION_RACE", None)
        said = f"plate@v{made} is made from v{version}, as asked: what changed up to v{missing} is not in it"
        assert warning["msg"] == said and env.summary.endswith("(version moved)")


@pytest.mark.parametrize("op_name", ["part.boolean", "mesh.boolean"])
@pytest.mark.brep
def test_what_a_cut_takes_away_is_not_in_the_result(ws: Any, op_name: str) -> None:
    """The plate less the plate with a hole is the plug of 120 mm3. It is called plate from then on, and what was done to
    the plate is not in it, although the call has read the newest version."""
    ws.save(fixture_model("box", x_mm=40, y_mm=30, z_mm=5, kernel="brep")[0], "plate", op="test", result=None)
    _ok("part.boolean", a="plate", b="fixture:box:x_mm=4,y_mm=6,z_mm=9,kernel=brep", op="cut")
    plug = _ok(op_name, a="plate@v1", b="plate", op="cut")
    assert plug.models["out"] == "plate@v3" and _volume("plate") == approx(120, rel=1e-6)
    assert _moved(plug) == ["plate@v3 is made from v1, as asked: what changed up to v2 is not in it"]
    beside = _ok(op_name, a="plate@v1", b="plate@v2", op="cut", save_as="plug")  # the way to compare two versions
    assert beside.models["out"] == "plug@v1" and not _moved(beside)


def _moved(env: Any) -> list[str]:
    """What the reply says about versions; its summary has the marker exactly then."""
    said = [w["msg"] for w in env.warn if w["code"] == "W_VERSION_RACE"]
    assert env.summary.count("version moved") == len(said) <= 1
    return said


@pytest.fixture
def pierced(ws: Any) -> Any:
    """A plate 40 x 30 x 5 and two pins for holes of 120 mm3 each. plate@v2 has the first hole, plate@v3 both."""
    ws.save(fixture_model("box", x_mm=40, y_mm=30, z_mm=5)[0], "plate", op="test", result=None)
    for name, x in (("pin", -10), ("rod", 12)):
        tool = _ok("model.transform", model="fixture:box:x_mm=4,y_mm=6,z_mm=9", translate_mm=[x, 0, -2]).model()
        ws.save(tool, name, op="test", result=None)
    assert not _moved(_ok("mesh.boolean", a="plate@v1", b="pin", op="cut"))
    assert not _moved(_ok("mesh.boolean", a="plate", b="rod", op="cut"))
    assert str(ws.resolve("plate")) == "plate@v3" and _volume("plate") == approx(6000 - 2 * 120)
    return ws


@pytest.mark.parametrize("cache", [True, False])
def test_an_earlier_call_once_more_says_what_is_missing(pierced: Any, cache: bool) -> None:
    """The first hole once more, from plate@v1: plate has only this hole again, whether the call is computed or its answer
    was stored. The reply says that the change up to v3 is missing. So it does when the call comes a second time, although
    nothing is saved then."""
    for _ in range(2):
        env = execute("mesh.boolean", {"a": "plate@v1", "b": "pin", "op": "cut"}, CallOptions(cache=cache))
        assert env.ok and env.meta["cached"] is cache and env.models["out"] == "plate@v4"
        assert _moved(env) == ["plate@v4 is made from v1, as asked: what changed up to v3 is not in it"]
        assert not any("retry" in w for w in env.warn) and _volume("plate") == approx(6000 - 120)
    events = [json.loads(line) for line in (Path(pierced.root) / ".cadforai" / "events.jsonl").read_text().splitlines()]
    assert [e["race"] for e in events if e["ev"] == "model" and e["name"] == "plate"] == [False, False, False, True]


def test_a_stored_warning_is_not_repeated_with_old_numbers(pierced: Any) -> None:
    """The first time, v2 and v3 are missing in the plate with the second hole only. Later calls get the same answer from
    the store, and the versions of their own time."""

    def ask(a: str) -> Any:
        return _ok("mesh.boolean", a=a, b="rod", op="cut")

    first = ask("plate@v1")
    said = "plate@v{} is made from v1, as asked: what changed up to v{} is not in it"
    assert _moved(first) == [said.format(4, 3)]
    assert _ok("model.transform", model="plate", translate_mm=[1, 0, 0]).models["out"] == "plate@v5"
    again = ask("plate@v1")
    assert (again.id, again.meta["cached"], again.models["out"]) == (first.id, True, "plate@v6")
    assert _moved(again) == [said.format(6, 5)]
    # plate holds what v1 held: who works with the name alone has read the newest version, and nothing is missing
    pierced.save(pierced.load("plate@v1"), "plate", op="test", result=None)
    plain = ask("plate")
    assert (plain.id, plain.meta["cached"], plain.models["out"]) == (first.id, True, "plate@v8")
    assert not _moved(plain) and plain.summary == first.summary.removesuffix(" (version moved)")
    # the record of the first call stays what it was
    assert [w["msg"] for w in pierced.result(first.id)["warn"]] == [said.format(4, 3)]


@op("x.names.inner_cut", version="0.1.0", returns={"volume_mm3": Metric("mm3", "what is left")})
def _inner_cut(ctx: Ctx) -> Result:
    """Cut the first plate in a call of its own (test op)."""
    cut = ctx.call("mesh.boolean", a="plate@v1", b="pin", op="cut", save_as="plate")
    return Result(data={"volume_mm3": cut.data["volume_mm3"]})


@pytest.mark.parametrize("cache", [True, False])
def test_an_inner_call_is_not_told(pierced: Any, cache: bool) -> None:
    """What a call saves inside of another one is a step on its way. The reply is the same whether the inner answer was
    stored or not."""
    env = execute("x.names.inner_cut", {}, CallOptions(cache=cache))
    assert env.ok and env.data["volume_mm3"] == approx(6000 - 120) and not _moved(env)
    assert str(pierced.resolve("plate")) == "plate@v4"


@op("x.names.two_cuts", version="0.1.0", produces="mesh", returns={"cuts": Metric("count", "cuts")})
def _two_cuts(ctx: Ctx, model: ModelRef) -> Result:
    """Cut pin and rod from a part with calls of its own (test op).

    Args:
        model: the part.
    """
    first = ctx.call("mesh.boolean", a=model, b="pin", op="cut").models["out"]
    cad.call("mesh.boolean", a=model, b="rod", op="cut")  # for a look; it is no step of the result
    return Result(data={"cuts": 2}, models=dict(ctx.call("mesh.boolean", a=first, b="rod", op="cut").models))


@op("x.names.removed", version="0.1.0", returns={"volume_mm3": Metric("mm3", "what the pin takes away")})
def _removed(ctx: Ctx, model: ModelRef) -> dict:
    """How much the pin would take from a part (test op).

    Args:
        model: the part.
    """
    cut = ctx.call("mesh.boolean", a=model, b="pin", op="cut").data["volume_mm3"]
    return {"volume_mm3": ctx.call("measure.volume", model=model).data["volume_mm3"] - cut}


@pytest.mark.parametrize("cache", [True, False])
def test_the_steps_inside_an_operation_leave_the_name_alone(ws: Any, cache: bool) -> None:
    """An operation of a plugin makes its result with booleans on the part. Under a name of its own the result leaves the
    part as it is, so that the next try starts from the same plate; without one it is the next plate. The same boolean by
    the user, before or after it, goes on from the plate as always, and none of them answers for the other."""
    ws.save(fixture_model("box", x_mm=40, y_mm=30, z_mm=5)[0], "plate", op="test", result=None)
    for name, x in (("pin", -10), ("rod", 12)):
        tool = _ok("model.transform", model="fixture:box:x_mm=4,y_mm=6,z_mm=9", translate_mm=[x, 0, -2]).model()
        ws.save(tool, name, op="test", result=None)

    def run(name: str, **params: Any) -> Any:
        env = execute(name, params, CallOptions(cache=cache))
        assert env.ok and not env.warn, (env.error, env.warn)
        return env

    for version in ("half@v1", "half@v1"):
        assert run("x.names.two_cuts", model="plate", save_as="half").models["out"] == version
        assert str(ws.resolve("plate")) == "plate@v1" and _volume("half") == approx(6000 - 2 * 120)
    assert str(ws.resolve("plate-boolean")).startswith("plate-boolean@v")
    assert run("x.names.removed", model="plate").data["volume_mm3"] == approx(
        120
    )  # it only looks, and goes by the name
    assert run("mesh.boolean", a="plate", b="pin", op="cut").models["out"] == "plate@v2"
    assert run("x.names.two_cuts", model="plate", save_as="half").ok and str(ws.resolve("plate")) == "plate@v2"
    assert run("x.names.two_cuts", model="plate").models["out"] == "plate@v3"


def test_other_markers_stay_when_nothing_has_moved(ws: Any) -> None:
    """The summary has the markers of two warnings: one is about the exact part, the other one about this call only."""
    ws.save(fixture_model("box", x_mm=40, y_mm=30, z_mm=5, kernel="brep")[0], "plate", op="test", result=None)
    _ok("model.transform", model="plate", translate_mm=[0, 0, 3])
    moved = _ok("mesh.boolean", a="plate@v1", b="fixture:box:x_mm=4,y_mm=6,z_mm=40", op="cut")
    assert moved.summary.endswith(" (tessellated) (version moved)") and len(_moved(moved)) == 1
    ws.save(ws.load("plate@v1"), "plate", op="test", result=None)
    plain = _ok("mesh.boolean", a="plate", b="fixture:box:x_mm=4,y_mm=6,z_mm=40", op="cut")
    assert plain.meta["cached"] and not _moved(plain) and plain.summary.endswith(" (tessellated)")


def test_results_that_leave_the_name_alone_say_nothing(pierced: Any) -> None:
    """The overlap of an older version, and a result with a name that the caller has chosen: plate stays what it is, so the
    answer from the store has nothing to say either."""
    for more, name in (({"op": "intersect"}, "plate-boolean"), ({"op": "cut", "save_as": "half"}, "half")):
        for version in (1, 1, 2):
            for a in ("plate@v1", "plate@v2") if version == 2 else ("plate@v1",):
                env = _ok("mesh.boolean", a=a, b="rod", **more)
                assert env.models["out"].partition("@")[0] == name and not _moved(env)
        env = _ok("mesh.boolean", a="plate@v1", b="rod", **more)
        assert env.meta["cached"] and env.models["out"] == f"{name}@v3" and not _moved(env)
    assert str(pierced.resolve("plate")) == "plate@v3"


def test_a_race_names_the_parameter_of_the_main_input(ws: Any, tmp_path: Path) -> None:
    """Somebody saves another version while the op runs: the retry pins the version read, in the parameter that it has."""
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):

        @op("mesh.fakeshift", version="1.0.0", returns={"x_mm": Metric("mm", "max x")}, produces="mesh", edits="base")
        def shift(ctx: Ctx, base: MeshIn) -> Result:
            """Move a part while somebody saves another one under its name.

            Args:
                base: the part.
            """
            mesh = ctx.load(base, "mesh")
            ws.save(mesh.translate((0, 9, 0)), "part", op="other", result=None)
            return Result(data={"x_mm": 1.0}, models={"out": mesh.translate((5, 0, 0))})

        ws.save(fixture_model("cube")[0], "part", op="test", result=None)
        env = cad.call("mesh.fakeshift", base="part")
        assert env.ok and env.models["out"] == "part@v3"
        (warning,) = [w for w in env.warn if w["code"] == "W_VERSION_RACE"]
        assert warning["retry"] == {"base": "part@v1"} and '{"base":"part@v1"}' in warning["msg"]


# --- the declaration -------------------------------------------------------------------------------------------------


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


@pytest.mark.parametrize(
    ("given", "problem"),
    [
        ({"edits": "wall", "produces": "mesh"}, "edits: 'wall' is not a parameter that takes a model"),
        ({"derives": "size", "produces": "mesh"}, "derives: 'size' is not a parameter that takes a model"),
        ({"edits": "part"}, "edits: the op produces no model"),
        ({"edits": "part", "derives": "rig", "produces": "mesh"}, "edits and derives exclude each other"),
        ({"edits": "part", "derives_when": ("how", 1), "produces": "mesh"}, "derives_when: 'how' is not a parameter"),
        ({"derives": "part", "derives_when": ("size", 1), "produces": "mesh"}, "derives_when goes with edits"),
        ({"edits": "part", "derives_when": ("op", "common"), "produces": "mesh"}, "derives_when: op is never 'common'"),
    ],
)
def test_a_wrong_declaration_is_refused(reg: Registry, given: dict[str, Any], problem: str) -> None:
    with pytest.raises(OpSpecError) as info:

        @op("mesh.fakewrong", version="1.0.0", returns={"n": Metric("count", "n")}, **given)
        def wrong(ctx: Ctx, part: ModelRef, rig: AsmIn, size: int = 1, op: Literal["cut", "both"] = "cut") -> dict:
            """An op.

            Args:
                part: a part.
                rig: an assembly.
                size: a number.
                op: what to do.
            """
            return {"n": size}

    assert problem in str(info.value)


def test_the_description_says_what_the_result_is_called(ws: Any) -> None:
    from cad_for_ai.core.registry import active

    def said(name: str) -> str:
        return str(active().get(name).params_schema["properties"]["save_as"]["description"])

    assert said("part.boolean") == (
        "workspace name for the produced model (default: the next version of a; for op=intersect the name of a with "
        "-boolean added)"
    )
    assert said("arch.opening") == "workspace name for the produced model (default: the next version of wall)"
    assert said("opt.topology") == (
        "workspace name for the produced model (default: the name of model with -topology added)"
    )
    assert said("part.primitive") == "workspace name for the produced model"
