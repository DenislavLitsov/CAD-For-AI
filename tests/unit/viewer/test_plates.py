"""Print bed previews, explicit saves, concurrent edits and untrusted inputs."""

import copy

import pytest

from cad_for_ai.core.errors import CadError
from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer.jobs import ViewerError
from cad_for_ai.viewer.plates import edit
from cad_for_ai.viewer.project import Project


@pytest.fixture
def plate_request(ws):
    h = ws.save(fixture_model("cube")[0], "support", op="fixture", result=None)
    source = {"model": "support", "v": 1, "expected": h.hash}
    return {
        "bed_mm": [220, 220, 250],
        "gap_mm": 5,
        "edge_mm": 2.5,
        "items": [{"id": "a", "source": source, "at_mm": [20, 25]}, {"id": "b", "source": source, "at_mm": [38, 27]}],
    }


def test_previews_publish_nothing_and_a_save_is_versioned(ws, plate_request):
    before = ws.names()
    preview = edit(ws, "plate/check", plate_request)
    assert preview["ready"] and ws.names() == before
    saved = edit(ws, "plate/save", {**plate_request, "name": "tray", "reviewed": preview["hash"]})
    assert saved["hash"] == preview["hash"] and saved["v"] == 1
    base = {"model": "tray", "v": 1, "expected": saved["hash"]}
    report = edit(ws, "plate/open", base)
    assert report == preview
    new = {
        **plate_request,
        "items": [
            {"id": key, "source": base, "part": key, "at_mm": item["at_mm"], "rotate_deg": item["rotate_deg"]}
            for key, item in report["items"].items()
        ],
    }
    new["items"][0]["at_mm"] = [100, 110]
    changed = edit(ws, "plate/check", new)
    save = {**new, "base": base, "name": "tray", "reviewed": changed["hash"]}
    assert edit(ws, "plate/save", save)["v"] == 2
    with pytest.raises(CadError) as err:
        edit(ws, "plate/save", save)
    assert err.value.code == "E_VIEW_STALE_REV"
    assert edit(ws, "plate/open", base) == preview
    assert len(ws.names()["tray"]) == 2 and ws.names()["support"] == before["support"]


@pytest.mark.parametrize("reason", ["path", "v", "hash", "extra", "part", "duplicate", "brim", "bad_kind"])
def test_inputs_are_pinned_to_a_saved_version(ws, plate_request, reason):
    data = copy.deepcopy(plate_request)
    row = data["items"][0]
    if reason == "path":
        row["source"] = {"file": "../not-a-source.stl"}
    elif reason == "v":
        row["source"]["v"] = True
    elif reason == "hash":
        row["source"]["expected"] = "0" * 64
    elif reason == "extra":
        row["source"]["path"] = "outside"
    elif reason == "part":
        row["part"] = "foot"
    elif reason == "duplicate":
        row["id"] = "b"
    elif reason == "brim":
        data["overrides"] = {"brim": 0}
    else:
        data["items"] = [None]
    with pytest.raises((CadError, ValueError)):
        edit(ws, "plate/check", data)
    assert list(ws.names()) == ["support"]


def test_revalidation_of_reviewed_placement_and_trashed_input(ws, plate_request):
    preview = edit(ws, "plate/check", plate_request)
    submit = {**plate_request, "name": "tray", "reviewed": preview["hash"]}
    with pytest.raises(CadError, match="changed"):
        edit(ws, "plate/save", {**submit, "gap_mm": 1})
    with pytest.raises(CadError, match="already in use"):
        edit(ws, "plate/save", {**submit, "name": "support"})
    with pytest.raises(ValueError, match="reviewed print plate"):
        edit(ws, "plate/save", {**submit, "name": "support", "base": plate_request["items"][0]["source"]})
    ws.set_trashed("support", v=1, expected=plate_request["items"][0]["source"]["expected"], trashed=True)
    with pytest.raises(CadError, match="changed"):
        edit(ws, "plate/save", submit)
    with pytest.raises(CadError, match="already in use"):
        h = ws.save(fixture_model("cube")[0], "another", op="fixture", result=None)
        for row in submit["items"]:
            row["source"] = {"model": "another", "v": 1, "expected": h.hash}
        edit(ws, "plate/save", {**submit, "name": "support"})
    assert "tray" not in ws.names()


def test_refuse_to_publish_collisions_and_read_only(ws, plate_request):
    plate_request["items"][0]["at_mm"] = [38, 27]
    invalid = edit(ws, "plate/check", plate_request)
    assert not invalid["ready"] and invalid["issues"][0]["kind"] == "overlap"
    submit = {**plate_request, "name": "new", "reviewed": invalid["hash"]}
    with pytest.raises(CadError, match="overlap"):
        edit(ws, "plate/save", submit)
    p = Project(ws.root)
    try:
        p.read_only = True
        with pytest.raises(ViewerError) as denied:
            p.plate("plate/save", submit)
        assert denied.value.status == 403
    finally:
        p.close()
    assert "new" not in ws.names()
