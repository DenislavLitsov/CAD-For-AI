"""Workspace gc and file robustness (section 4.11, acceptance 8.1 Workspace): gc keeps the newest keep_versions of
every name, every object a kept model references (the parts of a kept assembly, by hash), and the models of results
named by baselines and indexes; removed versions leave names.json. Writes go through a temp file + os.replace whose
PermissionError (Windows: another process has the file open) is retried with backoff (10 ms doubling, 8 tries);
reads are retried the same way."""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from cad_for_ai.core import workspace as workspace_mod
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.workspace import Workspace, atomic_write, read_bytes
from cad_for_ai.kernel.asm import AsmModel, PartRef
from cad_for_ai.testing import fixture_model


def _cube(size: int) -> object:
    model, _ = fixture_model("cube", size_mm=size)
    return model


def _objects(ws: Workspace) -> set[str]:
    return {p.name[:64] for p in (ws.state / "objects").glob("*/*.meta.json")}


def test_failed_history_commit_keeps_all_published_geometry(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    handles = [ws.save(_cube(s), "block", op="t", result=None) for s in (10, 11)]

    def reject(*args, **kwargs):
        raise OSError("history is not writable")

    with monkeypatch.context() as patch:
        patch.setattr(ws, "_commit_names", reject)
        with pytest.raises(OSError, match="history is not writable"):
            ws.gc(keep_versions=1, grace_s=0)
    reopened = Workspace(ws.root)
    for handle in handles:
        assert reopened.load(str(handle)).version_hash() == handle.hash
    assert reopened.gc(keep_versions=1, grace_s=0)["objects_removed"] == 1


def test_keep_versions(ws: Workspace) -> None:
    handles = [ws.save(_cube(s), "block", op="t", result=None) for s in (10, 11, 12, 13)]
    assert len(_objects(ws)) == 4
    report = ws.gc(keep_versions=2, grace_s=0)
    assert report["objects_removed"] == 2 and report["versions_removed"] == 2 and report["freed_mb"] > 0
    assert _objects(ws) == {h.hash for h in handles[2:]}
    assert [e["v"] for e in ws.names()["block"]] == [3, 4]
    with pytest.raises(CadError) as info:
        ws.resolve("block@v1")
    assert info.value.code == "E_REF_NOT_FOUND" and "removed by ws.gc" in info.value.msg
    assert str(ws.save(_cube(14), "block", op="t", result=None)) == "block@v5"  # numbering never repeats
    with pytest.raises(CadError) as info:
        ws.gc(keep_versions=0)
    assert info.value.code == "E_PARAM_RANGE"


def test_grace_period_keeps_fresh_objects(ws: Workspace) -> None:
    ws.store_object(_cube(10))  # saved by a concurrent op that has not named it yet
    assert ws.gc(keep_versions=1)["objects_removed"] == 0
    assert ws.gc(keep_versions=1, grace_s=0)["objects_removed"] == 1


def test_gc_keeps_the_parts_of_a_kept_assembly(ws: Workspace) -> None:
    """The assembly references lid v1 and base v1 by hash; newer lid and base versions push v1 out of
    keep_versions=1, yet v1 stays because the kept assembly references it."""
    lid1 = ws.save(_cube(10), "lid", op="t", result=None)
    base1 = ws.save(_cube(20), "base", op="t", result=None)
    asm = AsmModel(
        parts={"lid": PartRef(lid1.hash, str(lid1)), "base": PartRef(base1.hash, str(base1))},
        placements={"lid": np.eye(4), "base": np.eye(4)},
    )
    box = ws.save(asm, "box", op="t", result=None)
    lid2 = ws.save(_cube(11), "lid", op="t", result=None)
    base2 = ws.save(_cube(21), "base", op="t", result=None)
    stray = ws.save(_cube(30), "stray", op="t", result=None)
    ws.save(_cube(31), "stray", op="t", result=None)
    ws.gc(keep_versions=1, grace_s=0)
    kept = _objects(ws)
    assert {box.hash, lid1.hash, base1.hash, lid2.hash, base2.hash} <= kept
    assert stray.hash not in kept
    assert [e["v"] for e in ws.names()["lid"]] == [1, 2]  # lid v1 survives with its object
    loaded = ws.load("box")
    assert loaded.part_model("lid").version_hash() == lid1.hash  # the part loads by <source name>@<hash>


def test_results_named_by_baselines_and_indexes_keep_their_models(ws: Workspace) -> None:
    old = ws.save(_cube(10), "plate", op="t", result="r:aaaaaaaa")
    ws.save(_cube(11), "plate", op="t", result="r:bbbbbbbb")
    ws.store_result("r:aaaaaaaa", {"ok": True, "op": "t@1.0.0", "id": "r:aaaaaaaa", "models": {"out": "plate@v1"}})
    other = ws.save(_cube(12), "gear", op="t", result="r:cccccccc")
    ws.save(_cube(13), "gear", op="t", result="r:dddddddd")
    ws.store_result("r:cccccccc", {"ok": True, "op": "t@1.0.0", "id": "r:cccccccc", "models": {"out": "gear@v1"}})
    imported = ws.store_object(_cube(14))
    ws.set_baseline("release", "r:aaaaaaaa")
    ws.index("slices").put("gear", {"rid": "r:cccccccc"})
    ws.index("imports").put("k", {"hash": imported})
    ws.gc(keep_versions=1, grace_s=0)
    assert {old.hash, other.hash, imported} <= _objects(ws)
    assert ws.baseline("release") == "r:aaaaaaaa"
    with pytest.raises(CadError) as info:
        ws.baseline("relase")
    assert info.value.did_you_mean == ("release",)


def test_permission_error_on_replace_is_retried(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    real = os.replace

    def flaky(src: object, dst: object) -> None:
        calls.append(1)
        if len(calls) <= 3:
            raise PermissionError(13, "the process cannot access the file because it is being used")
        real(src, dst)  # type: ignore[arg-type]

    sleeps: list[float] = []
    monkeypatch.setattr(os, "replace", flaky)
    monkeypatch.setattr(workspace_mod.time, "sleep", sleeps.append)
    path = atomic_write(ws.state / "probe.json", b"{}")
    assert path.read_bytes() == b"{}"
    assert len(calls) == 4
    assert sleeps == [0.01, 0.02, 0.04]  # 10 ms doubling
    ws.index("slices").put("plate", 1)  # an index write survives a sharing violation too
    assert ws.index("slices").get("plate") == 1
    assert not list(ws.state.glob("**/*.tmp"))


def test_permission_error_gives_up_after_eight_tries(ws: Workspace, monkeypatch: pytest.MonkeyPatch) -> None:
    def locked(src: object, dst: object) -> None:
        raise PermissionError(13, "locked")

    sleeps: list[float] = []
    monkeypatch.setattr(os, "replace", locked)
    monkeypatch.setattr(workspace_mod.time, "sleep", sleeps.append)
    with pytest.raises(PermissionError):
        atomic_write(ws.state / "probe.json", b"{}")
    assert sleeps == [0.01, 0.02, 0.04, 0.08, 0.16, 0.32, 0.64]  # 8 tries, capped at 1 s
    assert not list(ws.state.glob("**/*.tmp"))  # the temp file is removed


def test_reads_are_retried(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "data.json"
    path.write_bytes(b"[1]")
    real = Path.read_bytes
    calls: list[int] = []

    def flaky(self: Path) -> bytes:
        calls.append(1)
        if len(calls) == 1:
            raise PermissionError(13, "locked")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", flaky)
    monkeypatch.setattr(workspace_mod.time, "sleep", lambda s: None)
    assert read_bytes(path) == b"[1]"
    assert len(calls) == 2
