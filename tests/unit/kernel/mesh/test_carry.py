"""kernel.carry (section 2.6, D24): tags and intents through kernel operations, losses warned, lineage extended."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import manifold3d as m3
import numpy as np
import pytest

from cad_for_ai.kernel import guards
from cad_for_ai.kernel.carry import Loss, carry, fingerprint_tag, read_fingerprint_tag, report_losses, resolves
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.model import Intent, Provenance
from cad_for_ai.kernel.names import NameTable
from cad_for_ai.kernel.select import select


def box(feature: str, size=(10.0, 10.0, 10.0), at=(0.0, 0.0, 0.0)) -> MeshModel:
    return MeshModel.from_manifold(m3.Manifold.cube(size, True).translate(at), feature=feature, roles_by_normal=True)


def pin() -> MeshModel:
    return MeshModel.from_manifold(
        m3.Manifold.cylinder(20, 3, -1, 32, True), feature="hole", role="wall", roles_by_normal=True
    )


KEEP = Intent(id="keep_out_1", kind="keep_out", targets=("box.top",), params={"min_gap_mm": 1.0}, why="lid area")
GAP = Intent(id="clearance_1", kind="clearance", targets=("box.side[+x]", "hole.wall"), params={"min_gap_mm": 0.3})


def codes(records: list[dict]) -> list[str]:
    return [r["code"] for r in records]


def test_one_intent_survives_boolean_transform_and_surface_repair() -> None:
    start = box("box").evolve(intents=(KEEP,), tags={"lid": "box.top"})
    tool = pin()
    with guards.collect_warnings() as warned:
        cut = carry([start, tool], start.boolean(tool, "cut", feature="cut1"), op="mesh.boolean@1.0.0")
        assert cut.intents == (KEEP,)
        turned = carry([cut], cut.transform(np.diag([1.0, -1.0, 1.0, 1.0])), op="model.transform@1.0.0")
        assert turned.intents == (KEEP,)  # kept once, not duplicated
        repaired = carry([turned], turned.to_surface().to_mesh(), op="mesh.repair@1.0.0")
    assert warned == []
    assert repaired.intents == (KEEP,)
    assert dict(repaired.tags) == {"lid": "box.top"}
    assert repaired.provenance is not None
    assert repaired.provenance.lineage == ("mesh.boolean", "mesh.repair", "model.transform")


@pytest.mark.brep
def test_one_intent_survives_a_tessellation() -> None:
    import build123d as bd

    from cad_for_ai.kernel.brep import BrepModel

    try:
        solid = BrepModel.from_shape(bd.Box(10, 10, 10), feature="plate")
    except NotImplementedError:
        pytest.skip("kernel.brep is not implemented yet")
    target = solid.names.names()[0]
    intent = Intent(id="draft_1", kind="draft", targets=(target,), params={"min_deg": 1.0})
    solid = solid.evolve(intents=(intent,))
    with guards.collect_warnings() as warned:
        mesh = carry([solid], solid.tessellate(0.01, 2.0), op="model.convert@1.0.0")
    assert warned == []
    assert mesh.kind == "mesh"
    assert mesh.intents == (intent,)
    assert mesh.names.ids(target)


def test_a_removed_target_warns_intent_lost() -> None:
    start = box("box").evolve(intents=(KEEP,))
    _, below = start.split_plane((0.0, 0.0, 1.0), 0.0, feature="sp")
    with guards.collect_warnings() as warned:
        out = carry([start], below, op="mesh.split@1.0.0")
    assert out.intents == ()
    assert codes(warned) == ["W_INTENT_LOST"]
    assert warned[0]["intents"] == ["keep_out_1"]
    assert "mesh.split" in warned[0]["msg"] and "keep_out_1" in warned[0]["msg"]


def test_fixed_target_counts_drop_the_intent_and_one_plus_keeps_the_rest() -> None:
    draft = Intent(id="draft_1", kind="draft", targets=("box.top", "box.bottom"), params={"min_deg": 1.0})
    start = box("box").evolve(intents=(GAP, draft))
    above, _ = start.split_plane((0.0, 0.0, 1.0), 0.0, feature="sp")
    with guards.collect_warnings() as warned:
        out = carry([start], above, op="mesh.split")
    # clearance has no hole.wall on the box: it can no longer be checked and is removed;
    # draft (1+ targets) keeps box.top and loses box.bottom
    assert [i.id for i in out.intents] == ["draft_1"]
    assert out.intents[0].targets == ("box.top",)
    assert codes(warned) == ["W_INTENT_LOST"]
    assert sorted(warned[0]["intents"]) == ["clearance_1", "draft_1"]


def test_ids_clash_and_identical_records_unite_once() -> None:
    other = Intent(id="keep_out_1", kind="keep_out", targets=("box.bottom",), params={"min_gap_mm": 2.0})
    a = box("box").evolve(intents=(KEEP,), tags={"t": "box.top"})
    b = box("box").evolve(intents=(KEEP, other), tags={"t": "box.bottom"})
    out = carry([a, b], box("box"), op="mesh.boolean")
    assert [i.id for i in out.intents] == ["keep_out_1", "keep_out_1_2"]
    assert out.intents[1].targets == ("box.bottom",)
    assert dict(out.tags) == {"t": "box.top", "t_2": "box.bottom"}


def test_a_record_held_under_a_renamed_id_is_kept_once() -> None:
    """Two inputs carry the same tag mount = box.top and the same intent keep_out_1, while the output has its own
    mount = box.bottom and another keep_out_1: each input record is added once, as mount_2 and keep_out_1_2."""
    own = Intent(id="keep_out_1", kind="keep_out", targets=("box.bottom",), params={"min_gap_mm": 2.0})
    output = box("box").evolve(tags={"mount": "box.bottom"}, intents=(own,))
    a = box("box").evolve(tags={"mount": "box.top"}, intents=(KEEP,))
    b = box("box").evolve(tags={"mount": "box.top"}, intents=(KEEP,))
    out = carry([a, b], output, op="mesh.boolean")
    assert dict(out.tags) == {"mount": "box.bottom", "mount_2": "box.top"}
    assert [(i.id, i.targets) for i in out.intents] == [("keep_out_1", ("box.bottom",)), ("keep_out_1_2", ("box.top",))]


def test_an_intent_with_tuple_params_unites_with_its_stored_copy(tmp_path: Path) -> None:
    """An envelope intent built with max_size_mm=(20, 20, 20) equals its saved and loaded copy (params in JSON form),
    so carrying the in-memory model into the loaded one keeps one intent, not envelope_1 and envelope_1_2."""
    env = Intent(id="envelope_1", kind="envelope", targets=("all",), params={"max_size_mm": (20, 20, 20)})
    m = box("box").evolve(intents=(env,))
    m.save(tmp_path / "m")
    loaded = MeshModel.load(tmp_path / "m")
    with guards.collect_warnings() as warned:
        out = carry([m], loaded.translate((1.0, 0.0, 0.0)), op="model.transform")
    assert [i.id for i in out.intents] == ["envelope_1"] and warned == []


def test_assembly_lifts_records_per_instance_only() -> None:
    """A repeated part gets independent targets. Parts on other plates do not leak into this one."""
    from cad_for_ai.kernel.asm import AsmModel, PartRef

    cube = box("box")
    fp = fingerprint_tag(cube, cube.names.ids("box.bottom"))
    part = cube.evolve(tags={"top": "box.top", "bottom": fp}, intents=(KEEP,))
    elsewhere = pin().evolve(tags={"wall": "hole.wall"})
    parts = {k: PartRef(part.version_hash(), k) for k in ("b", "a")}
    asm = AsmModel(parts=parts).with_parts(dict.fromkeys(parts, part))
    with guards.collect_warnings() as warned:
        out = carry([part, elsewhere], asm, op="print.arrange")
        repeated = carry([part, part], out, op="asm.create")
    assert not warned
    assert dict(out.tags) == {"top": "a/box.top", "top_2": "b/box.top", "bottom": "a/bottom", "bottom_2": "b/bottom"}
    assert [i.targets for i in out.intents] == [("a/box.top",), ("b/box.top",)]
    assert [i.id for i in out.intents] == [KEEP.id, KEEP.id + "_2"]
    assert repeated.intents == out.intents and repeated.tags == out.tags


def test_an_assembly_read_with_its_parts_loses_nothing() -> None:
    """An operation reads an assembly and each of its parts, and makes one mesh of them (arch.scale_for_print). The parts
    bring their tags and requirements themselves, so the assembly's copies (a/box.top) are not lost. A record that only
    the assembly has, or that belongs to a part which was not read, is."""
    from cad_for_ai.kernel.asm import AsmModel, PartRef

    cube = box("box")
    fp = fingerprint_tag(cube, cube.names.ids("box.bottom"))
    part = cube.evolve(tags={"lid": "box.top", "floor": fp}, intents=(KEEP, dataclasses.replace(KEEP, id="own")))
    rod = pin().evolve(tags={"grip": "hole.wall"})
    refs = {k: PartRef(m.version_hash(), k) for k, m in (("a", part), ("b", rod))}
    asm = carry([part, rod], AsmModel(parts=refs).with_parts({"a": part, "b": rod}), op="asm.create")
    assert set(asm.tags) == {"lid", "floor", "grip"} and len(asm.intents) == 2
    asm = asm.evolve(tags={**asm.tags, "front": "a/box.side[+x]"})
    with guards.collect_warnings() as warned:
        out = carry([asm, part], part.translate((5.0, 0.0, 0.0)), op="arch.scale_for_print")
    assert set(out.tags) == {"lid", "floor"} and [i.id for i in out.intents] == [KEEP.id, "own"]
    assert [w["msg"] for w in warned] == ["arch.scale_for_print: tags front, grip no longer resolve"]


def test_part_qualified_targets_are_resolved_inside_the_part() -> None:
    """Assembly targets are part-qualified ("lid/cylinder.top", 2.6). A lost face of a part, an unknown part and a
    qualifier on a model without parts do not resolve, so carry drops them with W_INTENT_LOST / W_TAG_LOST; a
    target that is no selector at all makes resolves raise E_REF_SYNTAX and carry drop it, named "(not a
    selector)"; a part whose model is neither attached nor in the workspace cannot be judged and is kept."""
    from cad_for_ai.core.errors import CadError
    from cad_for_ai.kernel.asm import AsmModel, Joint, PartRef
    from cad_for_ai.kernel.fixtures import get_fixture

    cube, _ = get_fixture("cube")
    lid, _ = get_fixture("cylinder")
    parts = {"base": PartRef(cube.version_hash(), "base@v1"), "lid": PartRef(lid.version_hash(), "lid@v1")}
    joint = Joint("hinge", "revolute", "base", "lid", (0.0, 0.0, 10.0), (1.0, 0.0, 0.0), (0.0, 90.0))
    asm = AsmModel(parts=parts, joints=(joint,)).with_parts({"base": cube, "lid": lid})
    assert resolves(asm, "lid/cylinder.top") and resolves(asm, "parts(name=lid)")
    assert not resolves(asm, "lid/no.such_face") and not resolves(asm, "nopart/cylinder.top")
    assert not resolves(cube, "lid/cube.top")
    with pytest.raises(CadError) as err:
        resolves(asm, "lid/(")
    assert err.value.code == "E_REF_SYNTAX"
    intents = tuple(
        Intent(id=f"no_seam_{k}", kind="no_seam", targets=(target,), params={})
        for k, target in enumerate(("lid/cylinder.top", "lid/no.such_face", "nopart/cylinder.top", "lid/("), 1)
    )
    source = asm.evolve(intents=intents, tags={"grip": "lid/cylinder.top", "old": "lid/x.gone"})
    with guards.collect_warnings() as warned:
        out = carry([source], asm, op="asm.create@1.0.0")
    assert [i.id for i in out.intents] == ["no_seam_1"]
    assert dict(out.tags) == {"grip": "lid/cylinder.top"}
    assert sorted(codes(warned)) == ["W_INTENT_LOST", "W_TAG_LOST"]
    lost = next(w for w in warned if w["code"] == "W_INTENT_LOST")
    assert lost["intents"] == ["no_seam_2", "no_seam_3", "no_seam_4"]
    assert "lid/( (not a selector)" in lost["msg"]
    detached = AsmModel(parts=parts, joints=(joint,))  # nothing attached and nothing in this test's workspace
    assert resolves(detached, "lid/no.such_face")


def test_selector_tags_are_re_resolved() -> None:
    start = box("box").evolve(tags={"lid": "box.top", "base": "box.bottom", "every": "all"})
    above, _ = start.split_plane((0.0, 0.0, 1.0), 0.0, feature="sp")
    with guards.collect_warnings() as warned:
        out = carry([start], above, op="mesh.split")
    assert dict(out.tags) == {"every": "all", "lid": "box.top"}
    assert codes(warned) == ["W_TAG_LOST"]
    assert warned[0]["tags"] == ["base"]


def test_name_map_renames_targets_and_edge_refs() -> None:
    lid = box("lid")
    edge = Intent(id="no_seam_1", kind="no_seam", targets=("box.side[+x]^box.top",), params={})
    start = box("box").evolve(intents=(KEEP, edge))
    renamed = {
        f"box.{role}": f"lid.{role}" for role in ("top", "bottom", "side[+x]", "side[-x]", "side[+y]", "side[-y]")
    }
    out = carry([start], lid, op="model.rename", name_map=renamed)
    assert [i.targets for i in out.intents] == [("lid.top",), ("lid.side[+x]^lid.top",)]
    with guards.collect_warnings() as warned:
        gone = carry([start], lid, op="model.rename", name_map={**renamed, "box.top": None})  # type: ignore[dict-item]
    assert [i.id for i in gone.intents] == []
    assert codes(warned) == ["W_INTENT_LOST"]


def test_fingerprint_tags_rematch_moved_and_renamed_faces() -> None:
    start = box("box")
    top = start.names.ids("box.top")[0]
    value = fingerprint_tag(start, [top])
    assert value.startswith("fp:")
    stored = read_fingerprint_tag(value)
    assert stored[0][0] == "box.top"
    assert stored[0][1].centroid_mm == pytest.approx((0.0, 0.0, 5.0))
    # the same box moved by 1 mm and renamed: the stored name is gone, the fingerprint matches (c_pos 1 / 17.3)
    moved = box("lid", at=(1.0, 0.0, 0.0))
    out = carry([start.evolve(tags={"grip": value})], moved, op="model.script")
    kept = json.loads(out.tags["grip"][3:])
    assert kept["faces"][0]["name"] == "lid.top"
    assert kept["faces"][0]["fp"]["centroid_mm"] == pytest.approx([1.0, 0.0, 5.0])
    # far away: no confident match
    with guards.collect_warnings() as warned:
        lost = carry([start.evolve(tags={"grip": value})], box("lid", at=(40.0, 0.0, 0.0)), op="model.script")
    assert "grip" not in lost.tags
    assert codes(warned) == ["W_TAG_LOST"]


def test_resolves_names_edges_tags_and_lineage_of_inputs() -> None:
    m = box("box").evolve(tags={"lid": "box.top"})
    assert resolves(m, "box.top") and resolves(m, "box.side[+x]^box.top") and resolves(m, "lid")
    assert resolves(m, "all") and resolves(m, "box.top + box.bottom")
    assert not resolves(m, "box.lid") and not resolves(m, "nolid")
    prov = Provenance(op="print.pip_hinge@1.0.0", params_hash="", inputs=(), kernels={}, lineage=("gen.vessel",))
    parent = m.evolve(provenance=prov)
    out = carry([parent], box("box"), op="mesh.boolean@1.0.0")
    assert out.provenance.lineage == ("gen.vessel", "mesh.boolean", "print.pip_hinge")
    own = box("box").evolve(provenance=Provenance(op="mesh.boolean@1.0.0", params_hash="ab", inputs=("h",), kernels={}))
    kept = carry([parent], own, op="mesh.boolean@1.0.0")
    assert kept.provenance.params_hash == "ab"
    assert kept.provenance.lineage == ("gen.vessel", "mesh.boolean", "print.pip_hinge")


def test_carry_with_a_ctx_warns_through_it() -> None:
    class Ctx:
        def __init__(self) -> None:
            self.seen: list[str] = []

        def warn(self, code: str, msg: str, **data: object) -> None:
            self.seen.append(code)

    ctx = Ctx()
    start = box("box").evolve(intents=(KEEP,))
    _, below = start.split_plane((0.0, 0.0, 1.0), 0.0, feature="sp")
    carry([start], below, op="mesh.split", ctx=ctx)  # type: ignore[arg-type]
    assert ctx.seen == ["W_INTENT_LOST"]
    names = NameTable({1: "a.b"})
    assert names.ids("a.b") == [1]


def solid(text: str) -> MeshModel:
    """A 10 mm cube named box, or a long pin d 6 named box.wall / box.top / box.bottom along z."""
    if text == "box":
        return box("box")
    return MeshModel.from_manifold(
        m3.Manifold.cylinder(20, 3, -1, 32, True), feature="box", role="wall", roles_by_normal=True
    )


def test_two_operands_with_one_tag_id_keep_their_own_faces() -> None:
    """Block and tool both have a tag `mount` and a requirement on it. The tool's becomes mount_2, and its requirement
    speaks of mount_2: it still means the wall of the hole, not the top of the block."""
    lid = Intent(id="lid", kind="no_seam", targets=("mount",), params={})
    hole = Intent(id="hole", kind="no_seam", targets=("mount",), params={})
    a = box("box").evolve(tags={"mount": "box.top"}, intents=(lid,))
    b = pin().evolve(tags={"mount": "hole.wall"}, intents=(hole,))
    with guards.collect_warnings() as warned:
        out = carry([a, b], a.boolean(b, "cut", feature="cut1"), op="mesh.boolean")
    assert warned == [] and dict(out.tags) == {"mount": "box.top", "mount_2": "hole.wall"}
    assert {i.id: i.targets for i in out.intents} == {"lid": ("mount",), "hole": ("mount_2",)}


def test_the_name_of_a_lost_record_does_not_go_to_another_part() -> None:
    """Two cubes side by side, each with a tag `end` and a requirement `flat` on its +x side. United, the end of the first
    one is gone. What the second one brings is called end_2 and flat_2: `end` is no name for its face, and the loss is
    reported as one of the part."""
    flat = Intent(id="flat", kind="no_seam", targets=("end",), params={})
    a = box("one").evolve(tags={"end": "one.side[+x]"}, intents=(flat,))
    b = box("two", at=(10.0, 0.0, 0.0)).evolve(tags={"end": "two.side[+x]"}, intents=(flat,))
    with guards.collect_warnings() as warned:
        out = carry([a, b], a.boolean(b, "union", feature="add1"), op="mesh.boolean")
    assert dict(out.tags) == {"end_2": "two.side[+x]"}
    assert [(i.id, i.targets) for i in out.intents] == [("flat_2", ("end_2",))]
    assert [(w["msg"], w.get("resolved")) for w in warned] == [
        ("mesh.boolean: tag end no longer resolves", None),
        ("mesh.boolean: intent flat removed (target end gone)", None),
    ]


def test_a_tag_on_all_pieces_loses_some_of_them() -> None:
    """The tag means the four sides. A cut takes the +x end away: the tag keeps three sides, the warning says that one of
    four is gone, and the new end face does not take its place (it would match the filter)."""
    start = box("box").evolve(tags={"sides": "faces(normal=+x)+faces(normal=-x)+faces(normal=+y)+faces(normal=-y)"})
    start = start.evolve(tags={**start.tags, "right": "faces(normal=+x)"})
    tool = box("tool", (4.0, 20.0, 20.0), (5.0, 0.0, 0.0))
    with guards.collect_warnings() as warned:
        out = carry([start], start.boolean(tool, "cut", feature="cut1"), op="mesh.boolean")
    assert set(select(out, "sides").names) == {"box.side[-x]", "box.side[+y]", "box.side[-y]"}
    assert "right" not in out.tags
    assert [w["msg"] for w in warned] == ["mesh.boolean: tag right no longer resolves; tag sides lost 1 of its 4 faces"]


def test_a_fingerprint_does_not_jump_to_a_similar_face() -> None:
    """A thin slice is cut off the top: the new top face looks almost like the tagged one, but it is the tool's. The same
    slice cut elsewhere leaves the tag alone."""
    start = box("box")
    start = start.evolve(tags={"grip": fingerprint_tag(start, start.names.ids("box.top"))})
    for z, kept in ((5.0, False), (-5.0, True)):
        tool = box("tool", (20.0, 20.0, 0.2), (0.0, 0.0, z))
        with guards.collect_warnings() as warned:
            out = carry([start], start.boolean(tool, "cut", feature="cut1"), op="mesh.boolean")
        assert ("grip" in out.tags) == kept and codes(warned) == ([] if kept else ["W_TAG_LOST"])
        if kept:
            assert select(out, "grip").names == ("box.top",)


@pytest.mark.brep
def test_a_face_merged_with_another_one_is_lost() -> None:
    """Two boxes side by side: their tops become one face, named after the first box. The tag on the first top stays; the
    one on the second is lost, and the warning says why: it can no longer be told from the first."""
    from cad_for_ai.testing import call

    tops = []
    for x, tag in ((0, "first"), (10, "second")):
        made = call("part.primitive", shape="box", size_mm=[10, 10, 10], feature=tag).models["out"]
        made = call("model.transform", model=made, translate_mm=[x, 0, 0]).models["out"]
        tops.append(call("model.tag", model=made, name=tag, select=f"{tag}.top").models["out"])
    from cad_for_ai.core.execute import execute, in_process

    with in_process():
        env = execute("part.boolean", {"a": tops[0], "b": tops[1], "op": "union"})
    model = env.model()
    (top,) = select(model, "first").ids
    assert model.face_props(top).area_mm2 == pytest.approx(200.0)
    assert dict(model.tags) == {"first": "first.top"}
    assert [w["msg"] for w in env.warn] == ["part.boolean: tag second of b lost: merged with another face"]


def test_a_warning_about_many_losses_stays_short() -> None:
    """30 tags and 30 requirements on the top, which is cut off: the warnings name the first ones and say how many more
    there are. The record itself has all ids."""
    tags = {f"t{k:02}": "box.top" for k in range(30)}
    intents = tuple(Intent(id=f"i{k:02}", kind="no_seam", targets=("box.top",), params={}) for k in range(30))
    start = box("box").evolve(tags=tags, intents=intents)
    _, below = start.split_plane((0.0, 0.0, 1.0), 0.0, feature="sp")
    with guards.collect_warnings() as warned:
        carry([start], below, op="mesh.split")
    tag, intent = warned
    assert tag["msg"] == f"mesh.split: tags {', '.join(list(tags)[:8])} and 22 more no longer resolve"
    assert len(tag["tags"]) == len(intent["intents"]) == 30
    assert intent["msg"].count("removed") == 8 and intent["msg"].endswith("; and 22 more")


def test_losses_of_several_outputs() -> None:
    """The halves of a cube: what one of them keeps is reported as resolved with its place; what neither has is lost. A
    face cut in two is on both, and nothing is said about it."""
    start = box("box").evolve(tags={"lid": "box.top", "wall": "box.side[+x]", "none": "box.gone"}, intents=(KEEP,))
    halves = dict(zip(("above", "below"), start.split_plane((0.0, 0.0, 1.0), 0.0, feature="sp")))
    losses: dict[str, list[Loss]] = {role: [] for role in halves}
    out = {role: carry([start], half, op="mesh.split", losses=losses[role]) for role, half in halves.items()}
    assert set(out["above"].tags) == {"lid", "wall"} and set(out["below"].tags) == {"wall"}
    with guards.collect_warnings() as warned:
        report_losses({role: (out[role], losses[role]) for role in out}, op="mesh.split@1.0.0")
    assert [(w["code"], w["msg"], w.get("resolved")) for w in warned] == [
        ("W_TAG_LOST", "mesh.split: tag none no longer resolves", None),
        ("W_TAG_LOST", "mesh.split: tag lid only on above", "the other models do not have these faces"),
        ("W_INTENT_LOST", "mesh.split: intent keep_out_1 only on above", "the other models do not have these faces"),
    ]


def test_piece_numbers_without_a_known_past_count_only_while_the_pieces_are_the_same() -> None:
    """Two bores named hole.wall~1 and ~2, and a model without notes (read again, or built from arrays by a plugin). While
    it has the same two, the numbers mean the same bores. With a third one further left, all are numbered anew: a tag by
    name would mean another bore, so it is lost with a warning, and with it the edge and the corner beside the bore. What
    has no number stays."""

    def drilled(*at: float) -> MeshModel:
        tools = [pin().translate((x, 0.0, 0.0)) for x in at]
        return box("plate", (60.0, 20.0, 10.0)).boolean(tools, "cut", feature="cut1")

    def stranger(m: MeshModel) -> MeshModel:
        return MeshModel(manifold=m.manifold, names=m.names, props=m.props, materials=m.materials)

    tags = {
        "left": "hole.wall~1",
        "rim": "hole.wall~2^plate.top",
        "both": "faces(type=cyl)",
        "end": "plate.side[+x]",
        "corner": "vertex(near=(30, 10, 5))",
        "part": "bodies(all)",
    }
    start = drilled(0.0, 20.0).evolve(tags=tags)
    with guards.collect_warnings() as warned:
        same = carry([start], stranger(drilled(0.0, 20.0)), op="x.test.rebuild")
    assert not warned and dict(same.tags) == tags
    with guards.collect_warnings() as warned:
        more = carry([start], stranger(drilled(0.0, 20.0, -20.0)), op="x.test.rebuild")
    assert dict(more.tags) == {t: tags[t] for t in ("end", "corner", "part")}
    assert [w["msg"] for w in warned] == ["x.test.rebuild: tags both, left, rim lost: cannot be told from another one"]


def test_records_that_an_op_passed_on_are_followed_as_well() -> None:
    """An op builds the part anew from arrays, with a post on the top, and gives it the tags and intents of the input. The
    tag `highest` is written as a rule that picks the post now: it stays on the top of the box all the same. So does the
    requirement, and the warning names the top of the post."""
    rule = "faces(max=z)"
    start = box("box").evolve(tags={"highest": rule}, intents=(dataclasses.replace(KEEP, targets=(rule,)),))
    built = start.boolean(box("post", (2.0, 2.0, 8.0), (0.0, 0.0, 6.0)), "union", feature="u")
    built = MeshModel.from_arrays(*built.arrays(), built.names).evolve(tags=start.tags, intents=start.intents)
    assert select(built, "highest").names == ("post.top",)
    with guards.collect_warnings() as warned:
        out = carry([start], built, op="x.test.rebuild")
    assert out.tags == {"highest": "box.top"} and out.intents[0].targets == ("box.top",)
    assert [w["msg"] for w in warned] == [
        "x.test.rebuild: intent keep_out_1 does not cover post.top, a new face that matches faces(max=z)"
    ]


def test_new_faces_of_a_model_without_a_known_past() -> None:
    """An op builds a drilled plate anew from arrays, with one more bore. No face of the plate had its name, so it is a new one:
    the rule for the walls of all bores covers it, and the support says that it does not."""
    walls = Intent(id="walls", kind="min_wall", targets=("faces(type=cyl)",), params={"min_mm": 3.0})
    hold = Intent(id="hold", kind="fixture", targets=("faces(type=cyl)",), params={})
    start = box("plate", (60.0, 20.0, 10.0)).boolean(pin(), "cut", feature="cut1").evolve(intents=(walls, hold))
    extra = MeshModel.from_manifold(m3.Manifold.cylinder(30, 2, 2, 32, True).translate((20, 0, 0)), feature="extra")
    built = start.boolean(extra, "cut", feature="cut2")
    built = MeshModel.from_arrays(*built.arrays(), built.names)
    with guards.collect_warnings() as warned:
        out = carry([start], built, op="x.test.rebuild")
    assert {i.id: i.targets for i in out.intents} == {"walls": ("faces(type=cyl)",), "hold": ("hole.wall",)}
    assert [w["msg"] for w in warned] == [
        "x.test.rebuild: intent hold does not cover extra.surface, a new face that matches faces(type=cyl)"
    ]


def test_lines_without_a_known_past_are_found_by_their_looks() -> None:
    """A sketch that was built anew from its lines, in another order and with a shorter base: the tag on the left side
    finds it under its new id. The base looks different now, and no other line takes its place."""
    from cad_for_ai.kernel.sketch import SketchModel

    corners = {"base": ((0, 0), (9, 0)), "right": ((9, 0), (9, 5)), "top": ((9, 5), (0, 5)), "left": ((0, 5), (0, 0))}
    lines = [{"type": "line", "p0": p, "p1": q} for p, q in corners.values()]
    start = SketchModel(entities=[{"id": f"e{k}", **line} for k, line in enumerate(lines)])
    start = start.evolve(tags={"left": "e3", "base": "entity(near=(4, 0, 0))"})
    lines = [lines[3], *lines[1:3], {**lines[0], "p1": (8, 0)}, {"type": "line", "p0": (8, 0), "p1": (9, 0)}]
    with guards.collect_warnings() as warned:
        out = carry(
            [start], SketchModel(entities=[{"id": f"e{k}", **x} for k, x in enumerate(lines)]), op="x.test.draw"
        )
    assert dict(out.tags) == {"left": "e0"}
    assert [w["msg"] for w in warned] == ["x.test.draw: tag base no longer resolves"]


def test_an_own_tag_goes_with_the_tag_it_names() -> None:
    """An operation passes the tag `lid` along and adds `grip`, written with it: both are there while the top is. On the
    lower half `lid` is lost, and `grip` with it, since it would name a tag that nobody knows."""
    start = box("box").evolve(tags={"lid": "box.top"})
    above, below = start.split_plane((0.0, 0.0, 1.0), 0.0, feature="sp")
    for half, left in ((above, {"lid": "box.top", "grip": "lid"}), (below, {})):
        with guards.collect_warnings() as warned:
            out = carry([start], half.evolve(tags={**start.tags, "grip": "lid"}), op="mesh.split")
        assert dict(out.tags) == left
        assert [w["tags"] for w in warned] == ([] if left else [["lid", "grip"]])


def test_a_distance_needs_both_of_its_faces() -> None:
    """The height of a cube, halved: top and bottom are still there, but on two models. When the top is cut away before,
    only this is said to be gone. With one output, one target alone removes the requirement too: it would be read as a
    diameter."""
    height = Intent(id="h", kind="dimension", targets=("box.top", "box.bottom"), params={"nominal_mm": 10})
    start = box("box").evolve(intents=(height,))
    above, below = start.split_plane((0.0, 0.0, 1.0), 0.0, feature="sp")
    lower, base = below.split_plane((0.0, 0.0, 1.0), -2.0, feature="sp2")
    for outputs, why in (
        ({"above": above, "below": below}, "removed (targets box.bottom, box.top on different models)"),
        ({"lower": lower, "base": base}, "removed (target box.top gone)"),
        ({"out": above}, "removed (target box.bottom gone)"),
    ):
        losses: dict[str, list[Loss]] = {role: [] for role in outputs}
        out = {role: carry([start], m, op="mesh.split", losses=losses[role]) for role, m in outputs.items()}
        assert not any(m.intents for m in out.values())
        with guards.collect_warnings() as warned:
            report_losses({role: (out[role], losses[role]) for role in out}, op="mesh.split")
        assert [(w["msg"], w.get("resolved")) for w in warned] == [(f"mesh.split: intent h {why}", None)]


def test_edges_follow_the_faces_they_join() -> None:
    """The edge between top and +x side of a cube, tagged by a filter: a slot through it leaves two pieces of it, a cut
    along it takes it away."""
    start = box("box").evolve(tags={"rim": "edge(near=(5, 0, 5))"})
    slot = box("slot", (4.0, 2.0, 4.0), (5.0, 1.0, 5.0))
    out = carry([start], start.boolean(slot, "cut", feature="cut1"), op="mesh.boolean")
    lines = [out.edge_names()[n] for n in select(out, "rim").names]
    assert sorted(float(np.ptp(line[:, 1])) for line in lines) == pytest.approx([3.0, 5.0])
    assert all(np.allclose(line[:, [0, 2]], 5.0) for line in lines)
    ledge = box("ledge", (4.0, 20.0, 4.0), (5.0, 0.0, 5.0))
    with guards.collect_warnings() as warned:
        out = carry([start], start.boolean(ledge, "cut", feature="cut1"), op="mesh.boolean")
    assert not out.tags and codes(warned) == ["W_TAG_LOST"]
