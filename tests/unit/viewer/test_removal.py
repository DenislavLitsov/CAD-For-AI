"""Verify reversible deletion across workspace, cache, revision and assembly boundaries."""

import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from cad_for_ai import call
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.kernel.asm import AsmModel, Coupling, Joint, PartRef
from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer.removal import change
from cad_for_ai.viewer.samples import create_sample


def _cube(size):
    return fixture_model("cube", size_mm=size)[0]


def _save(ws, model, name="block"):
    handle = ws.save(model, name, op="test", result=None)
    return {"name": name, "v": handle.version, "expected": handle.hash}


def _assembly():
    # One gear is driven away from nominal home. Removing the driver must keep the actual pose.
    parts = {name: _cube(i + 2) for i, name in enumerate(("base", "driver", "wheel", "cap", "lid"))}
    asm = AsmModel(
        parts={name: PartRef(model.version_hash(), name, "material:pla") for name, model in parts.items()},
        joints=(
            Joint("input", "revolute", "base", "driver", (1, 0, 0), home=30),
            Joint("output", "revolute", "base", "wheel", (5, 0, 0)),
            Joint("mount", "fixed", "wheel", "cap", (5, 0, 1)),
            Joint("hinge", "revolute", "base", "lid", (0, 2, 0), axis=(1, 1, 0), home=65),
        ),
        couplings=(Coupling("input", "output", -0.5, 5),),
    )
    return asm.with_parts(parts)


def test_trash_reserves_name_and_preserves_every_version_after_gc(ws):
    original = ws.root / "block.stl"
    original.write_bytes(b"untouched")
    first = _save(ws, _cube(4))
    latest = _save(ws, _cube(5))
    before = ws.names()
    peer = Workspace(ws.root)
    assert peer.names() == before
    change(peer, "trash", latest)
    assert ws.names() == {} and ws.models() == []
    assert ws.info()["models"] == ws.info()["versions"] == 0
    assert ws.names(include_trashed=True)["block"][-1]["trashed"] is True
    for ref in ("block", "block@latest"):
        with pytest.raises(CadError, match="Trash"):
            ws.resolve(ref)
    assert ws.resolve("block@v1").hash == first["expected"]
    assert ws.resolve("block@" + latest["expected"]).hash == latest["expected"]
    with pytest.raises(CadError, match="reserved"):
        _save(ws, _cube(8))
    with pytest.raises(ValueError, match="empty"):
        create_sample(ws, ws.root)
    ws.gc(keep_versions=1, grace_s=0)
    assert Workspace(ws.root).load("block@v1").version_hash() == first["expected"]
    restored = change(ws, "untrash", latest)
    assert restored == {"model": "block", "v": 2, "hash": latest["expected"], "trashed": False}
    assert peer.names() == before and peer.resolve("block").hash == latest["expected"]
    assert _save(ws, _cube(9))["v"] == 3
    assert original.read_bytes() == b"untouched"
    events = [json.loads(row) for row in (ws.state / "events.jsonl").read_text().splitlines()]
    assert [row["trashed"] for row in events if row["ev"] == "trash"] == [True, False]


def test_cached_outputs_cannot_restore_an_archived_name(ws):
    args = {"shape": "box", "size_mm": [10, 20, 30], "save_as": "box"}
    call("mesh.primitive", **args).unwrap()
    change(ws, "trash", {"name": "box", "v": 1, "expected": ws.resolve("box").hash})
    for cached in (True, False):
        result = call("mesh.primitive", cache=cached, **args)
        assert not result.ok and result.error.code == "E_PARAM_CONFLICT"
    assert not ws.names()


def test_pinned_history_and_notes_survive_but_stale_edits_are_rejected(ws):
    from cad_for_ai.lib.viewer import store

    _save(ws, _cube(4))
    latest = _save(ws, _cube(6))
    _save(ws, _cube(8), "other")
    pick = {"model": "block", "v": 2, "items": [{"kind": "face", "ref": "cube.top"}]}
    note = {"model": "block", "v": 2, "ref": "cube.top", "text": "Review this"}
    store.write_selection(ws, pick, base_rev=0)
    original = store.update_notes(ws, "add", note, base_rev=0)["notes"][0]
    with pytest.raises(CadError):
        change(ws, "trash", {**latest, "v": 1})
    assert store.read_selection(ws)["active"]
    change(ws, "trash", latest)
    assert call("model.history", model="block").error.code == "E_REF_NOT_FOUND"
    records = call("model.history", model="block@v1").data["versions"]["rows"]
    assert [row[0] for row in records] == [1, 2]
    assert not call("viewer.selection").data["active"]
    assert not call("viewer.notes").data["open_count"]
    assert call("viewer.notes", answer=[original["id"]], reply="Old").error.code == "E_REF_NOT_FOUND"
    with pytest.raises(CadError, match="E_VIEW_STALE_REV"):
        store.write_selection(ws, pick, base_rev=2)
    with pytest.raises(CadError, match="E_VIEW_STALE_REV"):
        store.update_notes(ws, "add", note, base_rev=1)
    with pytest.raises(CadError, match="E_REF_NOT_FOUND"):
        store.update_notes(ws, "delete", {"id": original["id"]}, base_rev=1)
    others = store.update_notes(ws, "add", {**note, "model": "other", "v": 1}, base_rev=1)
    assert [n["model"] for n in others["notes"]] == ["other"]
    change(ws, "untrash", latest)
    assert not store.read_selection(ws)["active"]
    assert store.read_notes(ws)["notes"][0] == original
    assert call("viewer.notes", answer=[original["id"]], reply="Current").ok


def test_multi_model_save_checks_every_role_before_publishing(ws, tmp_path):
    from cad_for_ai.core.ctx import Ctx
    from cad_for_ai.core.op import Metric, op
    from cad_for_ai.core.registry import Registry, use_registry
    from cad_for_ai.core.result import Result

    registry = Registry(packages=(), plugins=False, cache_dir=tmp_path / "cache")
    with use_registry(registry):

        @op("mesh.testpair", version="1.0.0", returns={"n": Metric("count", "roles")}, produces="mesh")
        def pair(ctx: Ctx) -> Result:
            """Produce two bodies."""
            return Result(data={"n": 2}, models={"out": _cube(3), "zone": _cube(7)})

        assert call("mesh.testpair", save_as="box").ok
        fresh = _save(ws, _cube(8), "box")
        change(ws, "trash", {"name": "box-zone", "v": 1, "expected": ws.resolve("box-zone").hash})
        for cached in (True, False):
            rejected = call("mesh.testpair", save_as="box", cache=cached)
            assert not rejected.ok and rejected.error.code == "E_PARAM_CONFLICT"
            assert ws.resolve("box").hash == fresh["expected"] and ws.resolve("box").version == 2
            assert "box-zone" not in ws.names()


def test_reserved_components_still_load_after_cache_eviction(ws):
    rig = _save(ws, _assembly(), "rig")
    change(ws, "trash", rig)
    assembly = ws.load("rig@v1")
    hashes = [rig["expected"], *(ref.hash for ref in assembly.parts.values())]
    ws.cache.put(
        "a" * 64,
        "r:0000aaaa",
        op="test",
        size=1000,
        deterministic=True,
        deps={},
        outputs={f"model:{digest}": digest for digest in hashes},
    )
    assert ws.cache.evict(max_gb=0) == 1
    ws.gc(keep_versions=1, grace_s=0)
    change(ws, "untrash", rig)
    restored = Workspace(ws.root).load("rig")
    for name in restored.parts:
        assert restored.part_model(name).version_hash() == restored.parts[name].hash


@pytest.mark.parametrize(
    ("part", "joints", "couplings"),
    [
        ("driver", ["input"], 1),
        ("wheel", ["mount", "output"], 1),
        ("cap", ["mount"], 0),
        ("lid", ["hinge"], 0),
        ("base", ["hinge", "input", "output"], 1),
    ],
)
def test_remove_one_instance_preserves_remaining_positions_and_history(ws, part, joints, couplings):
    first = _save(ws, _assembly(), "rig")
    saved = change(Workspace(ws.root), "remove-part", {**first, "part": part})
    assert saved["removedJoints"] == joints and saved["removedCouplings"] == couplings
    assert saved["part"] == part and saved["v"] == 2 and not saved["trashed"]
    assert ws.names()["rig"][-1]["parent"] == first["expected"]
    before, after = ws.load("rig@v1"), ws.load("rig")
    assert before.version_hash() == first["expected"] and after.version_hash() == saved["hash"]
    assert set(after.parts) == set(before.parts) - {part}
    for name in after.parts:
        np.testing.assert_allclose(before.pose({})[name], after.pose({})[name], atol=1e-12)
        assert after.parts[name] == before.parts[name]
    if part == "driver":
        assert after.joint_values()["output"] == -10
        assert after.joint_values({"output": 90})["output"] == 90
    if part == "lid":
        assert after.joint_values({"input": 90})["output"] == -40


def test_cannot_remove_last_or_unknown_part_or_an_instance_of_a_solid(ws):
    rig = _assembly()
    single = AsmModel(parts={"lid": rig.parts["lid"]}).with_parts({"lid": rig.part_model("lid")})
    target = _save(ws, single, "rig")
    for part in ("lid", "missing", "../part", "Lid", None):
        with pytest.raises(ValueError):
            change(ws, "remove-part", {**target, "part": part})
    with pytest.raises(TypeError):
        change(ws, "remove-part", {**_save(ws, _cube(6)), "part": "lid"})
    assert len(ws.names()["rig"]) == 1


def test_cannot_apply_stale_trash_or_part_edit_after_an_identical_hash_returns(ws):
    model = _assembly()
    first = _save(ws, model)
    _save(ws, _cube(10))
    new = _save(ws, model)
    assert new["expected"] == first["expected"] and new["v"] == 3
    for action, args in (
        ("trash", first),
        ("untrash", new),
        ("remove-part", {**first, "part": "lid"}),
        ("trash", {**new, "expected": "0" * 64}),
    ):
        with pytest.raises(CadError) as err:
            change(ws, action, args)
        assert err.value.code == "E_VIEW_STALE_REV"
    change(ws, "trash", new)
    with pytest.raises(CadError):
        change(ws, "remove-part", {**new, "part": "lid"})
    with pytest.raises(CadError):
        change(ws, "untrash", first)
    assert not ws.names()


def test_duplicate_deletion_is_serialized(ws):
    request = _save(ws, _cube(6))

    def remove(_):
        try:
            return change(Workspace(ws.root), "trash", request)["trashed"]
        except CadError as err:
            return err.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert set(pool.map(remove, range(2))) == {True, "E_VIEW_STALE_REV"}


@pytest.mark.parametrize("invalid", [{"name": "../x"}, {"v": True}, {"v": 0}, {"expected": "0"}, {"file": "x.stl"}])
def test_invalid_request_never_changes_names(ws, invalid):
    valid = _save(ws, _cube(4))
    with pytest.raises(ValueError):
        change(ws, "trash", {**valid, **invalid})
    assert ws.resolve("block").hash == valid["expected"]


def test_model_name_with_trailing_newline_cannot_damage_the_history(ws):
    target = _save(ws, _cube(4))
    with pytest.raises(CadError, match="E_REF_SYNTAX"):
        _save(ws, _cube(6), "block\n")
    assert Workspace(ws.root).resolve("block").hash == target["expected"]
