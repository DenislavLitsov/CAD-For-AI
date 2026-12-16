"""Verify signed, revision-specific AI callouts without touching human picks or camera state."""

import json
import shutil

import pytest

from cad_for_ai import call
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.lib.viewer import focus, presence, store
from cad_for_ai.testing import fixture_model


def _block(ws: Workspace, size: float = 10):
    return ws.save(fixture_model("cube", size_mm=size)[0], "block", op="test", result=None)


def test_face_and_dismiss(ws):
    source = _block(ws)
    store.write_selection(ws, {"model": "block", "v": 1, "items": [{"kind": "face", "ref": "cube.bottom"}]}, base_rev=0)
    saved = store.read_selection(ws)
    assert not call("viewer.focus").data["queued"] and focus.current(ws) is None
    result = call("viewer.focus", target="block::cube.top", text="Confirm this face")
    assert result.ok and result.data["model"] == "block@v1" and result.data["ttl_s"] == 300
    item = focus.current(ws)
    assert item["v"] == 1 and item["hash"] == source.hash and item["ref"] == "cube.top"
    assert item["text"] == "Confirm this face" and "sig" not in item and "folder" not in item
    _block(ws, 12)
    assert focus.current(ws) == item
    assert store.read_selection(ws) == saved
    assert call("viewer.focus", target="block@v2").ok
    replacement = focus.current(ws)
    assert replacement["v"] == 2 and replacement["id"] != item["id"]
    assert not focus.dismiss(ws, item["id"])["dismissed"]
    assert focus.current(ws) == replacement
    assert focus.dismiss(ws, replacement["id"])["dismissed"]
    assert focus.current(ws) is None
    assert store.read_selection(ws) == saved
    rows = [json.loads(line) for line in (ws.state / "events.jsonl").read_bytes().splitlines()]
    events = [row for row in rows if row["ev"] == "focus"]
    assert len(events) == 3 and events[-1]["id"] == replacement["id"]
    assert all("text" not in e and "sig" not in e for e in events)


def test_point_and_assembly_pose(ws):
    assembly = fixture_model("asm_hinge")[0]
    ws.save(assembly, "rig", op="test", result=None)
    assert call("viewer.focus", target="rig::lid/lid.top", pose={"hinge": "30deg"}).ok
    item = focus.current(ws)
    assert item["ref"] == "lid/lid.top" and item["pose"] == {"hinge": pytest.approx(30)}
    assert call("viewer.focus", target="rig@v1::lid/all").ok
    assert focus.current(ws)["ref"] == "lid"
    _block(ws)
    assert call("viewer.focus", target="block::point(2,1.5,3)").ok
    assert focus.current(ws)["at_mm"] == [2, 1.5, 3]
    assert not call("viewer.focus", target="rig::lid/unknown.face").ok
    assert not call("viewer.focus", target="rig", pose={"unknown": 3}).ok
    assert not call("viewer.focus", target="block", pose={"hinge": 3}).ok


def test_distance_callout_keeps_both_endpoints_on_the_measured_revision(ws):
    original = _block(ws)
    measured = call("measure.distance", a="block::cube.top", b="block::cube.bottom")
    assert measured.ok
    _block(ws, 12)
    result = call("viewer.focus", result=measured.id, text="Check the original height")
    assert result.ok and result.data["model"] == "block@v1"
    item = focus.current(ws)
    assert item["hash"] == original.hash and item["v"] == 1
    line = item["dimension"]
    assert line["distance_mm"] == pytest.approx(10)
    assert line["a_mm"][2] == pytest.approx(10) and line["b_mm"][2] == pytest.approx(0)
    assert line["mode"] == "min" and line["abs_mm"] >= 0
    assert call("viewer.focus", target="block@v2", result=measured.id).error.code == "E_REF_STALE"
    assert call("viewer.focus", target="block@v1::cube.top", result=measured.id).error.code == "E_PARAM_CONFLICT"
    assert focus.current(ws)["id"] == item["id"]
    path = ws.result_path(measured.id)
    full = json.loads(path.read_bytes())
    full["data"]["point_b_mm"] = [1, 1, 1]
    path.write_text(json.dumps(full), encoding="utf-8")
    assert focus.current(ws) is None
    assert call("viewer.focus", result=measured.id).error.code == "E_REF_STALE"


def test_distance_callout_preserves_assembly_pose(ws):
    ws.save(fixture_model("asm_hinge")[0], "rig", op="test", result=None)
    measured = call("measure.distance", a="rig::lid/lid.top", b="rig::base/base.top", pose={"hinge": 45})
    assert measured.ok and call("viewer.focus", result=measured.id).ok
    item = focus.current(ws)
    assert item["pose"] == {"hinge": pytest.approx(45)}
    # The viewer uses the stored full result, even if the agent display rounds coordinates.
    assert item["dimension"]["distance_mm"] == measured.full["data"]["distance_mm"]
    for key in ("a", "b"):
        assert item["dimension"][key + "_mm"] == measured.full["data"]["point_" + key + "_mm"]


def test_reject_distance_without_a_single_reference_frame_or_both_points(ws):
    _block(ws)
    ws.save(fixture_model("cube", size_mm=20)[0], "other", op="test", result=None)
    for args in [
        {"a": "block::cube.top", "b": "other::cube.bottom"},
        {"a": "point(0,0,0)", "b": "point(0,0,3)"},
        {"a": "block::cube.top", "b": "block::cube.bottom", "search_mm": 1},
    ]:
        measured = call("measure.distance", **args)
        assert measured.ok
        assert call("viewer.focus", result=measured.id).error.code == "E_REF_STALE"
    assert focus.current(ws) is None
    measured = call("measure.distance", a="block::cube.top", b="point(0,0,0)", mode="max")
    assert measured.ok and call("viewer.focus", result=measured.id).ok
    assert focus.current(ws)["dimension"]["mode"] == "max"


def test_report_finding(ws):
    model = fixture_model("chamfer_block", angle_deg=40, segments=64)[0]
    ws.save(model, "part", op="test", result=None)
    report = call("check.fdm", model="part")
    report.unwrap()
    i = next(i for i, row in enumerate(report.full["findings"]) if row["code"] == "FDM_OVERHANG")
    letter = chr(65 + i)
    raised = call("viewer.focus", result=report.id, finding=letter, text="Review this overhang.")
    assert raised.ok, raised.error
    item = focus.current(ws)
    finding = report.full["findings"][i]
    assert item["model"] == "part" and item["v"] == 1 and item["result"] == report.id
    assert item["finding"] == letter and item["at_mm"] == finding["at"] and item["ref"] == finding["ref"]
    other = fixture_model("chamfer_block", angle_deg=50, segments=64)[0]
    ws.save(other, "part", op="test", result=None)
    assert call("viewer.focus", target="part", result=report.id).error.code == "E_REF_STALE"
    assert call("viewer.focus", result=report.id, finding="AA").error.code == "E_REF_NOT_FOUND"
    assert focus.current(ws) == item
    # A replaced report must never inherit the old marker.
    path = ws.result_path(report.id)
    changed = json.loads(path.read_bytes())
    changed["findings"][i]["at"] = [1, 2, 3]
    path.write_text(json.dumps(changed), encoding="utf-8")
    assert focus.current(ws) is None


def test_imported_tampered_expired_and_archived_requests_are_ignored(ws, tmp_path, monkeypatch):
    source = _block(ws)
    assert call("viewer.focus", target="block@v1", text="Original").ok
    item = focus.current(ws)
    assert item
    p = ws.state / "viewer/focus.json"
    source_bytes = p.read_bytes()
    copied = Workspace(tmp_path / "duplicate")
    _block(copied)
    (copied.state / "viewer").mkdir(exist_ok=True)
    shutil.copyfile(p, copied.state / "viewer/focus.json")
    assert focus.current(copied) is None
    bad = json.loads(source_bytes)
    bad["text"] = "tampered"
    for data in (json.dumps(bad).encode(), b"{", b"[]", b"[" * 2000 + b"]" * 2000):
        p.write_bytes(data)
        assert focus.current(ws) is None
    p.write_bytes(source_bytes)
    with monkeypatch.context() as m:
        m.setattr(focus.time, "time", lambda: item["expires"] + 1)
        assert focus.current(ws) is None
    assert focus.current(ws) == item
    assert ws.set_trashed("block", v=1, expected=source.hash, trashed=True)
    assert focus.current(ws) is None
    assert call("viewer.focus", target="block@v1").error.code == "E_REF_STALE"


@pytest.mark.parametrize(
    "params",
    [
        {"text": "no location"},
        {"target": "block", "text": "z" * 2001},
        {"target": "block::"},
        {"target": "block::face()"},
        {"target": "block::bad.top"},
        {"target": "unknown"},
        {"target": "fixture:cube"},
        {"target": "file:data.stl"},
        {"result": "r:deadbeef"},
        {"finding": "A"},
    ],
)
def test_invalid_target_cannot_replace_valid_request(ws, params):
    _block(ws)
    assert call("viewer.focus", target="block").ok
    first = focus.current(ws)
    failed = call("viewer.focus", **params)
    assert not failed.ok and failed.error.code != "E_INTERNAL"
    assert first and focus.current(ws) == first


def test_reports_live_viewer_without_claiming_human_acknowledgement(ws):
    _block(ws)
    assert not call("viewer.focus", target="block").data["shown"]
    presence.publish(ws, inst="focus-test", sse_clients=1)
    try:
        result = call("viewer.focus", target="block").unwrap()
        assert result.data["viewer"] == "open" and result.data["shown"]
    finally:
        presence.remove("focus-test")
