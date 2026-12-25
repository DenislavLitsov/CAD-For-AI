"""Ctx.entities with a part in front of the selector ("bracket::box.top", section 4.9): on the model that an op works
on, the name must be that part and version, and the ids of the selection are those of that model. An exact solid counts
its faces from 0 and the mesh made from it has labels from 1, so the test part has three different sides and every face is
found again by its place."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

import cad_for_ai as cad
from cad_for_ai.core.ctx import Ctx
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.op import Metric, op
from cad_for_ai.core.registry import Registry, use_registry
from cad_for_ai.core.types import FaceSel, MeshIn, SolidIn
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.kernel.brep import BrepModel
from cad_for_ai.kernel.model import Intent
from cad_for_ai.testing import fixture_model

pytestmark = pytest.mark.brep

SIZE = (40.0, 24.0, 10.0)  # fixture:box stands on z = 0, centred on the z axis
CENTRES = {
    "box.side[-x]": (-20, 0, 5),
    "box.side[+x]": (20, 0, 5),
    "box.side[-y]": (0, -12, 5),
    "box.side[+y]": (0, 12, 5),
    "box.bottom": (0, 0, 0),
    "box.top": (0, 0, 10),
}


def _box(x: float = SIZE[0], y: float = SIZE[1], z: float = SIZE[2]) -> BrepModel:
    model, _ = fixture_model("box", x_mm=x, y_mm=y, z_mm=z, kernel="brep")
    return model


@pytest.fixture
def lid(ws: Workspace) -> Workspace:
    """lid@v1 is 40 x 24 x 10 mm, lid@v2 is 1 mm longer, pin is another part."""
    for name, model in (("lid", _box()), ("lid", _box(x=41)), ("pin", _box(8, 6, 30))):
        ws.save(model, name, op="test", result=None)
    return ws


@pytest.fixture
def reg(tmp_path: Path) -> Iterator[Registry]:
    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):
        yield registry


def _middle(mesh: Any, labels: tuple[int, ...]) -> np.ndarray:
    """The middle of the triangles with these labels."""
    verts, tris, lab = mesh.arrays()
    corners = np.asarray(verts)[np.unique(np.asarray(tris)[np.isin(lab, labels)])]
    return (corners.min(axis=0) + corners.max(axis=0)) / 2


@pytest.mark.parametrize("front", ["", "lid::", "lid@v1::", "lid@{hash}::"])
@pytest.mark.parametrize("face", CENTRES)
def test_every_face_is_found_on_the_model_that_is_worked_on(lid: Workspace, face: str, front: str) -> None:
    front = front.format(hash=lid.resolve("lid@v1").hash[:12])
    ctx = Ctx(op="mesh.x", workspace=lid)
    solid = ctx.load("lid@v1")
    mesh = ctx.load(solid, "mesh")
    on_mesh = ctx.entities(front + face, mesh)
    assert on_mesh.model is mesh and on_mesh.names == (face,)
    assert _middle(mesh, on_mesh.ids) == pytest.approx(CENTRES[face])
    on_solid = ctx.entities(front + face, solid)
    assert solid.face_props(on_solid.ids[0]).centroid_mm == pytest.approx(CENTRES[face])


@pytest.mark.parametrize(
    "selector",
    ["faces(max=z)", "face(normal=+z)", "edges(max=z)", "vertices(max=x)", "all", "bodies()", "box.top^box.side[+x]"],
)
def test_filters_edges_corners_and_bodies_too(lid: Workspace, selector: str) -> None:
    ctx = Ctx(op="mesh.x", workspace=lid)
    mesh = ctx.load("lid@v1", "mesh")
    plain, named = ctx.entities(selector, mesh), ctx.entities(f"lid@v1::{selector}", mesh)
    assert named == plain and named.model is mesh


def test_a_name_without_a_version_is_the_version_that_was_passed(lid: Workspace) -> None:
    ctx = Ctx(op="mesh.x", workspace=lid)
    old = ctx.load("lid@v1", "mesh")  # lid@v2 exists
    assert _middle(old, ctx.entities("lid::box.side[+x]", old).ids) == pytest.approx((20, 0, 5))
    now = Ctx(op="mesh.x", workspace=lid)
    new = now.load("lid", "mesh")
    assert _middle(new, now.entities("lid@v2::box.side[+x]", new).ids) == pytest.approx((20.5, 0, 5))


def test_the_latest_version_is_a_version(lid: Workspace) -> None:
    """lid alone is the version in the call, lid@latest the newest one: on lid@v1 that is another version."""
    ctx = Ctx(op="mesh.x", workspace=lid)
    old = ctx.load("lid@v1", "mesh")
    with pytest.raises(CadError, match="is on lid@v2, but mesh.x works on lid@v1"):
        ctx.entities("lid@latest::box.top", old)
    new = ctx.load("lid", "mesh")
    assert ctx.entities("lid@latest::box.top", new).names == ("box.top",)


@pytest.mark.parametrize("want", ["any", "mesh"])
@pytest.mark.parametrize("ref", ["lid@v1::box.top", "pin::box.top", "lid@v1::faces(max=z)", "pin::vertices(max=z)"])
def test_another_part_or_version_is_refused_with_both_names(lid: Workspace, ref: str, want: str) -> None:
    ctx = Ctx(op="mesh.x", workspace=lid, params={"model": "lid", "keep": ref})
    model = ctx.load("lid", want)  # type: ignore[arg-type]
    for look in (ctx.entities, ctx.selector):
        with pytest.raises(CadError) as info:
            look(ref, model)
        err = info.value
        other = "pin@v1" if ref.startswith("pin") else "lid@v1"
        assert (err.code, err.param) == ("E_PARAM_CONFLICT", "keep")
        assert other in err.msg and "mesh.x works on lid@v2" in err.msg and err.fix
    with pytest.raises(CadError, match="no model named 'lit'"):
        ctx.entities("lit::box.top", model)


@pytest.mark.parametrize(
    ("params", "name"),
    [
        ({"a": "x", "face": "pin::box.top"}, "face"),
        ({"a": ["x", "pin::box.top"]}, "a"),
        ({"loads": [{"at": "pin::box.top", "force_n": [0, 0, 1]}]}, "loads"),
        ({"assign": {"pin::box.top": "red"}}, "assign"),
        ({"placements": {"a": {"face": "pin::box.top"}}}, "placements"),
        ({"note": {"x": "pin::box.top"}, "face": "pin::box.top"}, "face"),  # the parameter itself comes first
    ],
)
def test_the_refusal_names_the_parameter(lid: Workspace, params: dict[str, Any], name: str) -> None:
    ctx = Ctx(op="mesh.x", workspace=lid, params={"model": "lid", **params})
    with pytest.raises(CadError) as info:
        ctx.entities("pin::box.top", ctx.load("lid"))
    assert info.value.param == name


def test_a_place_on_another_part_is_a_place(lid: Workspace) -> None:
    """A plane, an axis or a point holds no face number: a part can be mirrored at the plane of another one."""
    ctx = Ctx(op="part.mirror", workspace=lid)
    model = ctx.load("lid", "mesh")
    plane = ctx.entities("pin::plane(box.side[+x])", model)
    assert (plane.kind, plane.ids) == ("plane", ())
    assert plane.geometry["origin_mm"] == pytest.approx((4, 0, 15)) and plane.geometry["normal"] == (1, 0, 0)
    own = ctx.entities("lid::plane(box.side[+x])", model)
    assert own.geometry["origin_mm"] == pytest.approx((20.5, 0, 5))


def test_a_face_given_for_a_plane_says_how_to_write_the_plane(lid: Workspace) -> None:
    """The retry does what was meant: lid, 41 mm long, mirrored at the side of pin at x = 4 reaches from -20.5 to 28.5."""
    given = {"model": "lid", "plane": "pin::box.side[+x]", "keep_original": True, "save_as": "both"}
    refused = cad.call("part.mirror", **given)
    assert refused.error.code == "E_PARAM_CONFLICT" and refused.error.param == "plane"
    assert (
        refused.error.retry == {"plane": "pin::plane(box.side[+x])"}
        and refused.error.retry["plane"] in refused.error.fix
    )
    done = cad.call("part.mirror", **{**given, **refused.error.retry}).unwrap()
    lo, hi = lid.load("both").bbox()
    assert done.models["out"] and (lo[0], hi[0]) == pytest.approx((-20.5, 28.5))


@pytest.mark.parametrize("op", ["part.mirror", "part.split"])
@pytest.mark.parametrize("front", ["", "lid::", "lid@v2::"])
def test_so_does_a_face_of_the_part_itself(lid: Workspace, op: str, front: str) -> None:
    """Whatever stands in front, the retry is a text that the op can read: it goes on to the plane."""
    refused = cad.call(op, model="lid", plane=f"{front}box.side[+x]", save_as="out")
    assert (refused.error.code, refused.error.param) == ("E_PARAM_TYPE", "plane")
    assert refused.error.retry == {"plane": "plane(box.side[+x])"} and "use plane(box.side[+x])" in refused.error.fix
    done = cad.call(op, model="lid", save_as="out", **refused.error.retry)
    if op == "part.mirror":
        assert lid.load("out").bbox()[1][0] == pytest.approx(61.5)  # the mirrored one lies beyond x = 20.5
    else:
        assert done.error.code == "E_GEOM_EMPTY"  # nothing of lid lies beyond its own side


def test_the_path_of_a_sweep_is_on_the_part_that_is_named(lid: Workspace) -> None:
    ctx = Ctx(op="part.sweep", workspace=lid)
    model = ctx.load("lid")
    rail = ctx.entities("pin::box.side[+x]^box.side[+y]", model, foreign=True)
    assert rail.model is not model and rail.model.edge_props(rail.ids[0]).length_mm == pytest.approx(30)
    own = ctx.entities("lid::box.side[+x]^box.side[+y]", model, foreign=True)
    assert own.model is model


def test_a_moved_part_is_still_the_part(lid: Workspace) -> None:
    """An op that places or cuts its input selects on the result: the name in front is the input's."""
    ctx = Ctx(op="print.x", workspace=lid, params={"model": "lid@v1"})
    moved = ctx.load("lid@v1", "mesh").translate((100, 0, 0))
    for front in ("lid::", "lid@v1::", ""):
        assert _middle(moved, ctx.entities(f"{front}box.side[+x]", moved).ids) == pytest.approx((120, 0, 5))
    with pytest.raises(CadError, match="works on lid@v1"):
        ctx.entities("pin::box.side[+x]", moved)


def test_models_passed_in_memory(lid: Workspace) -> None:
    """A model object is the part whose content it has, in whatever version, and so is the mesh made from it."""
    from cad_for_ai.kernel.convert import to_mesh

    solid = lid.load("lid@v1")
    mesh = to_mesh(solid, tol_mm=0.01, angle_deg=2)
    for given in (solid, mesh):
        ctx = Ctx(op="mesh.x", workspace=lid, params={"model": given})
        model = ctx.load(given, "mesh")
        for front in ("lid::", "lid@v1::"):
            assert _middle(model, ctx.entities(f"{front}box.top", model).ids) == pytest.approx((0, 0, 10))
        ctx = Ctx(op="mesh.x", workspace=lid, params={"model": given})
        with pytest.raises(CadError, match=f"is on lid@v2, but mesh.x works on the {model.kind} that was passed"):
            ctx.entities("lid@v2::box.top", ctx.load(given, "mesh"))


def test_an_equal_copy_and_other_spellings_of_a_ref(ws: Workspace) -> None:
    """What counts is the content: a copy under another name, a result, a file and a fixture have the same faces."""
    from cad_for_ai import call

    made = call("part.primitive", shape="box", size_mm=list(SIZE), feature="box", save_as="lid")
    ws.save(ws.load("lid"), "copy", op="test", result=None)
    call("io.write", model="lid", path="parts/lid.step").unwrap()
    pairs = [
        ("lid", "copy"),
        ("lid", made.id),
        (made.id, "lid"),
        (f"{made.id}.models.out", "lid@v1"),
        ("parts/lid.step", "parts/lid.step"),
        ("parts/lid.step", "file:parts/lid.step"),
        ("fixture:box:x_mm=40,kernel=brep", "fixture:box:kernel=brep,x_mm=40"),
    ]
    for model, front in pairs:
        ctx = Ctx(op="mesh.x", workspace=ws)
        mesh = ctx.load(model, "mesh")
        name = next(n for n in mesh.names.names() if n.endswith("top"))
        assert ctx.entities(f"{front}::{name}", mesh) == ctx.entities(name, mesh), (model, front)


def test_the_name_of_an_older_copy_does_not_open_another_part(ws: Workspace) -> None:
    """blank is what case@v1 was: `case` alone is case@v2 today, so its faces are not those of blank."""
    for name, model in (("blank", _box()), ("case", _box()), ("case", _box(z=12))):
        ws.save(model, name, op="test", result=None)
    ctx = Ctx(op="mesh.x", workspace=ws)
    mesh = ctx.load("blank", "mesh")
    with pytest.raises(CadError, match="is on case@v2, but mesh.x works on blank@v1"):
        ctx.entities("case::box.top", mesh)
    assert ctx.entities("case@v1::box.top", mesh).names == ("box.top",)  # the same content


def test_faces_of_an_assembly_have_the_part_in_front(lid: Workspace) -> None:
    cad.call("asm.create", parts={"lid": "lid@v2", "bolt": "pin"}, save_as="rig").unwrap()
    lid.save(lid.load("rig").evolve(meta={"note": "changed"}), "rig", op="test", result=None)
    ctx = Ctx(op="asm.x", workspace=lid)
    asm = ctx.load("rig")
    assert ctx.selector("rig::lid/box.top", asm) == "lid/box.top"
    assert ctx.entities("rig@v2::lid/box.top", asm) == ctx.entities("lid/box.top", asm)
    with pytest.raises(CadError) as info:
        ctx.entities("lid::box.top", asm)
    assert info.value.code == "E_PARAM_CONFLICT" and "lid/box.top" in str(info.value.fix)
    with pytest.raises(CadError, match="is on rig@v1, but asm.x works on rig@v2"):
        ctx.entities("rig@v1::lid/box.top", asm)


def _advice(ws: Workspace, ref: str) -> str:
    ctx = Ctx(op="asm.x", workspace=ws)
    with pytest.raises(CadError) as info:
        ctx.entities(ref, ctx.load("rig"))
    assert info.value.code == "E_PARAM_CONFLICT" and "but asm.x works on rig@v1" in info.value.msg
    return str(info.value.fix)


def test_the_refusal_names_the_part_that_the_model_is(ws: Workspace) -> None:
    """In the assembly the parts have names of their own. Which one the model in front is, its content tells: a wrong name
    in the advice would be a face of another part."""
    for name, model in (("shell", _box()), ("cover", _box(z=4)), ("cover", _box(z=5)), ("bolt", _box(6, 6, 30))):
        ws.save(model, name, op="test", result=None)
    cad.call(
        "asm.create", parts={"base": "shell", "lid": "cover@v1", "m1": "bolt", "m2": "bolt"}, save_as="rig"
    ).unwrap()
    ws.save(_box(9, 9, 9), "stranger", op="test", result=None)
    for front in ("cover@v1", "cover", "cover@v2"):  # an earlier or later version of it is the same part
        assert _advice(ws, f"{front}::box.bottom").endswith(": lid/box.bottom"), front
    assert _advice(ws, "shell::faces(max=z)").endswith(": base/faces(max=z)")
    twice = _advice(ws, "bolt::box.top")  # which of the two is meant only the caller knows
    assert "m1/box.top" in twice and "m2/box.top" in twice and "base" not in twice and "lid" not in twice
    unknown = _advice(ws, "stranger::box.top")
    assert "base, lid, m1, m2" in unknown and "/box.top" not in unknown
    # the parts are called the other way round: the model shell is the part cover. Which one is meant stays open
    cad.call("asm.create", parts={"shell": "cover@v1", "cover": "shell"}, save_as="rig3").unwrap()
    ws.save(ws.load("rig3"), "rig", op="test", result=None)
    ctx = Ctx(op="asm.x", workspace=ws)
    with pytest.raises(CadError) as info:
        ctx.entities("shell::box.top", ctx.load("rig"))
    assert str(info.value.fix).endswith(": cover/box.top or shell/box.top")
    # a part that came from a file is known by its content as well
    cad.call("io.write", model="stranger", path="parts/knob.step").unwrap()
    cad.call("asm.create", parts={"k": "parts/knob.step", "b": "shell"}, save_as="rig2").unwrap()
    ws.save(ws.load("rig2"), "rig", op="test", result=None)
    ctx = Ctx(op="asm.x", workspace=ws)
    with pytest.raises(CadError) as info:
        ctx.entities("parts/knob.step::faces(max=z)", ctx.load("rig"))
    assert str(info.value.fix).endswith(": k/faces(max=z)")


def test_who_follows_the_refusal_gets_the_right_part(ws: Workspace) -> None:
    """cover lies 0.6 mm above shell. At least 1 mm is asked for, so the check has to fail; on the other faces of shell
    itself it would pass."""
    ws.save(_box(z=30), "shell", op="test", result=None)
    ws.save(_box(z=4), "cover", op="test", result=None)
    cad.call("model.transform", model="cover", translate_mm=[0, 0, 30.6]).unwrap()
    cad.call("asm.create", parts={"base": "shell", "lid": "cover"}, save_as="rig").unwrap()
    given = {"model": "rig", "kind": "clearance", "params": {"min_gap_mm": 1.0}, "save_as": "checked"}
    refused = cad.call("model.intent", targets=["base/box.top", "cover::box.bottom"], **given)
    advised = str(refused.error.fix).rsplit(" ", 1)[1]
    assert (refused.error.code, refused.error.param, advised) == ("E_PARAM_CONFLICT", "targets", "lid/box.bottom")
    cad.call("model.intent", targets=["base/box.top", advised], **given).unwrap()
    checked = cad.call("check.intent", model="checked")
    assert checked.verdict == "fail" and checked.checks[0].value == pytest.approx(0.6)
    refused = cad.call("asm.mate", asm="rig", a="base/box.top", b="cover::box.bottom", kind="distance", value_mm=2)
    assert (refused.error.param, str(refused.error.fix).rsplit(" ", 1)[1]) == ("b", "lid/box.bottom")


def test_a_selector_is_stored_without_the_name_of_its_part(lid: Workspace) -> None:
    ctx = Ctx(op="model.tag", workspace=lid)
    model = ctx.load("lid")
    for ref, stored in (
        ("box.top", "box.top"),
        ("lid::box.top", "box.top"),
        ("lid@v2::faces(max=z)+box.bottom", "faces(max=z)+box.bottom"),
    ):
        assert ctx.selector(ref, model) == stored


def _older(ws: Workspace, name: str, front: str, save: str, script: bool = False) -> None:
    """The newest `name` with a requirement on its height as an older version stored it, with `front` before the targets: by
    model.intent, or by a script, which says nothing of where the model comes from."""
    ends = (f"{front}::box.top", f"{front}::box.bottom")
    model, read = ws.load(name).evolve(intents=(Intent("high", "dimension", ends, {"plus_mm": 0.1}),)), ws.resolve(name)
    if script:
        ws.save(model, save, op="cad.save", result=None)
        return
    rid = f"r:{model.version_hash()[:12]}"
    ws.store_result(rid, {"op": "model.intent@1.0.0", "inputs": {"model": str(read), "targets": list(ends)}})
    ws.save(model, save, op="model.intent@1.0.0", result=rid, parent=read.hash)


def _targets(ws: Workspace, name: str, want: str = "any") -> tuple[str, ...]:
    ctx = Ctx(op="check.x", workspace=ws)
    model = ctx.load(name, want)  # type: ignore[arg-type]
    (intent,) = model.intents
    found = ctx.targets(intent, model)
    assert found in (("box.top", "box.bottom"), intent.targets)
    return found


def _intents(ws: Workspace, name: str) -> tuple[Intent, ...]:
    return ws.load(name).intents if "/" not in name else ()  # a face of an assembly is no model


def _by_older(ws: Workspace, op_name: str, save: str, **given: Any) -> None:
    """What an operation makes of parts with older requirements, as older versions saved it: a target with a name in front
    went on as it was written. They noted no parent for the main input of part.boolean; the record of the call has it."""
    done = cad.call(op_name, **given, save_as=save)
    assert done.ok, done.error
    brought = tuple(i for key in ("model", "asm", "a", "b") if key in given for i in _intents(ws, given[key]))
    ws.save(ws.load(save).evolve(intents=brought), save, op=f"{op_name}@1.0.0", result=done.id)


OWN = ("box.top", "box.bottom")


@pytest.mark.parametrize("want", ["any", "mesh"])
def test_a_stored_name_in_front_is_an_earlier_name_or_another_part(lid: Workspace, want: str) -> None:
    """The requirement of the lid went on with it through a cut, a turn and a union, under other names: it is on the part
    that has it. One on the lid that is stored with the pin is on the lid."""
    _older(lid, "lid", "lid@v2", "lid")
    _older(lid, "pin", "lid", "plug")
    _by_older(lid, "part.boolean", "cut", a="lid", b="pin", op="cut")
    _by_older(lid, "model.transform", "high", model="cut", translate_mm=[0, 0, 30])
    _by_older(lid, "part.boolean", "both", a="pin", b="high", op="union")
    for name in ("lid", "cut", "high", "both"):
        assert _targets(lid, name, want) == OWN, name
    assert _targets(lid, "plug", want) == ("lid::box.top", "lid::box.bottom")
    # the targets of an assembly are "<part>/<face>". Older versions left them as the part had them: the name of a part in
    # front is no earlier name of the assembly, which has no face box.top
    assert cad.call("asm.create", parts={"a": "high", "b": "plug"}, save_as="rig").ok
    assert [i.targets for i in lid.load("rig").intents] == [
        ("a/box.top", "a/box.bottom"),
        ("lid::box.top", "lid::box.bottom"),
    ]
    lid.store_result("r:0123456789ab", {"op": "asm.create@1.0.0", "inputs": {"parts": {"a": str(lid.resolve("lid"))}}})
    old = lid.load("rig").evolve(intents=lid.load("lid").intents)
    lid.save(old, "old_rig", op="asm.create@1.0.0", result="r:0123456789ab")
    if want == "any":
        assert _targets(lid, "old_rig") == ("lid@v2::box.top", "lid@v2::box.bottom")


def test_the_part_had_other_names_before(lid: Workspace) -> None:
    """The lid is saved as cover, then somebody puts a requirement on it with the name that it had first. The pin was
    only the tool of the cut, so its name in front means the pin."""
    _by_older(lid, "part.boolean", "cover", a="lid", b="pin", op="cut")
    _by_older(lid, "model.transform", "cap", model="cover", translate_mm=[0, 0, 5])
    for front, found in (
        ("lid", OWN),
        ("cover@v1", OWN),
        ("cap", OWN),
        ("pin", ("pin::box.top", "pin::box.bottom")),
    ):
        _older(lid, "cap", front, "cap")
        assert _targets(lid, "cap") == found, front
    # an assembly has earlier names too
    assert cad.call("asm.create", parts={"a": "lid", "b": "pin"}, save_as="rig").ok
    move = {"a": "a/box.top", "b": "b/box.bottom", "kind": "distance", "value_mm": 2}
    _by_older(lid, "asm.mate", "closed", asm="rig", **move)
    ends = ("rig::a/box.top", "rig::b/box.bottom")
    old = lid.load("closed").evolve(intents=(Intent("gap", "dimension", ends, {}),))
    lid.store_result("r:0123456789ab", {"op": "model.intent@1.0.0", "inputs": {"model": str(lid.resolve("closed"))}})
    lid.save(old, "closed", op="model.intent@1.0.0", result="r:0123456789ab")
    ctx = Ctx(op="check.x", workspace=lid)
    assert ctx.targets(old.intents[0], ctx.load("closed")) == ("a/box.top", "b/box.bottom")


def test_after_a_clean_up(lid: Workspace) -> None:
    """ws.gc removes old versions of a name. The records of the calls still have them, so the cut lid is known as the lid,
    and all that reads its requirements goes on working."""
    _older(lid, "lid", "lid", "lid")
    _by_older(lid, "part.boolean", "cover", a="lid", b="pin", op="cut")
    _older(lid, "cover", "pin", "wrong")
    made_from = str(lid.resolve("lid"))
    for x in (1, 2):
        _by_older(lid, "model.transform", "lid", model="lid", translate_mm=[x, 0, 0])
    lid.gc(keep_versions=1, grace_s=0)
    with pytest.raises(CadError, match="removed by ws.gc"):
        lid.resolve(made_from)
    assert _targets(lid, "cover") == OWN
    assert _targets(lid, "wrong") == ("pin::box.top", "pin::box.bottom")
    measured = cad.call("fit.stackup", model="cover", intents=["high"])
    assert measured.ok and measured.data["nominal_mm"] == pytest.approx(10), measured.error


def test_an_older_requirement_goes_on_with_its_faces(lid: Workspace) -> None:
    """From the next step on it is stored like a new one, and stays on its face: the top of the lid lies below after half a
    turn, and its bottom is the second of two after the union with the pin. One about another part stays as it is."""
    top = Intent("solid", "solid_zone", ("lid::faces(normal=+z)",), {"reach_mm": 1})
    lid.save(lid.load("lid").evolve(intents=(top,)), "lid", op="test", result=None)
    assert cad.call("model.transform", model="lid", rotate_deg=[180, 0, 0], save_as="turned").ok
    (kept,) = lid.load("turned").intents
    assert kept.targets == ("box.top",)
    _older(lid, "lid", "lid", "cover")
    assert cad.call("model.transform", model="cover", translate_mm=[0, 0, 30]).ok
    assert cad.call("part.boolean", a="pin", b="cover", op="union", save_as="both").ok
    (kept,) = lid.load("both").intents
    both = lid.load("both")
    heights = [both.face_props(both.names.ids(name)[0]).centroid_mm[2] for name in kept.targets]
    assert kept.targets == ("box.top", "box.bottom~2") and heights == pytest.approx([40, 30])
    _older(lid, "pin", "lid", "plug")
    assert cad.call("model.transform", model="plug", translate_mm=[0, 0, 5]).ok
    (kept,) = lid.load("plug").intents
    assert kept.targets == ("lid::box.top", "lid::box.bottom")


def test_an_answer_about_an_older_requirement_is_used_again(lid: Workspace) -> None:
    """Whatever is saved beside it. Only the name in front counts: as soon as a model is called so, the requirement can be
    about that one."""
    _older(lid, "lid", "lid", "lid")
    _by_older(lid, "part.boolean", "cover", a="lid", b="pin", op="cut")
    _older(lid, "pin", "stranger", "plug")

    def asked(name: str) -> tuple[Any, str]:
        env = cad.call("check.intent", model=name)
        assert env.ok, env.error
        ((_, _, status, *_),) = env.data["intents"]["rows"]
        return env.meta["cached"], status

    for name in ("lid", "cover", "plug"):
        assert asked(name) == (False, "measured")
    lid.save(_box(3, 3, 3), "something", op="test", result=None)
    for name in ("lid", "cover", "plug"):
        assert asked(name) == (True, "measured"), name
    lid.save(_box(3, 3, 3), "stranger", op="test", result=None)
    assert asked("plug") == (False, "unchecked") and asked("lid") == (True, "measured")


def test_two_equal_plates_are_two_parts(ws: Workspace) -> None:
    """Both plates were made with the same numbers, so they had the same content at first. A requirement on the upper one
    that is stored with the lower one is about the upper one."""
    given = {"shape": "box", "size_mm": [40, 24, 4], "feature": "box"}
    for name in ("lower", "upper"):
        assert cad.call("part.primitive", **given, save_as=name).ok
    assert ws.resolve("lower").hash == ws.resolve("upper").hash
    assert cad.call("model.transform", model="upper", translate_mm=[0, 0, 20]).ok
    _older(ws, "lower", "upper", "old")
    assert _targets(ws, "old") == ("upper::box.top", "upper::box.bottom")
    _older(ws, "lower", "lower", "good")
    assert _targets(ws, "good") == ("box.top", "box.bottom")
    # nor is it on the lower one when the upper one is united with it before
    assert cad.call("part.boolean", a="lower@v1", b="upper", op="union", save_as="both").ok
    _older(ws, "both", "upper", "stack")
    assert _targets(ws, "stack") == ("upper::box.top", "upper::box.bottom")
    # without a record of the call only the content of the parent is known, and both have it: that cannot be told
    bare = ws.load("lower@v1").evolve(intents=ws.load("old").intents)
    ws.save(bare, "bare", op="test", result=None, parent=ws.resolve("lower@v1").hash)
    assert _targets(ws, "bare") == ("upper::box.top", "upper::box.bottom")
    # in an assembly the faces of a part get its name there, and what is about the other plate stays as it is
    rig = cad.call("asm.create", parts={"a": "old", "b": "good"}, save_as="rig")
    assert rig.ok and [i.targets for i in ws.load("rig").intents] == [
        ("upper::box.top", "upper::box.bottom"),
        ("b/box.top", "b/box.bottom"),
    ]


def test_a_stored_name_that_nobody_knows(lid: Workspace) -> None:
    """A part that was renamed, or came from another project: the workspace has no model of the old name. Where it has
    one, and nothing says that the part was made from it, the requirement is not taken for one on this part."""
    own = ("box.top", "box.bottom")
    _older(lid, "lid", "cover", "top", script=True)
    assert _targets(lid, "top") == own
    _older(lid, "lid", "pin", "case", script=True)
    assert _targets(lid, "case") == ("pin::box.top", "pin::box.bottom")
    # a script has copied a part with its requirement: the same content is the same part
    _older(lid, "lid", "lid", "lid")
    cad.save(lid.load("lid"), "copy")
    assert _targets(lid, "copy") == own


def test_a_file_that_is_called_like_a_model(ws: Workspace) -> None:
    """The name in front of a requirement in a file is that of the file: a model of the same name changes nothing."""
    ws.save(_box(), "cover", op="test", result=None)
    _older(ws, "cover", "cover", "sent")
    done = cad.call("io.write", model="sent", path="cover.step")
    assert done.ok, done.error
    ws.save(_box(8, 6, 30), "cover", op="test", result=None)
    ctx = Ctx(op="check.x", workspace=ws, params={"model": "cover.step"})
    model = ctx.load("cover.step")
    intent = Intent("high", "dimension", ("cover::box.top", "cover::box.bottom"), {})
    assert ctx.targets(intent, model) == ("box.top", "box.bottom")


def test_through_an_op_on_a_mesh_and_its_second_kernel(reg: Registry, ws: Workspace) -> None:
    """An op reads the height of a face from its triangles; crosscheck=true runs it again on the tessellation, which it
    gets in memory: both know the part by its name."""

    @op("measure.faceheight", version="1.0.0", returns={"z_mm": Metric("mm", "height of the face")})
    def height(ctx: Ctx, model: SolidIn, face: FaceSel) -> dict:
        """The height of a face, from its triangles.

        Args:
            model: the part.
            face: the face.
        """
        mesh = ctx.load(model, "mesh")
        return {"z_mm": float(_middle(mesh, ctx.entities(face, mesh).ids)[2])}

    ws.save(_box(), "lid", op="test", result=None)
    for front in ("", "lid::", "lid@v1::"):
        env = cad.call("measure.faceheight", model="lid", face=f"{front}box.top", crosscheck=True)
        assert env.ok, env.error
        assert env.data == {"z_mm": 10}
        assert "W_CROSSCHECK_MISMATCH" not in [w["code"] for w in env.warn]


def test_a_stored_answer_follows_the_version_not_the_name(reg: Registry, ws: Workspace) -> None:
    """`lid::box.top` with model=lid@v1 means v1, also after lid@v2 was saved, and lid alone means the newest."""

    @op("measure.facetop", version="1.0.0", returns={"z_mm": Metric("mm", "height of the face")})
    def top(ctx: Ctx, model: MeshIn, faces: list[str]) -> dict:
        """The height of the first face, from its triangles.

        Args:
            model: the part.
            faces: selectors.
        """
        mesh = ctx.load(model, "mesh")
        return {"z_mm": float(_middle(mesh, ctx.entities(faces[0], mesh).ids)[2])}

    ws.save(_box(), "lid", op="test", result=None)
    first = cad.call("measure.facetop", model="lid", faces=["lid::box.top"])
    ws.save(_box(z=14), "lid", op="test", result=None)
    assert first.data == {"z_mm": 10}
    assert cad.call("measure.facetop", model="lid", faces=["lid::box.top"]).data == {"z_mm": 14}
    assert cad.call("measure.facetop", model="lid@v1", faces=["lid::box.top"]).data == {"z_mm": 10}
    refused = cad.call("measure.facetop", model="lid", faces=["lid@v1::box.top"])
    assert not refused.ok and refused.error.code == "E_PARAM_CONFLICT" and refused.error.param == "faces"
