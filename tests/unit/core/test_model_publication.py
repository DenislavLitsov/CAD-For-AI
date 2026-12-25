"""A reader must see one coherent set of output revisions, including on a cache hit."""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from cad_for_ai import call
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.kernel import guards
from cad_for_ai.testing import fixture_model


def cube(size: int):
    return fixture_model("cube", size_mm=size)[0]


def save(ws: Workspace, name: str, size: int):
    return ws.save(cube(size), name, op="example", result=None)


def events(ws: Workspace):
    path = ws.state / "events.jsonl"
    if not path.exists():
        return []
    return [row for line in path.read_bytes().splitlines() if (row := json.loads(line))["ev"] == "model"]


def test_readers_see_previous_versions_until_every_output_is_ready(ws: Workspace):
    """Stop a real writer between roles. Both the shared instance and a new reader stay usable."""
    for name in ("box-base", "box-lid", "box"):
        save(ws, name, 5)
    previous = ws.names()
    old_events = events(ws)
    paused, resume = Event(), Event()

    def write():
        with ws.saving_names(["box-base", "box-lid", "box"]):
            save(ws, "box-base", 8)
            paused.set()
            assert resume.wait(20)
            save(ws, "box-lid", 9)
            save(ws, "box", 10)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(write)
        try:
            assert paused.wait(20)
            assert ws.names() == previous
            assert Workspace(ws.root).names() == previous
            assert events(ws) == old_events
        finally:
            resume.set()
        future.result(timeout=20)
    assert {key: len(rows) for key, rows in ws.names().items()} == dict.fromkeys(previous, 2)
    assert [row["name"] for row in events(ws)[len(old_events) :]] == ["box-base", "box-lid", "box"]


def test_failed_role_leaves_no_version_or_notification_and_next_save_works(ws: Workspace):
    save(ws, "old", 7)
    before, initial_events = ws.names(), events(ws)
    with pytest.raises(CadError) as caught, ws.saving_names(["old", "new", "last"]):
        save(ws, "old", 10)
        save(ws, "new", 9)
        save(ws, "Invalid", 8)
    assert caught.value.code == "E_REF_SYNTAX"
    assert ws.names() == Workspace(ws.root).names() == before
    assert events(ws) == initial_events
    assert str(save(ws, "new", 9)) == "new@v1"
    assert str(save(ws, "old", 10)) == "old@v2"


def test_process_exit_mid_save_does_not_publish_a_partial_set(ws: Workspace):
    save(ws, "box", 5)
    history = ws.names()
    initial_events = events(ws)
    child = """
import os
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.testing import fixture_model
ws = Workspace.find()
with ws.saving_names(["box", "lid"]):
    ws.save(fixture_model("cube", size_mm=8)[0], "box", op="example", result=None)
    os._exit(37)
"""
    done = subprocess.run([sys.executable, "-c", child], cwd=ws.root, timeout=30, check=False)
    assert done.returncode == 37
    reopened = Workspace(ws.root)
    assert reopened.names() == history and events(reopened) == initial_events
    assert str(save(reopened, "box", 8)) == "box@v2"


def test_external_sync_between_roles_is_never_overwritten(ws: Workspace):
    save(ws, "kept", 8)
    path = ws.state / "names.json"
    incoming = {"elsewhere": ws.names()["kept"]}
    replacement = ws.state / "new-history.json"
    replacement.write_text(json.dumps(incoming), encoding="utf-8")
    initial_events = events(ws)
    with pytest.raises(CadError, match="history changed outside"), ws.saving_names(["base", "lid"]):
        save(ws, "base", 10)
        replacement.replace(path)
        save(ws, "lid", 7)
    assert Workspace(ws.root).names() == incoming
    assert events(ws) == initial_events
    assert not list(ws.state.glob(".names.json.*.tmp"))


def test_repeated_target_preserves_parent_revision_and_event_order(ws: Workspace):
    with ws.saving_names(["model", "model", "copy"]):
        one = save(ws, "model", 1)
        two = ws.save(cube(2), "model", op="move", result=None, parent=one.hash)
        assert two == save(ws, "model", 2)
        assert str(save(ws, "copy", 3)) == "copy@v1"
    assert [str(one), str(two)] == ["model@v1", "model@v2"]
    assert [(row["name"], row["v"], row["parent_v"]) for row in events(ws)] == [
        ("model", 1, None),
        ("model", 2, 1),
        ("copy", 1, None),
    ]
    with ws.saving_names(["model", "model"]):
        assert ws.renew_name("model@v1") == "model@v3"
        assert ws.renew_name("model@v2") == "model@v4"
    assert [row["v"] for row in events(ws)[-2:]] == [3, 4]
    assert ws.resolve("model").hash == two.hash


def test_a_group_of_renewed_names_says_what_one_of_them_lacks(ws: Workspace):
    """An earlier answer with two outputs is given once more. model@v2 was made from v1, and v3 has come since: that is told
    when the group is saved, and also the second time, when nothing has to be saved."""
    first = save(ws, "model", 1)
    for name, size in (("model", 2), ("model", 3), ("copy", 5), ("copy", 6)):
        save(ws, name, size)
    for _ in range(2):
        with guards.collect_warnings() as said, ws.saving_names(["model", "copy"]):
            assert ws.renew_name("model@v2", parent=first.hash, seen=[first.hash]) == "model@v4"
            assert ws.renew_name("copy@v1") == "copy@v3"
        assert [w["msg"].partition(";")[0] for w in said] == ["model moved to v3 while this op read v1"]
    assert ws.resolve("model").hash == ws.resolve("model@v2").hash


def split(*, cache: bool = True):
    return call("mesh.split", model="fixture:cube", plane="plane:z=5", save_as="unit", cache=cache)


def test_real_calls_and_cache_hits_commit_once_before_the_first_event(ws: Workspace, monkeypatch):
    commits, observed = [], []
    write, notify = Workspace._commit_names, Workspace._model_event

    def record(self, names, expected):
        commits.append(set(names))
        write(self, names, expected)

    def watch(self, name, rows, **kwargs):
        observed.append({k: records[-1]["v"] for k, records in Workspace(self.root).names().items()})
        notify(self, name, rows, **kwargs)

    monkeypatch.setattr(Workspace, "_commit_names", record)
    monkeypatch.setattr(Workspace, "_model_event", watch)
    keys = {"unit-above", "unit-below"}
    fresh = split()
    assert fresh.ok and not fresh.meta["cached"]
    assert commits == [keys] and observed == [dict.fromkeys(keys, 1)] * 2
    assert set(fresh.models.values()) == {f"{k}@v1" for k in keys}
    for name in keys:
        save(ws, name, 5)
    commits.clear()
    observed.clear()
    cached = split()
    assert cached.ok and cached.meta["cached"]
    assert set(cached.models.values()) == {f"{k}@v3" for k in keys}
    assert commits == [keys] and observed == [dict.fromkeys(keys, 3)] * 2
    commits.clear()
    observed.clear()
    assert split().models == cached.models
    assert split(cache=False).models == cached.models
    assert not commits and not observed


def test_cache_renewal_never_publishes_a_subset_on_error(ws: Workspace, monkeypatch):
    assert split().ok
    for name in ("unit-above", "unit-below"):
        save(ws, name, 8)
    before, initial_events = ws.names(), events(ws)
    renew = Workspace.renew_name
    visits = []

    def interrupted(self, ref, **kwargs):
        visits.append(ref)
        if len(visits) == 2:
            raise CadError("E_MODEL_LOAD", "history unavailable", "retry")
        return renew(self, ref, **kwargs)

    with monkeypatch.context() as patches:
        patches.setattr(Workspace, "renew_name", interrupted)
        failed = split()
    assert not failed.ok and failed.error.code == "E_MODEL_LOAD"
    assert ws.names() == before and events(ws) == initial_events
    replayed = split()
    assert replayed.ok and replayed.meta["cached"]
    assert replayed.models == {"above": "unit-above@v3", "below": "unit-below@v3"}


@pytest.mark.parametrize("restore", ["partial", "swapped"])
def test_cache_miss_after_a_different_history_is_restored(ws: Workspace, restore: str):
    """Every object still exists, but an older or conflicting copy reassigned a version."""
    first = split()
    assert first.ok
    expected = {role: ws.resolve(ref).hash for role, ref in first.models.items()}
    assert expected["above"] != expected["below"]
    incoming = ws.names()
    if restore == "partial":
        del incoming["unit-above"]
    else:
        incoming["unit-above"], incoming["unit-below"] = incoming["unit-below"], incoming["unit-above"]
    path = ws.state / "synced-history.json"
    path.write_text(json.dumps(incoming), encoding="utf-8")
    path.replace(ws.state / "names.json")
    assert all(ws.has_object(digest) for digest in expected.values())
    repaired = split()
    assert repaired.ok and not repaired.meta["cached"]
    for role, ref in repaired.models.items():
        assert ws.resolve(ref).hash == expected[role]
    assert split().meta["cached"]


@pytest.mark.parametrize("cached", [True, False])
def test_unwritable_history_leaves_both_heads_and_events_intact(ws: Workspace, monkeypatch, cached: bool):
    assert split().ok
    for name in ("unit-above", "unit-below"):
        save(ws, name, 8)
    before, initial_events = ws.names(), events(ws)
    from cad_for_ai.core import workspace

    replace = workspace._replace

    def blocked(source, destination):
        if destination == ws.state / "names.json":
            raise OSError("no space for model history")
        replace(source, destination)

    with monkeypatch.context() as patches:
        patches.setattr(workspace, "_replace", blocked)
        failed = split(cache=cached)
    assert not failed.ok and failed.error.code != "E_INTERNAL"
    assert not list(ws.state.glob(".names.json.*.tmp"))
    assert Workspace(ws.root).names() == before and events(ws) == initial_events
    assert split(cache=cached).models == {"above": "unit-above@v3", "below": "unit-below@v3"}


def test_changed_binding_between_cache_validation_and_publication_is_rejected(ws: Workspace, monkeypatch):
    from cad_for_ai.core.cache import Cache

    assert split().ok
    for name in ("unit-above", "unit-below"):
        save(ws, name, 8)
    incoming = ws.names()
    incoming["unit-below"][0] = dict(incoming["unit-above"][0])
    replacement = ws.state / "synced-history.json"
    replacement.write_text(json.dumps(incoming), encoding="utf-8")
    previous_events = events(ws)
    lookup = Cache.get

    def restore(self, key):
        hit = lookup(self, key)
        if hit and hit.op.startswith("mesh.split"):
            replacement.replace(ws.state / "names.json")
        return hit

    with monkeypatch.context() as patches:
        patches.setattr(Cache, "get", restore)
        replaced = split()
    assert not replaced.ok and replaced.error.code == "E_MODEL_LOAD"
    assert ws.names() == incoming and events(ws) == previous_events
    assert split().models == {"above": "unit-above@v3", "below": "unit-below@v3"}
