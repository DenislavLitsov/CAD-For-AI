"""The carry contract (section 7.6 "carry", decision D24, section 2.6): one tag and one intent survive mesh.boolean,
model.transform, model.convert, mesh.repair, asm.create and a 3MF round trip (io.write + io.read).

Integration: the chain needs the real ops of WP-mesh (mesh.boolean, model.transform, model.convert, mesh.repair),
WP-mech (asm.create) and WP-io (io.write, io.read); it runs after the merge. The model is a 20 x 20 x 10 plate with
box-like face names (plate.top, plate.bottom, plate.side[+x], ...) tagged `mount` -> plate.bottom and carrying the
intent plate_wall (min_wall 1.2 mm on plate.top). A d6 pin is cut through it, so both faces keep existing (with a
hole) and every target must still resolve. Each step passes the previous step's saved model by its "name@vN" ref,
so the workspace store is part of the chain. "Survive" means: no step warns W_TAG_LOST or W_INTENT_LOST, the tag
and the intent are present on the final model (part-qualified with the part name `plate` from asm.create on, 2.6:
`plate/plate.bottom`), and every target resolves on it (kernel.carry.resolves)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import manifold3d as m3d
import pytest

from cad_for_ai.core.execute import execute, in_process
from cad_for_ai.core.result import Envelope
from cad_for_ai.kernel.carry import resolves
from cad_for_ai.kernel.mesh import MeshModel
from cad_for_ai.kernel.model import Intent

pytestmark = pytest.mark.integration

LOST = ("W_TAG_LOST", "W_INTENT_LOST")
TAG, TAG_TARGET = "mount", "plate.bottom"
INTENT = Intent("plate_wall", "min_wall", ("plate.top",), {"min_mm": 1.2}, why="the plate carries the load")


def _plate() -> MeshModel:
    """The tagged plate with its intent (built here, not by a model.tag / model.intent op)."""
    plate = MeshModel.from_manifold(m3d.Manifold.cube((20, 20, 10), center=True), feature="plate", roles_by_normal=True)
    return plate.evolve(tags={TAG: TAG_TARGET}, intents=(INTENT,))


def _pin() -> MeshModel:
    return MeshModel.from_manifold(m3d.Manifold.cylinder(12, 3, 3, 48, center=True), feature="hole", role="wall")


def _run(name: str, /, **params: Any) -> Envelope:
    """One step: ok, and no tag or intent lost on the way."""
    with in_process():
        env = execute(name, params)
    assert env.ok, f"{name}: {env.error.code if env.error else ''} {env.error.msg if env.error else ''}"
    lost = [w for w in env.warn if w.get("code") in LOST]
    assert lost == [], f"{name} lost a tag or an intent: {lost}"
    return env


def _out(env: Envelope, role: str = "out") -> str:
    """The saved output ref of a step ("name@vN"), the next step's input."""
    ref = env.models.get(role)
    assert isinstance(ref, str) and "@" in ref, f"{env.op}: no saved model {role!r} in {env.models}"
    return ref


def _assert_carried(model: Any, part: str = "") -> None:
    """The tag and the intent are on `model` (targets qualified with `part/` on assemblies) and resolve."""
    prefix = f"{part}/" if part else ""
    tags = dict(model.tags)
    tagged = [name for name, target in tags.items() if target == prefix + TAG_TARGET]
    assert tagged, f"tag {TAG} -> {prefix}{TAG_TARGET} missing; tags {tags}"
    assert TAG in tagged or any(name.endswith(TAG) for name in tagged), f"tag renamed: {tagged}"
    kept = [i for i in model.intents if i.kind == INTENT.kind and i.id.startswith(INTENT.id)]
    assert len(kept) == 1, f"intent {INTENT.id} missing or doubled: {model.intents}"
    intent = kept[0]
    assert tuple(intent.targets) == tuple(prefix + t for t in INTENT.targets)
    assert dict(intent.params) == dict(INTENT.params)
    for target in (prefix + TAG_TARGET, *intent.targets):
        assert resolves(model, target), f"{target} does not resolve on the final model"


@pytest.mark.brep
def test_one_tag_and_one_intent_survive_the_chain(ws: Any) -> None:
    """plate -> mesh.boolean cut -> model.transform -> model.convert to brep -> mesh.repair -> asm.create (with a
    second part) -> io.write 3MF -> io.read: the tag and the intent are carried by every step."""
    cut = _run("mesh.boolean", a=_plate(), b=_pin(), op="cut", expect_bodies=1)
    _assert_carried(cut.model())
    moved = _run("model.transform", model=_out(cut), translate_mm=[5, 0, 0], rotate_deg=[0, 0, 90])
    _assert_carried(moved.model())
    brep = _run("model.convert", model=_out(moved), to="brep")
    _assert_carried(brep.model())
    repaired = _run("mesh.repair", model=_out(brep))
    _assert_carried(repaired.model())
    other = MeshModel.from_manifold(m3d.Manifold.cube((5, 5, 5)).translate((30, 0, 0)), feature="block")
    asm = _run("asm.create", parts={"plate": _out(repaired), "block": other})
    _assert_carried(asm.model(), part="plate")
    path = "carry/plate_asm.3mf"
    written = _run("io.write", model=_out(asm), path=path)
    assert Path(ws.root, written.files["out"]).is_file()
    back = _run("io.read", path=path)
    _assert_carried(back.model(), part="plate")


def test_a_mesh_keeps_both_through_a_3mf_round_trip(ws: Any) -> None:
    """The single-part case of the 3MF record (Metadata/cadforai.json): io.write then io.read of the cut plate."""
    cut = _run("mesh.boolean", a=_plate(), b=_pin(), op="cut", expect_bodies=1)
    _run("io.write", model=_out(cut), path="carry/plate.3mf")
    back = _run("io.read", path="carry/plate.3mf")
    _assert_carried(back.model())
