"""Saved picks, stable refs, version changes, assembly frames and compact answers."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from cad_for_ai import call
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.registry import Registry
from cad_for_ai.core.render import estimate_tokens
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.lib.viewer import presence, store
from cad_for_ai.testing import fixture_model


def _save(ws: Workspace, fixture: str = "cube") -> None:
    ws.save(fixture_model(fixture)[0], "block", op="test", result=None)


def test_selection_and_clear(ws: Workspace) -> None:
    empty = call("viewer.selection")
    assert empty.ok and empty.summary == "Nothing is selected in the CAD_For_AI viewer for this folder"
    assert not empty.data["active"] and not empty.data["items"]["rows"]
    _save(ws)
    payload = {
        "model": "block",
        "v": 1,
        "items": [
            {"kind": "face", "ref": "cube.top", "at_mm": [0, 0, 10]},
            {"kind": "finding", "result": "r:abcd1234", "letter": "B", "code": "FDM_OVERHANG", "at_mm": [1, 2, 0]},
        ],
    }
    accepted = store.write_selection(ws, payload, base_rev=0)
    assert accepted["rev"] == 1 and accepted["verified"] and "sig" not in accepted
    selected = call("viewer.selection")
    assert selected.ok and selected.data["active"]
    assert selected.data["verified"] and selected.data["latest"]
    assert selected.data["model"] == "block@v1" and selected.data["viewer"] == "closed"
    assert estimate_tokens(str(selected)) <= 200
    rows = selected.data["items"]["rows"]
    assert rows[0] == ["face", "block@v1::cube.top", "plane", None, 100, [0, 0, 10]]
    assert rows[1][1:3] == ["r:abcd1234/B", "FDM_OVERHANG"]
    assert call("viewer.selection", max_items=1).data["items"]["rows"] == rows[:1]
    with pytest.raises(CadError, match="E_VIEW_STALE_REV"):
        store.write_selection(ws, {"active": False}, base_rev=0)
    store.write_selection(ws, {"active": False}, base_rev=1)
    cleared = call("viewer.selection")
    assert not cleared.data["active"] and cleared.data["items"]["rows"] == rows
    assert cleared.data["age_s"] >= 0 and cleared.id != selected.id


def test_newer_version_preserves_old_target(ws: Workspace) -> None:
    _save(ws)
    store.write_selection(ws, {"model": "block", "items": [{"kind": "face", "ref": "cube.top"}]}, base_rev=0)
    _save(ws, "box")
    read = call("viewer.selection")
    assert read.ok and read.data["verified"] and not read.data["latest"]
    assert read.data["items"]["rows"][0][1] == "block@v1::cube.top"
    assert "W_REF_UNSTABLE" in {w["code"] for w in read.warn}
    store.write_selection(ws, {"model": "block", "v": 1, "items": []}, base_rev=1)
    whole = call("viewer.selection")
    assert whole.data["model"] == "block@v1" and not whole.data["latest"] and whole.data["active"]


def test_signed_pose(ws: Workspace) -> None:
    assembly = fixture_model("asm_hinge")[0]
    ws.save(assembly, "rig", op="test", result=None)
    pose = {"hinge": 30}
    at = (assembly.pose(pose)["lid"] @ [0, 0, 4, 1])[:3]
    payload = {"model": "rig", "pose": pose, "items": [{"kind": "face", "ref": "lid/lid.top", "at_mm": at.tolist()}]}
    store.write_selection(ws, payload, base_rev=0)
    picked = call("viewer.selection")
    assert picked.ok and picked.data["pose"] == pose
    assert picked.data["items"]["rows"][0][1] == "rig@v1::lid/lid.top"
    item = picked.unwrap().data["items"]["rows"][0]
    placed = ws.load("rig").pose(picked.data["pose"])["lid"] @ [0, 0, 4, 1]
    np.testing.assert_allclose(item[-1], placed[:3], atol=1e-6)
    pin = {"model": "rig", "pose": pose, "ref": "lid/lid.top", "at_mm": at.tolist(), "text": "Here at 30 degrees"}
    store.update_notes(ws, "add", pin, base_rev=0)
    assert call("viewer.notes").data["notes"]["rows"][0][4] == pose
    for value, code in [
        ({"explode": 1}, "E_PARAM_UNKNOWN"),
        ({"hinge": "30deg"}, "E_PARAM_TYPE"),
        ({"hinge": float("inf")}, "E_PARAM_TYPE"),
    ]:
        with pytest.raises(CadError, match=code):
            store.write_selection(ws, {**payload, "pose": value}, base_rev=1)
        with pytest.raises(CadError, match=code):
            store.update_notes(ws, "add", {**pin, "pose": value}, base_rev=1)
    assert store.read_selection(ws)["rev"] == 1 and store.read_notes(ws)["rev"] == 1


def test_heartbeat_and_unverified_selection(ws: Workspace, tmp_path: Path) -> None:
    _save(ws)
    presence.publish(ws, inst="test")
    try:
        assert call("viewer.selection").data["viewer"] == "open"
        elsewhere = Workspace(tmp_path)
        presence.publish(elsewhere, inst="test")
        other = call("viewer.selection")
        assert other.data["viewer"] == "elsewhere"
        assert any(w["code"] == "W_VIEWER_ELSEWHERE" and tmp_path.as_posix() in w["msg"] for w in other.warn)
    finally:
        presence.remove("test")
    payload = {"model": "block", "items": [{"kind": "point", "at_mm": [1, 2, 3]}], "via": "hosted"}
    store.write_selection(ws, payload, base_rev=0)
    trusted = call("viewer.selection")
    assert trusted.data["via"] == "hosted" and trusted.data["verified"]
    path = ws.state / "viewer" / "selection.json"
    changed = json.loads(path.read_bytes())
    changed.pop("via")
    path.write_text(json.dumps(changed))
    untrusted = call("viewer.selection")
    assert not untrusted.data["verified"] and any(w["code"] == "W_NOTE_UNVERIFIED" for w in untrusted.warn)
    cleared = store.write_selection(ws, {"active": False}, base_rev=1)
    assert not cleared["items"]


def test_viewer_search(tmp_path: Path) -> None:
    registry = Registry(plugins=False, cache_dir=tmp_path)
    for name in ("CAD_For_AI", "CAD-For-AI", "CAD For AI"):
        assert registry.find(f"selected in the {name} viewer", limit=1)[0].name == "viewer.selection"
        assert registry.find(f"notes in the {name} viewer", limit=1)[0].name == "viewer.notes"
