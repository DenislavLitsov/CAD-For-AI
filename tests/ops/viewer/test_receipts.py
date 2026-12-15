"""Retrieval receipts are scoped to signed rows, without logging any note contents."""

import json

from cad_for_ai import call
from cad_for_ai.core import link
from cad_for_ai.lib.viewer import receipts, store
from cad_for_ai.testing import fixture_model
from cad_for_ai.viewer.project import _events as watched_events


def _events(ws):
    log = ws.state / "events.jsonl"
    return [event for line in log.read_bytes().splitlines() if (event := json.loads(line))["ev"] == "receipt"]


def _cube(ws, name="part"):
    return ws.save(fixture_model("cube")[0], name, op="test", result=None)


def test_pinned_selection_receipt_excludes_cleared_empty_and_unverified(ws):
    assert call("viewer.selection").ok
    first = _cube(ws)
    items = [{"kind": "point", "at_mm": [i, 1, 0]} for i in range(3)]
    store.write_selection(ws, {"model": "part", "items": items}, base_rev=0)
    ws.save(fixture_model("box")[0], "part", op="test", result=None)
    assert call("viewer.selection", max_items=1).ok
    (event,) = _events(ws)
    assert (event["name"], event["v"], event["hash"], event["rev"]) == ("part", 1, first.hash, 1)
    assert event["kind"] == "selection" and event["shown"] == 1 and event["total"] == 3
    assert "at_mm" not in str(event) and receipts.valid_receipt(ws.root, event)
    assert not receipts.valid_receipt(ws.root.parent, event)
    assert not receipts.valid_receipt(ws.root, {**event, "v": 2})
    log = ws.state / "events.jsonl"
    with log.open("ab") as stream:
        stream.write(json.dumps({**event, "v": 2}).encode() + b"\n")
    _, watched = watched_events(log)
    verified = [row for row in watched if row["ev"] == "receipt"]
    assert verified == [{k: v for k, v in event.items() if k != "sig"}]
    store.write_selection(ws, {"active": False}, base_rev=1)
    assert call("viewer.selection").ok
    path = ws.state / "viewer/selection.json"
    path.write_text(json.dumps({**json.loads(path.read_bytes()), "active": True}))
    assert not call("viewer.selection").data["verified"]
    assert len(_events(ws)) == 2  # original plus the forged line


def test_receipt_only_describes_verified_filtered_rows_and_excerpts(ws):
    _cube(ws)
    for rev, value in enumerate(["first secret " * 25, "second secret", "third secret"]):
        state = store.update_notes(ws, "add", {"model": "part", "text": value}, base_rev=rev)
    one, two, three = (n["id"] for n in state["notes"])
    path = ws.state / "viewer/notes.json"
    changed = json.loads(path.read_bytes())
    changed["notes"][-1]["text"] = "tampered"
    path.write_text(json.dumps(changed))
    assert call("viewer.notes", answer=[two], reply="reply secret").ok
    assert not call("viewer.notes", ids=["n:missing"]).ok
    assert call("viewer.notes", status="answered").ok
    assert not _events(ws)
    assert call("viewer.notes").ok
    assert call("viewer.notes", ids=[one, one, three]).ok
    assert call("viewer.notes", status="done").ok
    listing, direct, closed = _events(ws)
    assert listing["pins"] == [[one, 1, True]] and listing["rev"] == 4
    assert direct["pins"] == [[one, 1, False]]
    assert closed["pins"] == [[two, 2, False]]
    assert "secret" not in str(_events(ws)) and three not in str(_events(ws))
    assert all(receipts.valid_receipt(ws.root, item) for item in _events(ws))


def test_receipt_bound_and_signed_even_with_long_client_and_many_notes(ws, monkeypatch):
    model = _cube(ws)
    monkeypatch.setenv("CADFORAI_CLIENT", "🧩" * 128)
    pins = [
        {"verified": True, "model": "part", "v": 1, "hash": model.hash, "id": f"n:{i:08x}", "no": i + 1}
        for i in range(500)
    ]
    token = link.call_id.set("1-2")
    try:
        receipts.notes_read(ws, 500, pins, set())
        receipts.notes_read(ws, 501, [{**pins[0], "hash": "0" * 64}, {**pins[1], "v": 2}], set())
    finally:
        link.call_id.reset(token)
    records = _events(ws)
    assert len(records) == 16 and sum(len(r["pins"]) for r in records) == 500
    assert all(receipts.valid_receipt(ws.root, r) for r in records)
    assert max(map(len, (ws.state / "events.jsonl").read_bytes().splitlines())) < 4096


def test_receipt_failure_never_breaks_the_read(ws, monkeypatch):
    _cube(ws)
    store.write_selection(ws, {"model": "part"}, base_rev=0)
    store.update_notes(ws, "add", {"model": "part", "text": "Question"}, base_rev=0)

    def denied(_):
        raise PermissionError("local state is not writable")

    monkeypatch.setattr(link, "sign", denied)
    assert call("viewer.selection").data["verified"]
    assert call("viewer.notes").data["open_count"] == 1
    assert not _events(ws)
