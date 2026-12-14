"""kernel.carry (section 2.6, D24): tags and intents through kernel operations, losses warned, lineage extended."""

from __future__ import annotations

import json
from pathlib import Path

import manifold3d as m3
import numpy as np
import pytest

from cad_for_ai.kernel import guards
from cad_for_ai.kernel.carry import carry, fingerprint_tag, read_fingerprint_tag, resolves
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.model import Intent, Provenance
from cad_for_ai.kernel.names import NameTable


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
