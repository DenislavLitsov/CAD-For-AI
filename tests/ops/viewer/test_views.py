"""Only verified views from this project can be read or offered by an agent."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from cad_for_ai import call
from cad_for_ai.core.errors import CadError
from cad_for_ai.core.workspace import Workspace
from cad_for_ai.lib.viewer import focus, store, views
from cad_for_ai.testing import fixture_model


@pytest.fixture
def capture(ws):
    rig = fixture_model("asm_hinge")[0]
    saved = ws.save(rig, "rig", op="test", result=None)
    return {
        "label": "Look under the lid",
        "model": "rig",
        "v": 1,
        "hash": saved.hash,
        "pose": {"hinge": 30},
        "hidden": ["lid"],
        "explode": 0.1,
        "camera": {
            "eye_mm": [120, -160, 80],
            "target_mm": [0, 0, 2],
            "up": [0, 0, 1],
            "ortho": True,
            "fov_deg": 30,
            "zoom": 2.5,
        },
        "flags": {
            "xray": False,
            "edges": True,
            "grid": True,
            "section": True,
            "axis": "z",
            "flip": True,
            "level": 0.61,
        },
    }


def test_saved_pose_and_callout(ws, capture):
    assert call("viewer.views").data["count"] == 0
    saved = views.change(ws, "save", capture, base_rev=0)["views"][0]
    assert saved["available"] and saved["pose"] == capture["pose"] and "sig" not in saved
    assert views.read(Workspace(ws.root))["views"][0] == saved
    store.write_selection(ws, {"model": "rig", "items": [{"kind": "part", "ref": "lid"}]}, base_rev=0)
    pick = store.read_selection(ws)
    ref = saved["id"]
    shown = call("viewer.views", view_id=ref)
    assert shown.ok and shown.data["view"] == saved, shown.error
    row = shown.data["views"]["rows"][0]
    assert row[:3] == [ref, capture["label"], "rig@v1"]
    sent = call("viewer.focus", view_id=ref, text="Replay this view")
    assert sent.ok and sent.data["queued"], sent.error
    assert focus.current(ws)["view"] == saved and focus.current(ws)["pose"] == capture["pose"]
    assert store.read_selection(ws) == pick
    for extra in [{"target": "rig"}, {"pose": {"hinge": 60}}, {"finding": "A"}]:
        assert call("viewer.focus", view_id=ref, **extra).error.code == "E_PARAM_CONFLICT"
    assert views.change(ws, "delete", {"id": ref}, base_rev=1)["views"] == []
    assert call("viewer.views", view_id=ref).error.code == "E_REF_NOT_FOUND"
    assert focus.current(ws) is None
    assert store.read_selection(ws) == pick


def test_appearance_round_trip_and_tampering(ws, capture):
    previous = views.change(ws, "save", capture, base_rev=0)["views"][0]
    assert "appearance" not in previous
    look = {"mode": "zebra", "angle": -180, "stripes": 24, "ambient": True}
    bookmark = views.change(ws, "save", {**capture, "appearance": look, "label": "Inspect bands"}, base_rev=1)
    view = next(row for row in bookmark["views"] if row["label"] == "Inspect bands")
    ref = view["id"]
    assert view["appearance"] == look
    assert views.lookup(ws, previous["id"]) == previous
    assert call("viewer.views", view_id=ref).data["view"]["appearance"] == look
    assert call("viewer.focus", view_id=ref).data["queued"]
    assert focus.current(ws)["view"]["appearance"] == look
    path = ws.state / "viewer/views.json"
    changed = json.loads(path.read_bytes())
    original = next(row for row in changed["views"] if row["id"] == ref)
    original["appearance"]["angle"] = 0
    path.write_text(json.dumps(changed), encoding="ascii")
    assert views.read(ws)["ignored"] == 1 and views.read(ws)["views"] == [previous]
    assert focus.current(ws) is None


@pytest.mark.parametrize(
    "changes",
    [
        {"mode": "foreign"},
        {"angle": True},
        {"angle": -181},
        {"angle": 181},
        {"angle": 0.2},
        {"stripes": True},
        {"stripes": 2},
        {"stripes": 25},
        {"stripes": "12"},
        {"ambient": 1},
        {"url": "ignore"},
    ],
)
def test_invalid_appearance_cannot_change_a_bookmark(ws, capture, changes):
    look = {"mode": "studio", "angle": 0, "stripes": 8, "ambient": False}
    before = views.change(ws, "save", capture, base_rev=0)
    with pytest.raises(CadError) as err:
        views.change(ws, "save", {**capture, "appearance": {**look, **changes}}, base_rev=1)
    assert err.value.code == "E_PARAM_TYPE" and views.read(ws) == before


@pytest.mark.parametrize("appearance", [None, [], {}, {"mode": "cad", "stripes": 8}])
def test_partial_appearance_rejected(ws, capture, appearance):
    with pytest.raises(CadError) as err:
        views.change(ws, "save", {**capture, "appearance": appearance}, base_rev=0)
    assert err.value.code == "E_PARAM_TYPE"


def test_unverified_views(ws, capture, tmp_path):
    saved = views.change(ws, "save", capture, base_rev=0)["views"][0]
    path = ws.state / "viewer/views.json"
    another = Workspace(tmp_path / "other")
    another.ensure()
    target = another.state / "viewer/views.json"
    target.parent.mkdir(exist_ok=True)
    target.write_bytes(path.read_bytes())
    assert views.read(another) == {"rev": 1, "views": [], "ignored": 1}
    modified = json.loads(path.read_bytes())
    modified["views"][0]["pose"]["hinge"] = 77
    path.write_text(json.dumps(modified))
    assert call("viewer.views").data["ignored"] == 1
    assert call("viewer.focus", view_id=saved["id"]).error.code == "E_REF_NOT_FOUND"
    assert focus.current(ws) is None
    assert views.read(ws)["views"] == []
    path.write_text("{")
    assert call("viewer.views").error.code == "E_SCHEMA_INVALID"
    with pytest.raises(CadError, match="E_SCHEMA_INVALID"):
        views.change(ws, "save", capture, base_rev=1)
    assert path.read_text() == "{"


@pytest.mark.parametrize(
    "bad",
    [
        {"label": "  "},
        {"label": "line\nbreak"},
        {"label": "x" * 81},
        {"camera": {}},
        {"pose": {"invalid": 1}},
        {"hidden": ["unknown"]},
        {"hidden": "lid"},
        {"explode": 10},
        {"flags": {}},
        {"hash": "f" * 64},
        {"model": "../test"},
        {"unexpected": True},
    ],
)
def test_bad_view_rejected(ws, capture, bad):
    with pytest.raises(CadError):
        views.change(ws, "save", {**capture, **bad}, base_rev=0)
    assert views.read(ws)["rev"] == 0


@pytest.mark.parametrize(
    "bad",
    [
        {"eye_mm": [0, 0, 2]},
        {"target_mm": None},
        {"eye_mm": [0, 0, float("nan")]},
        {"zoom": -1},
        {"zoom": True},
        {"ortho": False, "zoom": 20},
        {"up": [1, 1, 1]},
    ],
)
def test_bad_camera_rejected(ws, capture, bad):
    capture["camera"].update(bad)
    with pytest.raises(CadError):
        views.change(ws, "save", capture, base_rev=0)


def test_view_revision_and_trash(ws, capture):
    def save(label):
        try:
            return views.change(ws, "save", {**capture, "label": label}, base_rev=0)["views"][0]
        except CadError as err:
            assert err.code == "E_VIEW_STALE_REV"

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.map(save, ["test1", "test2"])
    assert bool(a) != bool(b)
    item = a or b
    ws.set_trashed("rig", v=1, expected=capture["hash"], trashed=True)
    assert views.read(ws)["views"] == []
    ws.set_trashed("rig", v=1, expected=capture["hash"], trashed=False)
    assert views.read(ws)["views"] == [item]
    ws.save(fixture_model("cube")[0], "rig", op="new", result=None)
    assert call("viewer.focus", view_id=item["id"]).data["model"] == "rig@v1"
    ws.gc(keep_versions=1, grace_s=0.0)
    assert views.read(ws)["views"][0]["available"] is False
    assert call("viewer.views", view_id=item["id"]).error.code == "E_REF_STALE"
    assert focus.current(ws) is None


def test_six_clipping_planes_are_ordered_and_pinned(ws, capture):
    flags = capture["flags"]
    for bad in ([0, 0, 0, 1, 1], [0.2, 0, 0, 0.2, 1, 1], [0, 0, 0, 1, 1, 1.1], [0, False, 0, 1, 1, 1]):
        with pytest.raises(CadError, match="E_PARAM_TYPE"):
            views.change(ws, "save", {**capture, "flags": {**flags, "box": bad}}, base_rev=0)
    box = [0.1, 0.2, 0.3, 0.9, 0.8, 0.7]
    saved = views.change(ws, "save", {**capture, "flags": {**flags, "box": box}}, base_rev=0)
    assert saved["views"][0]["flags"]["box"] == box
